#!/usr/bin/env python3
"""Regression tests for API pet ingest emitting per-level stats (+abilities)."""
from util.scrapers.ingest_pets_from_api import parse_level_stats_nested, build_pet_code, _clean_html


def test_parse_level_stats_percent_and_scope():
    level = {'level': 2, 'attributes': [
        {'requirements': [], 'stats': [{'stat': 'find_collectibles', 'value': 0.1, 'isPercent': True}]},
        {'requirements': [{'type': 'mainSkill', 'requirement': {'skill': 'mining'}}],
         'stats': [{'stat': 'work_efficiency', 'value': 0.03, 'isPercent': True}]},
        {'requirements': [], 'stats': [{'stat': 'inventory_space', 'value': 1, 'isPercent': False}]},
    ]}
    st = parse_level_stats_nested(level)
    assert st['global']['global']['find_collectibles'] == 10.0   # 0.1 -> 10.0
    assert st['mining']['global']['work_efficiency'] == 3.0
    assert st['global']['global']['inventory_space'] == 1        # flat, not *100


def test_build_pet_code_emits_stats_and_ability():
    pet = {'name': 'Pixie', 'egg': {'name': 'Pixie egg'},
           'abilities': [{'unlockLevel': 3, 'ability': 'party_mode'}],
           'levels': [
               {'level': 1, 'xp': 50000,
                'attributes': [{'requirements': [], 'stats': [{'stat': 'find_collectibles', 'value': 0.05, 'isPercent': True}]}]},
               {'level': 3, 'xp': 150000, 'attributes': []},
           ]}
    defs = {'party_mode': {'name': 'Party Mode', 'type': 'passive', 'desc': 'Buff to <hl>Find collectibles</hl>.', 'cooldown': None}}
    code = build_pet_code(pet, defs)
    assert "PIXIE = PetLevels(" in code
    assert "species='pixie'" in code
    assert "PIXIE._levels[1]._stats = {" in code
    assert "'find_collectibles': 5.0" in code
    assert "'name': 'Party Mode'" in code
    assert "'passive': True" in code  # type == passive


def test_clean_html():
    assert _clean_html('Buff to <hl>Find collectibles</hl>.') == 'Buff to Find collectibles.'
    assert _clean_html('Counts as a <object id="climbing_gear" />.') == 'Counts as a climbing gear.'
