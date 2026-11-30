"""Regression tests for the wiki Travelling Chest Chance formula.

The Agility (Travelling) chest's per-action base chance is UNIQUE to travelling:
it scales with the route's raw Base Steps rather than a flat skilling-chest rate.

    Chest Chance per Action (%) = max(0.1, Base Steps / 2510.04)

https://wiki.walkscape.app/wiki/Travelling_(Mechanics)#Travelling_Chest_Chance

This applies ONLY to travelling drops. Other activities keep their own
drop-table chest rates (untouched). When a route's Base Steps are unavailable
the legacy flat rate is used as a fallback so the aggregate optimizer metric
and non-route callers keep their prior behavior.
"""

import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import optimize_travel_gearsets as opt  # noqa: E402
from optimize_travel_gearsets import (  # noqa: E402
    compute_travel_segment_drops,
    _travel_chest_base_rate_pct,
    TRAVEL_BASE_CHEST_RATE_PCT,
    TRAVEL_CHEST_STEPS_DIVISOR,
    TRAVEL_CHEST_MIN_RATE_PCT,
)


# ---------------------------------------------------------------------------
# Base-rate helper (the pure formula)
# ---------------------------------------------------------------------------

def test_base_rate_matches_wiki_kallaheim_frusenholm():
    """Wiki worked example: 840 Base Steps -> 0.334656% per action."""
    rate = _travel_chest_base_rate_pct(840)
    assert abs(rate - (840 / 2510.04)) < 1e-9
    assert abs(rate - 0.334656) < 1e-4, rate


def test_base_rate_floor_applies_below_251_steps():
    """<= 251 base steps floors the per-action chance at 0.1%."""
    # 100 / 2510.04 = 0.03984% -> floored to 0.1
    assert _travel_chest_base_rate_pct(100) == TRAVEL_CHEST_MIN_RATE_PCT
    # 251 is right at the boundary (251/2510.04 = 0.09999... -> floor wins)
    assert _travel_chest_base_rate_pct(251) == TRAVEL_CHEST_MIN_RATE_PCT
    # Just above the boundary uses the formula
    assert _travel_chest_base_rate_pct(252) > TRAVEL_CHEST_MIN_RATE_PCT


def test_base_rate_scales_with_base_steps():
    """Longer routes (more base steps) => higher per-action chest chance."""
    assert _travel_chest_base_rate_pct(1500) > _travel_chest_base_rate_pct(500)


def test_base_rate_fallback_when_base_steps_unknown():
    """None / non-positive base steps fall back to the legacy flat rate."""
    assert _travel_chest_base_rate_pct(None) == TRAVEL_BASE_CHEST_RATE_PCT
    assert _travel_chest_base_rate_pct(0) == TRAVEL_BASE_CHEST_RATE_PCT
    assert _travel_chest_base_rate_pct(-5) == TRAVEL_BASE_CHEST_RATE_PCT
    assert _travel_chest_base_rate_pct("bad") == TRAVEL_BASE_CHEST_RATE_PCT


# ---------------------------------------------------------------------------
# Segment drops use the route-dependent chest chance
# ---------------------------------------------------------------------------

def test_segment_chest_chance_uses_base_steps_formula():
    """With base_steps supplied, the chest chance_percent follows the wiki
    formula (before chest_finding)."""
    drops = compute_travel_segment_drops({}, steps_avg=3000, base_steps=840)
    chest = next(d for d in drops if d['target'] == 'cat:chests')
    assert abs(chest['chance_percent'] - (840 / 2510.04)) < 1e-6, chest['chance_percent']


def test_segment_chest_chance_scaled_by_chest_finding():
    """chest_finding multiplies the route base rate on top of the formula."""
    drops = compute_travel_segment_drops(
        {'chest_finding': 0.5}, steps_avg=3000, base_steps=840)
    chest = next(d for d in drops if d['target'] == 'cat:chests')
    expected = (840 / 2510.04) * 1.5
    assert abs(chest['chance_percent'] - expected) < 1e-6, chest['chance_percent']


def test_segment_chest_steps_per_item_matches_rate():
    """steps/chest = base_spr * 100 / effective_rate, with base_spr = steps/10
    (no DR). Verifies steps_per_item is derived from the route rate."""
    import math
    steps_avg = 3000
    drops = compute_travel_segment_drops({}, steps_avg=steps_avg, base_steps=840)
    chest = next(d for d in drops if d['target'] == 'cat:chests')
    base_spr = steps_avg / 10.0
    rate = 840 / 2510.04
    expected_spi = math.ceil((base_spr * 100) / rate)
    assert chest['steps_per_item'] == expected_spi, (chest['steps_per_item'], expected_spi)


def test_longer_route_has_fewer_steps_per_chest():
    """A longer route (higher base-step chest chance) finds chests in fewer
    steps than a short route with the SAME displayed steps_avg."""
    short = compute_travel_segment_drops({}, steps_avg=3000, base_steps=300)
    long = compute_travel_segment_drops({}, steps_avg=3000, base_steps=1500)
    short_chest = next(d for d in short if d['target'] == 'cat:chests')['steps_per_item']
    long_chest = next(d for d in long if d['target'] == 'cat:chests')['steps_per_item']
    assert long_chest < short_chest, (short_chest, long_chest)


def test_segment_without_base_steps_uses_legacy_fallback():
    """Omitting base_steps keeps the legacy flat 0.4% behavior (fallback)."""
    drops = compute_travel_segment_drops({}, steps_avg=3000)
    chest = next(d for d in drops if d['target'] == 'cat:chests')
    assert abs(chest['chance_percent'] - TRAVEL_BASE_CHEST_RATE_PCT) < 1e-6


# ---------------------------------------------------------------------------
# Summary plumbs base_steps per segment
# ---------------------------------------------------------------------------

def test_summary_passes_base_steps_per_segment():
    """compute_travel_drops_summary forwards each segment's base_steps so the
    per-segment chest chance is route-accurate; only travelling is affected."""
    segs = [
        {'steps_avg': 3000, 'stats': {}, 'base_steps': 840, 'start_name': 'K', 'end_name': 'F'},
        {'steps_avg': 3000, 'stats': {}, 'base_steps': 100, 'start_name': 'F', 'end_name': 'X'},
    ]
    s = opt.compute_travel_drops_summary(segs)
    seg0_chest = next(d for d in s['segments'][0]['drops'] if d['target'] == 'cat:chests')
    seg1_chest = next(d for d in s['segments'][1]['drops'] if d['target'] == 'cat:chests')
    # Route 0 (840 steps) uses the formula; route 1 (100 steps) hits the 0.1% floor.
    assert abs(seg0_chest['chance_percent'] - (840 / 2510.04)) < 1e-6
    assert abs(seg1_chest['chance_percent'] - TRAVEL_CHEST_MIN_RATE_PCT) < 1e-6


def test_divisor_constant_is_wiki_value():
    assert TRAVEL_CHEST_STEPS_DIVISOR == 2510.04
