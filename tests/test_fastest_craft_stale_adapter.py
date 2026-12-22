#!/usr/bin/env python3
"""Phase 4 (cont.) tests: the live-detector adapter — canonical scope keys,
converting detect_stale_scopes() StaleScope output into the key set, and the
predicate that fastest_craft_stale_items consumes.
"""
from __future__ import annotations

import os
import sys
import unittest
from dataclasses import dataclass

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import util.walkscape_constants  # noqa: E402,F401
from ui import fastest_craft as fc  # noqa: E402


@dataclass
class _Scope:
    category: str
    subcategory: str
    source_name: str
    location: str
    service: str


class TestCanonicalKeyAndAdapter(unittest.TestCase):
    def test_canonical_key_format(self):
        self.assertEqual(
            fc.canonical_scope_key('target_items', 'bars', 'Material.IRON_BAR', 'NONE', 'NONE'),
            'target_items::bars::Material.IRON_BAR::NONE::NONE')

    def test_canonical_key_none_becomes_empty(self):
        self.assertEqual(fc.canonical_scope_key('a', None, 'c', None, 'e'), 'a::::c::::e')

    def test_detector_keys_from_scopes(self):
        scopes = [
            _Scope('target_items', 'bars', 'Material.IRON_BAR', 'NONE', 'NONE'),
            _Scope('chests_recipes', 'gem_pouch', 'Create a gold ring', 'anvil', 'Basic Forge'),
        ]
        keys = fc.detector_stale_scope_keys(scopes)
        self.assertIn('target_items::bars::Material.IRON_BAR::NONE::NONE', keys)
        self.assertIn('chests_recipes::gem_pouch::Create a gold ring::anvil::Basic Forge', keys)
        self.assertEqual(len(keys), 2)

    def test_predicate_matches_only_in_set(self):
        pred = fc.stale_predicate_from_keys({'A', 'B'})
        self.assertTrue(pred('A'))
        self.assertFalse(pred('C'))

    def test_end_to_end_predicate_marks_dependent_item(self):
        # A row whose stored subtree scope key matches a detector stale scope
        # is flagged stale through the whole adapter chain.
        scope_key = fc.canonical_scope_key('target_items', 'bars', 'Material.IRON_BAR', 'NONE', 'NONE')
        rows = [{'item_ref': 'Item.IRON_SWORD', 'subtree_scope_keys': [scope_key]},
                {'item_ref': 'Item.GOLD_RING', 'subtree_scope_keys': ['target_items::gems::Material.RUBY::NONE::NONE']}]
        key_set = fc.detector_stale_scope_keys([_Scope('target_items', 'bars', 'Material.IRON_BAR', 'NONE', 'NONE')])
        stale = fc.fastest_craft_stale_items(rows, fc.stale_predicate_from_keys(key_set))
        self.assertEqual(stale, {'Item.IRON_SWORD'})


class _StubDB:
    """Minimal db stub for live_stale_items: only get_fastest_craft_results."""
    def __init__(self, rows):
        self._rows = rows

    def get_fastest_craft_results(self, session_uuid, item_refs=None):
        if item_refs:
            return [r for r in self._rows if r['item_ref'] in item_refs]
        return list(self._rows)

    def _get_connection(self):  # live_stale_items passes this to the detector
        return self

    def cursor(self):  # detect_stale_scopes calls db.cursor(); raises -> detector fails
        raise RuntimeError("detector not available in stub")


class TestLiveStaleItemsBestEffort(unittest.TestCase):
    def test_detector_failure_yields_empty(self):
        # live_stale_items swallows detector failures (stub's cursor raises) ->
        # no detector-derived FC refs, never raises. The row carries a valid
        # total so the always-on corrupt-total self-heal stays clean too.
        db = _StubDB([{'item_ref': 'Item.X', 'subtree_scope_keys': ['k'],
                       'total_steps_per_craft': 100.0, 'root_self_steps': 10.0}])
        out = fc.live_stale_items(db, 'sess', curr_snapshot=object())
        self.assertEqual(out, set())


if __name__ == '__main__':
    unittest.main(verbosity=2)
