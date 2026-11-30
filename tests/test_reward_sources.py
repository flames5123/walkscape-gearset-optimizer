"""Regression tests for util/reward_sources.build_reward_source_index.

The index powers the /api/item-sources "sources" section for items that are
only obtainable from an achievement, an Achievement-Points milestone, or a
faction-reputation tier (previously "No sources found").
"""
from util.reward_sources import build_reward_source_index

_VALID_TYPES = {"achievement_reward", "ap_reward", "faction_reward"}


def _all_sources(index):
    for entries in index.values():
        for s in entries:
            yield s


def test_index_nonempty_and_well_shaped():
    index = build_reward_source_index()
    assert index, "expected a non-empty reward-source index"
    # Every key is a lowercased item name; every source is one of the 3 types
    # and carries a stable 'id' (needed for add_source de-dup in app.py).
    for key, entries in index.items():
        assert key == key.lower().strip()
        assert isinstance(entries, list) and entries
        for s in entries:
            assert s["type"] in _VALID_TYPES
            assert s.get("id"), f"source missing id: {s}"


def test_all_three_source_types_present():
    types = {s["type"] for s in _all_sources(build_reward_source_index())}
    assert types == _VALID_TYPES, f"expected all three reward types, got {types}"


def test_achievement_reward_maps_item_to_achievement():
    index = build_reward_source_index()
    # 'A Bone To Pick' (normal) rewards 100x Ectoplasm.
    ecto = index.get("ectoplasm", [])
    ach = [s for s in ecto if s["type"] == "achievement_reward" and s["id"] == "a_bone_to_pick"]
    assert ach, "Ectoplasm should list the 'a_bone_to_pick' achievement source"
    assert ach[0]["difficulty"] == "normal"
    assert ach[0]["name"]  # display name resolved
    # description comes from the wiki-scraped requirements (best-effort)
    assert "description" in ach[0]


def test_ap_reward_carries_points_threshold():
    index = build_reward_source_index()
    # AP track: reaching 10 Achievement Points grants the Pathfinder.
    pathfinder = index.get("pathfinder", [])
    ap = [s for s in pathfinder if s["type"] == "ap_reward"]
    assert ap, "Pathfinder should list an ap_reward source"
    assert any(s.get("points") == 10 for s in ap), f"expected an AP threshold of 10, got {ap}"


def test_faction_reward_carries_faction_and_reputation():
    index = build_reward_source_index()
    # Erdwise tier at 5 reputation grants a Proper cape.
    cape = index.get("proper cape", [])
    fac = [s for s in cape if s["type"] == "faction_reward" and s.get("faction") == "Erdwise"]
    assert fac, "Proper cape should list an Erdwise faction_reward source"
    assert any(s.get("reputation") == 5 for s in fac), f"expected reputation 5 tier, got {fac}"


def test_ids_unique_per_item_and_type():
    # add_source() in app.py de-dupes on (id, type); ensure the index does not
    # emit two entries with the same (id, type) for a single item (which would
    # collapse into one and drop a real source).
    index = build_reward_source_index()
    for key, entries in index.items():
        seen = set()
        for s in entries:
            sig = (s["type"], s["id"])
            assert sig not in seen, f"duplicate (type,id) {sig} for item '{key}'"
            seen.add(sig)
