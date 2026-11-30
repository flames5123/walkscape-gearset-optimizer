"""
Tests for per-target MATERIALS_PER_CHEST scoring.

Before the fix, every `Materials / Target item` entry scored the same
(chest_finding only) regardless of which IF category was selected. This
meant the optimizer couldn't actually pick different gearsets for
Adventurers' Guild Tokens vs Bird Nests vs Ectoplasm vs chests.

The per-target implementation writes composite keys like
`materials_per_chest::cat:if:adventurers_guild_tokens` to the metrics
dict so two entries with different targets are scored independently.
"""
import os
import sys

import pytest

# Make project root importable
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import optimize_craft_gearsets  # noqa: E402
from optimize_craft_gearsets import (  # noqa: E402
    _if_category_stat_key,
    _compute_materials_per_target_item,
)


# ---------------------------------------------------------------------------
# _if_category_stat_key
# ---------------------------------------------------------------------------

def test_if_category_stat_key_basic():
    assert _if_category_stat_key('cat:if:adventurers_guild_tokens') == \
        'ItemFindingCategory.ADVENTURERS_GUILD_TOKENS'


def test_if_category_stat_key_ectoplasm():
    assert _if_category_stat_key('cat:if:ectoplasm') == \
        'ItemFindingCategory.ECTOPLASM'


def test_if_category_stat_key_strips_fine_suffix():
    """Fine variants reuse the base IF category stat — fine material
    finding is layered on at score time, not baked into the stat key."""
    assert _if_category_stat_key('cat:if:ectoplasm_fine') == \
        'ItemFindingCategory.ECTOPLASM'


def test_if_category_stat_key_returns_none_for_non_if():
    assert _if_category_stat_key('cat:chests') is None
    assert _if_category_stat_key('cat:collectibles') is None
    assert _if_category_stat_key('') is None
    assert _if_category_stat_key(None) is None


# ---------------------------------------------------------------------------
# _compute_materials_per_target_item — different targets produce different
# scores with different stats
# ---------------------------------------------------------------------------

def _base_args(**overrides):
    args = dict(
        materials_per_craft=1.0,
        chest_rate_with_bonus=0.004,  # base 0.4%
        double_rewards=0.0,
        total_stats={},
    )
    args.update(overrides)
    return args


def test_cat_chests_uses_chest_finding():
    # 1 / (0.004 * 1) = 250 materials per chest
    score = _compute_materials_per_target_item('cat:chests', **_base_args())
    assert score == pytest.approx(250.0, rel=1e-3)


def test_cat_chests_improves_with_chest_finding():
    # DR enters via materials_per_craft = (1-NMC)/(1+DR), NOT an explicit
    # (1+DR) factor in this function: the reward-roll (1+DR) cancels the
    # materials (1+DR) — see _compute_materials_per_target_item docstring.
    # A higher-DR gearset is therefore modeled by a smaller materials_per_craft.
    score_nodr = _compute_materials_per_target_item(
        'cat:chests', **_base_args(materials_per_craft=1.0))
    score_dr = _compute_materials_per_target_item(
        'cat:chests', **_base_args(materials_per_craft=1.0 / 1.5))  # +50% DR
    assert score_dr < score_nodr


def test_cat_if_agt_uses_agt_stat_not_chest_finding():
    """AGT target reads ItemFindingCategory.ADVENTURERS_GUILD_TOKENS,
    not chest_finding. Prior to the fix, both targets scored identically."""
    # Zero AGT stat → 0% drop rate → very large penalty
    stats_no_agt = {}
    score_no_agt = _compute_materials_per_target_item(
        'cat:if:adventurers_guild_tokens',
        **_base_args(total_stats=stats_no_agt),
    )
    # With +1% AGT stat → effective rate 1% → 100 materials per drop
    stats_with_agt = {'ItemFindingCategory.ADVENTURERS_GUILD_TOKENS': 1.0}
    score_with_agt = _compute_materials_per_target_item(
        'cat:if:adventurers_guild_tokens',
        **_base_args(total_stats=stats_with_agt),
    )
    assert score_with_agt == pytest.approx(100.0, rel=1e-3)
    assert score_with_agt < score_no_agt, (
        "AGT stat should reduce materials-per-drop — it didn't, meaning "
        "the stat isn't being read for this target"
    )


def test_cat_if_agt_summed_across_gear():
    """Two gear pieces with AGT stats should sum — total_stats is the
    aggregated-across-slots dict so a value of 2.5 means +2.5% total."""
    stats = {'ItemFindingCategory.ADVENTURERS_GUILD_TOKENS': 2.5}
    score = _compute_materials_per_target_item(
        'cat:if:adventurers_guild_tokens',
        **_base_args(total_stats=stats),
    )
    # 1 / 0.025 = 40 materials per drop
    assert score == pytest.approx(40.0, rel=1e-3)


def test_cat_if_agt_double_rewards_multiplies():
    """Double rewards halves materials-per-drop — but it enters via
    materials_per_craft = (1-NMC)/(1+DR), not an explicit factor in this
    function (the reward-roll (1+DR) cancels the materials (1+DR))."""
    stats = {'ItemFindingCategory.ADVENTURERS_GUILD_TOKENS': 1.0}
    no_dr = _compute_materials_per_target_item(
        'cat:if:adventurers_guild_tokens',
        **_base_args(total_stats=stats, materials_per_craft=1.0),
    )
    with_dr = _compute_materials_per_target_item(
        'cat:if:adventurers_guild_tokens',
        **_base_args(total_stats=stats, materials_per_craft=1.0 / 2.0),  # +100% DR
    )
    # 1 / 0.01 = 100 vs 0.5 / 0.01 = 50
    assert no_dr == pytest.approx(100.0, rel=1e-3)
    assert with_dr == pytest.approx(50.0, rel=1e-3)


def test_cat_if_agt_independent_of_chest_finding():
    """AGT target score should NOT change when only chest_finding changes
    — that was the bug: all IF targets were scoring off chest_finding."""
    # Scenario A: chest_finding=0, AGT=1
    a = _compute_materials_per_target_item(
        'cat:if:adventurers_guild_tokens',
        **_base_args(
            chest_rate_with_bonus=0.004,  # chest_finding = 0
            total_stats={'ItemFindingCategory.ADVENTURERS_GUILD_TOKENS': 1.0},
        ),
    )
    # Scenario B: chest_finding=10x (huge), AGT=1
    b = _compute_materials_per_target_item(
        'cat:if:adventurers_guild_tokens',
        **_base_args(
            chest_rate_with_bonus=0.04,   # chest_finding = +900%
            total_stats={'ItemFindingCategory.ADVENTURERS_GUILD_TOKENS': 1.0},
        ),
    )
    assert a == pytest.approx(b, rel=1e-6), (
        "AGT score changed when only chest_finding changed — the metric "
        "is leaking the chest rate through, defeating per-target scoring"
    )


def test_different_if_categories_score_differently():
    """Two different IF categories with different stats should produce
    different scores — the whole point of per-target scoring."""
    stats = {
        'ItemFindingCategory.ADVENTURERS_GUILD_TOKENS': 5.0,
        'ItemFindingCategory.ECTOPLASM': 0.0,
    }
    agt = _compute_materials_per_target_item(
        'cat:if:adventurers_guild_tokens',
        **_base_args(total_stats=stats),
    )
    ecto = _compute_materials_per_target_item(
        'cat:if:ectoplasm',
        **_base_args(total_stats=stats),
    )
    assert agt < ecto, (
        "AGT (with +5 stat) should score better than Ectoplasm (with 0 stat) "
        "— but scoring is identical, meaning both are reading the same stat"
    )


def test_unknown_target_falls_back_to_chest():
    """Unknown targets don't crash; they use the bare chest formula so
    the scorer remains valid for legacy / unmigrated entries."""
    score = _compute_materials_per_target_item(
        'cat:unknown_category_name',
        **_base_args(),
    )
    # Should match the chest computation (1 / 0.004 = 250)
    assert score == pytest.approx(250.0, rel=1e-3)


def test_zero_effective_rate_returns_large_value():
    """If effective rate is somehow 0, return a very large penalty instead
    of raising ZeroDivisionError."""
    score = _compute_materials_per_target_item(
        'cat:if:adventurers_guild_tokens',
        **_base_args(
            chest_rate_with_bonus=0.0,
            total_stats={'ItemFindingCategory.ADVENTURERS_GUILD_TOKENS': -1.0},  # drives effective to 0
        ),
    )
    assert score >= 1e5  # very large penalty
