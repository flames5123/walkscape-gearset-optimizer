#!/usr/bin/env python3
"""Regression tests for the 2026-07 gear-API schema changes verified live:

- itemValue changed from a string tier to a dict {currency, value:{rarity:n}}
  (value may be None). extract_item_value handles both shapes.
- The master /api/lootTables list is metadata-only (no tableRows); the emitter
  resolves rows for just the matched tables via /api/lootTables/multiple.
"""
import util.walkscape_constants  # noqa: F401
from util.scrapers.ingest_gear_from_api import extract_item_value


# ---- itemValue extraction -------------------------------------------------

def test_item_value_legacy_string_tier():
    assert extract_item_value({'itemValue': 'medium'}) == 5
    assert extract_item_value({'itemValue': 'none'}) == 0


def test_item_value_dict_none_value():
    # Collection ring / Pet Egg: valueless -> 0, no crash.
    assert extract_item_value({'itemValue': {'currency': 'none', 'value': None}}) == 0


def test_item_value_dict_rarity_keyed():
    item = {'itemValue': {'currency': 'money', 'value': {'rare': 44}}, 'quality': 'rare'}
    assert extract_item_value(item) == 44
    # per-quality crafted lookup via rarity_key
    multi = {'itemValue': {'currency': 'money', 'value': {'common': 2, 'rare': 44}}}
    assert extract_item_value(multi, rarity_key='common') == 2
    assert extract_item_value(multi, rarity_key='rare') == 44


def test_item_value_missing_or_bad():
    assert extract_item_value({}) == 0
    assert extract_item_value({'itemValue': {'currency': 'none', 'value': {}}}) == 0


# ---- roll_special_table resolution (buckler = AGT, not ectoplasm) ----------

def test_resolve_special_table_by_item_name():
    from util.scrapers.ingest_gear_from_api import _resolve_special_table
    assert _resolve_special_table("Adventurers' guild buckler") == 'ItemFindingCategory.ADVENTURERS_GUILD_TOKENS'
    assert _resolve_special_table('Spectral sickle') == 'ItemFindingCategory.ECTOPLASM'
    assert _resolve_special_table('Ectoplasm net') == 'ItemFindingCategory.ECTOPLASM'


# ---- set-bonus (distinctKeywordItemsEquipped) parsing ----------------------

def _set_bonus_attrs():
    """Mirror the Treasure hunter bandolier itemAttrs: base double_rewards +
    6 set-bonus tiers gated on distinctKeywordItemsEquipped."""
    def tier(qty, val):
        return {'requirements': [{'type': 'distinctKeywordItemsEquipped',
                                  'requirement': {'quantity': qty, 'keywords': ['treasure_hunter_set']}}],
                'stats': [{'stat': 'find_collectibles', 'value': val, 'isPercent': True}]}
    return [
        {'requirements': [], 'stats': [{'stat': 'double_rewards', 'value': 0.02, 'isPercent': True}]},
        tier(1, 0.05), tier(2, 0.05), tier(3, 0.1), tier(4, 0.05), tier(5, 0.05), tier(6, 0.1),
    ]


def test_set_bonus_attrs_not_baked_into_base_stats():
    from util.scrapers.ingest_gear_from_api import parse_attrs
    base = parse_attrs(_set_bonus_attrs(), 'Treasure hunter bandolier')
    # Only the always-on double_rewards; the +5/5/10/5/5/10 tiers must NOT sum
    # into an always-on find_collectibles: 40.0 (the original bug).
    assert base == {'global': {'global': {'double_rewards': 2.0}}}


def test_parse_set_bonus_attrs_builds_set_pieces_tiers():
    from util.scrapers.ingest_gear_from_api import parse_set_bonus_attrs
    gated = parse_set_bonus_attrs(_set_bonus_attrs())
    tiers = gated['set_pieces']['treasure hunter set']
    assert set(tiers) == {1, 2, 3, 4, 5, 6}
    assert tiers[1]['global']['global']['find_collectibles'] == 5.0
    assert tiers[3]['global']['global']['find_collectibles'] == 10.0
    assert tiers[6]['global']['global']['find_collectibles'] == 10.0


def test_set_bonus_keyword_underscore_to_space():
    from util.scrapers.ingest_gear_from_api import _set_bonus_gate
    assert _set_bonus_gate([{'type': 'distinctKeywordItemsEquipped',
                             'requirement': {'quantity': 2, 'keywords': ['treasure_hunter_set']}}]) == (2, 'treasure hunter set')
    assert _set_bonus_gate([{'type': 'skillLevel', 'requirement': {}}]) is None
