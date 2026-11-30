"""Regression tests for build_cooldown_string (item- and coin-charged abilities).

Golden Frog's Lucky Day is charged by spending coins; before the fix,
build_cooldown_string only handled item inputs and returned None for coins,
so the pet ability showed no "how to charge" info in the UI.
"""
from util.scrapers.ingest_pets_from_api import build_cooldown_string


def test_coin_charged_ability():
    # Lucky Day: 100 coins per charge (amount 100, value 1)
    cd = {
        'inputsNeeded': 10,
        'charges': 20,
        'inputs': [{'type': 'coins', 'amount': 100, 'value': 1}],
    }
    s = build_cooldown_string(cd)
    assert s == 'This ability is charged by spending coins. One full charge requires 10. 1 gained from 100 coins'


def test_item_charged_ability_unchanged():
    cd = {
        'inputsNeeded': 10,
        'charges': 10,
        'inputs': [
            {'type': 'item', 'item': 'stone', 'value': 1},
            {'type': 'item', 'item': 'large_stone', 'value': 10},
        ],
    }
    s = build_cooldown_string(cd)
    assert s.startswith('This ability is charged by using items. One full charge requires 10.')
    assert '1 gained from Stone' in s
    assert '10 gained from Large stone' in s


def test_no_inputs_returns_none():
    assert build_cooldown_string({'inputsNeeded': 5, 'inputs': []}) is None
    assert build_cooldown_string(None) is None
