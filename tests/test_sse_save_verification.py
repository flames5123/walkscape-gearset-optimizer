"""
Regression tests for the SSE-stale-watcher race fix in optimization-events.

The bug: a daemon watcher thread for a previously-running worker could outlive
its own optimization and call `event.set()` AFTER the user clicked Optimize a
new time. That woke the new SSE before the new worker had actually saved,
and the frontend showed "Optimization failed" even though the worker was
still running and saved seconds later.

Fix: anchor SSE wait at active_optimizations.started_at, then after each
event.wait() wakeup verify an optimized gearset was actually saved at/after
that anchor. The two helpers exercised here:

  - DatabaseManager.has_optimized_gearset_since(session_uuid, since_iso)
  - DatabaseManager.get_active_optimization_started_at(session_uuid)

Bug report: cfd790d0-d8b2-42e2-ad6d-24d365ad30e1 (El Chopera, 2026-05-24).
"""

import os
import sys
import time
import uuid

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ui.database import DatabaseManager, _utc_now


def _db():
    db = DatabaseManager(":memory:")
    return db


def _session(db):
    sid = str(uuid.uuid4())
    db.create_session(sid)
    return sid


# ---------------------------------------------------------------------------
# get_active_optimization_started_at
# ---------------------------------------------------------------------------

def test_started_at_returns_none_when_no_active_opt():
    db = _db()
    sid = _session(db)
    assert db.get_active_optimization_started_at(sid) is None


def test_started_at_returns_iso_when_active_opt_exists():
    db = _db()
    sid = _session(db)
    db.start_optimization(sid, "recipe", "farganite_bar", pid=None)
    started = db.get_active_optimization_started_at(sid)
    # Format produced by _utc_now(): 'YYYY-MM-DDTHH:MM:SS.fffZ'
    assert started is not None
    assert started.endswith("Z")
    assert "T" in started


def test_started_at_clears_when_finish_optimization_called():
    db = _db()
    sid = _session(db)
    db.start_optimization(sid, "recipe", "farganite_bar", pid=None)
    assert db.get_active_optimization_started_at(sid) is not None
    db.finish_optimization(sid, exit_code=0)
    assert db.get_active_optimization_started_at(sid) is None


# ---------------------------------------------------------------------------
# has_optimized_gearset_since — the core "save freshness" check
# ---------------------------------------------------------------------------

def test_no_gearsets_returns_false():
    db = _db()
    sid = _session(db)
    assert db.has_optimized_gearset_since(sid, _utc_now()) is False


def test_gearset_saved_BEFORE_anchor_returns_false():
    """The exact bug we're guarding against: the user has an old optimized
    gearset from a previous click. SSE for the NEW click must not match it."""
    db = _db()
    sid = _session(db)
    db.create_gear_set(sid, "Old optimized set", {"head": None}, is_optimized=True)
    # Sleep long enough that the next _utc_now() is strictly greater
    # (millisecond precision in the timestamp string).
    time.sleep(0.005)
    anchor = _utc_now()
    assert db.has_optimized_gearset_since(sid, anchor) is False


def test_gearset_saved_AFTER_anchor_returns_true():
    db = _db()
    sid = _session(db)
    anchor = _utc_now()
    time.sleep(0.005)
    db.create_gear_set(sid, "Fresh optimized set", {"head": None}, is_optimized=True)
    assert db.has_optimized_gearset_since(sid, anchor) is True


def test_non_optimized_gearset_AFTER_anchor_returns_false():
    """User-saved (manual) gearsets must not satisfy the SSE freshness check.
    Only is_optimized=1 rows count as a "worker save"."""
    db = _db()
    sid = _session(db)
    anchor = _utc_now()
    time.sleep(0.005)
    db.create_gear_set(sid, "Manual set", {"head": None}, is_optimized=False)
    assert db.has_optimized_gearset_since(sid, anchor) is False


def test_other_session_gearset_does_not_satisfy_check():
    """Cross-session bleed-through must never count."""
    db = _db()
    sid_a = _session(db)
    sid_b = _session(db)
    anchor = _utc_now()
    time.sleep(0.005)
    db.create_gear_set(sid_b, "Session B set", {"head": None}, is_optimized=True)
    assert db.has_optimized_gearset_since(sid_a, anchor) is False
    assert db.has_optimized_gearset_since(sid_b, anchor) is True


def test_empty_anchor_returns_false():
    """Defensive: empty/None anchor should never accidentally pass."""
    db = _db()
    sid = _session(db)
    db.create_gear_set(sid, "Set", {"head": None}, is_optimized=True)
    assert db.has_optimized_gearset_since(sid, "") is False
    assert db.has_optimized_gearset_since(sid, None) is False


def test_upsert_overwrite_advances_updated_at():
    """save_gear_set is an upsert keyed by name. When a new optimized run
    overwrites a previously-named gearset, only updated_at advances —
    created_at stays stuck at the original timestamp. The freshness check
    must accept either field crossing the anchor."""
    db = _db()
    sid = _session(db)
    # First save (creates row at T0).
    db.save_gear_set(
        sid, "My optimization", {"head": None}, is_optimized=True
    )
    time.sleep(0.005)
    # Anchor between the two saves — created_at < anchor, but the second
    # save updates the row's updated_at to > anchor.
    anchor = _utc_now()
    time.sleep(0.005)
    db.save_gear_set(
        sid, "My optimization", {"head": "different"}, is_optimized=True
    )
    assert db.has_optimized_gearset_since(sid, anchor) is True


# ---------------------------------------------------------------------------
# Integration: the full bug-report scenario in DB terms
# ---------------------------------------------------------------------------

def test_bug_scenario_stale_anchor_vs_fresh_save():
    """Simulates the user's scenario: prior optimized gearsets exist (49 of
    them in the bug report). New click registers an active optimization.
    Until the worker actually saves a NEW row, the freshness check must
    return False — that's what tells the SSE handler to ignore stale
    wakeups and keep waiting."""
    db = _db()
    sid = _session(db)
    # Pre-existing gearsets from prior optimizations
    for i in range(3):
        db.create_gear_set(
            sid, f"Prior opt {i}", {"head": None}, is_optimized=True
        )
        time.sleep(0.002)

    # User clicks Optimize — POST handler pre-records the active opt
    db.start_optimization(sid, "recipe", "farganite_bar", pid=None)
    anchor = db.get_active_optimization_started_at(sid)
    assert anchor is not None

    # SSE wakes up early due to a stale watcher signal.
    # No new gearset has been saved yet. Freshness check returns False
    # → SSE handler ignores the wakeup and re-waits.
    assert db.has_optimized_gearset_since(sid, anchor) is False

    # Eventually the actual worker saves the new gearset.
    time.sleep(0.005)
    db.create_gear_set(
        sid, "Smelt a farganite bar - 2026-05-24",
        {"head": "Smelting goggles"}, is_optimized=True,
    )

    # Now the freshness check returns True → SSE yields done.
    assert db.has_optimized_gearset_since(sid, anchor) is True
