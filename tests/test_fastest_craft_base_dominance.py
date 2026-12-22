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


class _FCCursor:
    """Fake cursor serving only the FC-pass SELECT (one execute + fetchall)."""
    def __init__(self, fc_rows):
        self._fc_rows = fc_rows
    def execute(self, sql, params=None):
        self._sql = sql
    def fetchall(self):
        return list(self._fc_rows)


_BASE_SCOPE_JSON = ('{"skill": "crafting", "location": "town", '
                    '"service": "NONE", "quality_mode": "recipe_quality"}')


def _fc_row(ref, stored_bm_hex, *, subtree='[]', version=1):
    # Column order matches the FC-pass SELECT:
    # item_ref, variant, quality, subtree_scope_keys_json,
    # base_dominance_bitmap, base_scope_json, optimization_version
    return (ref, 'normal', 'Normal', subtree, stored_bm_hex,
            _BASE_SCOPE_JSON, version)


class TestDetectorFastestCraftPass(unittest.TestCase):
    """The base/final-craft gear recompute + reused-leaf + version-bump signals
    now live in detect_stale_scopes' FC pass (_fc_stale_scopes). These test it
    directly: same compute_effective_owned_bitmap machinery as every category."""

    def setUp(self):
        import util.stats_report.stale_detector as sd
        self._sd = sd
        self._orig_ceob = sd.compute_effective_owned_bitmap

    def tearDown(self):
        self._sd.compute_effective_owned_bitmap = self._orig_ceob

    def _run(self, fc_rows, results=None):
        results = results if results is not None else []
        self._sd._fc_stale_scopes(None, object(), None,
                                  _FCCursor(fc_rows), 's1', results)
        return results

    def _refs(self, results):
        return {r.source_name for r in results if r.category == 'fastest_craft'}

    def test_changed_bitmap_flags_item(self):
        self._sd.compute_effective_owned_bitmap = lambda *a, **k: bytes.fromhex('aa')
        results = self._run([_fc_row('Item.A', '00ff')])
        self.assertEqual(self._refs(results), {'Item.A'})
        self.assertEqual(results[0].reason, 'item_change')

    def test_matching_bitmap_does_not_flag(self):
        # Badge-storm safety: unchanged gear -> same bitmap -> clean.
        self._sd.compute_effective_owned_bitmap = lambda *a, **k: bytes.fromhex('00ff')
        results = self._run([_fc_row('Item.A', '00ff')])
        self.assertEqual(self._refs(results), set())

    def test_none_recompute_does_not_flag(self):
        self._sd.compute_effective_owned_bitmap = lambda *a, **k: None  # can't compute
        results = self._run([_fc_row('Item.A', '00ff')])
        self.assertEqual(self._refs(results), set())

    def test_missing_base_scope_does_not_flag(self):
        self._sd.compute_effective_owned_bitmap = lambda *a, **k: bytes.fromhex('aa')
        # base_dominance_bitmap None + base_scope_json None -> base branch skipped.
        row = ('Item.B', 'normal', 'Normal', '[]', None, None, 1)
        results = self._run([row])
        self.assertEqual(self._refs(results), set())

    def test_reused_leaf_stale_flags_item(self):
        # A reused goals scope flagged stale in the Sources 1-4 results -> FC
        # row inherits it (item_change), no gear recompute needed.
        from util.stats_report.stale_detector import StaleScope
        leaf = StaleScope('target_items', 'bars', 'Material.IRON_BAR', 'NONE', 'NONE',
                          reason='item_change')
        key = 'target_items::bars::Material.IRON_BAR::NONE::NONE'
        self._sd.compute_effective_owned_bitmap = lambda *a, **k: bytes.fromhex('00ff')
        results = self._run([_fc_row('Item.A', '00ff', subtree='["%s"]' % key)],
                            results=[leaf])
        self.assertIn('Item.A', self._refs(results))

    def test_version_bump_flags_item(self):
        # Stored version below the current constant -> version_bump.
        self._sd.compute_effective_owned_bitmap = lambda *a, **k: bytes.fromhex('00ff')
        results = self._run([_fc_row('Item.A', '00ff', version=0)])
        self.assertEqual(self._refs(results), {'Item.A'})
        self.assertEqual(results[0].reason, 'version_bump')


if __name__ == '__main__':
    unittest.main(verbosity=2)
