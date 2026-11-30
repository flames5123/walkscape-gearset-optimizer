"""Gather-pull for the "Crafting tree" button: instead of re-running each
gather's expensive gear branch-and-bound, build_fastest_craft_tree transplants
the gather's STORED Fastest Target Items gearset onto its node — but ONLY when
every gather leaf has a stored gearset (so a gather never renders blank). These
tests cover the pure helpers that gate + perform that transplant.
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


def _a_real_gather_ref():
    """A Material.* ref that target-items actually scopes (from the live index),
    with its (group_slug, item_slug) key — so the helpers resolve it like a real
    gather leaf would."""
    idx = fc._target_items_scope_index() or {}
    for ref, key in idx.items():
        if isinstance(ref, str) and ref.startswith('Material.'):
            return ref, key
    return None, None


class TestGatherPullHelpers(unittest.TestCase):
    def setUp(self):
        self.ref, self.key = _a_real_gather_ref()
        if not self.ref:
            self.skipTest("no Material scope keys in the target-items index")

    def _gather_node(self):
        return {'node_id': 'g1', 'parent_id': 'r0', 'source_type': 'activity',
                'item_id': self.ref, 'gear_config': {}}

    def test_all_have_gearset_true_when_present(self):
        nodes = [self._gather_node()]
        emap = {self.key: 'EXPORT_ABC'}
        self.assertTrue(fc._all_gathers_have_stored_gearset(nodes, emap, False))

    def test_all_have_gearset_false_when_missing(self):
        nodes = [self._gather_node()]
        self.assertFalse(fc._all_gathers_have_stored_gearset(nodes, {}, False))

    def test_false_when_no_gathers(self):
        # A pure craft/recipe tree (no activity leaf) is not gather-pull eligible.
        nodes = [{'node_id': 'r0', 'source_type': 'recipe', 'item_id': 'Item.X',
                  'gear_config': {}}]
        self.assertFalse(fc._all_gathers_have_stored_gearset(nodes, {'x': 'y'}, False))

    def test_transplant_sets_optimized_export(self):
        nodes = [self._gather_node()]
        emap = {self.key: 'EXPORT_ABC'}
        n = fc._transplant_gather_gearsets(nodes, emap, False)
        self.assertEqual(n, 1)
        self.assertEqual(nodes[0]['gear_config']['optimized_export'], 'EXPORT_ABC')

    def test_transplant_skips_unmatched(self):
        nodes = [self._gather_node()]
        n = fc._transplant_gather_gearsets(nodes, {}, False)
        self.assertEqual(n, 0)
        self.assertIsNone(nodes[0]['gear_config'].get('optimized_export'))


if __name__ == '__main__':
    unittest.main(verbosity=2)
