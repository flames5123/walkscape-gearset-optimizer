#!/usr/bin/env python3
"""
Regression test for bug 24ed6dac-c782-4c05-a8df-71f8d1646d08.

Reported: "Steps per fine item set to 1% with XP per step as the next goal
still gives the same gear set as Steps per fine item set to 100%."

Root cause: Sorting.is_better_with_floors treated a threshold weight (1-99)
as a hard floor but then STILL did a strict raw compare on the metric once
both gearsets cleared the floor. So the top-priority metric was always fully
maximized whenever its (low) floor was trivially met -> a 1% weight behaved
identically to 100% and the next goal was never consulted.

Fix: when both gearsets clear a threshold floor, the goal is "satisfied" ->
defer it (move on to the next goal) and only use it as a final Pareto
tiebreaker. This restores "meet the floor, then optimize the next goal" while
preserving the free-improvement ("why didn't it swap?") behavior.

The scenario uses the reporter's real numbers for a bones activity:
  - steps/fine item (STEPS_PER_REWARD_ROLL, minimize): baseline 11,825, best 471
  - a 1% floor therefore = 11,825 + (471 - 11,825) * 0.01 = 11,711.46
  - fully steps-optimized set ("ghost trap pack"): steps 471, xp/step 2.732
  - after swapping to Globetrotter's backpack:       steps 487, xp/step 3.05
Both sets clear the 1% floor (471 and 487 are far below 11,711), so at 1% the
optimizer should prefer the higher xp/step set (Globetrotter), NOT the one
with the marginally-lower raw steps.
"""

import math
import pytest

from util.walkscape_constants import Sorting, SortingEntry

STEPS = Sorting.STEPS_PER_REWARD_ROLL   # minimize ("Minimize Steps/Target")
XP = Sorting.XP_PER_STEP                # maximize ("Primary XP/Step")

# Reporter's measured endpoints for the bones activity.
STEPS_BASELINE = 11825.0   # worst (no gear)
STEPS_BEST = 471.0         # best achievable

# Two candidate gearsets.
GHOST_TRAP = {STEPS.metric_key: 471.0, XP.metric_key: 2.732}   # steps-optimal
GLOBETROTTER = {STEPS.metric_key: 487.0, XP.metric_key: 3.05}  # better xp/step


def _floors(priority, weights):
    """Compute static floors the way the worker does, from the endpoints."""
    baseline = {STEPS.metric_key: STEPS_BASELINE, XP.metric_key: 1.0}
    max_metrics = {STEPS.metric_key: STEPS_BEST, XP.metric_key: 3.05}
    return Sorting.calculate_floors(priority, weights, baseline, max_metrics)


def test_floor_matches_reporter_math():
    """Sanity: the 1% floor is ~11,711 as the reporter computed."""
    priority = [SortingEntry(sort=STEPS, weight=1)]
    weights = {STEPS: 1}
    floors = _floors(priority, weights)
    assert floors[STEPS.metric_key] == pytest.approx(11711.46, abs=0.5)


def test_1pct_steps_then_xp_prefers_higher_xp_set():
    """
    Steps/fine item @ 1% (primary), XP/step @ 100% (next goal).

    Both sets clear the trivial 1% steps floor, so the *next goal* (xp/step)
    must decide: Globetrotter (3.05) beats ghost-trap (2.732) even though its
    raw steps (487) are slightly worse than ghost-trap's (471).

    Pre-fix, is_better_with_floors raw-compared steps here and picked the
    lower-steps set, ignoring xp -> this assertion failed (1% acted like 100%).
    """
    priority = [SortingEntry(sort=STEPS, weight=1), SortingEntry(sort=XP, weight=100)]
    weights = {STEPS: 1, XP: 100}
    floors = _floors(priority, weights)

    # Globetrotter should be preferred over ghost-trap.
    assert Sorting.is_better_with_floors(GLOBETROTTER, GHOST_TRAP, priority, weights, floors) is True
    # ...and ghost-trap must NOT be preferred over Globetrotter.
    assert Sorting.is_better_with_floors(GHOST_TRAP, GLOBETROTTER, priority, weights, floors) is False


def test_1pct_differs_from_100pct():
    """
    Direct contrast: at 100% the steps-optimal set wins; at 1% it must not.
    This is the exact "1% gives the same set as 100%" complaint.
    """
    # 100%: strict steps priority -> ghost-trap (471) beats Globetrotter (487).
    p100 = [SortingEntry(sort=STEPS, weight=100), SortingEntry(sort=XP, weight=100)]
    w100 = {STEPS: 100, XP: 100}
    f100 = _floors(p100, w100)
    assert Sorting.is_better_with_floors(GHOST_TRAP, GLOBETROTTER, p100, w100, f100) is True

    # 1%: the outcome must be the OPPOSITE of 100% (Globetrotter wins).
    p1 = [SortingEntry(sort=STEPS, weight=1), SortingEntry(sort=XP, weight=100)]
    w1 = {STEPS: 1, XP: 100}
    f1 = _floors(p1, w1)
    assert Sorting.is_better_with_floors(GHOST_TRAP, GLOBETROTTER, p1, w1, f1) is False


def test_pareto_free_improvement_still_preferred():
    """
    Preserve the "why didn't it swap?" fix: when the strict goal is tied and
    both clear the threshold floor, a free improvement on the threshold metric
    is still preferred via the final Pareto tiebreaker.

    priority: XP/step @ 100% (tied), steps/fine item @ 1% (better on 'new').
    """
    priority = [SortingEntry(sort=XP, weight=100), SortingEntry(sort=STEPS, weight=1)]
    weights = {XP: 100, STEPS: 1}
    floors = _floors(priority, weights)

    old = {XP.metric_key: 3.0, STEPS.metric_key: 500.0}
    new = {XP.metric_key: 3.0, STEPS.metric_key: 480.0}  # same xp, fewer steps

    assert Sorting.is_better_with_floors(new, old, priority, weights, floors) is True
    assert Sorting.is_better_with_floors(old, new, priority, weights, floors) is False


def test_threshold_floor_is_still_a_hard_minimum():
    """
    A set that DROPS the threshold metric below its floor is rejected even if
    it wins big on the next goal. The floor is a real minimum, not just a hint.
    """
    priority = [SortingEntry(sort=STEPS, weight=1), SortingEntry(sort=XP, weight=100)]
    weights = {STEPS: 1, XP: 100}
    floors = _floors(priority, weights)

    good = {STEPS.metric_key: 471.0, XP.metric_key: 2.7}     # clears steps floor
    # Violates the ~11,711 steps floor (15,000 > 11,711) but has amazing xp.
    violates = {STEPS.metric_key: 15000.0, XP.metric_key: 9.9}

    assert Sorting.is_better_with_floors(violates, good, priority, weights, floors) is False
    # The floor-clearing set beats the violating one regardless of xp.
    assert Sorting.is_better_with_floors(good, violates, priority, weights, floors) is True


if __name__ == "__main__":
    import sys
    sys.exit(pytest.main([__file__, "-v"]))
