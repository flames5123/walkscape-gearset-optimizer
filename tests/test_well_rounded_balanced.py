"""Tests for the "Balanced" (well_rounded) activity optimization target.

Covers:
  1. The UI X/Y bridge resolving x='well_rounded' to Sorting.WELL_ROUNDED
     (Y-agnostic, weight carried, no per-entry target).
  2. The pure geometric-mean helper.
  3. The normalized geometric-mean blend direction + clamping, driven through
     a controlled `norm` argument (no optimizer run required).

These are fast, dependency-light unit tests — they do NOT run a full gearset
optimization (that path is exercised by the broader optimizer tests).
"""
import math

import pytest

from util.walkscape_constants import (
    Sorting,
    SortingEntry,
    xy_activity_entry_to_sorting_entry,
    xy_activity_entries_to_sorting_entries,
)
import optimize_activity_gearsets as oag


# ---------------------------------------------------------------------------
# 1. Bridge: x='well_rounded' -> Sorting.WELL_ROUNDED
# ---------------------------------------------------------------------------

def test_bridge_well_rounded_resolves_regardless_of_y():
    for y in ('steps', 'action', 'target_item', None):
        entry = {'mode': 'ratio', 'x': 'well_rounded', 'y': y, 'weight': 100}
        se = xy_activity_entry_to_sorting_entry(entry)
        assert se is not None, f"well_rounded with y={y!r} should resolve"
        assert se.sort is Sorting.WELL_ROUNDED
        assert se.metric_key == 'well_rounded'
        # Self-contained objective — never carries a per-entry target.
        assert se.target is None


def test_bridge_well_rounded_carries_weight():
    entry = {'mode': 'ratio', 'x': 'well_rounded', 'y': 'steps', 'weight': 90}
    se = xy_activity_entry_to_sorting_entry(entry)
    assert se.weight == 90


def test_bridge_well_rounded_batch_and_maximize_direction():
    entries = [
        {'mode': 'ratio', 'x': 'well_rounded', 'y': 'steps', 'weight': 100},
        {'mode': 'ratio', 'x': 'steps', 'y': 'target_item',
         'targetItem': 'cat:chests', 'weight': 50},
    ]
    out = xy_activity_entries_to_sorting_entries(entries)
    assert len(out) == 2
    assert out[0].sort is Sorting.WELL_ROUNDED
    # Balanced is a maximize metric (higher blend == more balanced).
    assert Sorting.WELL_ROUNDED.is_reverse is True


# ---------------------------------------------------------------------------
# 2. Geometric-mean helper
# ---------------------------------------------------------------------------

def test_geometric_mean_basic():
    assert oag._geometric_mean([]) == 0.0
    assert oag._geometric_mean([1.0, 1.0, 1.0]) == pytest.approx(1.0)
    assert oag._geometric_mean([0.5, 0.5]) == pytest.approx(0.5)
    # Geometric mean punishes a weak dimension harder than an arithmetic mean.
    gm = oag._geometric_mean([1.0, 1.0, 0.1])
    assert gm < (1.0 + 1.0 + 0.1) / 3.0
    assert gm == pytest.approx((1.0 * 1.0 * 0.1) ** (1.0 / 3.0))


# ---------------------------------------------------------------------------
# 3. Normalized blend direction + clamping
#
# 'cat:normal_items' maps (via get_target_name -> 'raw_rewards') to the
# unadjusted base_spr, so _compute_spr_for_target returns base_spr verbatim —
# giving us a deterministic minimize sub-metric with no activity object.
# ---------------------------------------------------------------------------

def _blend(norm, base_spr, metrics):
    return oag._compute_well_rounded_blend(
        base_spr=base_spr,
        drop_rates={},
        total_stats={},
        metrics=metrics,
        norm=norm,
    )


def test_blend_empty_norm_is_zero():
    assert _blend([], 100.0, {}) == 0.0


def test_blend_minimize_ratio_is_best_over_value():
    # best steps = 100, this gearset = 200 steps -> ratio 0.5.
    norm = [{'kind': 'min', 'target': 'cat:normal_items', 'best': 100.0}]
    assert _blend(norm, 200.0, {}) == pytest.approx(0.5)


def test_blend_maximize_ratio_is_value_over_best():
    # best xp/step = 10, this gearset = 5 -> ratio 0.5.
    norm = [{'kind': 'max', 'key': 'total_xp_per_step', 'best': 10.0}]
    assert _blend(norm, 123.0, {'total_xp_per_step': 5.0}) == pytest.approx(0.5)


def test_blend_combines_min_and_max_via_geomean():
    norm = [
        {'kind': 'min', 'target': 'cat:normal_items', 'best': 100.0},  # 100/200=0.5
        {'kind': 'max', 'key': 'total_xp_per_step', 'best': 10.0},     # 5/10 =0.5
    ]
    assert _blend(norm, 200.0, {'total_xp_per_step': 5.0}) == pytest.approx(0.5)


def test_blend_clamps_above_best_to_one():
    # This gearset beats the greedy "best" (50 < 100 steps) -> ratio capped at 1.
    norm = [{'kind': 'min', 'target': 'cat:normal_items', 'best': 100.0}]
    assert _blend(norm, 50.0, {}) == pytest.approx(1.0)


def test_blend_skips_nonpositive_and_nonfinite_submetrics():
    norm = [
        {'kind': 'min', 'target': 'cat:normal_items', 'best': 100.0},  # 0.5
        {'kind': 'max', 'key': 'total_xp_per_step', 'best': 10.0},     # skipped: v<=0
    ]
    # total_xp_per_step missing -> defaults 0 -> that sub-metric skipped;
    # result is the geomean of the single remaining ratio (0.5).
    assert _blend(norm, 200.0, {}) == pytest.approx(0.5)


# ---------------------------------------------------------------------------
# 4. Persistence: the server-side activity-sorting validation must NOT strip
#    a Balanced entry (regression: well_rounded wasn't in _VALID_ACTIVITY_X_AXES
#    so it was silently dropped on save/load and never reached the gear set).
# ---------------------------------------------------------------------------

def test_well_rounded_survives_activity_sorting_validation():
    from ui.optimization_settings_migration import is_new_form_activity_entry
    entry = {'mode': 'ratio', 'x': 'well_rounded', 'y': 'steps', 'weight': 100,
             'targetItem': None, 'hiddenInQuick': False, 'editing': False}
    out = is_new_form_activity_entry(entry)
    # Before the fix this returned a falsy/None value (well_rounded wasn't in
    # _VALID_ACTIVITY_X_AXES), which dropped the entry on save/load.
    assert out, "Balanced entry must not be stripped on save/load"
    # If the validator echoes the normalized dict, the X axis is preserved.
    if isinstance(out, dict):
        assert out['x'] == 'well_rounded'
        assert out['weight'] == 100


# ---------------------------------------------------------------------------
# 5. Performance: the per-run normalization key must NOT vary with the
#    per-candidate consumable, or the greedy pre-pass re-runs on every
#    consumable the local search trials and the (Pyodide) optimizer hangs.
# ---------------------------------------------------------------------------

def test_well_rounded_norm_key_is_consumable_invariant():
    import inspect

    class _FakeActivity:
        name = 'TreasureHunt'

    act = _FakeActivity()
    char = object()
    # Stable across calls for the same (activity, character).
    assert oag._well_rounded_norm_key(act, char) == oag._well_rounded_norm_key(act, char)
    # consumable must no longer be part of the key — that was the hang bug.
    params = list(inspect.signature(oag._well_rounded_norm_key).parameters)
    assert 'consumable' not in params, "norm key must not depend on per-candidate consumable"


# ---------------------------------------------------------------------------
# 6. Collectibles are a one-time drop: when the character already owns every
#    collectible the activity drops, the collectibles sub-metric must be
#    excluded from the Balanced blend (otherwise it pulls in collectible-
#    finding gear like Treasure Hunter for nothing).
# ---------------------------------------------------------------------------

class _Drop:
    def __init__(self, item_name, item_ref):
        self.item_name = item_name
        self.item_ref = item_ref


class _Activity:
    def __init__(self, drops):
        self.drop_table = drops
        self.secondary_drop_table = []


class _Char:
    def __init__(self, owned_names):
        self.collectibles = [type('C', (), {'name': n})() for n in owned_names]


_COLL = _Drop('Tiny swan ice sculpture', 'Collectible.TINY_SWAN_ICE_SCULPTURE')


def test_collectibles_included_when_unowned():
    act = _Activity([_COLL])
    char = _Char(owned_names=[])  # owns nothing
    assert oag._activity_drops_reward_type(act, 'cat:collectibles', char) is True


def test_collectibles_excluded_when_all_owned():
    act = _Activity([_COLL])
    char = _Char(owned_names=['Tiny swan ice sculpture'])
    assert oag._activity_drops_reward_type(act, 'cat:collectibles', char) is False


def test_collectibles_excluded_when_activity_has_none():
    act = _Activity([_Drop('Copper ore', 'Material.COPPER_ORE')])
    char = _Char(owned_names=[])
    assert oag._activity_drops_reward_type(act, 'cat:collectibles', char) is False


def test_collectibles_kept_when_ownership_unknown():
    act = _Activity([_COLL])
    # character=None → ownership unknown → keep (safe pre-existing default)
    assert oag._activity_drops_reward_type(act, 'cat:collectibles', None) is True



