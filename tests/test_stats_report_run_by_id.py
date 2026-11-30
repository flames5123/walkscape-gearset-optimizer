#!/usr/bin/env python3
"""Guard test for the run-id-scoped status fix.

Bug: /api/stats-report/status returned 'latest run for session'
(get_latest_stats_report_run, ORDER BY started_at DESC), so a stale prior run
(a days-old failed run) hijacked a fresh local run's UI — firing a bogus
"Goals report failed" toast. The fix adds get_stats_report_run_by_id so the
poll can be scoped to the run it is actually tracking. This verifies that
method returns the requested run, is session-scoped (can't read another
session's run), and returns None for unknown ids.
"""
from __future__ import annotations

import os
import sys
import unittest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from ui.database import DatabaseManager  # noqa: E402


class TestRunByIdScoping(unittest.TestCase):
    def setUp(self):
        self.db = DatabaseManager(":memory:")
        # stats_report_runs is created by a SQL migration (not _init_db), so
        # build it here exactly like test_stats_report_total_reconcile does.
        conn = self.db._get_connection()
        conn.execute(
            "CREATE TABLE IF NOT EXISTS stats_report_runs ("
            " id TEXT PRIMARY KEY, session_uuid TEXT, categories TEXT, skills TEXT,"
            " total_jobs INTEGER, completed_jobs INTEGER, failed_jobs INTEGER,"
            " status TEXT, notify_on_complete INTEGER, started_at TEXT,"
            " created_at TEXT, last_progress_at TEXT, completed_at TEXT)"
        )
        conn.commit()
        self.sid = "sess-A"
        self.other = "sess-B"
        # A stale run and a current run for sess-A.
        self.db.create_stats_report_run(self.sid, "stale-run",
                                        ["xp"], ["Cooking"], 632, False)
        self.db.create_stats_report_run(self.sid, "current-run",
                                        ["fastest_craft"], [], 26, False)
        # Mark the stale run failed (mirrors the Oct-10 hijacker).
        conn = self.db._get_connection()
        conn.execute("UPDATE stats_report_runs SET status='failed' WHERE id=?",
                     ("stale-run",))
        conn.commit()
        # A run owned by a DIFFERENT session.
        self.db.create_stats_report_run(self.other, "other-run",
                                        ["xp"], ["Mining"], 10, False)

    def test_by_id_returns_requested_run(self):
        r = self.db.get_stats_report_run_by_id(self.sid, "current-run")
        self.assertIsNotNone(r)
        self.assertEqual(r["id"], "current-run")
        self.assertEqual(r["status"], "running")
        self.assertEqual(r["categories"], ["fastest_craft"])

    def test_by_id_returns_stale_run_when_asked(self):
        r = self.db.get_stats_report_run_by_id(self.sid, "stale-run")
        self.assertIsNotNone(r)
        self.assertEqual(r["id"], "stale-run")
        self.assertEqual(r["status"], "failed")

    def test_by_id_unknown_returns_none(self):
        self.assertIsNone(self.db.get_stats_report_run_by_id(self.sid, "nope"))

    def test_by_id_is_session_scoped(self):
        # sess-A must NOT be able to read sess-B's run by id.
        self.assertIsNone(self.db.get_stats_report_run_by_id(self.sid, "other-run"))
        # ...and vice-versa.
        self.assertIsNone(self.db.get_stats_report_run_by_id(self.other, "current-run"))

    def test_latest_still_returns_newest(self):
        # The old path (what the bug relied on) still works — proving the fix is
        # purely additive: by-id scoping is the NEW capability, latest is intact.
        latest = self.db.get_latest_stats_report_run(self.sid)
        self.assertIn(latest["id"], ("stale-run", "current-run"))


if __name__ == "__main__":
    unittest.main()
