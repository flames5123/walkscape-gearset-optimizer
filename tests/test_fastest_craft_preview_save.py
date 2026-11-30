#!/usr/bin/env python3
"""Phase 5/6 completion tests: owned_counts bridge (real banked), preview tree
builder, and build+save-tree round-trip.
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


class TestOwnedCountsBridge(unittest.TestCase):
    def test_resolves_owned_from_slug_map(self):
        # owned_quantities is keyed by item-name slug; the bridge maps the
        # Material ref -> slug -> count (same resolver the crafting tree uses).
        sd = {'owned_quantities': {'kelp': 5, 'volcanic_rock': 2}}
        oc = fc.owned_counts_for_refs(
            ['Material.KELP', 'Material.VOLCANIC_ROCK', 'Material.HYDRILIUM'], sd)
        self.assertEqual(oc['Material.KELP'], 5)
        self.assertEqual(oc['Material.VOLCANIC_ROCK'], 2)
        self.assertEqual(oc['Material.HYDRILIUM'], 0)  # not owned

    def test_empty_inventory_is_zero(self):
        oc = fc.owned_counts_for_refs(['Material.KELP'], {})
        self.assertEqual(oc.get('Material.KELP'), 0)

    def test_banked_deducts_with_bridged_owned(self):
        # Integration: given offsets, owning stock reduces the banked total.
        offsets = {'Material.KELP': {'needed': 4.0, 'cum': 10.0}}
        total, root_self = 100.0, 20.0
        owned = fc.owned_counts_for_refs(
            ['Material.KELP'], {'owned_quantities': {'kelp': 3}})
        banked = fc.compute_with_banked(total, root_self, offsets, owned)
        # saved = min(3,4)*10 = 30 -> 100-30 = 70 (above the root_self floor)
        self.assertEqual(banked, 70.0)


class TestPreviewTree(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sd = {'character_config': {}}
        cls.tree = fc.build_preview_tree(
            'Material.HYDRILIUM', {}, {}, quality='Normal', variant='normal',
            log=lambda *a, **k: None)

    def test_root_and_children_shape(self):
        t = self.tree
        self.assertIsNotNone(t)
        self.assertEqual(t['item_ref'], 'Material.HYDRILIUM')
        self.assertEqual(t['name'], 'Hydrilium')
        for k in ('icon', 'qty', 'steps_per_item', 'source_type', 'children'):
            self.assertIn(k, t)
        self.assertTrue(len(t['children']) >= 1)
        # Kelp appears somewhere beneath the Hardened kelp intermediate.
        def refs(n):
            acc = [n['item_ref']]
            for c in n.get('children', []):
                acc += refs(c)
            return acc
        all_refs = refs(t)
        self.assertIn('Material.HARDENED_KELP', all_refs)
        self.assertIn('Material.KELP', all_refs)


class TestBuildAndSaveTree(unittest.TestCase):
    def test_saves_and_round_trips(self):
        from ui.database import DatabaseManager
        db = DatabaseManager(':memory:')
        # saved_crafting_trees is created by a migration (not inline in
        # _init_db_with_conn), so add it for the in-memory test DB.
        _conn = db._get_connection()
        _conn.execute(
            "CREATE TABLE IF NOT EXISTS saved_crafting_trees ("
            " id TEXT PRIMARY KEY, session_uuid TEXT NOT NULL, name TEXT NOT NULL,"
            " target_item_id TEXT NOT NULL, tree_data TEXT NOT NULL,"
            " created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)")
        _conn.commit()
        res = fc.build_and_save_tree(
            db, 'sess-save', 'Material.HYDRILIUM', {}, {},
            quality='Normal', variant='normal', log=lambda *a, **k: None)
        self.assertTrue(res['tree_id'])
        self.assertIn('Fastest Craft', res['name'])
        loaded = db.load_crafting_tree(res['tree_id'], 'sess-save')
        self.assertIsNotNone(loaded)
        td = loaded.get('tree_data') or {}
        self.assertIn('nodes', td)
        self.assertTrue(len(td['nodes']) >= 2)  # root + >=1 child
        root = next((n for n in td['nodes'] if not n.get('parent_id')), None)
        self.assertIsNotNone(root)
        self.assertEqual(root['item_id'], 'Material.HYDRILIUM')


if __name__ == '__main__':
    unittest.main(verbosity=2)
