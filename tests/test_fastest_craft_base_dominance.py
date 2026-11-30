#!/usr/bin/env python3
"""Phase 4 base-node dominance recompute: closes the gap where a base/final-craft
gear change moves no gather-leaf target_items scope.

Covers: the fastest_craft_results base columns round-trip; _base_scope_for_recipe
derivation on real data; base_dominance_bitmap stability (same snapshot ->
identical hex, so no false positive); and the live_stale_items base-compare
branch — flags on a changed bitmap, and does NOT flag when it matches (the
badge-storm safety property).
"""
from __future__ import annotations

import os
import sys
import unittest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import util.walkscape_constants  # noqa: E402,F401
from ui import fastest_craft as fc  # noqa: E402


class TestBaseColumnsRoundTrip(unittest.TestCase):
    def test_upsert_and_get_base_fields(self):
        from ui.database import DatabaseManager
        db = DatabaseManager(':memory:')
        scope = {'skill': 'crafting', 'location': 'town', 'service': 'NONE',
                 'quality_mode': 'recipe_quality'}
        db.upsert_fastest_craft_result(
            's1', 'Item.X', 'normal', 'Normal',
            total_steps=10.0, with_banked_steps=10.0, root_self_steps=2.0,
            base_dominance_bitmap='deadbeef', base_scope=scope)
        rows = db.get_fastest_craft_results('s1')
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['base_dominance_bitmap'], 'deadbeef')
        self.assertEqual(rows[0]['base_scope'], scope)


class TestBaseScopeDerivation(unittest.TestCase):
    def test_real_recipe_yields_wellformed_scope(self):
        # At least one enumerated crafted item's recipe must resolve to a
        # well-formed base scope (skill + recipe_quality mode).
        items = fc.enumerate_craftable_items(None)
        self.assertTrue(items)
        got = None
        for it in items[:40]:
            sc = fc._base_scope_for_recipe(it['recipe_name'], {})
            if sc:
                got = sc
                break
        self.assertIsNotNone(got, "no crafted recipe produced a base scope")
        self.assertTrue(got['skill'])
        self.assertEqual(got['quality_mode'], 'recipe_quality')
        self.assertIn('location', got)
        self.assertIn('service', got)


class TestBitmapStability(unittest.TestCase):
    def test_same_snapshot_same_bitmap(self):
        from util.stats_report.state_snapshot import from_char_config
        from ui.database import DatabaseManager
        db = DatabaseManager(':memory:')
        snap = from_char_config({}, {})
        scope = {'skill': 'crafting', 'location': 'town', 'service': 'NONE',
                 'quality_mode': 'recipe_quality'}
        a = fc.base_dominance_bitmap(snap, scope, db)
        b = fc.base_dominance_bitmap(snap, scope, db)
        self.assertEqual(a, b)  # deterministic -> no spurious staleness

    def test_bad_scope_returns_none(self):
        self.assertIsNone(fc.base_dominance_bitmap(object(), None, None))


class _StubDB:
    """Minimal db exposing only get_fastest_craft_results for live_stale_items."""
    def __init__(self, rows):
        self._rows = rows
    def get_fastest_craft_results(self, session_uuid, item_refs=None):
        return list(self._rows)


class TestLiveStaleBaseBranch(unittest.TestCase):
    def setUp(self):
        import util.stats_report.stale_detector as sd
        self._sd = sd
        self._orig_detect = sd.detect_stale_scopes
        # No target_items / detector staleness in these tests — isolate the
        # base-node branch.
        sd.detect_stale_scopes = lambda *a, **k: []
        self._orig_bm = fc.base_dominance_bitmap

    def tearDown(self):
        self._sd.detect_stale_scopes = self._orig_detect
        fc.base_dominance_bitmap = self._orig_bm

    def _row(self, ref, stored_bm):
        return {'item_ref': ref, 'subtree_scope_keys': [],
                'base_scope': {'skill': 'crafting', 'location': 'town',
                               'service': 'NONE', 'quality_mode': 'recipe_quality'},
                'base_dominance_bitmap': stored_bm}

    def test_changed_bitmap_flags_item(self):
        db = _StubDB([self._row('Item.A', '00ff')])
        fc.base_dominance_bitmap = lambda snap, scope, dbh: ' aa'.strip()  # 'aa' != '00ff'
        stale = fc.live_stale_items(db, 's1', object())
        self.assertEqual(stale, {'Item.A'})

    def test_matching_bitmap_does_not_flag(self):
        # The badge-storm safety property: unchanged gear -> same bitmap -> clean.
        db = _StubDB([self._row('Item.A', '00ff')])
        fc.base_dominance_bitmap = lambda snap, scope, dbh: '00ff'
        stale = fc.live_stale_items(db, 's1', object())
        self.assertEqual(stale, set())

    def test_none_recompute_does_not_flag(self):
        db = _StubDB([self._row('Item.A', '00ff')])
        fc.base_dominance_bitmap = lambda snap, scope, dbh: None  # can't compute -> no signal
        stale = fc.live_stale_items(db, 's1', object())
        self.assertEqual(stale, set())

    def test_missing_base_scope_does_not_flag(self):
        row = {'item_ref': 'Item.B', 'subtree_scope_keys': [],
               'base_scope': None, 'base_dominance_bitmap': None}
        db = _StubDB([row])
        fc.base_dominance_bitmap = lambda snap, scope, dbh: 'whatever'
        stale = fc.live_stale_items(db, 's1', object())
        self.assertEqual(stale, set())


if __name__ == '__main__':
    unittest.main(verbosity=2)
