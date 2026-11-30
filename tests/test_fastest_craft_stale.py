#!/usr/bin/env python3
"""Phase 4 tests: Fastest Craft stale-detection subscription (R7).

A row is stale iff ANY of its scope keys (reused subtree scopes + its own
base-node scope) is stale, per an injected is_scope_stale predicate that the
real integration backs with the goals-report stale detector.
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


def _row(item_ref, subtree_scope_keys):
    return {'item_ref': item_ref, 'subtree_scope_keys': list(subtree_scope_keys)}


class TestStaleSubscription(unittest.TestCase):
    def test_base_scope_key_distinct_per_item(self):
        self.assertNotEqual(fc.item_base_scope_key('Item.A'),
                            fc.item_base_scope_key('Item.B'))
        self.assertTrue(fc.item_base_scope_key('Item.A').endswith('Item.A'))

    def test_row_scope_keys_include_base(self):
        keys = fc.row_scope_keys(_row('Item.X', ['Material.KELP', 'Material.VOLCANIC_ROCK']))
        self.assertIn('Material.KELP', keys)
        self.assertIn(fc.item_base_scope_key('Item.X'), keys)

    def test_nothing_stale(self):
        rows = [_row('Item.X', ['Material.KELP']), _row('Item.Y', ['Material.RUBY'])]
        self.assertEqual(fc.fastest_craft_stale_items(rows, lambda k: False), set())

    def test_subtree_scope_stale_marks_item(self):
        rows = [_row('Item.X', ['Material.KELP']), _row('Item.Y', ['Material.RUBY'])]
        stale = fc.fastest_craft_stale_items(rows, lambda k: k == 'Material.KELP')
        self.assertEqual(stale, {'Item.X'})

    def test_base_scope_stale_marks_item(self):
        rows = [_row('Item.X', ['Material.KELP'])]
        stale = fc.fastest_craft_stale_items(
            rows, lambda k: k == fc.item_base_scope_key('Item.X'))
        self.assertEqual(stale, {'Item.X'})

    def test_or_semantics_any_scope(self):
        rows = [_row('Item.X', ['A', 'B', 'C'])]
        self.assertEqual(fc.fastest_craft_stale_items(rows, lambda k: k == 'C'), {'Item.X'})

    def test_predicate_exception_is_swallowed(self):
        rows = [_row('Item.X', ['A'])]

        def _boom(k):
            raise RuntimeError('detector down')
        # must not raise; nothing marked stale
        self.assertEqual(fc.fastest_craft_stale_items(rows, _boom), set())

    def test_shared_subtree_marks_all_dependents(self):
        rows = [_row('Item.Hydrilium', ['Material.HARDENED_KELP', 'Material.VOLCANIC_ROCK']),
                _row('Item.KelpDivingMask', ['Material.HARDENED_KELP'])]
        # Hardened kelp subtree went stale -> both dependents stale
        stale = fc.fastest_craft_stale_items(rows, lambda k: k == 'Material.HARDENED_KELP')
        self.assertEqual(stale, {'Item.Hydrilium', 'Item.KelpDivingMask'})


if __name__ == '__main__':
    unittest.main(verbosity=2)
