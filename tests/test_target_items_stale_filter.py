"""Tests for target_items stale detection (2026-08-13, target_items v3).

Covers:
  1. _target_items_filter_core — the pure new/version/changed/fresh decision
     (no DB, injected signal_fn), including fail-open on signal errors.
  2. DatabaseManager.prune_orphaned_target_items_results — orphan pruning of
     BOTH backing tables, restricted to the groups built this run.

The heavy bitmap/hash computation (_target_items_stale_signals) reuses the
already-tested compute_effective_owned_bitmap / compute_metric_inputs_hash
infra and is exercised end-to-end by the worker; here we inject a stub
signal_fn so the decision logic is tested in isolation.
"""

import types

import util.walkscape_constants  # noqa: F401
from ui.stats_report_worker import (
    _target_items_filter_core,
    _target_items_scope_key,
)
from ui.database import DatabaseManager


def _job(group_slug, item_slug, activity_name):
    """Minimal ReportJob-like stub carrying just what the scope key reads."""
    return types.SimpleNamespace(
        category="target_items",
        skill_name=group_slug,      # OVERLOADED: group_slug
        chest_name=item_slug,       # OVERLOADED: item leaf
        activity=types.SimpleNamespace(name=activity_name),
        precomputed_metric_name=item_slug,
        extras={"item_slug": item_slug, "group_slug": group_slug,
                "activity_name": activity_name},
    )


# ── 1. Pure filter core ──────────────────────────────────────────────────

def test_first_run_all_new():
    """No stored rows -> every job is kept as newly-applicable."""
    jobs = [_job("agt", "adventurers_guild_tokens", "Bird watching"),
            _job("gold_nugget", "gold_nugget", "Gold mining")]
    kept, built, reasons = _target_items_filter_core(
        jobs, stored={}, current_version=3,
        signal_fn=lambda j: (b"x", "h"),
    )
    assert len(kept) == 2
    assert reasons["new"] == 2
    assert built == {_target_items_scope_key(j) for j in jobs}


def test_fresh_scope_dropped():
    """Stored, same version, matching signals -> dropped (not re-run)."""
    j = _job("agt", "adventurers_guild_tokens", "Bird watching")
    key = _target_items_scope_key(j)
    stored = {key: (b"BM", "HASH", 3)}
    kept, _built, reasons = _target_items_filter_core(
        [j], stored, current_version=3,
        signal_fn=lambda job: (b"BM", "HASH"),
    )
    assert kept == []
    assert reasons["fresh"] == 1


def test_version_bump_kept():
    """Stored version < current -> re-run regardless of signals."""
    j = _job("agt", "adventurers_guild_tokens", "Bird watching")
    key = _target_items_scope_key(j)
    stored = {key: (b"BM", "HASH", 2)}   # old v2
    kept, _b, reasons = _target_items_filter_core(
        [j], stored, current_version=3,
        signal_fn=lambda job: (b"BM", "HASH"),  # would otherwise be fresh
    )
    assert len(kept) == 1
    assert reasons["version"] == 1


def test_changed_bitmap_alone_is_re_run():
    """A bitmap-only change (same hash, same version) is re-run again.

    Bug 8990f0e4 originally DISABLED the bitmap comparison because the
    module-global scope-keyed bitmap memo leaked bitmaps across concurrent
    runs/sessions, so stored bitmaps were wrong and the comparison looped.
    2026-09-21 [fix:stale-detection]: the memo is now snapshot-scoped
    (_scoped_owned_bitmap) so write and recompute agree, and the bitmap
    comparison is re-enabled — a bitmap-only delta (owned better gear, e.g. the
    Heavy pick handle for Ore) that the metric hash cannot see now correctly
    re-runs the scope. Guarded: only when BOTH bitmaps are non-empty.
    """
    j = _job("agt", "adventurers_guild_tokens", "Bird watching")
    key = _target_items_scope_key(j)
    stored = {key: (b"OLD", "HASH", 3)}
    kept, _b, reasons = _target_items_filter_core(
        [j], stored, current_version=3,
        signal_fn=lambda job: (b"NEW", "HASH"),
    )
    assert len(kept) == 1
    assert reasons["changed"] == 1


def test_empty_bitmap_delta_is_hash_only_fresh():
    """Guard: if EITHER bitmap is empty (legacy row / transient compute error),
    the bitmap is ignored and the decision falls back to the hash — a stored
    empty bitmap vs a fresh non-empty one must NOT re-run when the hash matches.
    """
    j = _job("agt", "adventurers_guild_tokens", "Bird watching")
    key = _target_items_scope_key(j)
    stored = {key: (b"", "HASH", 3)}
    kept, _b, reasons = _target_items_filter_core(
        [j], stored, current_version=3,
        signal_fn=lambda job: (b"NEW", "HASH"),
    )
    assert kept == []
    assert reasons["fresh"] == 1


def test_changed_hash_kept():
    """A different metric-inputs hash (level/custom-stat/pet) -> re-run."""
    j = _job("agt", "adventurers_guild_tokens", "Bird watching")
    key = _target_items_scope_key(j)
    stored = {key: (b"BM", "OLDHASH", 3)}
    kept, _b, reasons = _target_items_filter_core(
        [j], stored, current_version=3,
        signal_fn=lambda job: (b"BM", "NEWHASH"),
    )
    assert len(kept) == 1
    assert reasons["changed"] == 1


def test_empty_bitmap_migration_kept_via_version():
    """Pre-v3 rows stored b''/'' at v2 -> version bump forces recompute."""
    j = _job("agt", "adventurers_guild_tokens", "Bird watching")
    key = _target_items_scope_key(j)
    stored = {key: (b"", "", 2)}
    kept, _b, reasons = _target_items_filter_core(
        [j], stored, current_version=3, signal_fn=lambda job: (b"", ""),
    )
    assert len(kept) == 1 and reasons["version"] == 1


def test_signal_error_fails_open():
    """signal_fn raising -> keep the job (never wrongly skip a scope)."""
    j = _job("agt", "adventurers_guild_tokens", "Bird watching")
    key = _target_items_scope_key(j)
    stored = {key: (b"BM", "HASH", 3)}

    def _boom(job):
        raise RuntimeError("bitmap compute failed")

    kept, _b, reasons = _target_items_filter_core(
        [j], stored, current_version=3, signal_fn=_boom,
    )
    assert len(kept) == 1
    assert reasons["error"] == 1


def test_new_activity_for_existing_item_kept():
    """Same item, a NEW activity (new game content) -> the new (item,activity)
    scope key is unseen -> kept."""
    stored_job = _job("agt", "adventurers_guild_tokens", "Bird watching")
    stored = {_target_items_scope_key(stored_job): (b"BM", "H", 3)}
    new_job = _job("agt", "adventurers_guild_tokens", "Crab tracking")  # new activity
    kept, _b, reasons = _target_items_filter_core(
        [stored_job, new_job], stored, current_version=3,
        signal_fn=lambda job: (b"BM", "H"),
    )
    assert kept == [new_job]
    assert reasons["new"] == 1 and reasons["fresh"] == 1


# ── 2. Orphan prune (both tables, group-restricted) ───────────────────────

# The real stats_report_* tables are created by SQL migrations, not the inline
# _init_db schema, so build the (full) production DDL the prune + read helpers
# need. Columns/PK mirror ui/migrations/20260522_120000 (results) and
# 20260522_120002 (gearsets, incl. metrics_json).
_RESULTS_DDL = (
    "CREATE TABLE IF NOT EXISTS stats_report_results ("
    " session_uuid TEXT NOT NULL, category TEXT NOT NULL, subcategory TEXT NOT NULL,"
    " source_name TEXT NOT NULL, location TEXT NOT NULL, service TEXT NOT NULL,"
    " rank INTEGER NOT NULL, metric_value REAL NOT NULL, metric_name TEXT NOT NULL,"
    " export_string TEXT NOT NULL, dominance_bitmap BLOB NOT NULL,"
    " metric_inputs_hash TEXT NOT NULL, optimization_version INTEGER NOT NULL,"
    " extras_json TEXT, computed_at INTEGER NOT NULL,"
    " PRIMARY KEY (session_uuid, category, subcategory, source_name, location, service))"
)
_GEARSETS_DDL = (
    "CREATE TABLE IF NOT EXISTS stats_report_gearsets ("
    " id TEXT PRIMARY KEY, run_id TEXT NOT NULL, session_uuid TEXT NOT NULL,"
    " category TEXT NOT NULL, activity_name TEXT, skill_name TEXT, chest_name TEXT,"
    " metric_value REAL, metric_name TEXT, gearset_export TEXT,"
    " job_status TEXT NOT NULL DEFAULT 'pending', error_message TEXT,"
    " created_at TEXT NOT NULL, refreshed_at TEXT, metrics_json TEXT)"
)


def _make_db():
    db = DatabaseManager(":memory:")
    conn = db._get_connection()
    conn.execute(_RESULTS_DDL)
    conn.execute(_GEARSETS_DDL)
    conn.commit()
    return db


def _seed_target_items_rows(db, session, group, item, activity):
    act_slug = activity.lower().replace(" ", "_").replace("'", "")
    db.create_stats_report_result(
        session_uuid=session, category="target_items", subcategory=group,
        source_name=item, location=act_slug, service="NONE", rank=0,
        metric_value=100.0, metric_name="Steps/item", export_string="",
        dominance_bitmap=b"BM", metric_inputs_hash="H", optimization_version=3,
        extras_json="{}",
    )
    db.create_stats_report_gearset(
        result_id=f"{group}:{item}:{activity}", run_id="r1", session_uuid=session,
        category="target_items", activity_name=activity, skill_name=group,
        chest_name=item, metric_value=100.0, metric_name="Steps/item",
        gearset_export="", job_status="complete",
    )


def test_prune_removes_orphan_within_built_group_only():
    db = _make_db()
    session = "sess-1"
    # Built group 'agt': itemA@Bird watching (valid) + itemB@Bird watching (orphan)
    _seed_target_items_rows(db, session, "agt", "item_a", "Bird watching")
    _seed_target_items_rows(db, session, "agt", "item_b", "Bird watching")
    # Group 'gold_nugget' NOT built this run -> must be preserved
    _seed_target_items_rows(db, session, "gold_nugget", "gold_nugget", "Gold mining")

    built_groups = {"agt"}
    valid_result = {("agt", "item_a", "bird_watching")}
    valid_gearset = {("agt", "item_a", "Bird watching")}

    deleted = db.prune_orphaned_target_items_results(
        session, built_groups, valid_result, valid_gearset)
    # item_b orphan: one results row + one gearsets row
    assert deleted == 2

    res = db.get_stats_report_results_latest_per_scope(session)
    ti = res.get("target_items", [])
    keys = {(r["skill_name"], r["chest_name"], r["activity_name"]) for r in ti}
    assert ("agt", "item_a", "Bird watching") in keys      # valid kept
    assert ("agt", "item_b", "Bird watching") not in keys  # orphan pruned
    assert ("gold_nugget", "gold_nugget", "Gold mining") in keys  # unbuilt group kept


def test_generic_prune_never_deletes_target_items():
    """Regression (2026-08-14): the generic prune_orphaned_stats_report_scopes
    must NOT delete target_items rows. enumerate_applicable_sources emits
    target_items keys with location='NONE' (v2), but v3 stores rows with
    location=<activity_slug>, so they'd ALWAYS look orphaned to the generic
    prune -> it wiped every completed target_items row on each Optimize start,
    making resume never subtract (stored=0 -> all 'new'). target_items must be
    reconciled ONLY by prune_orphaned_target_items_results.
    """
    db = _make_db()
    session = "sess-gp"
    _seed_target_items_rows(db, session, "crustacean", "raw_crab", "Crab tracking")
    _seed_target_items_rows(db, session, "fish", "raw_salmon", "Bodysurfing")
    # A non-target_items applicable set (mirrors enumerate_applicable_sources,
    # which emits target_items only as (…, 'NONE', 'NONE') — never the stored
    # activity-slug keys). Pass a non-empty applicable set so the prune runs.
    applicable = {("xp", "woodcutting", "cut_pine_trees", "forest", "NONE")}
    out = db.prune_orphaned_stats_report_scopes(session, applicable)
    assert out["pruned_results"] == 0, out
    res = db.get_stats_report_results_latest_per_scope(session)
    ti = res.get("target_items", [])
    keys = {(r["skill_name"], r["chest_name"], r["activity_name"]) for r in ti}
    assert ("crustacean", "raw_crab", "Crab tracking") in keys
    assert ("fish", "raw_salmon", "Bodysurfing") in keys


def test_prune_noop_when_no_built_groups():
    db = _make_db()
    session = "sess-2"
    _seed_target_items_rows(db, session, "agt", "item_a", "Bird watching")
    # Empty built_groups -> prune must do nothing (protects against nuking rows
    # on a de-selected / empty target_items build).
    deleted = db.prune_orphaned_target_items_results(session, set(), set(), set())
    assert deleted == 0
    res = db.get_stats_report_results_latest_per_scope(session)
    assert len(res.get("target_items", [])) == 1
