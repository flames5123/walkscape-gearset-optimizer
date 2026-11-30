"""Regression test for bug 30add94e — goals-report "finished but won't show".

A local (Pyodide) goals-report run's server-side stale PRECOUNT can undercount
how many scopes the browser actually runs, so completed_jobs overshoots
total_jobs (the reporter's run had completed_jobs=9 vs total_jobs=5). That
corrupt count pins the progress bar into its "completed >= total" ("Finishing…")
branch and makes the /local-scope self-finalize flip the run to complete before
the browser posts its last scopes.

complete_stats_report_run now reconciles total_jobs up to completed_jobs
(MAX(total_jobs, completed_jobs)) so the persisted record can never show more
completed jobs than exist. MAX only ever RAISES total, so a normal run
(completed == total) is left untouched.

The real stats_report_runs table is created by SQL migrations; this test builds
the minimal schema it needs on the in-memory DB (same approach as
test_reset_stats_report_category.py).
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

from ui.database import DatabaseManager


def _make_db():
    db = DatabaseManager(':memory:')
    conn = db._get_connection()
    conn.execute(
        "CREATE TABLE IF NOT EXISTS stats_report_runs ("
        " id TEXT PRIMARY KEY, session_uuid TEXT, categories TEXT, skills TEXT,"
        " total_jobs INTEGER, completed_jobs INTEGER, failed_jobs INTEGER,"
        " status TEXT, notify_on_complete INTEGER, started_at TEXT,"
        " created_at TEXT, last_progress_at TEXT, completed_at TEXT)"
    )
    conn.commit()
    return db


def _make_run(db, run_id, total_jobs):
    db.create_stats_report_run(
        session_uuid='sess-1',
        run_id=run_id,
        categories=['xp', 'new_items', 'chests', 'chests_recipes', 'coins'],
        skills=['Mining'],
        total_jobs=total_jobs,
        notify_on_complete=True,
    )


def test_overshoot_completed_is_clamped_on_finalize():
    """completed_jobs (9) > total_jobs (5) -> after finalize total_jobs == 9."""
    db = _make_db()
    _make_run(db, 'run-overshoot', total_jobs=5)

    # The browser posts more scopes than the server precounted.
    for _ in range(9):
        db.update_stats_report_progress('run-overshoot', success=True)

    pre = db.get_stats_report_run('run-overshoot')
    assert pre['completed_jobs'] == 9
    assert pre['total_jobs'] == 5          # the corrupt "9/5" state, pre-finalize

    db.complete_stats_report_run('run-overshoot')

    post = db.get_stats_report_run('run-overshoot')
    assert post['status'] == 'complete'
    assert post['completed_jobs'] == 9
    assert post['total_jobs'] == 9         # reconciled up so completed <= total
    assert post['completed_jobs'] <= post['total_jobs']


def test_normal_run_total_is_not_lowered():
    """A correct run (completed == total) keeps its total; MAX() never lowers it."""
    db = _make_db()
    _make_run(db, 'run-normal', total_jobs=5)

    for _ in range(5):
        db.update_stats_report_progress('run-normal', success=True)

    db.complete_stats_report_run('run-normal')

    post = db.get_stats_report_run('run-normal')
    assert post['status'] == 'complete'
    assert post['completed_jobs'] == 5
    assert post['total_jobs'] == 5         # unchanged — MAX(5, 5)


def test_undercompleted_run_total_preserved():
    """If completed < total (e.g. failures), total_jobs must stay the larger value."""
    db = _make_db()
    _make_run(db, 'run-under', total_jobs=8)

    for _ in range(3):
        db.update_stats_report_progress('run-under', success=True)

    db.complete_stats_report_run('run-under')

    post = db.get_stats_report_run('run-under')
    assert post['completed_jobs'] == 3
    assert post['total_jobs'] == 8         # MAX(8, 3) — total preserved


if __name__ == '__main__':
    sys.exit(pytest.main([__file__, '-v']))
