"""Regression tests for stale detection when the cached snapshot has advanced
past the stored results (bug report 6dcff2e9, jwbail 2026-09-23).

Bug: a user acquired the Quickdraw map (all its stats live under an
`explore_realm` gate that their explored_realm custom stats already satisfy),
which genuinely improves hundreds of activity scopes. Stale detection never
flagged them. Root cause: ``detect_stale_scopes`` gated its per-row
"recompute the row's dominance bitmap / metric-inputs hash from `curr` and
compare against the row's OWN stored signature" check behind
``state_changed = (prev != curr)``. But the cached ``prev`` snapshot is advanced
to full-current by the optimize-finalize and state-changed handlers even when
the stored per-row results were computed under an OLDER state. In that window
``prev == curr`` while the stored bitmaps/hashes are stale, so the short-circuit
skipped the check and the staleness was invisible.

Fix: the per-row check is self-contained (it compares against each row's own
stored signature, not against ``prev``), so it now runs on every call. These
tests pin that: with ``prev == curr`` a row whose stored signature differs from
the freshly-computed one MUST still be flagged. Before the fix both assertions
failed (the loop ``continue``d past every row).
"""
import util.stats_report.stale_detector as sd
from util.stats_report.optimization_versions import OPTIMIZATION_VERSIONS


class _FakeCursor:
    def __init__(self, rows):
        self._rows = rows

    def execute(self, sql, params=None):
        # detect_stale_scopes issues exactly one query (the results SELECT).
        return self

    def fetchall(self):
        return self._rows

    def fetchone(self):
        return None


class _FakeDB:
    def __init__(self, rows):
        self._rows = rows

    def cursor(self):
        return _FakeCursor(self._rows)


# SELECT column order in detect_stale_scopes:
# category, subcategory, source_name, location, service,
# dominance_bitmap, metric_inputs_hash, optimization_version
def _row(cat, bitmap, hash_, version):
    return (cat, "sub", "Source act", "loc", "NONE", bitmap, hash_, version)


def _patch_common(monkeypatch, curr_bitmap):
    """Patch the heavy externals so the test exercises only the control flow.

    - _scope_for_row: return a valid (non-None) scope so the row is processed.
    - compute_effective_owned_bitmap: return ``curr_bitmap``.
    - enumerate_applicable_sources: no newly-unlocked noise.
    """
    monkeypatch.setattr(sd, "_scope_for_row",
                        lambda *a, **k: ("mining", "loc", "activity", set()))
    monkeypatch.setattr(sd, "compute_effective_owned_bitmap",
                        lambda *a, **k: curr_bitmap)
    monkeypatch.setattr(sd, "enumerate_applicable_sources",
                        lambda *a, **k: set())


_SENTINEL = object()  # prev is curr => (prev != curr) is False (the bug state)


def test_input_change_surfaces_when_prev_equals_curr(monkeypatch):
    """Owned set unchanged (prev == curr) but the stored metric-inputs hash is
    stale: must flag input_change. This is the exact Quickdraw-map case — the
    map is owned in both prev and curr, so the signal is the hash divergence
    against the older stored results, not an owned-set delta."""
    ver = OPTIMIZATION_VERSIONS.get("xp", 1)
    db = _FakeDB([_row("xp", b"\x00", "OLD_HASH", ver)])
    # Same bitmap => no item_change; different hash => input_change.
    _patch_common(monkeypatch, curr_bitmap=b"\x00")
    monkeypatch.setattr(sd, "compute_metric_inputs_hash", lambda *a, **k: "NEW_HASH")

    scopes = sd.detect_stale_scopes(_SENTINEL, _SENTINEL, db,
                                    session_uuid="s", char_config={})
    reasons = [(s.category, s.reason) for s in scopes]
    assert ("xp", sd.REASON_INPUT_CHANGE) in reasons, (
        "stale row must surface as input_change even when prev == curr; "
        f"got {reasons}")


def test_item_change_surfaces_when_prev_equals_curr(monkeypatch):
    """A row whose maximal-owned bitmap differs from stored must flag
    item_change even when prev == curr (gate removed)."""
    ver = OPTIMIZATION_VERSIONS.get("xp", 1)
    db = _FakeDB([_row("xp", b"\x00", "SAME", ver)])
    # bit 5 set (0x20) => bitmap_diff vs stored 0x00 yields added {5}.
    _patch_common(monkeypatch, curr_bitmap=b"\x20")
    monkeypatch.setattr(sd, "compute_metric_inputs_hash", lambda *a, **k: "SAME")
    # Keep the raw diff (bypass owned-delta restriction) so item_change fires.
    monkeypatch.setattr(sd, "_restrict_to_owned_delta",
                        lambda added, removed, prev, curr, db: (added, removed))

    scopes = sd.detect_stale_scopes(_SENTINEL, _SENTINEL, db,
                                    session_uuid="s", char_config={})
    item_changes = [s for s in scopes if s.reason == sd.REASON_ITEM_CHANGE]
    assert item_changes, f"expected an item_change scope; got {[(s.category, s.reason) for s in scopes]}"
    assert 5 in item_changes[0].added_items


def test_version_bump_still_short_circuits_before_recompute(monkeypatch):
    """A version bump is detected first and must not require the per-row
    recompute (guards that the cheap check still precedes the heavy one)."""
    ver = OPTIMIZATION_VERSIONS.get("xp", 1)
    db = _FakeDB([_row("xp", b"\x00", "H", ver - 1)])  # stored below current

    def _boom(*a, **k):
        raise AssertionError("compute_effective_owned_bitmap must not run for a version bump")

    monkeypatch.setattr(sd, "_scope_for_row",
                        lambda *a, **k: ("mining", "loc", "activity", set()))
    monkeypatch.setattr(sd, "compute_effective_owned_bitmap", _boom)
    monkeypatch.setattr(sd, "enumerate_applicable_sources", lambda *a, **k: set())

    scopes = sd.detect_stale_scopes(_SENTINEL, _SENTINEL, db,
                                    session_uuid="s", char_config={})
    assert any(s.reason == sd.REASON_VERSION_BUMP for s in scopes)
