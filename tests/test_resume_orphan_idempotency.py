#!/usr/bin/env python3
"""Guard test for the blue-green orphan-resume double-execution fix.

_resume_orphan_stats_report_runs must:
  • never resume a run whose run-id already has a LIVE worker,
  • never resume a run whose SESSION already has a live worker,
  • resume at most ONE run per session per sweep.

Regression: a user's session had two run-ids (b7e9bf9d + 88ffbd86) each running
as two duplicate workers (6 workers / 3 runs, ~388% CPU on a 4-core host)
because every blue-green flip's startup sweeper re-spawned already-running runs.
"""
from __future__ import annotations

import asyncio
import os
import sys
import unittest
from unittest import mock

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import ui.app as app  # noqa: E402


def _run(orphans, live_runs, live_sessions):
    """Drive _resume_orphan_stats_report_runs with mocked deps; return the set
    of run-ids actually (re)spawned."""
    spawned = []

    class _FakeDB:
        def fail_resume_exhausted_runs(self, **k):
            return 0

        def fail_abandoned_runs(self, **k):
            return 0

        def get_orphan_runs(self, **k):
            return list(orphans)

    def _fake_spawn(db, run, db_path):
        spawned.append(run["id"])
        return 1

    with mock.patch.object(app, "get_db", lambda: _FakeDB()), \
         mock.patch.object(app, "_live_stats_report_runs",
                           lambda: (set(live_runs), set(live_sessions))), \
         mock.patch.object(app, "_spawn_stats_report_resume_worker", _fake_spawn), \
         mock.patch("asyncio.sleep", new=mock.AsyncMock(return_value=None)):
        asyncio.run(app._resume_orphan_stats_report_runs("sessions.db"))
    return set(spawned)


A1 = {"id": "b7e9bf9d", "session_uuid": "sessA"}
A2 = {"id": "88ffbd86", "session_uuid": "sessA"}
B1 = {"id": "68f555f6", "session_uuid": "sessB"}


class TestOrphanResumeGuard(unittest.TestCase):
    def test_dedups_one_per_session(self):
        # Two runs for sessA + one for sessB, nothing live -> one per session.
        got = _run([A1, A2, B1], live_runs=set(), live_sessions=set())
        self.assertEqual(got, {"b7e9bf9d", "68f555f6"})  # A2 dropped (dup session)

    def test_skips_session_with_live_worker(self):
        # sessA already has a live worker -> skip BOTH sessA runs.
        got = _run([A1, A2, B1], live_runs=set(), live_sessions={"sessA"})
        self.assertEqual(got, {"68f555f6"})

    def test_skips_run_with_live_worker(self):
        # 68f555f6 already live -> skip it; sessA resumes one (first).
        got = _run([A1, A2, B1], live_runs={"68f555f6"}, live_sessions=set())
        self.assertEqual(got, {"b7e9bf9d"})

    def test_all_live_resumes_nothing(self):
        got = _run([A1, A2, B1], live_runs=set(),
                   live_sessions={"sessA", "sessB"})
        self.assertEqual(got, set())

    def test_clean_slate_resumes_distinct_sessions(self):
        got = _run([A1, B1], live_runs=set(), live_sessions=set())
        self.assertEqual(got, {"b7e9bf9d", "68f555f6"})


if __name__ == "__main__":
    unittest.main()
