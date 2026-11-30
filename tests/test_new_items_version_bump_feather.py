"""Regression: Feather boots from Shoreline scramble missing until a reset
(2026-07-20).

Root cause: the July combined-odds feature changed the new_items row payload
format (added best_drop / new_items_combined to metrics_json) but never bumped
OPTIMIZATION_VERSIONS['new_items'] past 5. So rows written before that change
sit in stale-detection's seen_keys at the CURRENT version with stale/old-format
payloads — including a `gear`-subcategory Shoreline scramble row that still
stored the COLLECTIBLE "Shiny broken skydisc" instead of "Feather boots".
detect_stale_scopes only invalidates on a version bump or character-state
change, so an incremental "run optimization" never re-ran the scope; only a
full RESET (cache wipe) regenerated it.

Fix: bump new_items to 6 so every pre-format-change row is flagged version_bump
and re-optimized on the next run WITHOUT a reset.
"""
import sqlite3

import util.walkscape_constants  # noqa: F401
from util.stats_report import stale_detector as sd
from util.stats_report.optimization_versions import OPTIMIZATION_VERSIONS


def _make_db_with_row(stored_version):
    conn = sqlite3.connect(":memory:")
    conn.execute(
        """CREATE TABLE stats_report_results (
            session_uuid TEXT, category TEXT, subcategory TEXT, source_name TEXT,
            location TEXT, service TEXT, dominance_bitmap BLOB,
            metric_inputs_hash TEXT, optimization_version INTEGER
        )"""
    )
    conn.execute(
        "INSERT INTO stats_report_results (session_uuid, category, subcategory, "
        "source_name, location, service, dominance_bitmap, metric_inputs_hash, "
        "optimization_version) VALUES (?,?,?,?,?,?,?,?,?)",
        ("sess1", "new_items", "gear", "Shoreline scramble", "kildome_cross",
         "NONE", b"", "h", stored_version),
    )
    conn.commit()
    return conn


def test_new_items_version_is_past_5():
    """The July best_drop/combined format change must have bumped new_items."""
    assert OPTIMIZATION_VERSIONS["new_items"] >= 6, (
        "new_items row format changed (best_drop/new_items_combined) — the "
        "version MUST be bumped past 5 or pre-change rows never re-run "
        "incrementally (Feather boots missing until reset)."
    )


def test_stale_new_items_row_flagged_version_bump(monkeypatch):
    """A stored v5 new_items/gear row is flagged version_bump even when
    character state is unchanged, so the incremental run re-generates it."""
    # enumerate is only used for the newly-unlocked pass; stub it so the test
    # is a pure version-bump check with no catalog dependencies.
    monkeypatch.setattr(sd, "enumerate_applicable_sources", lambda *a, **k: set())

    conn = _make_db_with_row(stored_version=5)
    # Same object for prev and curr => state_changed is False. The version
    # check must still fire (it runs before the state-unchanged skip).
    snap = object()
    scopes = sd.detect_stale_scopes(
        snap, snap, conn, session_uuid="sess1", char_config={}
    )

    match = [
        s for s in scopes
        if s.category == "new_items"
        and s.subcategory == "gear"
        and s.source_name == "Shoreline scramble"
    ]
    assert match, "expected the stale v5 new_items/gear row to be surfaced"
    assert match[0].reason == sd.REASON_VERSION_BUMP, (
        f"expected version_bump, got {match[0].reason}"
    )
