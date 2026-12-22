"""Regression tests: re-enable the owned-gear dominance-bitmap signal for
target_items staleness (2026-09-21, jwbail [fix:stale-detection]).

Bug: "Ore not detecting stale even though I now have a better item (the Heavy
pick handle, previously an alt item)." The target_items stale filter + badge
compared ONLY the metric_inputs_hash (skill level / pets / custom-stats /
rings), which does NOT capture owned gear. The owned-gear signal — the
effective-owned dominance bitmap — had been DISABLED on 2026-09-01 to stop a
false-positive re-optimize loop caused by the module-global, scope-keyed bitmap
memo leaking bitmaps across concurrent runs/sessions.

The fix:
  1. `_scoped_owned_bitmap` memoizes the bitmap ON THE SNAPSHOT instance, so it
     can never leak across sessions/states/concurrent runs (removes the
     divergence at its root).
  2. The write path stores the exact bitmap scope params (`_stale_scope`) in the
     row extras so the read-side badge recomputes with byte-identical inputs.
  3. `_target_items_filter_core` and `compute_target_items_stale_groups`
     re-enable the bitmap comparison, GUARDED so a legacy empty-bitmap row or a
     transient compute error falls back to hash-only and never false-flags.

These tests drive the decision logic with controlled bitmap/hash signals (the
heavy bitmap computation itself is unchanged and covered elsewhere).
"""

import json
import sqlite3
import types

import util.walkscape_constants  # noqa: F401
import ui.stats_report_worker as W
from ui.stats_report_worker import (
    _target_items_filter_core,
    _target_items_scope_key,
    _scoped_owned_bitmap,
    compute_target_items_stale_groups,
)
from util.stats_report.optimization_versions import OPTIMIZATION_VERSIONS

CUR_V = OPTIMIZATION_VERSIONS.get("target_items", 1)


def _job(skill_name="ore", item_slug="iron_ore", activity_name="Mining iron"):
    return types.SimpleNamespace(
        skill_name=skill_name,
        extras={"item_slug": item_slug, "activity_name": activity_name},
        activity=None,
        precomputed_metric_name="",
    )


# ── _target_items_filter_core: the optimize-time stale decision ──────────────

def test_bitmap_change_flags_even_when_hash_unchanged():
    """The whole bug: owned gear changed (bitmap differs) but the metric hash is
    identical -> the scope MUST be re-optimized."""
    job = _job()
    key = _target_items_scope_key(job)
    stored = {key: (b"OLD_GEAR", "H", CUR_V)}
    kept, _built, reasons = _target_items_filter_core(
        [job], stored, CUR_V, lambda j: (b"NEW_GEAR", "H")
    )
    assert job in kept
    assert reasons["changed"] == 1


def test_identical_bitmap_and_hash_is_fresh():
    """No change at all -> NOT re-optimized (no false-positive loop)."""
    job = _job()
    key = _target_items_scope_key(job)
    stored = {key: (b"SAME", "H", CUR_V)}
    kept, _built, reasons = _target_items_filter_core(
        [job], stored, CUR_V, lambda j: (b"SAME", "H")
    )
    assert job not in kept
    assert reasons["fresh"] == 1


def test_empty_stored_bitmap_falls_back_to_hash_only():
    """A legacy row stored with an empty bitmap must NOT be flagged purely
    because the recompute now yields a real bitmap (guarded fallback)."""
    job = _job()
    key = _target_items_scope_key(job)
    stored = {key: (b"", "H", CUR_V)}
    kept, _built, reasons = _target_items_filter_core(
        [job], stored, CUR_V, lambda j: (b"NEW_GEAR", "H")
    )
    assert job not in kept
    assert reasons["fresh"] == 1


def test_empty_recompute_bitmap_falls_back_to_hash_only():
    """A transient bitmap compute error (b'') must not false-flag when the hash
    is unchanged."""
    job = _job()
    key = _target_items_scope_key(job)
    stored = {key: (b"OLD", "H", CUR_V)}
    kept, _built, reasons = _target_items_filter_core(
        [job], stored, CUR_V, lambda j: (b"", "H")
    )
    assert job not in kept
    assert reasons["fresh"] == 1


def test_hash_change_still_flags():
    """Metric-input changes (level/pets/custom-stats) still flag regardless of
    the bitmap."""
    job = _job()
    key = _target_items_scope_key(job)
    stored = {key: (b"SAME", "H1", CUR_V)}
    kept, _built, reasons = _target_items_filter_core(
        [job], stored, CUR_V, lambda j: (b"SAME", "H2")
    )
    assert job in kept
    assert reasons["changed"] == 1


# ── _scoped_owned_bitmap: the anti-pollution memo ────────────────────────────

def test_scoped_bitmap_memo_is_per_snapshot(monkeypatch):
    """The bitmap memo must live on the snapshot instance, so two different
    snapshots (different sessions / states) never share a cached bitmap — this
    is the root-cause fix for the cross-session pollution that forced the
    bitmap comparison off."""
    calls = {"n": 0}

    def _fake_bitmap(snapshot, skill, loc, service, quality_mode, db=None, required_keywords=None):
        calls["n"] += 1
        return b"BM"

    import util.stats_report.effective_bitmap as eb
    monkeypatch.setattr(eb, "compute_effective_owned_bitmap", _fake_bitmap)

    class _Snap:  # plain (non-frozen) stand-in that supports __dict__
        pass

    snap1, snap2 = _Snap(), _Snap()
    # First snapshot: two calls -> computed once, then cached.
    assert _scoped_owned_bitmap(snap1, "mining", "loc", "activity", set(), None) == b"BM"
    assert _scoped_owned_bitmap(snap1, "mining", "loc", "activity", set(), None) == b"BM"
    assert calls["n"] == 1
    # Different snapshot with the SAME scope key: must NOT reuse snap1's cache.
    assert _scoped_owned_bitmap(snap2, "mining", "loc", "activity", set(), None) == b"BM"
    assert calls["n"] == 2
    # Each snapshot carries its own cache dict.
    assert "_stale_bitmap_cache" in snap1.__dict__
    assert snap1.__dict__["_stale_bitmap_cache"] is not snap2.__dict__["_stale_bitmap_cache"]


def test_scoped_bitmap_does_not_cache_failures(monkeypatch):
    """An error must return b'' and NOT be cached, so a later retry recomputes."""
    state = {"fail": True, "n": 0}

    def _fake_bitmap(snapshot, skill, loc, service, quality_mode, db=None, required_keywords=None):
        state["n"] += 1
        if state["fail"]:
            raise RuntimeError("transient")
        return b"BM"

    import util.stats_report.effective_bitmap as eb
    monkeypatch.setattr(eb, "compute_effective_owned_bitmap", _fake_bitmap)

    class _Snap:
        pass

    snap = _Snap()
    assert _scoped_owned_bitmap(snap, "mining", "loc", "activity", set(), None) == b""
    state["fail"] = False
    assert _scoped_owned_bitmap(snap, "mining", "loc", "activity", set(), None) == b"BM"
    assert state["n"] == 2  # recomputed after the failure (not cached as b"")


# ── compute_target_items_stale_groups: the (!) badge read-side ───────────────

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


def _insert(c, session, group, item_slug, act_slug, bm, mh, extras):
    c.execute(
        "INSERT INTO stats_report_results VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (session, "target_items", group, item_slug, act_slug, "NONE", 0, 1.0,
         "m", "", bm, mh, CUR_V, json.dumps(extras), 0),
    )
    c.commit()


def _patch_activity_and_hash(monkeypatch, hash_value="H"):
    fake_act = types.SimpleNamespace(skill="Mining", requirements={})
    import util.autogenerated.activities as acts
    monkeypatch.setattr(acts, "ACTIVITIES_BY_NAME", {"Mining ore": fake_act}, raising=False)
    import util.stats_report.metric_inputs as mi
    monkeypatch.setattr(mi, "compute_metric_inputs_hash",
                        lambda *a, **k: hash_value)


def test_badge_flags_on_bitmap_change_with_stored_scope(monkeypatch):
    """A row written with `_stale_scope` params: a bitmap change (owned better
    gear) flags the group even when the metric hash is unchanged."""
    _patch_activity_and_hash(monkeypatch, hash_value="H")
    import util.stats_report.effective_bitmap as eb
    monkeypatch.setattr(eb, "compute_effective_owned_bitmap",
                        lambda *a, **k: b"NEW_GEAR")
    c = _conn()
    _insert(c, "s1", "ore", "iron_ore", "mining_ore", b"OLD_GEAR", "H",
            {"activity_name": "Mining ore", "location": "Somewhere",
             "_stale_scope": {"skill": "mining", "loc": "somewhere", "req_kw": []}})
    groups, scopes = compute_target_items_stale_groups(object(), c, "s1")
    assert "ore" in groups
    assert ("ore", "iron_ore", "mining_ore") in scopes


def test_badge_no_false_flag_when_bitmap_unchanged(monkeypatch):
    """Same bitmap + same hash -> no badge (no false-positive)."""
    _patch_activity_and_hash(monkeypatch, hash_value="H")
    import util.stats_report.effective_bitmap as eb
    monkeypatch.setattr(eb, "compute_effective_owned_bitmap",
                        lambda *a, **k: b"OLD_GEAR")
    c = _conn()
    _insert(c, "s2", "ore", "iron_ore", "mining_ore", b"OLD_GEAR", "H",
            {"activity_name": "Mining ore", "location": "Somewhere",
             "_stale_scope": {"skill": "mining", "loc": "somewhere", "req_kw": []}})
    groups, scopes = compute_target_items_stale_groups(object(), c, "s2")
    assert groups == set()
    assert scopes == []


def test_badge_legacy_row_without_scope_is_hash_only(monkeypatch):
    """A row written before the fix (no `_stale_scope`) must NOT be badged from
    a bitmap change — it falls back to hash-only until the next Optimize
    rewrites it with stored scope params (prevents a deploy-time badge storm)."""
    _patch_activity_and_hash(monkeypatch, hash_value="H")
    import util.stats_report.effective_bitmap as eb
    monkeypatch.setattr(eb, "compute_effective_owned_bitmap",
                        lambda *a, **k: b"NEW_GEAR")
    c = _conn()
    _insert(c, "s3", "ore", "iron_ore", "mining_ore", b"OLD_GEAR", "H",
            {"activity_name": "Mining ore", "location": "Somewhere"})  # no _stale_scope
    groups, scopes = compute_target_items_stale_groups(object(), c, "s3")
    assert groups == set()
    assert scopes == []


def test_row_saved_with_other_activity_reruns():
    """A row whose saved activity is not the job's activity re-runs."""
    job = _job()
    key = _target_items_scope_key(job)
    stored = {key: (b"SAME", "H", CUR_V, "Some other activity")}
    kept, _built, reasons = _target_items_filter_core(
        [job], stored, CUR_V, lambda j: (b"SAME", "H")
    )
    assert kept == [job] and reasons["changed"] == 1
    stored = {key: (b"SAME", "H", CUR_V, "Mining iron")}
    kept, _built, _r = _target_items_filter_core([job], stored, CUR_V, lambda j: (b"SAME", "H"))
    assert kept == []


def test_local_scope_matches_item_and_activity():
    from ui.app import _find_local_job
    a = types.SimpleNamespace(category="target_items", extras={"item_slug": "raw_crab"},
                              activity=types.SimpleNamespace(name="Crab tracking"))
    b = types.SimpleNamespace(category="target_items", extras={"item_slug": "raw_crab"},
                              activity=types.SimpleNamespace(name="Sea fishing (Net)"))
    scope = {"category": "target_items", "item_slug": "raw_crab", "activity_name": "Sea fishing (Net)"}
    assert _find_local_job([a, b], scope) is b


def test_partial_bump_reruns_only_if_items():
    """v5 is a partial bump: a v4 crab row re-runs, a v4 iron ore row stays."""
    crab = _job("crustacean", "raw_crab", "Sea fishing")
    ore = _job()
    stored = {_target_items_scope_key(crab): (b"SAME", "H", 4),
              _target_items_scope_key(ore): (b"SAME", "H", 4)}
    kept, _built, reasons = _target_items_filter_core(
        [crab, ore], stored, 5, lambda j: (b"SAME", "H")
    )
    assert kept == [crab]
    assert reasons["version"] == 1 and reasons["fresh"] == 1
