"""
Regression test for the Travel info section dropping pet + consumable stats.

Reported (2026-06-18): Traveling info section showed 46.5% WE while Combined
Stats showed 50.5% — the 4% gap was the Reindeer pet's level-3 agility WE, which
the backend Gearset never included. Food consumables (e.g. Bagel +5% WE) were
likewise never even encoded.

Root cause: backend `Gearset` modeled only gear/rings/tools — `get_all_items()`
excluded the pet and consumable slots, and `_load_from_export` could not resolve
them (pets live in pets.py, consumables in consumables.py, not equipment.py).

Fix: `Gearset` now carries `_pet`/`_consumable`, resolves them in
`_load_from_export` (PETS_BY_NAME.get_level / Consumable.by_export_name), and
includes them in `get_all_items()` so they aggregate per-segment like gear.
"""
import base64
import gzip
import json

import pytest

from util.gearset_utils import Gearset, aggregate_gearset_stats
from util.character_export_util import Character


def _encode_gearset(items):
    """Encode a gearset items list the same way decode_gearset expects
    (gzip-compressed JSON, base64)."""
    payload = json.dumps({"items": items})
    compressed = gzip.compress(payload.encode())
    return base64.b64encode(compressed).decode()


def _guest_character():
    return Character(json.dumps({
        "name": "Guest", "game_version": "1.0", "steps": 0,
        "achievement_points": 0, "coins": 0,
        "skills": {"agility": 1}, "reputation": {},
        "inventory": {}, "bank": {}, "gear": {}, "collectibles": [],
    }))


def _reindeer_l3_and_bagel_export():
    return _encode_gearset([
        {"type": "pet", "index": 0,
         "item": json.dumps({"id": "reindeer", "species": "reindeer",
                             "level": 3, "use_ability": False, "tag": None}),
         "errors": []},
        {"type": "consumable", "index": 0,
         "item": json.dumps({"id": "bagel", "is_fine": False}),
         "errors": []},
    ])


def test_gearset_includes_pet_and_consumable_slots():
    gs = Gearset(_reindeer_l3_and_bagel_export())
    assert gs.pet is not None, "Reindeer pet should resolve from the export"
    assert gs.consumable is not None, "Bagel consumable should resolve from the export"

    slots = {slot for slot, _ in gs.get_all_items(include_pet_consumable=True)}
    assert "pet" in slots, "get_all_items() must include the pet slot"
    assert "consumable" in slots, "get_all_items() must include the consumable slot"
    # Default (equipment-only) must NOT include them, to avoid changing the many
    # activity/crafting/service callers that expect gear-only.
    default_slots = {slot for slot, _ in gs.get_all_items()}
    assert "pet" not in default_slots and "consumable" not in default_slots


def test_travel_stats_include_reindeer_agility_and_bagel_we():
    """The reported case: Reindeer L3 (+4% agility WE) + Bagel (+5% WE) must both
    be counted in travel WE. location=None excludes the Jarvonia-only travel
    bonus, isolating the two global-agility bonuses the user was missing."""
    gs = Gearset(_reindeer_l3_and_bagel_export())
    items = [item for _, item in gs.get_all_items(include_pet_consumable=True)]

    stats = aggregate_gearset_stats(
        items, "travel", None, _guest_character(),
        include_level_bonus=False, include_collectibles=False,
    )

    # Reindeer L3 agility/global WE = 4.0% -> 0.04 ; Bagel agility WE = 5.0% -> 0.05
    assert stats.get("work_efficiency", 0.0) == pytest.approx(0.09, abs=1e-6), (
        f"expected 9% WE from pet(+4%) + bagel(+5%), got {stats.get('work_efficiency')}"
    )


def test_reindeer_level_scales_we():
    """Pet WE is level-scoped: L1=1%, L2=2%, L3=4%. Confirms the level travels
    through the export and PetInfo resolution rather than defaulting."""
    char = _guest_character()
    expected = {1: 0.01, 2: 0.02, 3: 0.04}
    for level, want in expected.items():
        export = _encode_gearset([
            {"type": "pet", "index": 0,
             "item": json.dumps({"id": "reindeer", "species": "reindeer",
                                 "level": level, "tag": None}),
             "errors": []},
        ])
        items = [item for _, item in Gearset(export).get_all_items(include_pet_consumable=True)]
        stats = aggregate_gearset_stats(
            items, "travel", None, char,
            include_level_bonus=False, include_collectibles=False,
        )
        assert stats.get("work_efficiency", 0.0) == pytest.approx(want, abs=1e-6), (
            f"reindeer L{level}: expected {want} WE, got {stats.get('work_efficiency')}"
        )


def test_empty_pet_consumable_slots_are_noops():
    """A gearset with null pet/consumable entries must not error or add stats."""
    export = _encode_gearset([
        {"type": "pet", "index": 0, "item": "null", "errors": []},
        {"type": "consumable", "index": 0, "item": "null", "errors": []},
    ])
    gs = Gearset(export)
    assert gs.pet is None
    assert gs.consumable is None
    assert gs.get_all_items() == []


def _reindeer_l3_petinfo():
    from util.autogenerated.pets import PETS_BY_NAME
    return PETS_BY_NAME["Reindeer"].get_level(3)


def _bagel_consumable():
    from util.autogenerated.consumables import Consumable
    return Consumable.by_export_name("bagel")


def test_optimizer_scores_with_fixed_pet_and_consumable():
    """The travel optimizer must count the equipped pet + consumable (set via
    FIXED_TRAVEL_ITEMS) in calculate_travel_metrics, so candidate scoring reflects
    Reindeer +4% agility WE and Bagel +5% WE the same way the Travel info shows."""
    import optimize_travel_gearsets as opt

    # Pick a real route whose START location is NOT in Jarvonia, so the Reindeer
    # Jarvonia-only travel bonus is excluded and we isolate the two global-agility
    # bonuses (pet agility/global + bagel agility/global).
    route = None
    for r in opt.RAW_ROUTES.keys():
        start = r[0]
        if hasattr(start, "is_in_region") and not start.is_in_region("jarvonia"):
            route = r
            break
    assert route is not None, "expected at least one non-Jarvonia route in RAW_ROUTES"

    char = _guest_character()
    prev_fixed = opt.FIXED_TRAVEL_ITEMS
    try:
        # Baseline: empty gearset, no fixed items.
        opt.FIXED_TRAVEL_ITEMS = []
        _, base_stats = opt.calculate_travel_metrics({}, [route], char)
        base_we = base_stats.get("work_efficiency", 0.0)

        # With the equipped Reindeer L3 + Bagel as fixed items.
        opt.FIXED_TRAVEL_ITEMS = [_reindeer_l3_petinfo(), _bagel_consumable()]
        _, fixed_stats = opt.calculate_travel_metrics({}, [route], char)
        fixed_we = fixed_stats.get("work_efficiency", 0.0)
    finally:
        opt.FIXED_TRAVEL_ITEMS = prev_fixed

    # Reindeer L3 agility/global (+4%) + Bagel agility (+5%) = +9% WE over baseline.
    assert fixed_we - base_we == pytest.approx(0.09, abs=1e-6), (
        f"optimizer should score +9% WE from fixed pet+consumable; "
        f"base={base_we}, fixed={fixed_we}"
    )


def test_fixed_travel_items_empty_is_noop():
    """Default empty FIXED_TRAVEL_ITEMS must not change scoring (all other callers)."""
    import optimize_travel_gearsets as opt
    assert opt.FIXED_TRAVEL_ITEMS == [], "module default must be empty so non-travel callers are unaffected"
