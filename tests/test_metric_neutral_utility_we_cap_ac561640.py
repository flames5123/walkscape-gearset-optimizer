"""Regression tests for bug ac561640: cap-aware work_efficiency in the
gearset tiebreaker (``metric_neutral_utility``).

The optimizer "insisted on Gem shield over Adventuring buckler" because the
metric-neutral tiebreaker rewarded Gem shield's agility work_efficiency even
though the build was already at/over the activity's work-efficiency cap, making
that WE wasted. Once WE is clamped to the cap in the tiebreaker, the wasted WE
no longer wins, and an item that carries a genuinely different stat is no longer
out-ranked by phantom WE.
"""
from util.optimization_utils import metric_neutral_utility


def test_no_cap_preserves_legacy_behavior():
    # Without we_cap the WE contribution is summed uncapped (unchanged behavior).
    assert metric_neutral_utility({'work_efficiency': 0.5}) == 0.5
    assert metric_neutral_utility({'work_efficiency': 2.0}) == 2.0


def test_under_cap_we_still_rewarded():
    # WE below the cap is genuinely useful and must still be counted fully.
    assert metric_neutral_utility({'work_efficiency': 0.30}, we_cap=0.5) == 0.30


def test_over_cap_we_is_clamped():
    # WE above the cap is wasted and clamped to the cap.
    assert metric_neutral_utility({'work_efficiency': 0.80}, we_cap=0.5) == 0.5


def test_cap_flips_gem_shield_vs_buckler_tiebreak():
    """The core bug: over-cap WE flips the winner without cap awareness."""
    # Gem shield gearset: pure (wasted) WE, slightly higher total WE.
    gem_shield = {'work_efficiency': 0.60}
    # Buckler gearset: a hair less WE, but carries a distinct applicable stat.
    buckler = {'work_efficiency': 0.595, 'roll_special_table': 0.003}

    # Uncapped (old behavior): Gem shield's extra WE wins on raw sum.
    assert metric_neutral_utility(gem_shield) > metric_neutral_utility(buckler)

    # Cap-aware (fixed): both WE contributions clamp to 0.5, so the buckler's
    # distinct stat makes it the more-useful pick — Gem shield no longer wins on
    # phantom over-cap WE.
    assert (
        metric_neutral_utility(buckler, we_cap=0.5)
        > metric_neutral_utility(gem_shield, we_cap=0.5)
    )


def test_inventory_space_still_ignored_with_cap():
    # inventory_space remains excluded regardless of we_cap.
    assert metric_neutral_utility({'inventory_space': 5.0}, we_cap=0.5) == 0.0
