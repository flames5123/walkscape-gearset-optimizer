"""Regression tests for compute_travel_drops_summary (whole-route Total + coins/AGT per 1k).

Backs the column-3 travel DROPS "Total" section and the coins/AGT per-1k pills.
Total drops carry whole-route steps/item + a cumulative whole-route % (expected
count over the ENTIRE route, not per action). Currency mirrors the activity/
recipe coins-per-1k convention (value * items_per_1k).
"""

import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import optimize_travel_gearsets as opt  # noqa: E402


def _segs():
    # Two segments, AGT-finding (1%) + base chests, no DR.
    return [
        {'steps_avg': 1200, 'stats': {'chest_finding': 0.1, 'ItemFindingCategory.ADVENTURERS_GUILD_TOKENS': 1.0}, 'start_name': 'A', 'end_name': 'B'},
        {'steps_avg': 800, 'stats': {'ItemFindingCategory.ADVENTURERS_GUILD_TOKENS': 1.0}, 'start_name': 'B', 'end_name': 'C'},
    ]


def test_summary_has_segments_and_total():
    s = opt.compute_travel_drops_summary(_segs())
    assert len(s['segments']) == 2
    assert 'total' in s and 'drops' in s['total']
    assert s['total']['steps'] == 2000


def test_total_agt_whole_route_metrics():
    """Whole-route AGT: rolls=10/seg, 1% rate -> expected 0.1/seg -> 0.2 total.
    steps/item = 2000/0.2 = 10000; whole-route % = 20%."""
    s = opt.compute_travel_drops_summary(_segs())
    agt = next(d for d in s['total']['drops'] if d['target'] == 'cat:if:adventurers_guild_tokens')
    assert abs(agt['expected_count'] - 0.2) < 1e-6, agt['expected_count']
    assert agt['steps_per_item'] == 10000, agt['steps_per_item']
    assert abs(agt['chance_percent'] - 20.0) < 1e-6, agt['chance_percent']


def test_total_agt_per_1k():
    """AGT/1k over whole route = 1 token * 0.2 expected / 2000 steps * 1000 = 0.1."""
    s = opt.compute_travel_drops_summary(_segs())
    assert abs(s['total']['agt_per_1k'] - 0.1) < 1e-4, s['total']['agt_per_1k']


def test_total_coins_per_1k_from_chests():
    """Coins/1k over whole route comes from the Agility chest value (64.88)."""
    s = opt.compute_travel_drops_summary(_segs())
    # seg0 chest rate 0.44%, seg1 0.4% -> expected 0.044 + 0.04 = 0.084
    # coins/1k = 64.88 * 0.084 / 2000 * 1000 ~= 2.72
    assert s['total']['coins_per_1k'] > 0
    assert abs(s['total']['coins_per_1k'] - 2.72) < 0.05, s['total']['coins_per_1k']


def test_agt_drop_carries_token_value_not_coin():
    s = opt.compute_travel_drops_summary(_segs())
    agt = next(d for d in s['segments'][0]['drops'] if d['target'] == 'cat:if:adventurers_guild_tokens')
    assert agt['ag_token_value'] == 1.0
    assert agt['coin_value'] == 0.0
    chest = next(d for d in s['segments'][0]['drops'] if d['target'] == 'cat:chests')
    assert chest['coin_value'] > 0
    assert chest['ag_token_value'] == 0.0


def test_no_agt_when_not_dropping():
    """A route with no AGT-finding gear yields agt_per_1k == 0 (pill hidden)."""
    s = opt.compute_travel_drops_summary([
        {'steps_avg': 1000, 'stats': {'chest_finding': 0.0}, 'start_name': 'A', 'end_name': 'B'},
    ])
    assert s['total']['agt_per_1k'] == 0.0
    assert s['total']['coins_per_1k'] > 0  # chests still drop coins
