"""Tests for activity-side IF category target scoring.

Bug: When user picked an Item Finding category target like "Adventurers'
Guild Tokens" for an activity (e.g. birch tree cutting), the optimizer
returned 0 tokens per step because:

  1. `_resolve_category_target_for_activity` in optimize_worker collapsed
     `cat:if:*` targets to None, erasing the user's choice.
  2. `get_target_name` in optimize_activity_gearsets mapped `cat:if:*` to
     'raw_rewards', so `_compute_spr_for_target` skipped the IF-specific
     adjustment and returned the target-agnostic SPR.
  3. `get_useful_finding_stats` never added the corresponding
     `ItemFindingCategory.<CAT>` stat key, so `has_activity_relevant_stats`
     filtered out items whose only stat was the IF category (e.g.
     Adventuring amulet carries only IFC.ADVENTURERS_GUILD_TOKENS: 1.0).

These tests lock in the fix end-to-end.
"""
import os
import sys

import pytest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import optimize_activity_gearsets  # noqa: E402
from optimize_activity_gearsets import (  # noqa: E402
    _compute_spr_for_target,
    get_target_name,
    get_useful_finding_stats,
)
from ui.optimize_worker import _resolve_category_target_for_activity  # noqa: E402


# ---------------------------------------------------------------------------
# get_target_name — IF categories must survive unchanged
# ---------------------------------------------------------------------------

def test_get_target_name_preserves_if_category():
    """cat:if:* must NOT collapse to raw_rewards; the scorer needs the
    raw target to look up the right ItemFindingCategory stat."""
    assert get_target_name('cat:if:adventurers_guild_tokens') == \
        'cat:if:adventurers_guild_tokens'


def test_get_target_name_preserves_if_category_fine():
    """Fine IF variants must also survive — the scorer computes
    if_stat * 0.01 * (1 + fmf) which requires the IF identity."""
    assert get_target_name('cat:if:ectoplasm_fine') == 'cat:if:ectoplasm_fine'


# ---------------------------------------------------------------------------
# _compute_spr_for_target — IF category branch reads the stat correctly
# ---------------------------------------------------------------------------

def test_compute_spr_for_if_target_with_stat():
    """1% AGT stat → 100 reward rolls per AGT drop → 100 * base_spr."""
    base_spr = 10.0  # steps_per_reward_roll
    total_stats = {'ItemFindingCategory.ADVENTURERS_GUILD_TOKENS': 1.0}
    spr = _compute_spr_for_target(
        target='cat:if:adventurers_guild_tokens',
        base_spr=base_spr,
        drop_rates={},
        total_stats=total_stats,
        target_drop_rate=0,
    )
    # Expected: base_spr * 100 / 1.0 = 1000 steps per AGT
    assert spr == pytest.approx(1000.0, rel=1e-6)


def test_compute_spr_for_if_target_without_stat():
    """No AGT stat anywhere → large penalty so the optimizer prefers
    gear that provides the stat."""
    base_spr = 10.0
    total_stats = {}  # no AGT anywhere
    spr = _compute_spr_for_target(
        target='cat:if:adventurers_guild_tokens',
        base_spr=base_spr,
        drop_rates={},
        total_stats=total_stats,
        target_drop_rate=0,
    )
    assert spr == 999999999.0


def test_compute_spr_for_if_target_scales_with_stat():
    """More IF stat → fewer steps per drop (strict monotonic)."""
    base_spr = 10.0
    score_low = _compute_spr_for_target(
        target='cat:if:adventurers_guild_tokens',
        base_spr=base_spr,
        drop_rates={},
        total_stats={'ItemFindingCategory.ADVENTURERS_GUILD_TOKENS': 0.5},
        target_drop_rate=0,
    )
    score_high = _compute_spr_for_target(
        target='cat:if:adventurers_guild_tokens',
        base_spr=base_spr,
        drop_rates={},
        total_stats={'ItemFindingCategory.ADVENTURERS_GUILD_TOKENS': 2.0},
        target_drop_rate=0,
    )
    assert score_high < score_low
    # 0.5% → 2000 steps, 2.0% → 500 steps
    assert score_low == pytest.approx(2000.0, rel=1e-6)
    assert score_high == pytest.approx(500.0, rel=1e-6)


def test_compute_spr_for_if_target_fine_layers_fmf():
    """Fine IF variant: effective rate = if_pct * 0.01 * (1 + fmf)."""
    base_spr = 10.0
    # Without FMF: 1% * 0.01 = 0.01 → 10 * 100 / 0.01 = 100000 steps/fine
    spr_no_fmf = _compute_spr_for_target(
        target='cat:if:adventurers_guild_tokens_fine',
        base_spr=base_spr,
        drop_rates={},
        total_stats={'ItemFindingCategory.ADVENTURERS_GUILD_TOKENS': 1.0},
        target_drop_rate=0,
    )
    # With FMF 1.0 (100%): 1% * 0.01 * 2 = 0.02 → 50000 steps/fine
    spr_with_fmf = _compute_spr_for_target(
        target='cat:if:adventurers_guild_tokens_fine',
        base_spr=base_spr,
        drop_rates={},
        total_stats={
            'ItemFindingCategory.ADVENTURERS_GUILD_TOKENS': 1.0,
            'fine_material_finding': 1.0,
        },
        target_drop_rate=0,
    )
    assert spr_no_fmf == pytest.approx(100000.0, rel=1e-6)
    assert spr_with_fmf == pytest.approx(50000.0, rel=1e-6)
    assert spr_with_fmf < spr_no_fmf


# ---------------------------------------------------------------------------
# get_useful_finding_stats — IF category stats must be marked relevant
# ---------------------------------------------------------------------------

class _FakeDrop:
    def __init__(self, item_name, item_ref):
        self.item_name = item_name
        self.item_ref = item_ref


class _FakeActivity:
    """Minimal fake activity for get_useful_finding_stats.

    Woodcutting-style: no chests / collectibles / gems in the base drop
    table. The user's IF-category target is what forces the IF stat into
    the useful set.
    """
    drop_table = [
        _FakeDrop('Birch log', 'Material.BIRCH_LOG'),
    ]
    secondary_drop_table = []


def test_get_useful_finding_stats_includes_if_stat_from_target_item():
    """When TARGET_ITEM is a cat:if:* target, the corresponding
    ItemFindingCategory.<CAT> stat must be marked useful. Otherwise
    items whose only stat is the IF category get filtered out."""
    activity = _FakeActivity()
    old_target = optimize_activity_gearsets.TARGET_ITEM
    old_priority = list(optimize_activity_gearsets.SORTING_PRIORITY)
    try:
        optimize_activity_gearsets.TARGET_ITEM = 'cat:if:adventurers_guild_tokens'
        optimize_activity_gearsets.SORTING_PRIORITY = []
        useful = get_useful_finding_stats(activity)
        assert 'ItemFindingCategory.ADVENTURERS_GUILD_TOKENS' in useful
    finally:
        optimize_activity_gearsets.TARGET_ITEM = old_target
        optimize_activity_gearsets.SORTING_PRIORITY = old_priority


def test_get_useful_finding_stats_fine_if_includes_fmf():
    """Fine IF target pulls in both the IF stat AND fine_material_finding
    since the scorer layers both."""
    activity = _FakeActivity()
    old_target = optimize_activity_gearsets.TARGET_ITEM
    old_priority = list(optimize_activity_gearsets.SORTING_PRIORITY)
    try:
        optimize_activity_gearsets.TARGET_ITEM = 'cat:if:ectoplasm_fine'
        optimize_activity_gearsets.SORTING_PRIORITY = []
        useful = get_useful_finding_stats(activity)
        assert 'ItemFindingCategory.ECTOPLASM' in useful
        assert 'fine_material_finding' in useful
    finally:
        optimize_activity_gearsets.TARGET_ITEM = old_target
        optimize_activity_gearsets.SORTING_PRIORITY = old_priority


def test_get_useful_finding_stats_from_priority_entry():
    """X/Y grid: target lives on a SortingEntry, not TARGET_ITEM. Must
    still mark the IF stat as useful."""
    from util.walkscape_constants import Sorting, SortingEntry
    activity = _FakeActivity()
    old_target = optimize_activity_gearsets.TARGET_ITEM
    old_priority = list(optimize_activity_gearsets.SORTING_PRIORITY)
    try:
        optimize_activity_gearsets.TARGET_ITEM = None
        optimize_activity_gearsets.SORTING_PRIORITY = [
            SortingEntry(
                sort=Sorting.STEPS_PER_REWARD_ROLL,
                target='cat:if:bird_nest',
                weight=100,
            ),
        ]
        useful = get_useful_finding_stats(activity)
        assert 'ItemFindingCategory.BIRD_NEST' in useful
    finally:
        optimize_activity_gearsets.TARGET_ITEM = old_target
        optimize_activity_gearsets.SORTING_PRIORITY = old_priority


# ---------------------------------------------------------------------------
# Worker-side resolver — must not drop the IF identity
# ---------------------------------------------------------------------------

def test_resolver_preserves_if_target():
    """cat:if:* must not be collapsed to None — the scorer and the
    gearset-metric calculator both need the raw string to read the
    correct ItemFindingCategory stat from total_stats."""
    class _Act:
        drop_table = []
        secondary_drop_table = []
    resolved = _resolve_category_target_for_activity(
        'cat:if:adventurers_guild_tokens', _Act()
    )
    assert resolved == 'cat:if:adventurers_guild_tokens'


def test_resolver_preserves_if_target_fine():
    class _Act:
        drop_table = []
        secondary_drop_table = []
    resolved = _resolve_category_target_for_activity(
        'cat:if:ectoplasm_fine', _Act()
    )
    assert resolved == 'cat:if:ectoplasm_fine'


# ---------------------------------------------------------------------------
# Single-item IF redirect — when the activity drops the IF item directly,
# the resolver must redirect to the item name so the scorer reads the
# COMBINED drop rate (regular drop_table + IF expansion) instead of the
# IF-stat-only rate. Mirrors how cat:gems works: pick a specific gem name
# and let drop_rates handle the harmonic-mean combination of sources.
# ---------------------------------------------------------------------------

class _DropStub:
    def __init__(self, item_name, item_ref=None):
        self.item_name = item_name
        self.item_ref = item_ref or f"Material.{item_name.upper().replace(' ', '_')}"


def test_resolver_redirects_sea_shells_when_dropped_directly():
    """Wreck diving drops Sea shell at 44.94% — picking
    cat:if:sea_shells should optimize for the COMBINED rate (regular
    drop + IF expansion), not the IF-stat-only path. The resolver
    achieves this by returning the item name, which the scorer looks
    up in drop_rates (which already merges both sources)."""
    class _Act:
        drop_table = [_DropStub('Sea shell', 'Material.SEA_SHELL')]
        secondary_drop_table = []
    resolved = _resolve_category_target_for_activity(
        'cat:if:sea_shells', _Act()
    )
    assert resolved == 'Sea shell'


def test_resolver_redirects_gold_nugget_when_dropped_directly():
    class _Act:
        drop_table = [_DropStub('Gold nugget', 'Material.GOLD_NUGGET')]
        secondary_drop_table = []
    resolved = _resolve_category_target_for_activity(
        'cat:if:gold_nugget', _Act()
    )
    assert resolved == 'Gold nugget'


def test_resolver_redirects_via_secondary_drop_table_too():
    """Bird nest typically lives in secondary_drop_table — the
    redirect must search both tables."""
    class _Act:
        drop_table = []
        secondary_drop_table = [_DropStub('Bird nest', 'Container.BIRD_NEST')]
    resolved = _resolve_category_target_for_activity(
        'cat:if:bird_nest', _Act()
    )
    assert resolved == 'Bird nest'


def test_resolver_keeps_if_target_when_item_not_in_drops():
    """If the activity does NOT drop the IF item directly, the
    resolver must keep cat:if:* — the scorer's IF stat path is the
    only signal available, and dropping it would penalize correct
    IF-only optimization."""
    class _Act:
        drop_table = [_DropStub('Pirate hat', 'Item.PIRATE_HAT')]
        secondary_drop_table = []
    resolved = _resolve_category_target_for_activity(
        'cat:if:sea_shells', _Act()
    )
    assert resolved == 'cat:if:sea_shells'


def test_resolver_keeps_fine_if_targets_unredirected():
    """Fine variants of single-item IF categories are NOT redirected.
    drop_rates is keyed by base item name only ('Sea shell', not
    'Sea shell (Fine)') — fine yield is computed via the IF stat
    formula scaled by FMF. Redirecting would silently use the
    non-fine drop rate which is wrong by ~100x."""
    class _Act:
        drop_table = [_DropStub('Sea shell', 'Material.SEA_SHELL')]
        secondary_drop_table = []
    resolved = _resolve_category_target_for_activity(
        'cat:if:sea_shells_fine', _Act()
    )
    assert resolved == 'cat:if:sea_shells_fine'


def test_resolver_keeps_multi_item_if_targets_unredirected():
    """Multi-item IF categories (random_gem, crustacean, etc.) have
    no single drop_rates key to redirect to. They MUST stay as the
    IF identifier so the scorer reads the ItemFindingCategory stat."""
    class _Act:
        drop_table = [
            _DropStub('Rough opal', 'Material.ROUGH_OPAL'),
            _DropStub('Rough ruby', 'Material.ROUGH_RUBY'),
        ]
        secondary_drop_table = []
    resolved = _resolve_category_target_for_activity(
        'cat:if:random_gem', _Act()
    )
    assert resolved == 'cat:if:random_gem'


# ---------------------------------------------------------------------------
# cat:sea_shells (2026-05-31 onward) — synthetic aggregator that rolls
# up direct sea shell drops, fine sea shells (×10 via SEA_SHELL_FINE
# special_sell), and shell-bearing chests (Coral/Sunken/Chest of
# Syrenthia). Resolver always returns the synthetic 'cat:sea_shells'
# key; the actual aggregation happens in
# util.shell_value.compute_shell_targets_for_activity which injects a
# steps_per_shell entry into drop_rates. cat:sea_shells_fine REMOVED
# 2026-05-31 — fine variants are folded automatically.
# ---------------------------------------------------------------------------

def test_cat_sea_shells_returns_synthetic_key_when_dropped_directly():
    """The resolver no longer redirects to the bare 'Sea shell' item
    name. It returns the synthetic 'cat:sea_shells' key which the
    scorer reads from drop_rates after compute_shell_targets_for_activity
    injects the aggregated value."""
    class _Act:
        drop_table = [_DropStub('Sea shell', 'Material.SEA_SHELL')]
        secondary_drop_table = []
    assert _resolve_category_target_for_activity('cat:sea_shells', _Act()) == 'cat:sea_shells'


def test_cat_sea_shells_returns_synthetic_key_for_secondary_table_too():
    class _Act:
        drop_table = []
        secondary_drop_table = [_DropStub('Sea shell', 'Material.SEA_SHELL')]
    assert _resolve_category_target_for_activity('cat:sea_shells', _Act()) == 'cat:sea_shells'


def test_cat_sea_shells_returns_synthetic_key_when_not_dropped_directly():
    """The aggregator handles the no-direct-drops case internally —
    it returns infinity when no shell sources exist (the optimizer's
    "no target" sentinel). Activities with flatpack shark / shell
    snatcher gear still score because IF expansion populates
    drop_rates['Sea shell'], which the aggregator picks up.
    """
    class _Act:
        drop_table = [_DropStub('Pirate hat', 'Item.PIRATE_HAT')]
        secondary_drop_table = []
    assert _resolve_category_target_for_activity('cat:sea_shells', _Act()) == 'cat:sea_shells'


# ---------------------------------------------------------------------------
# Sea shell aggregator math (replaces the old _FINE_FOLD_MULTIPLIER tests).
# Aggregator combines: direct shells + fine shells (×10) + shell-bearing
# chests (CHEST_SHELL_VALUES). Steps per shell = 1 / shells_per_step.
# ---------------------------------------------------------------------------

def test_chest_shell_values_includes_coral_sunken_syrenthia():
    """CHEST_SHELL_VALUES is computed at module load by scanning
    Container.* drop tables for Material.SEA_SHELL entries. The three
    known shell-bearing chests must appear with linear-expectation
    values (4 rolls × chance × avg_qty × 1.09 fine factor)."""
    from util.shell_value import CHEST_SHELL_VALUES
    # Coral chest: 4 × 0.265714 × 9 × 1.09 ≈ 10.43
    assert 'Container.CORAL_CHEST' in CHEST_SHELL_VALUES
    assert abs(CHEST_SHELL_VALUES['Container.CORAL_CHEST'] - 10.43) < 0.05
    # Sunken chest: 4 × 0.10172 × 4 × 1.09 ≈ 1.77
    assert 'Container.SUNKEN_CHEST' in CHEST_SHELL_VALUES
    assert abs(CHEST_SHELL_VALUES['Container.SUNKEN_CHEST'] - 1.77) < 0.02
    # Chest of Syrenthia: 4 × 0.2311 × 9 × 1.09 ≈ 9.07
    assert 'Container.CHEST_OF_SYRENTHIA' in CHEST_SHELL_VALUES
    assert abs(CHEST_SHELL_VALUES['Container.CHEST_OF_SYRENTHIA'] - 9.07) < 0.05


def test_get_drop_shell_value_resolves_each_source():
    """get_drop_shell_value returns 1.0 for direct shells, 10 for fine
    shells (special_sell folded), and CHEST_SHELL_VALUES[ref] for chests."""
    from util.shell_value import get_drop_shell_value, CHEST_SHELL_VALUES
    assert get_drop_shell_value(_DropStub('Sea shell', 'Material.SEA_SHELL')) == 1.0
    assert get_drop_shell_value(_DropStub('Sea shell (Fine)', 'Material.SEA_SHELL_FINE')) == 10.0
    coral_drop = _DropStub('Coral chest', 'Container.CORAL_CHEST')
    assert get_drop_shell_value(coral_drop) == CHEST_SHELL_VALUES['Container.CORAL_CHEST']
    # Non-shell drops return 0.
    assert get_drop_shell_value(_DropStub('Pirate hat', 'Item.PIRATE_HAT')) == 0.0


def test_compute_shell_targets_aggregates_direct_plus_fine():
    """Direct sea shells at 50 steps/shell + fine sea shells at 2500
    steps/shell folded as 10×: shells_per_step = 1/50 + 10/2500 = 0.024,
    so steps_per_shell = 1/0.024 ≈ 41.67."""
    from util.shell_value import compute_shell_targets_for_activity, SHELL_TARGET
    class _Act:
        drop_table = [_DropStub('Sea shell', 'Material.SEA_SHELL')]
        secondary_drop_table = []
    drop_rates = {'Sea shell': 50.0, 'Sea shell (Fine)': 2500.0}
    out = compute_shell_targets_for_activity(_Act(), drop_rates, stats={})
    assert abs(out[SHELL_TARGET] - 41.6667) < 0.01


def test_compute_shell_targets_aggregates_chest_contribution():
    """A chest in the drop table at 1000 steps/chest with shells_per_chest
    of 10.65: shells_per_step = 10.65/1000 = 0.01065, steps_per_shell ≈ 93.9."""
    from util.shell_value import compute_shell_targets_for_activity, SHELL_TARGET, CHEST_SHELL_VALUES
    class _Act:
        drop_table = [_DropStub('Coral chest', 'Container.CORAL_CHEST')]
        secondary_drop_table = []
    drop_rates = {'Coral chest': 1000.0}
    out = compute_shell_targets_for_activity(_Act(), drop_rates, stats={})
    expected = 1.0 / (CHEST_SHELL_VALUES['Container.CORAL_CHEST'] / 1000.0)
    assert abs(out[SHELL_TARGET] - expected) < 0.5


def test_compute_shell_targets_returns_inf_when_no_sources():
    """Activity with no shell sources at all → aggregator returns infinity
    (the optimizer's 'no target' sentinel)."""
    from util.shell_value import compute_shell_targets_for_activity, SHELL_TARGET
    class _Act:
        drop_table = [_DropStub('Pirate hat', 'Item.PIRATE_HAT')]
        secondary_drop_table = []
    drop_rates = {'Pirate hat': 100.0}
    out = compute_shell_targets_for_activity(_Act(), drop_rates, stats={})
    assert out[SHELL_TARGET] == float('inf')



def test_compute_spr_non_sea_shell_target_unchanged():
    """Targets without a fine-fold entry (e.g. Pirate hat) bypass
    the fold and return drop_rates[target] directly."""
    drop_rates = {'Pirate hat': 800.0, 'Pirate hat (Fine)': 80000.0}
    result = _compute_spr_for_target(
        'Pirate hat', base_spr=10, drop_rates=drop_rates,
        total_stats={}, target_drop_rate=0,
    )
    assert result == 800.0
