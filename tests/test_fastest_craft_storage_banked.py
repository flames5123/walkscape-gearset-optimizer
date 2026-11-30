#!/usr/bin/env python3
"""Phase 3.4 tests: Fastest Craft storage + banked-materials recompute.

Covers compute_with_banked arithmetic (pure), the fastest_craft_results DB
round-trip, and refresh_banked_if_stale firing ONLY when the owned counts for
an item's materials actually change. Uses an in-memory DatabaseManager, so no
optimizer solve is needed — synthetic detail rows.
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
from ui.database import DatabaseManager  # noqa: E402

_OFFSETS = {
    'Material.A': {'needed': 3, 'cum': 10},
    'Material.B': {'needed': 1, 'cum': 100},
}


class TestComputeWithBanked(unittest.TestCase):
    def test_no_owned_is_full_total(self):
        self.assertEqual(fc.compute_with_banked(500.0, 50.0, _OFFSETS, {}), 500.0)

    def test_partial_owned_capped_at_needed(self):
        # own 2 of A (needed 3) -> save 2*10
        self.assertEqual(fc.compute_with_banked(500.0, 50.0, _OFFSETS, {'Material.A': 2}), 480.0)
        # own 5 of A -> capped at needed 3 -> save 30
        self.assertEqual(fc.compute_with_banked(500.0, 50.0, _OFFSETS, {'Material.A': 5}), 470.0)

    def test_multiple_materials(self):
        self.assertEqual(
            fc.compute_with_banked(500.0, 50.0, _OFFSETS, {'Material.A': 3, 'Material.B': 1}),
            370.0)

    def test_floored_at_root_self(self):
        off = {'Material.A': {'needed': 10, 'cum': 20}}
        # 100 - min(10,10)*20 = -100 -> floored at root_self 50
        self.assertEqual(fc.compute_with_banked(100.0, 50.0, off, {'Material.A': 10}), 50.0)

    def test_none_total_returns_none(self):
        self.assertIsNone(fc.compute_with_banked(None, 50.0, _OFFSETS, {'Material.A': 1}))


def _details(total_n=500.0, total_f=480.0):
    return {
        'normal': {'Normal': {
            'total_steps': total_n, 'root_self': 50.0, 'offsets': dict(_OFFSETS),
            'base_gearset_export': 'EXP_N', 'child_quantities': {'Material.A': 3},
            'subtree_scope_keys': ['Material.A', 'Material.B']}},
        'fine': {'Normal': {
            'total_steps': total_f, 'root_self': 50.0,
            'offsets': {'Material.A_FINE': {'needed': 3, 'cum': 12}},
            'base_gearset_export': 'EXP_F', 'child_quantities': {'Material.A_FINE': 3},
            'subtree_scope_keys': ['Material.A_FINE']}},
    }


class TestStorageAndRefresh(unittest.TestCase):
    def setUp(self):
        self.db = DatabaseManager(":memory:")
        self.sid = "sess-1"
        self.ref = "Item.WIDGET"

    def test_persist_and_read_roundtrip(self):
        n = fc.persist_fastest_craft(self.db, self.sid, self.ref, _details(), owned_counts={})
        self.assertEqual(n, 2)
        rows = self.db.get_fastest_craft_results(self.sid)
        self.assertEqual(len(rows), 2)
        by_variant = {r['variant']: r for r in rows}
        self.assertEqual(by_variant['normal']['total_steps_per_craft'], 500.0)
        self.assertEqual(by_variant['normal']['with_banked_steps'], 500.0)  # no owned
        self.assertEqual(by_variant['normal']['base_gearset_export'], 'EXP_N')
        self.assertEqual(by_variant['normal']['material_offsets']['Material.A']['needed'], 3)
        self.assertEqual(by_variant['normal']['needed_owned_counts'], {'Material.A': 0, 'Material.B': 0})
        self.assertEqual(by_variant['normal']['root_self_steps'], 50.0)

    def test_refresh_noop_when_owned_unchanged(self):
        fc.persist_fastest_craft(self.db, self.sid, self.ref, _details(), owned_counts={})
        updated = fc.refresh_banked_if_stale(self.db, self.sid, owned_counts={})
        self.assertEqual(updated, 0)
        # banked unchanged
        rows = {r['variant']: r for r in self.db.get_fastest_craft_results(self.sid)}
        self.assertEqual(rows['normal']['with_banked_steps'], 500.0)

    def test_refresh_updates_only_affected_rows(self):
        fc.persist_fastest_craft(self.db, self.sid, self.ref, _details(), owned_counts={})
        # own 2 of Material.A — affects the normal row (uses A), not the fine row (uses A_FINE)
        updated = fc.refresh_banked_if_stale(self.db, self.sid, owned_counts={'Material.A': 2})
        self.assertEqual(updated, 1)
        rows = {r['variant']: r for r in self.db.get_fastest_craft_results(self.sid)}
        self.assertEqual(rows['normal']['with_banked_steps'], 480.0)  # 500 - 2*10
        self.assertEqual(rows['normal']['needed_owned_counts'], {'Material.A': 2, 'Material.B': 0})
        self.assertEqual(rows['fine']['with_banked_steps'], 480.0)   # untouched (= its total)
        # second refresh with the same owned set is a no-op
        self.assertEqual(fc.refresh_banked_if_stale(self.db, self.sid, owned_counts={'Material.A': 2}), 0)


class TestDeleteResults(unittest.TestCase):
    def setUp(self):
        self.db = DatabaseManager(":memory:")
        self.sid = "sess-del"
        # Two items, each with a normal+fine Normal row (2 rows each = 4 total).
        fc.persist_fastest_craft(self.db, self.sid, "Item.A", _details(), owned_counts={})
        fc.persist_fastest_craft(self.db, self.sid, "Item.B", _details(), owned_counts={})

    def _refs(self):
        return sorted({r['item_ref'] for r in self.db.get_fastest_craft_results(self.sid)})

    def test_delete_all(self):
        n = self.db.delete_fastest_craft_results(self.sid)
        self.assertEqual(n, 4)
        self.assertEqual(self.db.get_fastest_craft_results(self.sid), [])

    def test_delete_by_item_refs(self):
        n = self.db.delete_fastest_craft_results(self.sid, item_refs=["Item.A"])
        self.assertEqual(n, 2)
        self.assertEqual(self._refs(), ["Item.B"])

    def test_delete_by_quality(self):
        # Only Normal rows exist here, so a quality=Perfect delete removes nothing.
        self.assertEqual(
            self.db.delete_fastest_craft_results(self.sid, item_refs=["Item.A"], quality="Perfect"), 0)
        self.assertEqual(
            self.db.delete_fastest_craft_results(self.sid, item_refs=["Item.A"], quality="Normal"), 2)
        self.assertEqual(self._refs(), ["Item.B"])


if __name__ == '__main__':
    unittest.main(verbosity=2)
