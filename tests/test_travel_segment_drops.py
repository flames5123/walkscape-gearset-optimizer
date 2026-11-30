"""Regression tests for per-segment travel drops (#6).

compute_travel_segment_drops(stats, steps_avg) powers the column-3 per-segment
DROPS list: expected steps to find each APPLICABLE item-finding drop plus agility
(skilling) chests, using that segment's location-scoped stats + double_rewards.
It shares _compute_travel_steps_per_target with the optimizer so the display and
the "Steps / Target Item" optimization metric agree.
"""

import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import optimize_travel_gearsets as opt  # noqa: E402
from optimize_travel_gearsets import compute_travel_segment_drops  # noqa: E402


def test_chests_always_listed_even_with_no_finding_gear():
    """Skilling chests have a 0.4% base rate, so they're always applicable even
    when the gear provides no item-finding stats."""
    drops = compute_travel_segment_drops({}, steps_avg=3000)
    targets = [d['target'] for d in drops]
    assert 'cat:chests' in targets, f"chests should always be listed, got {targets}"
    chest = next(d for d in drops if d['target'] == 'cat:chests')
    assert chest['name'] == 'Agility Chest'
    assert chest['steps_per_item'] > 0


def test_applicable_item_finding_drop_listed_zero_rate_excluded():
    """A category with a non-zero ItemFindingCategory stat is listed; a category
    with zero is not."""
    stats = {
        'ItemFindingCategory.BIRD_NEST': 5.0,      # applies
        'ItemFindingCategory.GOLD_NUGGET': 0.0,    # zero -> excluded
    }
    drops = compute_travel_segment_drops(stats, steps_avg=3000)
    targets = [d['target'] for d in drops]
    assert 'cat:if:bird_nest' in targets, f"bird_nest should be listed, got {targets}"
    assert 'cat:if:gold_nugget' not in targets, f"zero-rate gold_nugget excluded, got {targets}"


def test_skill_chest_category_not_double_listed():
    """ItemFindingCategory.SKILL_CHEST must NOT appear as a separate item-finding
    row — skilling chests are represented by the single 'cat:chests' entry."""
    stats = {'ItemFindingCategory.SKILL_CHEST': 3.0, 'chest_finding': 0.1}
    drops = compute_travel_segment_drops(stats, steps_avg=3000)
    targets = [d['target'] for d in drops]
    assert 'cat:if:skill_chest' not in targets, f"skill_chest must not double-list, got {targets}"
    assert targets.count('cat:chests') == 1, f"exactly one chest entry expected, got {targets}"


def test_drops_sorted_best_first():
    """Drops are sorted by fewest expected steps/item first."""
    stats = {
        'ItemFindingCategory.BIRD_NEST': 1.0,     # rarer -> more steps/item
        'ItemFindingCategory.CRUSTACEAN': 20.0,   # common -> fewer steps/item
    }
    drops = compute_travel_segment_drops(stats, steps_avg=3000)
    spis = [d['steps_per_item'] for d in drops]
    assert spis == sorted(spis), f"drops should be sorted ascending by steps/item, got {spis}"


def test_chest_finding_lowers_chest_steps_per_item():
    """More chest_finding -> fewer expected steps per chest."""
    base = compute_travel_segment_drops({}, steps_avg=3000)
    boosted = compute_travel_segment_drops({'chest_finding': 0.5}, steps_avg=3000)
    base_chest = next(d for d in base if d['target'] == 'cat:chests')['steps_per_item']
    boosted_chest = next(d for d in boosted if d['target'] == 'cat:chests')['steps_per_item']
    assert boosted_chest < base_chest, (
        f"chest_finding should reduce steps/chest: base={base_chest} boosted={boosted_chest}"
    )


def test_drops_carry_chance_percent_for_drop_card():
    """Each drop carries a chance_percent so the DROPS card can show a % like
    activities/recipes. Chests reflect the 0.4% base scaled by chest_finding;
    item-finding categories reflect their per-roll stat value."""
    drops = compute_travel_segment_drops(
        {'chest_finding': 0.5, 'ItemFindingCategory.BIRD_NEST': 5.0}, steps_avg=3000)
    chest = next(d for d in drops if d['target'] == 'cat:chests')
    nest = next(d for d in drops if d['target'] == 'cat:if:bird_nest')
    # 0.4% base * (1 + 0.5) = 0.6%
    assert abs(chest['chance_percent'] - 0.6) < 1e-6, chest['chance_percent']
    assert abs(nest['chance_percent'] - 5.0) < 1e-6, nest['chance_percent']

