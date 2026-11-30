"""Tests for the "with owned materials" (i) tooltip breakdown
(material_usage_tree): it must show the TOTAL units each material the whole
craft consumes (not the per-single-craft recipe amount), nest children under
their parent, flag a shortfall (owned < needed), and key the result by
{variant: {quality: [...]}} so the tooltip tracks whichever variant/quality the
row shows. Uses an in-memory DatabaseManager with synthetic solved cells.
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
from ui.crafting_tree import _owned_quantity_for_ref  # noqa: E402
from ui.database import DatabaseManager  # noqa: E402


def _cell(total, root_self, offsets, child_q):
    return {'total_steps': total, 'root_self': root_self, 'offsets': offsets,
            'base_gearset_export': 'EXP', 'child_quantities': child_q,
            'subtree_scope_keys': list(offsets.keys())}


class TestMaterialUsageTree(unittest.TestCase):
    def setUp(self):
        self.db = DatabaseManager(":memory:")
        self.sid = "sess-mut"
        # Tree: WIDGET -> Material.A (total 10) -> Material.B (total 20).
        # The ROOT cell's offsets carry the GRAND TOTAL for every material.
        fc.persist_fastest_craft(self.db, self.sid, "Item.WIDGET", {
            'normal': {'Normal': _cell(
                300.0, 50.0,
                {'Material.A': {'needed': 10, 'cum': 5},
                 'Material.B': {'needed': 20, 'cum': 2}},
                {'Material.A': 10})}}, owned_counts={})
        # Material.A's own cell: it is crafted from Material.B (so B nests under A).
        fc.persist_fastest_craft(self.db, self.sid, "Material.A", {
            'normal': {'Normal': _cell(
                60.0, 10.0, {'Material.B': {'needed': 2, 'cum': 2}},
                {'Material.B': 2})}}, owned_counts={})

    def test_structure_totals_and_nesting(self):
        mut = fc.material_usage_tree("Item.WIDGET", {}, db=self.db,
                                     session_uuid=self.sid)
        self.assertIn('normal', mut)
        self.assertIn('Normal', mut['normal'])
        top = mut['normal']['Normal']
        self.assertEqual(len(top), 1)
        a = top[0]
        self.assertEqual(a['ref'], 'Material.A')
        self.assertEqual(a['needed'], 10)          # GRAND total, not per-craft
        self.assertEqual(len(a['children']), 1)
        b = a['children'][0]
        self.assertEqual(b['ref'], 'Material.B')
        self.assertEqual(b['needed'], 20)          # grand total from root offsets

    def test_shortfall_flag(self):
        slug_a = _owned_quantity_for_ref  # keep import used
        # Own enough A (10) but short on B (owns 5, needs 20).
        from ui.crafting_tree import _resolve_item_ref, _slug_item_name
        def _slug(ref):
            o = _resolve_item_ref(ref)
            nm = getattr(o, 'name', None) or ref.split('.')[-1].replace('_', ' ')
            return _slug_item_name(nm)
        session = {'owned_quantities': {_slug('Material.A'): 10,
                                        _slug('Material.B'): 5}}
        mut = fc.material_usage_tree("Item.WIDGET", session, db=self.db,
                                     session_uuid=self.sid)
        a = mut['normal']['Normal'][0]
        self.assertEqual(a['owned'], 10)
        self.assertTrue(a['enough'])               # 10 >= 10
        b = a['children'][0]
        self.assertEqual(b['owned'], 5)
        self.assertFalse(b['enough'])              # 5 < 20 -> shortfall

    def test_fallback_to_catalog_when_no_rows(self):
        mut = fc.material_usage_tree("Item.NOT_SOLVED", {}, db=self.db,
                                     session_uuid=self.sid)
        # No stored rows -> empty (catalog build also yields nothing for an
        # unknown ref), never a crash.
        self.assertIsInstance(mut, dict)


if __name__ == '__main__':
    unittest.main(verbosity=2)
