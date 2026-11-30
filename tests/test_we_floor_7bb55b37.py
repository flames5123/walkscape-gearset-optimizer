"""Regression test for bug 7bb55b37 — "negative work efficiency".

Game rule (Work Efficiency mechanics, wiki step 4): the TOTAL efficiency
multiplier (base 100% + added WE, after the max cap) is floored at 1%.
"If your calculated efficiency is negative or zero it is set to a minimum of 1%."

Before the fix, negative-WE gear drove total_efficiency to 0 (ZeroDivisionError)
or negative (the max(base_over_eff, min_steps) safety net then inverted to the
FEWEST possible steps). This test locks in the 1% floor so steps grow correctly
and never crash.
"""

import math

import pytest

from util.activity_metrics import (
    MIN_TOTAL_EFFICIENCY,
    calculate_activity_metrics,
    calculate_crafting_metrics,
)

BASE_STEPS = 318
BASE_XP = 172
MAX_EFF = 0.60


def _activity(we):
    return calculate_activity_metrics(
        BASE_STEPS, BASE_XP, MAX_EFF, work_efficiency=we
    )


def _craft(we, base_steps=100):
    return calculate_crafting_metrics(
        base_steps, 50, MAX_EFF, total_stats={"work_efficiency": we}
    )


def test_floor_constant_is_one_percent():
    assert MIN_TOTAL_EFFICIENCY == 0.01


# --- The actual bug: negative WE must not crash and must not invert ---------

def test_activity_we_exactly_negative_one_does_not_crash():
    # total_efficiency = 1 + (-1.0) = 0.0 -> previously ZeroDivisionError.
    r = _activity(-1.0)
    # Floored to 0.01 -> BASE_STEPS / 0.01.
    assert r["displayed_steps_per_action"] == BASE_STEPS * 100  # 31800


@pytest.mark.parametrize("we", [-1.0, -1.5, -3.0, -50.0])
def test_activity_very_negative_we_floors_at_one_percent(we):
    r = _activity(we)
    # Total efficiency floored at 0.01 => base / 0.01, then max(., 10).
    expected = max(math.ceil(BASE_STEPS / MIN_TOTAL_EFFICIENCY), 10)
    assert r["displayed_steps_per_action"] == expected
    # Must be MORE steps than base (a penalty), never the minimum.
    assert r["displayed_steps_per_action"] > BASE_STEPS


def test_activity_negative_we_is_not_inverted_to_minimum():
    # The old min_steps safety net inverted very-negative WE into the FEWEST
    # steps (base / (1 + max_eff)). Guard against regression.
    min_steps_floor = math.ceil(BASE_STEPS / (1 + MAX_EFF))  # 199
    r = _activity(-2.0)
    assert r["displayed_steps_per_action"] != min_steps_floor
    assert r["displayed_steps_per_action"] > min_steps_floor


# --- Mildly negative WE (total eff still > 1%) is unchanged / correct -------

def test_activity_mildly_negative_we_increases_steps():
    # WE = -0.30 -> total eff 0.70 -> 318/0.70 = 454.28 -> 455.
    r = _activity(-0.30)
    assert r["displayed_steps_per_action"] == math.ceil(BASE_STEPS / 0.70)


# --- Positive WE unchanged (still capped at max) ----------------------------

def test_activity_positive_we_unchanged():
    assert _activity(0.16)["displayed_steps_per_action"] == math.ceil(BASE_STEPS / 1.16)
    # Above the cap is clamped to max_efficiency (0.60).
    assert _activity(0.80)["displayed_steps_per_action"] == math.ceil(BASE_STEPS / 1.60)


# --- Crafting path mirrors the same floor -----------------------------------

@pytest.mark.parametrize("we", [-1.0, -2.0, -10.0])
def test_craft_very_negative_we_floors_and_no_crash(we):
    r = _craft(we, base_steps=100)
    assert r["current_steps"] == max(math.ceil(100 / MIN_TOTAL_EFFICIENCY), 1)  # 10000


def test_craft_positive_and_mild_negative_unchanged():
    assert _craft(0.2, 100)["current_steps"] == math.ceil(100 / 1.2)   # 84
    assert _craft(-0.5, 100)["current_steps"] == math.ceil(100 / 0.5)  # 200
