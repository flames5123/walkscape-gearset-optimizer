"""Tests for the target_items (!) badge read-side staleness
(compute_target_items_stale_groups), 2026-08-13.

Covers the paths that don't require the heavy precompute tables:
  - no stored rows -> empty
  - a row at an older optimization_version -> its group is flagged (version bump)
  - a row whose extras_json activity is not in the catalog -> SKIPPED (fail-safe,
    never a false-positive perpetual badge)

The bitmap/hash comparison path reuses compute_effective_owned_bitmap /
compute_metric_inputs_hash (separately tested) and is exercised end-to-end by
the worker; here we assert the read-side plumbing + fail-safe behavior.
"""
from unittest import mock

import json
import sqlite3

import util.walkscape_constants  # noqa: F401
from ui.stats_report_worker import compute_target_items_stale_groups, _ti_required_version
from util.stats_report.optimization_versions import OPTIMIZATION_VERSIONS

_RESULTS_DDL = (
    "CREATE TABLE stats_report_results ("
    " session_uuid TEXT, category TEXT, subcategory TEXT, source_name TEXT,"
    " location TEXT, service TEXT, rank INTEGER, metric_value REAL,"
    " metric_name TEXT, export_string TEXT, dominance_bitmap BLOB,"
    " metric_inputs_hash TEXT, optimization_version INTEGER, extras_json TEXT,"
    " computed_at INTEGER)"
)


def _conn():
    c = sqlite3.connect(":memory:")
    c.execute(_RESULTS_DDL)
    return c


def _insert(c, session, group, item_slug, act_slug, version, extras):
    c.execute(
        "INSERT INTO stats_report_results VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (session, "target_items", group, item_slug, act_slug, "NONE", 0, 1.0,
         "m", "", b"BM", "H", version, json.dumps(extras), 0),
    )
    c.commit()


def test_no_rows_returns_empty():
    groups, scopes = compute_target_items_stale_groups(None, _conn(), "sess-x")
    assert groups == set()
    assert scopes == []


def test_version_bump_flags_group():
    c = _conn()
    cur_v = OPTIMIZATION_VERSIONS.get("target_items", 1)
    _insert(c, "s1", "alcohol", "beer", "wine_grape_stomping", _ti_required_version("beer", cur_v) - 1,
            {"activity_name": "Wine grape stomping", "location": "Wraithwater"})
    groups, scopes = compute_target_items_stale_groups(None, c, "s1")
    assert "alcohol" in groups
    assert ("alcohol", "beer", "wine_grape_stomping") in scopes


def test_unknown_activity_is_skipped_not_flagged():
    # Row at current version whose activity_name isn't in the catalog: we can't
    # confidently recompute, so it must be SKIPPED (no false-positive badge).
    c = _conn()
    cur_v = OPTIMIZATION_VERSIONS.get("target_items", 1)
    _insert(c, "s2", "gem", "rough_ruby", "no_such_activity", cur_v,
            {"activity_name": "This Activity Does Not Exist", "location": "Nowhere"})
    groups, scopes = compute_target_items_stale_groups(None, c, "s2")
    assert groups == set()
    assert scopes == []


def test_multiple_groups_flagged_on_version_bump():
    c = _conn()
    cur_v = OPTIMIZATION_VERSIONS.get("target_items", 1)
    _insert(c, "s3", "alcohol", "beer", "act_a", _ti_required_version("beer", cur_v) - 1,
            {"activity_name": "A", "location": "L"})
    _insert(c, "s3", "gold_nugget", "gold_nugget", "act_b", cur_v - 1, {"activity_name": "B", "location": "L"})
    groups, _scopes = compute_target_items_stale_groups(None, c, "s3")
    assert groups == {"alcohol", "gold_nugget"}


def test_partial_bump_flags_only_if_items():
    # v5 only re-runs items listed in an ItemFindingCategory.
    c = _conn()
    _insert(c, "s5", "crustacean", "raw_crab", "act_a", 4, {"activity_name": "A", "location": "L"})
    _insert(c, "s5", "fish", "raw_cod", "act_b", 4, {"activity_name": "This Activity Does Not Exist", "location": "L"})
    with mock.patch.dict(OPTIMIZATION_VERSIONS, {"target_items": 5}):
        groups, _scopes = compute_target_items_stale_groups(None, c, "s5")
    assert groups == {"crustacean"}


def test_required_version_per_item():
    assert _ti_required_version("raw_crab", 5) == 5
    assert _ti_required_version("rough_opal_(fine)", 5) == 5
    assert _ti_required_version("raw_cod", 5) == 4
    assert _ti_required_version("bird_nest", 5) == 4
    assert _ti_required_version("raw_cod", 6) == 6


def test_placeholder_newly_unlocked_row_is_flagged():
    # ensure_target_items_applicability_rows() materializes newly-applicable
    # scopes as version=0 placeholders so they 'have a row to read'. The badge
    # must flag those (0 < current version) -> newly-unlocked gets badged.
    c = _conn()
    _insert(c, "s4", "bird_nest", "bird_nest", "some_activity", 0,
            {"activity_name": "Some activity", "location": "L", "pending": True})
    groups, scopes = compute_target_items_stale_groups(None, c, "s4")
    assert "bird_nest" in groups
    assert ("bird_nest", "bird_nest", "some_activity") in scopes

