#!/usr/bin/env python3
"""Regression tests for Mummy's That's A Wrap passive ability ingest (find_linens).

That's A Wrap is a PASSIVE (not an activatable buff): the API carries its stat in
a TOP-LEVEL ``attributes`` list (empty ``data``), as roll_special_table 0.07 whose
rolled table is 'find_linens'. So it must:
  * parse to find_linens 7% (via the attribute's `tables`, not item-name resolution),
  * fold into the pet's always-on _stats (NOT emit ability_stats — a passive must
    not render a 'Use ability' checkbox),
  * be refreshed for EXISTING pets by the guarded stats-update path.

Fixture: util/cache/tools_api_cache/abilities/thats_a_wrap.json (live passive shape).
"""
import json
from pathlib import Path

from util.scrapers.ingest_pets_from_api import (
    parse_ability_stats,
    compute_passive_folds,
    build_pet_code,
)

FIXTURE = Path('util/cache/tools_api_cache/abilities/thats_a_wrap.json')


def test_thats_a_wrap_parses_to_find_linens_via_tables():
    stats, duration = parse_ability_stats(json.loads(FIXTURE.read_text()))
    # roll_special_table 0.07 + tables:['find_linens'] -> find_linens 7%, global, no duration.
    assert stats == {'global': {'global': {'find_linens': 7.0}}}
    assert duration is None


def test_compute_passive_folds_returns_unlock_and_stats():
    defs = {'thats_a_wrap': {'name': "That's A Wrap", 'type': 'passive'}}
    folds = compute_passive_folds([{'unlockLevel': 4, 'ability': 'thats_a_wrap'}], defs)
    assert folds == [(4, {'global': {'global': {'find_linens': 7.0}}})]
    # An active ability is not folded (it stays an activatable ability_stats).
    assert compute_passive_folds([{'unlockLevel': 3, 'ability': 'party_mode'}],
                                 {'party_mode': {'type': 'active'}}) == []


def test_build_pet_code_folds_passive_into_stats_no_checkbox():
    pet = {'name': 'Mummy', 'egg': {'name': 'Mummy egg'},
           'abilities': [{'unlockLevel': 4, 'ability': 'thats_a_wrap'}],
           'levels': [
               {'level': 3, 'xp': 150000, 'attributes': []},
               {'level': 4, 'xp': 250000, 'attributes': [
                   {'requirements': [], 'stats': [{'stat': 'find_collectibles', 'value': 0.05, 'isPercent': True}]}]},
           ]}
    defs = {'thats_a_wrap': {'name': "That's A Wrap", 'type': 'passive', 'desc': 'Gives linens'}}
    code = build_pet_code(pet, defs)
    # Passive: no ability_stats key (would render a spurious checkbox), passive True.
    assert "'passive': True" in code
    assert 'ability_stats' not in code
    # find_linens folded into L4 always-on stats (with the level's own find_collectibles).
    assert "'find_linens': 7.0" in code
    # ...but NOT into L3 (unlock is level 4).
    l3 = code.split("_levels[3]._stats")[1].split("_levels[4]._stats")[0] if "_levels[3]._stats" in code else ""
    assert "'find_linens'" not in l3
