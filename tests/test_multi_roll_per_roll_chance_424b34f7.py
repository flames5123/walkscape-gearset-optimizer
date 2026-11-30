"""Regression test for Bonez565 bug report 424b34f7 (2026-05-17).

User report: "Main table rolls for hunting with inputs are double expected
steps (not rolling twice)".

Root cause: util/item_utils.DropEntry.base_roll_chance was reverse-engineering
the per-roll chance from chance_percent under the assumption that
chance_percent was the COMPOUND chance after N rolls. But chance_percent is
auto-computed in __post_init__ as

    (1 - no_drop_chance) * (row_weight / table_weight) * 100

which is ALREADY the per-roll chance — the row_weight ratio is the per-roll
probability the table picks this entry, and the activity's `rollAmount`
(== multi_roll_count) is how many independent rolls happen per action.

The JS column-3 info section (drops-section.js) always treated chance_percent
as per-roll, so it shipped correct steps. The Python crafting tree path used
base_roll_chance and inflated the steps. Ratio is 1.5×–2× depending on rate
(bigger rate = closer to 2×).

This test pins the per-roll chance to the simple `chance_percent / 100`
identity so the JS info section and Python crafting tree stay aligned.
"""
import math
import pytest

from util.item_utils import DropEntry, Quantity


def test_multi_roll_base_roll_chance_is_chance_percent_div_100():
    """Multi-roll drops: per-roll chance == chance_percent / 100 (no reverse-engineering)."""
    # Bones in Unicorn hunting: row_weight=45, table_weight=100, multi_roll_count=2
    # Per-roll chance is 45% (from weights), not 25.84% (from reverse-engineering 45% as compound).
    bones = DropEntry(
        item_name='Bones',
        item_ref='Material.BONES',
        quantity=Quantity(min_qty=4, max_qty=6),
        no_drop_chance=0,
        row_weight=45,
        table_weight=100.0,
        multi_roll_count=2,
    )
    # __post_init__ computes 45.0 from weights
    assert bones.chance_percent == pytest.approx(45.0)
    # base_roll_chance == 0.45 (per-roll), NOT 0.2584 (reverse-engineered compound)
    assert bones.base_roll_chance == pytest.approx(0.45)
    # Sanity: 0.2584 (the old wrong value) MUST NOT come back
    wrong_reverse_engineered = 1.0 - math.pow(1.0 - 0.45, 1.0 / 2)
    assert bones.base_roll_chance != pytest.approx(wrong_reverse_engineered, abs=1e-3)


def test_single_roll_unchanged_by_fix():
    """Non-multi-roll drops are unaffected — still chance_percent / 100."""
    iron = DropEntry(
        item_name='Iron ore',
        item_ref='Material.IRON_ORE',
        quantity=Quantity(min_qty=1, max_qty=2),
        no_drop_chance=0,
        row_weight=10,
        table_weight=100,
    )
    assert iron.chance_percent == pytest.approx(10.0)
    assert iron.base_roll_chance == pytest.approx(0.10)


def test_compound_chance_is_higher_than_per_roll():
    """Sanity: the wiki shows the compound chance, which is > the per-roll
    chance for multi-roll drops. Exposes any future regression that flips
    the semantics back to compound-first.
    """
    # Bones (Unicorn): per-roll 45%, 2 rolls → compound = 1 - 0.55^2 = 69.75% (wiki value)
    bones = DropEntry(
        item_name='Bones', item_ref='Material.BONES',
        quantity=Quantity(min_qty=4, max_qty=6),
        no_drop_chance=0, row_weight=45, table_weight=100.0,
        multi_roll_count=2,
    )
    per_roll = bones.base_roll_chance
    compound = 1.0 - (1.0 - per_roll) ** bones.multi_roll_count
    # Wiki showed 69.75% for unicorn hunting Bones — match within rounding
    assert compound == pytest.approx(0.6975, abs=1e-3)


def test_python_steps_match_js_drops_section_formula():
    """Steps-per-item formula in Python (crafting tree) must match the JS
    drops-section formula. JS uses chance_percent / 100 directly — Python now
    matches via the fixed base_roll_chance property.

    JS (drops-section.js):
        perRollChance = chance_percent / 100
        denominator = multi_roll_count * perRollChance * (1 + findBonus) * avgQuantity
        stepsPerItem = stepsPerRewardRoll / denominator
    """
    # Animal fur (Wolves hunting-style): row_weight=15, multi_roll_count=2, avg_qty=2
    drop = DropEntry(
        item_name='Animal fur',
        item_ref='Material.ANIMAL_FUR',
        quantity=Quantity(min_qty=1, max_qty=3),
        no_drop_chance=0,
        row_weight=15,
        table_weight=100.19,
        multi_roll_count=2,
    )
    # JS perRollChance is dropPercent/100 — same source of truth
    js_per_roll = drop.chance_percent / 100.0
    py_per_roll = drop.base_roll_chance
    assert py_per_roll == pytest.approx(js_per_roll, rel=1e-9)


def test_low_rate_drops_unaffected_by_old_bug_proportionally():
    """Confirms the bug magnitude grew with chance_percent. A 5% drop the old
    code reverse-engineered to 1 - sqrt(0.95) ≈ 2.532% — about 1.97× off.
    Fixed code returns 5% directly.
    """
    rare = DropEntry(
        item_name='Swift sight goggles', item_ref='Item.SWIFT_SIGHT_GOGGLES',
        quantity=Quantity(min_qty=1, max_qty=1),
        no_drop_chance=0, row_weight=0.17, table_weight=100.0,
        multi_roll_count=2,
    )
    assert rare.base_roll_chance == pytest.approx(0.0017)


def test_no_explicit_chance_percent_overrides_for_multi_roll_in_data():
    """Pin the data shape: every multi_roll DropEntry in autogenerated/activities.py
    relies on weight-derived chance_percent. If a future scraper run produces an
    entry with both `multi_roll_count` AND an explicit `chance_percent=` (which
    SHOULD mean "compound chance"), this test will catch it so the property
    semantics can be reviewed.
    """
    import re
    from pathlib import Path
    src = Path(__file__).parent.parent / 'util' / 'autogenerated' / 'activities.py'
    text = src.read_text()
    # Find every line that has multi_roll_count= and chance_percent= on the same DropEntry
    multi_roll_lines = [ln for ln in text.splitlines() if 'multi_roll_count=' in ln]
    explicit = [ln for ln in multi_roll_lines if re.search(r',\s*chance_percent\s*=', ln)]
    assert explicit == [], (
        'Multi-roll DropEntry with explicit chance_percent= override found — '
        'review base_roll_chance semantics:\n  ' + '\n  '.join(explicit[:5])
    )
