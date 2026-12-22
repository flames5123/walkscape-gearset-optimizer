#!/usr/bin/env python3
"""Parity gate for the Pyodide-local Steps-per-Recipe path.

The browser computes Fastest Craft on-device via run_fastest_craft(db=None,
with_details=True) and POSTs the per-item details to
/api/fastest-craft/local-result, where the server applies ONLY the DB-bound
layer (owned-count banked, base-dominance bitmap, row upserts). This test
reproduces that server-side persist loop VERBATIM against the local-computed
details and asserts the stored rows are byte-identical to a full server run
(run_fastest_craft(db=...)). If they ever diverge, a local run would persist
different numbers than a server run — the exact regression this guards.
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

_SKILLS = ("cooking", "crafting", "smithing", "tailoring", "foraging",
           "fishing", "mining", "woodcutting", "agility", "trinketry", "carpentry")


def _cfg(owned):
    return {
        "name": "LR", "game_version": "1.0", "steps": 10_000_000,
        "achievement_points": 400, "coins": 1_000_000,
        "skills": {s: 99 for s in _SKILLS},
        "owned_items": list(owned), "item_qualities": {}, "pets": [],
        "reputation": {}, "region_unlocks": [], "collectibles": [],
    }


def _persist_like_endpoint(db, sid, items, session_data, ui_config):
    """Byte-for-byte reproduction of the /api/fastest-craft/local-result persist
    loop in ui/app.py (fastest_craft_local_result)."""
    written = 0
    for it in items:
        ref = it.get("output_ref")
        details = it.get("details")
        if not ref or not details:
            continue
        oc = fc.owned_counts_for_refs(fc._refs_in_details(details), session_data)
        bscope = fc._base_scope_for_recipe(it.get("recipe_name"), session_data)
        bbm = None
        if bscope is not None:
            try:
                from util.stats_report.state_snapshot import from_char_config
                snap = from_char_config(session_data or {}, ui_config or {})
                bbm = fc.base_dominance_bitmap(snap, bscope, db)
            except Exception:
                bbm = None
        written += fc.persist_fastest_craft(
            db, sid, ref, details, oc, base_scope=bscope, base_bitmap=bbm)
    return written


_COMPARE_KEYS = (
    "item_ref", "variant", "quality", "total_steps_per_craft",
    "with_banked_steps", "root_self_steps", "base_gearset_export",
    "material_offsets", "needed_owned_counts", "child_quantities",
    "subtree_scope_keys", "base_dominance_bitmap",
)


def _norm(rows):
    out = {}
    for r in rows:
        key = (r["item_ref"], r["variant"], r["quality"])
        out[key] = {k: r.get(k) for k in _COMPARE_KEYS}
    return out


class TestLocalResultParity(unittest.TestCase):
    """A toolbox (quality-bearing Item w/ a crafted plank input) exercises all
    variants x qualities, material offsets, base bitmap, and auto-expand — the
    full persist surface."""

    SELECTED = None  # None = enumerate all; we restrict to the toolbox below.
    REF = "Item.BAMBOO_TOOLBOX"

    def _run_items_local(self, session):
        # Compute the way the browser does: no DB, details on.
        orig = fc.enumerate_craftable_items
        tb = [it for it in orig(None) if it["output_ref"] == self.REF]
        fc.enumerate_craftable_items = lambda sel: (orig(None) if sel is None else tb)
        try:
            res = fc.run_fastest_craft("local-sid", {"x"}, session, {},
                                       db=None, with_details=True,
                                       log=lambda *a, **k: None)
        finally:
            fc.enumerate_craftable_items = orig
        return res["items"]

    def _run_server(self, db, sid, session):
        orig = fc.enumerate_craftable_items
        tb = [it for it in orig(None) if it["output_ref"] == self.REF]
        fc.enumerate_craftable_items = lambda sel: (orig(None) if sel is None else tb)
        try:
            fc.run_fastest_craft(sid, {"x"}, session, {}, db=db,
                                 with_details=True, log=lambda *a, **k: None)
        finally:
            fc.enumerate_craftable_items = orig

    def test_local_persist_matches_server(self):
        for label, owned in (("gearless", []),
                             ("geared", ["spectral_saw", "spectral_chisel",
                                         "adventuring_saw", "handsaw"])):
            with self.subTest(config=label):
                session = _cfg(owned)
                db_s = DatabaseManager(":memory:")
                db_l = DatabaseManager(":memory:")

                self._run_server(db_s, "server-sid", session)
                items = self._run_items_local(session)
                # The browser-computed items carry recipe_name + details, which
                # is all the endpoint needs.
                self.assertTrue(items, "local compute returned no items")
                self.assertTrue(any(it.get("details") for it in items),
                                "local items carry no details to persist")
                _persist_like_endpoint(db_l, "local-sid", items, session, {})

                server_rows = _norm(db_s.get_fastest_craft_results("server-sid"))
                local_rows = _norm(db_l.get_fastest_craft_results("local-sid"))

                # Compare keyed on (ref, variant, quality) but ignore the sid
                # column (item_ref is the same; sid differs by construction).
                self.assertEqual(set(server_rows), set(local_rows),
                                 "row (ref,variant,quality) sets differ")
                for key in server_rows:
                    self.assertEqual(server_rows[key], local_rows[key],
                                     f"row {key} differs server vs local")

    def test_endpoint_skips_items_without_details(self):
        db = DatabaseManager(":memory:")
        n = _persist_like_endpoint(
            db, "sid",
            [{"output_ref": "Item.X"},                       # no details -> skip
             {"output_ref": None, "details": {}},            # no ref -> skip
             {"details": {"normal": {}}}],                   # no ref -> skip
            _cfg([]), {})
        self.assertEqual(n, 0)
        self.assertEqual(db.get_fastest_craft_results("sid"), [])


class TestGenerateMissingTargetItems(unittest.TestCase):
    """A2: FC generates a Fastest Target Items row for a gather material it
    needs when the CURRENT run doesn't already show it, under that run_id, and
    skips materials already present in the run."""

    @staticmethod
    def _mk_gearsets_table(db, seed=None):
        conn = db._get_connection()
        conn.execute(
            "CREATE TABLE IF NOT EXISTS stats_report_gearsets ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT, session_uuid TEXT, "
            "category TEXT, activity_name TEXT, skill_name TEXT, chest_name TEXT)")
        for row in (seed or []):
            conn.execute(
                "INSERT INTO stats_report_gearsets "
                "(run_id, session_uuid, category, activity_name, skill_name, chest_name) "
                "VALUES (?,?,?,?,?,?)", row)
        conn.commit()

    @staticmethod
    def _job(group, item):
        class _A:
            name = "act_" + item
        j = type("J", (), {})()
        j.job_id = "job-%s-%s" % (group, item)
        j.run_id = None
        j.session_uuid = "sid"
        j.category = "target_items"
        j.skill_name = group          # OVERLOADED: group_slug
        j.chest_name = item           # OVERLOADED: item_slug
        j.precomputed_metric = 100.0
        j.precomputed_metric_name = item
        j.activity = _A()
        j.extras = {"item_slug": item, "activity_name": "act_" + item,
                    "group_slug": group}
        return j

    def test_key_extraction_from_items(self):
        from ui import stats_report_worker as srw
        items = [
            {"details": {"normal": {"Normal": {"subtree_scope_keys": [
                "target_items::plant::kelp::NONE::NONE",
                "target_items::ore::volcanic_rock::NONE::NONE"]}}}},
            {"details": {"fine": {"Good": {"subtree_scope_keys": [
                "target_items::plant::kelp::NONE::NONE"]}}}},        # dup -> set
            {"output_ref": "Item.X"},                                # no details
            {"details": {"normal": {"Normal": {"subtree_scope_keys": [
                "fastest_craft::Item.X"]}}}},                        # not a TI key
        ]
        self.assertEqual(
            srw.needed_target_items_keys_from_fc_items(items),
            {"target_items::plant::kelp::NONE::NONE",
             "target_items::ore::volcanic_rock::NONE::NONE"})

    def test_generates_only_missing_under_current_run(self):
        from unittest import mock
        import tempfile
        from ui import stats_report_worker as srw
        from ui.database import DatabaseManager

        fd, path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        try:
            db = DatabaseManager(path)
            # Run "run1" already SHOWS (plant, kelp) -> must be skipped.
            self._mk_gearsets_table(
                db, seed=[("run1", "sid", "target_items", "cut_kelp", "plant", "kelp")])

            written_calls = []

            def _rec_gearset(self, **kw):
                written_calls.append((kw.get("run_id"), kw.get("skill_name"),
                                      kw.get("chest_name")))
                return True

            def _fake_build(run_id, sid, character, include_fine=True, target_groups=None,
                            db_path=None):
                allj = [self._job("plant", "kelp"), self._job("ore", "volcanic_rock"),
                        self._job("ore", "iron_ore")]
                tg = set(target_groups or [])
                return [j for j in allj if j.skill_name in tg]

            needed = {
                "target_items::plant::kelp::NONE::NONE",         # in run1 -> skip
                "target_items::ore::volcanic_rock::NONE::NONE",  # missing -> gen
                "target_items::ore::iron_ore::NONE::NONE",       # missing -> gen
            }
            with mock.patch.object(srw, "load_character", lambda *a, **k: object()),                  mock.patch.object(srw, "_build_pet_items", lambda *a, **k: []),                  mock.patch.object(srw, "_collect_owned_consumables", lambda *a, **k: []),                  mock.patch.object(srw, "_build_hidden_items", lambda *a, **k: set()),                  mock.patch.object(srw, "build_target_items_jobs", _fake_build),                  mock.patch.object(srw, "run_optimizer_for_job",
                                   lambda *a, **k: {"metric_value": 50.0,
                                                    "metric_name": "Steps/item",
                                                    "gearset_export": "EXP",
                                                    "metrics_json": {}}),                  mock.patch.object(srw, "_write_stats_report_result_row",
                                   lambda *a, **k: None),                  mock.patch.object(DatabaseManager, "create_stats_report_gearset",
                                   _rec_gearset):
                written = srw.generate_missing_target_items_rows(
                    "sid", path, needed, run_id="run1")

            self.assertEqual(written, 2)
            self.assertEqual({(s, c) for (_r, s, c) in written_calls},
                             {("ore", "volcanic_rock"), ("ore", "iron_ore")})
            # All generated rows carry the CURRENT run_id so they display.
            self.assertTrue(all(r == "run1" for (r, _s, _c) in written_calls))
            self.assertNotIn(("plant", "kelp"),
                             {(s, c) for (_r, s, c) in written_calls})
        finally:
            os.remove(path)

    def test_no_missing_is_a_noop(self):
        from unittest import mock
        import tempfile
        from ui import stats_report_worker as srw
        from ui.database import DatabaseManager
        fd, path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        try:
            db = DatabaseManager(path)
            self._mk_gearsets_table(
                db, seed=[("run1", "sid", "target_items", "cut_kelp", "plant", "kelp")])
            called = []
            with mock.patch.object(srw, "load_character",
                                   lambda *a, **k: called.append(1) or object()),                  mock.patch.object(srw, "build_target_items_jobs",
                                   lambda *a, **k: called.append(1) or []):
                written = srw.generate_missing_target_items_rows(
                    "sid", path, {"target_items::plant::kelp::NONE::NONE"}, run_id="run1")
            self.assertEqual(written, 0)
            self.assertEqual(called, [], "no setup/solve when nothing is missing")
        finally:
            os.remove(path)


if __name__ == "__main__":
    unittest.main()
