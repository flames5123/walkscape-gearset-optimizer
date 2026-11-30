#!/usr/bin/env python3
"""Regression tests for Pixie's Party Mode activatable ability ingest.

The pet-list abilities endpoint only carries summary fields (name/type/desc),
so the ingest must read the per-ability detail endpoint (/api/abilities/{id})
to emit the machine-readable `ability_stats` / `duration` / `charges` / cooldown
that drive the column-2 "Use ability" checkbox + buff (mirroring the Tiger).

The party_mode fixture lives at
util/cache/tools_api_cache/abilities/party_mode.json (the exact live API shape).
"""
import json
from pathlib import Path

from util.scrapers.ingest_pets_from_api import (
    parse_ability_stats,
    build_cooldown_string,
    fetch_ability_detail,
    build_pet_code,
    _format_effect_stats,
)

FIXTURE = Path('util/cache/tools_api_cache/abilities/party_mode.json')


def _party_mode():
    return json.loads(FIXTURE.read_text())


def test_party_mode_ability_stats_are_global_find_collectibles():
    stats, duration = parse_ability_stats(_party_mode())
    # +20% find_collectibles, global scope (buff applies to every skill/location)
    assert stats == {'global': {'global': {'find_collectibles': 20.0}}}
    assert duration == 1000  # steps


def test_party_mode_cooldown_string_lists_inputs():
    cd = _party_mode()['cooldown']
    s = build_cooldown_string(cd)
    # Must be parseable by the UI popover regex (gear-slot-grid.js).
    assert 'charged by using items' in s
    # 'requires N' uses the API inputsNeeded (3), NOT the sum of input values (4).
    assert 'One full charge requires 3.' in s
    assert cd['inputsNeeded'] == 3
    assert '3 gained from Wine' in s
    assert '1 gained from Beer' in s
    assert cd['charges'] == 100


def test_party_mode_effect_summary():
    stats, _ = parse_ability_stats(_party_mode())
    assert _format_effect_stats(stats) == '+20% Find collectibles'


def test_fetch_ability_detail_is_cache_first_offline():
    # Cache-first: resolves the fixture without any network access.
    detail = fetch_ability_detail('party_mode')
    assert detail.get('id') == 'party_mode'


def test_build_pet_code_emits_party_mode_buff_fields():
    """A fresh Pixie onboard must emit the full activatable-buff ability, not the
    bare name/effect the summary endpoint would give."""
    pet = {
        'name': 'Pixie', 'egg': {'name': 'Pixie egg'},
        'abilities': [{'unlockLevel': 3, 'ability': 'party_mode'}],
        'levels': [
            {'level': 1, 'xp': 50000, 'attributes': [
                {'requirements': [], 'stats': [{'stat': 'find_collectibles', 'value': 0.05, 'isPercent': True}]}]},
            {'level': 3, 'xp': 150000, 'attributes': []},
        ],
    }
    # Summary-endpoint def (what fetch_ability_defs returns): no rich fields.
    defs = {'party_mode': {'name': 'Party Mode', 'type': 'active',
                           'desc': 'Gives a buff to Find collectibles.'}}
    code = build_pet_code(pet, defs)
    assert "'name': 'Party Mode'" in code
    assert "'ability_stats': {'global': {'global': {'find_collectibles': 20.0}}}" in code
    assert "'duration': 1000" in code
    assert "'charges': 100" in code
    assert "'passive': False" in code  # type == active
    assert 'gained from Wine' in code
