#!/usr/bin/env python3
"""Regression tests for bug 7ee43a0c.

The "AGT tokens per 1k steps" pill (column-3 drops + gearset comparison)
summed only the BASE item's special_sell quantity and silently dropped the
Fine variant's AGT sell value. A normal item like the Adventurers' enamel
pin sells for 2 AGT but its fine variant sells for 10 AGT, so the pill
under-counted any set whose AGT came (partly) from fines — the user saw
"significantly less" than Fala's tool.

The fix mirrors the coins/shells pattern: surface a `fine_ag_token_value`
on the base drop row and add `(1000/steps_per_fine_item) * fine_ag_token_value`
to the per-1k total.

These tests cover the new backend helper and replicate the per-1k
aggregation math the frontend now performs.
"""

from util.ag_token_value import (
    get_drop_ag_token_value,
    get_drop_fine_ag_token_value,
)
import pytest


class _Drop:
    """Minimal stand-in for a DropEntry (only item_ref is consulted)."""
    def __init__(self, item_ref):
        self.item_ref = item_ref


def test_base_ag_token_values():
    # Adventurers' enamel pin: base sells for 2 AGT.
    assert get_drop_ag_token_value(_Drop('Material.ADVENTURERS_ENAMEL_PIN')) == 2.0
    # Name tag: base sells for 10 AGT.
    assert get_drop_ag_token_value(_Drop('Material.NAME_TAG')) == 10.0
    # The currency itself awards 1 per drop.
    assert get_drop_ag_token_value(_Drop('Currency.ADVENTURERS_GUILD_TOKEN')) == 1.0


def test_fine_ag_token_values():
    # Adventurers' enamel pin (Fine): sells for 10 AGT.
    assert get_drop_fine_ag_token_value(_Drop('Material.ADVENTURERS_ENAMEL_PIN')) == 10.0
    # Name tag (Fine): sells for 50 AGT.
    assert get_drop_fine_ag_token_value(_Drop('Material.NAME_TAG')) == 50.0


def test_non_agt_drops_return_zero():
    # Sea shell special-sells for shells, not AGT.
    assert get_drop_ag_token_value(_Drop('Material.SEA_SHELL')) == 0.0
    assert get_drop_fine_ag_token_value(_Drop('Material.SEA_SHELL')) == 0.0
    # No ref / non-material refs are safe.
    assert get_drop_ag_token_value(_Drop(None)) == 0.0
    assert get_drop_fine_ag_token_value(_Drop('Container.FISHING_CHEST')) == 0.0


def _agt_per_1k(base_qty, steps_per_item, fine_qty=0.0, steps_per_fine_item=0.0):
    """Replicate the frontend calculateCurrencyPer1kSteps AGT math.

    A fine drop replaces a normal one (mutually exclusive), so the net AGT
    from a fine is (fine_qty - base_qty)."""
    total = 0.0
    if base_qty > 0 and steps_per_item > 0:
        total += (1000.0 / steps_per_item) * base_qty
    if fine_qty > 0 and steps_per_fine_item > 0:
        total += (1000.0 / steps_per_fine_item) * (fine_qty - base_qty)
    return total


def test_fine_replaces_normal_not_additive():
    """A fine drop displaces a normal, so net gain is (fine_qty - base_qty)."""
    pin = _Drop('Material.ADVENTURERS_ENAMEL_PIN')
    base_qty = get_drop_ag_token_value(pin)       # 2
    fine_qty = get_drop_fine_ag_token_value(pin)  # 10

    steps_per_item = 500.0          # base item every 500 steps
    steps_per_fine_item = 5000.0    # fine variant every 5000 steps

    base_only = _agt_per_1k(base_qty, steps_per_item)
    with_fine = _agt_per_1k(base_qty, steps_per_item, fine_qty, steps_per_fine_item)

    # Base: (1000/500)*2 = 4.0
    assert base_only == 4.0
    # Fine replaces a normal: (1000/5000)*(10-2) = 0.2*8 = 1.6 → 5.6 total
    # (NOT 6.0 — the displaced normal's 2 AGT must not be double-counted).
    assert with_fine == pytest.approx(5.6)
    assert with_fine > base_only
