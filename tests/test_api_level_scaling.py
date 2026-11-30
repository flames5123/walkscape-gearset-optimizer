"""Regression tests for gear-API per-level drop scaling.

The tools-api loot rows express per-level drop scaling via ``rowWeight`` +
``minWeightScale`` + ``requirementsBonuses`` (level gate / scaling band).
``overlay_gear_api.convert_loot_tables`` translates these into the existing
level-based drop model (``initial_level`` / ``max_chance_level`` /
``final_chance``) so the proven ``get_chance_at_level`` renormalization pipeline
works unchanged.

Ground truth is the live wiki page for Sea fishing (Net)
(https://wiki.walkscape.app/wiki/Sea_fishing_(Net)):

    Level   Raw shrimp   Raw jellyfish   Pink pearl trinket   Nothing
    1- 29   75.000%      0.000%          0.000%               25%
    60- 99  29.964%      44.946%         0.0899%              25%

Raw jellyfish is gated at Fishing 30 and scales to full weight at 60. Raw shrimp
is not gated (always present). Pink pearl is an instant step at level 30.
"""

import json

import pytest

from util.item_utils import DropEntry, Quantity
from util.scrapers.old_shape_emitters import (
    _activity_table_rows_to_drops,
    _match_level_scaling_bonus,
)


SEA_FISHING_NET_TABLE = json.loads(r"""{
  "id": "sea_fishing_jarvonia_net",
  "name": "sea fishing jarvonia net",
  "category": "normal",
  "noDropChance": 0.25,
  "tableRows": [
    {"rowItemID": "raw_shrimp", "name": "Raw shrimp", "isMoney": false,
     "linearWeightScaling": true, "rowWeight": 10, "rowMinimumAmount": 1,
     "rowMaximumAmount": 1, "minWeightScale": 0.05, "requirementsBonuses": []},
    {"rowItemID": "raw_jellyfish", "name": "Raw jellyfish", "isMoney": false,
     "linearWeightScaling": true, "rowWeight": 15, "rowMinimumAmount": 1,
     "rowMaximumAmount": 1, "minWeightScale": 0.05,
     "requirementsBonuses": [{"relatedSkill": "fishing", "levelRequirement": 30,
       "levelMinScaling": 30, "levelMaxScaling": 60, "scalingWeight": 1, "xpBonus": 46}]},
    {"rowItemID": "pink_pearl_trinket", "name": "Pink pearl trinket", "isMoney": false,
     "linearWeightScaling": true, "rowWeight": 0.03, "rowMinimumAmount": 1,
     "rowMaximumAmount": 1, "minWeightScale": 0.05,
     "requirementsBonuses": [{"relatedSkill": "fishing", "levelRequirement": 30,
       "levelMinScaling": 30, "levelMaxScaling": 30, "scalingWeight": 0, "xpBonus": 150}]}
  ],
  "subTables": []
}""")

TABLE_ID = "sea_fishing_jarvonia_net"


def _convert(table=None, *, primary_skill="fishing", enable_level_scaling=True):
    table = table or SEA_FISHING_NET_TABLE
    loot_tables = {table["id"]: table}
    return _activity_table_rows_to_drops(
        table["id"], loot_tables, {},
        multi_roll_count=1,
        primary_skill=primary_skill,
        enable_level_scaling=enable_level_scaling,
    )


def _build_drops():
    drops = []
    for e in _convert():
        drops.append(DropEntry(
            item_name=e["item_name"], quantity=Quantity(min_qty=1, max_qty=1),
            no_drop_chance=e.get("no_drop_chance"), row_weight=e.get("row_weight"),
            table_weight=e.get("table_weight"), initial_level=e.get("initial_level"),
            max_chance_level=e.get("max_chance_level"), final_chance=e.get("final_chance"),
            bonus_xp=e.get("bonus_xp"),
        ))
    return {d.item_name: d for d in drops}, drops


def _chances(drops, level):
    """Mirror the consumer logic in app.py / crafting_tree.py."""
    total_weight = sum(d.calculate_weight(level) for d in drops if d.is_level_based)
    non_level_weighted = 100.0 - sum(d.final_chance for d in drops if d.final_chance)
    return {d.item_name: d.get_chance_at_level(level, total_weight, non_level_weighted)
            for d in drops}


def test_level_fields_translated_from_api():
    by_name, _ = _build_drops()

    # Non-gated row: present from level 1, constant full weight.
    shrimp = by_name["Raw shrimp"]
    assert shrimp.is_level_based
    assert shrimp.initial_level == 1
    assert shrimp.max_chance_level == 1

    # Gated + scaling band -> initial_level=levelRequirement, max=levelMaxScaling.
    jelly = by_name["Raw jellyfish"]
    assert jelly.initial_level == 30
    assert jelly.max_chance_level == 60
    assert jelly.bonus_xp == 46

    # Instant step (levelMinScaling == levelMaxScaling).
    pearl = by_name["Pink pearl trinket"]
    assert pearl.initial_level == 30
    assert pearl.max_chance_level == 30

    # final_chance == raw rowWeight share of the pool.
    assert shrimp.final_chance == pytest.approx(29.96404, abs=1e-4)
    assert jelly.final_chance == pytest.approx(44.94606, abs=1e-4)
    assert pearl.final_chance == pytest.approx(0.08989, abs=1e-4)


@pytest.mark.parametrize("level", [1, 2, 29])
def test_below_gate_only_shrimp_drops(level):
    _, drops = _build_drops()
    c = _chances(drops, level)
    assert c["Raw shrimp"] == pytest.approx(75.0, abs=1e-3)
    assert c["Raw jellyfish"] == pytest.approx(0.0, abs=1e-6)
    assert c["Pink pearl trinket"] == pytest.approx(0.0, abs=1e-6)


@pytest.mark.parametrize("level", [60, 99])
def test_max_level_matches_wiki(level):
    _, drops = _build_drops()
    c = _chances(drops, level)
    assert c["Raw shrimp"] == pytest.approx(29.964, abs=1e-3)
    assert c["Raw jellyfish"] == pytest.approx(44.946, abs=1e-3)
    assert c["Pink pearl trinket"] == pytest.approx(0.0899, abs=1e-3)


def test_gate_boundary_jellyfish_appears_at_30():
    _, drops = _build_drops()
    assert _chances(drops, 29)["Raw jellyfish"] == pytest.approx(0.0, abs=1e-6)
    assert _chances(drops, 30)["Raw jellyfish"] > 0.0


def test_ramp_is_monotonic_between_gate_and_max():
    """Jellyfish chance rises and shrimp falls monotonically across 30->60."""
    _, drops = _build_drops()
    jelly = [_chances(drops, lvl)["Raw jellyfish"] for lvl in range(30, 61)]
    shrimp = [_chances(drops, lvl)["Raw shrimp"] for lvl in range(30, 61)]
    assert jelly == sorted(jelly)
    assert shrimp == sorted(shrimp, reverse=True)


def test_no_scaling_when_no_gated_rows():
    """A pool with no level-gated rows stays flat (no level fields emitted)."""
    flat = json.loads(json.dumps(SEA_FISHING_NET_TABLE))
    for row in flat["tableRows"]:
        row["requirementsBonuses"] = []
    for e in _convert(flat):
        assert "initial_level" not in e
        assert "final_chance" not in e


def test_secondary_drops_never_level_scaled():
    """Secondary / multi-table pools (enable_level_scaling=False) stay flat
    even when rows are gated."""
    for e in _convert(enable_level_scaling=False):
        assert "initial_level" not in e
        assert "final_chance" not in e


def test_match_bonus_respects_primary_skill():
    bonuses = [{"relatedSkill": "cooking", "levelRequirement": 10},
               {"relatedSkill": "fishing", "levelRequirement": 30}]
    assert _match_level_scaling_bonus(bonuses, "fishing")["levelRequirement"] == 30
    # Skill mismatch -> not scaled by the (fishing) primary level.
    assert _match_level_scaling_bonus([{"relatedSkill": "cooking",
                                        "levelRequirement": 10}], "fishing") is None
    # Unknown primary skill -> first bonus.
    assert _match_level_scaling_bonus(bonuses, None)["relatedSkill"] == "cooking"
    assert _match_level_scaling_bonus([], "fishing") is None
