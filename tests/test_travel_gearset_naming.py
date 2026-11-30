"""
Regression test for bugs d7c77316 / 0cec4bb8 / e9b367c5:

When the popup-flow appends a payload-hash segment to a simple-travel task_key
(e.g. "simple:old_arena_ruins:halfling_campgrounds:066fef95"), the saved
gearset must still be named "Travel: {Start} → {End}" so the frontend's name
lookup in optimize-button.js _handleTravelOptimizationComplete() finds it.

Previously the backend used `len(parts) == 3` which fell through to the
generic "Travel Optimized" name on 4-part task_keys; the frontend then
hit a stale-data fallback that equipped an unrelated old gearset and
silently dropped the user's locked slots (Primary, Feet, etc.).

This test exercises only the naming logic — it does not boot Flask or
hit the database — so it stays fast and isolated.
"""

import pytest


def derive_simple_travel_gearset_name(task_key: str) -> str:
    """Mirror of the naming branch in ui/app.py _run_travel_optimization_background.

    We replicate the exact logic here rather than importing app.py because the
    real function is a 200+ line subprocess driver. Keep the two in sync — the
    test file references the source location it mirrors.
    """
    parts = task_key.split(":")
    if len(parts) >= 3:
        start_id = parts[1].replace("_", " ").title()
        end_id = parts[2].replace("_", " ").title()
        return f"Travel: {start_id} → {end_id}"
    return "Travel Optimized"


def expected_frontend_name(start_id: str, end_id: str) -> str:
    r"""Mirror of optimize-button.js expectedName computation:
        const toTitle = s => s.replace(/_/g, ' ').replace(/\b\w/g, c => c.toUpperCase());
        const expectedName = `Travel: ${toTitle(parts[1])} \u2192 ${toTitle(parts[2])}`;
    """
    def to_title(s: str) -> str:
        return s.replace("_", " ").title()
    return f"Travel: {to_title(start_id)} \u2192 {to_title(end_id)}"


class TestSimpleTaskKeyNaming:
    def test_three_part_task_key_produces_named_gearset(self):
        name = derive_simple_travel_gearset_name("simple:old_arena_ruins:halfling_campgrounds")
        assert name == "Travel: Old Arena Ruins → Halfling Campgrounds"

    def test_four_part_task_key_with_hash_produces_named_gearset(self):
        # The bug: this used to return "Travel Optimized" because of len(parts) == 3.
        # The fix: len(parts) >= 3 now handles the popup-flow hash suffix too.
        name = derive_simple_travel_gearset_name("simple:old_arena_ruins:halfling_campgrounds:066fef95")
        assert name == "Travel: Old Arena Ruins → Halfling Campgrounds"

    def test_four_part_underwater_route(self):
        # Matches the e9b367c5 bug report (Casbrant's Grave → Darktide Trench).
        name = derive_simple_travel_gearset_name("simple:casbrants_grave:darktide_trench:9abf447f")
        assert name == "Travel: Casbrants Grave → Darktide Trench"

    def test_short_task_key_falls_back_to_generic(self):
        # A truly malformed task_key (only 2 segments) still falls back safely.
        assert derive_simple_travel_gearset_name("simple:foo") == "Travel Optimized"

    def test_empty_task_key_falls_back_to_generic(self):
        assert derive_simple_travel_gearset_name("") == "Travel Optimized"


class TestRealCodeStillUsesPermissivePartsCheck:
    """The mirror in this file is only useful if the real `ui/app.py` keeps the
    same naming logic. Scrape the actual source to confirm the gearset-naming
    branch uses `>= 3`, never `== 3`. If someone regresses the real code (as
    happened in bonez bug 7c9d53d2 on 2026-05-16) this test fails — the mirror
    test can't catch that on its own because it tests its own copy of the code.
    """

    def _read_app_py(self) -> str:
        import os
        here = os.path.dirname(os.path.abspath(__file__))
        app_py = os.path.normpath(os.path.join(here, "..", "ui", "app.py"))
        with open(app_py, "r", encoding="utf-8") as fh:
            return fh.read()

    def test_app_py_does_not_use_eq_three_for_simple_travel_task_key(self):
        src = self._read_app_py()
        # Find the gearset-naming branch by anchoring on the surrounding marker.
        marker = '# Parse task_key: "simple:'
        assert marker in src, (
            "Couldn't find the simple-travel gearset-naming branch in ui/app.py. "
            "If the surrounding code changed, update this test's anchor."
        )
        # Grab a window after the marker that's wide enough to span the
        # comment + the `if len(parts) ...` line we care about.
        i = src.index(marker)
        window = src[i:i + 1200]
        assert "if len(parts) == 3:" not in window, (
            "ui/app.py regressed to `if len(parts) == 3:` for the simple-travel "
            "gearset-naming branch. The popup-flow task_key has 4 parts when "
            "payload_hash is appended (locked_slots present), so this falls "
            "through to the generic 'Travel Optimized' name and the frontend's "
            "named-lookup misses. Use `>= 3` instead. See bonez bug 7c9d53d2."
        )
        assert "if len(parts) >= 3:" in window, (
            "Expected `if len(parts) >= 3:` near the simple-travel gearset-naming "
            "marker in ui/app.py. The naming logic moved or changed shape — "
            "update this test if intentional."
        )


class TestBackendFrontendNamingAlignment:
    """The saved gearset name from the backend MUST equal the expectedName the
    frontend computes from the same task_key — otherwise the named lookup in
    _handleTravelOptimizationComplete fails and we hit the stale fallback.
    """

    @pytest.mark.parametrize(
        "task_key,start_id,end_id",
        [
            ("simple:old_arena_ruins:halfling_campgrounds", "old_arena_ruins", "halfling_campgrounds"),
            ("simple:old_arena_ruins:halfling_campgrounds:066fef95", "old_arena_ruins", "halfling_campgrounds"),
            ("simple:casbrants_grave:darktide_trench:9abf447f", "casbrants_grave", "darktide_trench"),
            ("simple:halfling_campgrounds:granfiddich:abcdef01", "halfling_campgrounds", "granfiddich"),
        ],
    )
    def test_backend_name_matches_frontend_expected_name(self, task_key, start_id, end_id):
        backend_name = derive_simple_travel_gearset_name(task_key)
        frontend_expected = expected_frontend_name(start_id, end_id)
        assert backend_name == frontend_expected, (
            f"backend saved as {backend_name!r} but frontend looks for "
            f"{frontend_expected!r} — name mismatch will trigger stale fallback"
        )
