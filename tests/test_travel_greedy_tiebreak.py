"""
Unit tests for the travel optimizer greedy-pick tiebreaker.

Bug context: on a surface route that requires a "diving gear" keyword
(e.g. Port Skildar -> Casabrants Grave), the user has both Rusty diving
helmet (value=7) and Hydrilium diving helm (value=25). Both satisfy the
keyword gate; neither contributes active stats at a surface location
(their WE stats are scoped under `global/underwater`). The optimizer's
primary metric therefore ties, and the previous tiebreaker was strict
`<` on metric — so first-seen in `character.items` iteration order
wins arbitrarily, often picking Rusty over Hydrilium.

Fix: `_greedy_is_better` now falls back to `item.value` (monotonic across
quality tiers and item progression) when the primary metric is exactly
equal. `_item_value` safely returns 0 for items without a `value`
attribute or where the attribute is non-numeric.
"""

import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from optimize_travel_gearsets import _item_value, _greedy_is_better


class FakeItem:
    def __init__(self, value):
        self.value = value


class NoValueItem:
    pass


class BrokenValueItem:
    value = "not-a-number"


# ---------------------------------------------------------------------------
# _item_value
# ---------------------------------------------------------------------------

def test_item_value_reads_value_attr():
    assert _item_value(FakeItem(25)) == 25


def test_item_value_missing_attr_returns_zero():
    assert _item_value(NoValueItem()) == 0


def test_item_value_non_numeric_returns_zero():
    assert _item_value(BrokenValueItem()) == 0


def test_item_value_none_returns_zero():
    assert _item_value(None) == 0


# ---------------------------------------------------------------------------
# _greedy_is_better — MINIMIZE (travel's primary mode: lower total steps)
# ---------------------------------------------------------------------------

def test_minimize_first_candidate_always_wins():
    assert _greedy_is_better(100.0, None, FakeItem(7), None, is_reverse=False) is True


def test_minimize_strict_better_metric_wins():
    rusty = FakeItem(7)
    hydrilium = FakeItem(25)
    # Rusty has LOWER metric (better for minimize) despite lower value
    assert _greedy_is_better(90.0, 100.0, rusty, hydrilium, is_reverse=False) is True


def test_minimize_strict_worse_metric_loses():
    rusty = FakeItem(7)
    hydrilium = FakeItem(25)
    # Rusty has HIGHER metric (worse for minimize); keep Hydrilium
    assert _greedy_is_better(110.0, 100.0, rusty, hydrilium, is_reverse=False) is False


def test_minimize_tied_metric_higher_value_wins():
    rusty = FakeItem(7)
    hydrilium = FakeItem(25)
    # Exact metric tie — Hydrilium wins by value
    assert _greedy_is_better(100.0, 100.0, hydrilium, rusty, is_reverse=False) is True


def test_minimize_tied_metric_lower_value_does_not_oust():
    rusty = FakeItem(7)
    hydrilium = FakeItem(25)
    # Rusty cannot displace Hydrilium on a metric tie
    assert _greedy_is_better(100.0, 100.0, rusty, hydrilium, is_reverse=False) is False


def test_minimize_tied_metric_and_value_keeps_incumbent():
    a = FakeItem(10)
    b = FakeItem(10)
    assert _greedy_is_better(100.0, 100.0, a, b, is_reverse=False) is False


# ---------------------------------------------------------------------------
# _greedy_is_better — MAXIMIZE (e.g. chest_finding-weighted sorts)
# ---------------------------------------------------------------------------

def test_maximize_strict_better_metric_wins():
    assert _greedy_is_better(110.0, 100.0, FakeItem(7), FakeItem(25), is_reverse=True) is True


def test_maximize_strict_worse_metric_loses():
    assert _greedy_is_better(90.0, 100.0, FakeItem(7), FakeItem(25), is_reverse=True) is False


def test_maximize_tied_metric_higher_value_wins():
    assert _greedy_is_better(100.0, 100.0, FakeItem(25), FakeItem(7), is_reverse=True) is True


# ---------------------------------------------------------------------------
# Safety: missing .value doesn't crash the tiebreaker
# ---------------------------------------------------------------------------

def test_tied_metric_no_value_attr_treated_as_zero():
    rusty = FakeItem(7)
    ghost = NoValueItem()  # .value missing → 0
    # Rusty (value=7) should beat ghost (value=0) on a tie
    assert _greedy_is_better(100.0, 100.0, rusty, ghost, is_reverse=False) is True
    # And ghost should not beat Rusty on a tie
    assert _greedy_is_better(100.0, 100.0, ghost, rusty, is_reverse=False) is False
