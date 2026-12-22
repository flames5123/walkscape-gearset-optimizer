"""XP per Recipe shares the Fastest Craft tables via a `type` column.

Steps rows ('steps') and XP rows ('xp', quality 'Any') must never see or
overwrite each other, and a legacy DB without the column must upgrade in place.
"""
from __future__ import annotations

import os
import sqlite3
import sys
import tempfile
import unittest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import util.walkscape_constants  # noqa: E402,F401
from ui.database import DatabaseManager  # noqa: E402

SID = "sess-xp"


class TypeIsolationTest(unittest.TestCase):
    def setUp(self):
        self.db = DatabaseManager(":memory:")

    def _seed(self):
        self.db.upsert_fastest_craft_result(SID, "Item.A", "normal", "Normal", total_steps=100.0)
        self.db.upsert_fastest_craft_result(
            SID, "Item.A", "normal", "Any", result_type="xp",
            metrics={"total": {"xp_per_step": 2.5}})

    def test_reads_are_scoped_by_type(self):
        self._seed()
        steps = self.db.get_fastest_craft_results(SID)
        xp = self.db.get_fastest_craft_results(SID, result_type="xp")
        self.assertEqual([(r["quality"], r["type"]) for r in steps], [("Normal", "steps")])
        self.assertEqual([(r["quality"], r["type"]) for r in xp], [("Any", "xp")])
        self.assertEqual(xp[0]["metrics"], {"total": {"xp_per_step": 2.5}})
        self.assertIsNone(steps[0]["metrics"])
        self.assertEqual(len(self.db.get_fastest_craft_results(SID, ["Item.A"], result_type="xp")), 1)

    def test_delete_only_touches_its_type(self):
        self._seed()
        self.assertEqual(self.db.delete_fastest_craft_results(SID, result_type="xp"), 1)
        self.assertEqual(len(self.db.get_fastest_craft_results(SID)), 1)
        self.assertEqual(self.db.delete_fastest_craft_results(SID), 1)

    def test_routes_are_scoped_by_type(self):
        self.db.upsert_fastest_craft_route(SID, "Item.A", "normal", "Normal", "r1",
                                           steps_per_craft=10.0, is_selected=True)
        self.db.upsert_fastest_craft_route(SID, "Item.A", "normal", "Any", "r1",
                                           steps_per_craft=12.0, result_type="xp")
        self.assertEqual(len(self.db.get_fastest_craft_routes(SID)), 1)
        self.assertEqual(len(self.db.get_fastest_craft_routes(SID, result_type="xp")), 1)
        self.assertEqual(self.db.delete_fastest_craft_routes(SID, result_type="xp"), 1)
        self.assertEqual(len(self.db.get_fastest_craft_routes(SID)), 1)


class LegacyUpgradeTest(unittest.TestCase):
    def test_legacy_table_gains_type_column(self):
        fd, path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        try:
            conn = sqlite3.connect(path)
            # The pre-`type` table shape (every column except type/metrics_json).
            conn.execute(
                "CREATE TABLE fastest_craft_results (session_uuid TEXT NOT NULL, "
                "item_ref TEXT NOT NULL, variant TEXT NOT NULL, quality TEXT NOT NULL, "
                "base_gearset_export TEXT, total_steps_per_craft REAL, "
                "with_banked_steps REAL, root_self_steps REAL, child_quantities_json TEXT, "
                "material_offsets_json TEXT, needed_owned_counts_json TEXT, "
                "subtree_scope_keys_json TEXT, base_dominance_bitmap TEXT, "
                "base_scope_json TEXT, node_services_json TEXT, slot_alternatives_json TEXT, "
                "extra_scopes_id INTEGER, base_service_bitmap TEXT, "
                "optimization_version INTEGER DEFAULT 1, "
                "last_computed_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP, "
                "PRIMARY KEY (session_uuid, item_ref, variant, quality))")
            conn.execute("INSERT INTO fastest_craft_results (session_uuid, item_ref, variant, "
                         "quality, total_steps_per_craft) VALUES (?,?,?,?,?)",
                         (SID, "Item.A", "normal", "Normal", 50.0))
            conn.commit()
            conn.close()
            db = DatabaseManager(path)
            rows = db.get_fastest_craft_results(SID)
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["type"], "steps")
            db.upsert_fastest_craft_result(SID, "Item.A", "normal", "Any", result_type="xp")
            self.assertEqual(len(db.get_fastest_craft_results(SID)), 1)
            self.assertEqual(len(db.get_fastest_craft_results(SID, result_type="xp")), 1)
        finally:
            os.unlink(path)


if __name__ == "__main__":
    unittest.main()
