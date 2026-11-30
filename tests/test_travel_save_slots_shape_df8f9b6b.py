"""Regression test for bug df8f9b6b (Banbo).

Bug:
    When the user ran a simple A→B travel optimization and then clicked
    "Equip" on the resulting "Travel: A → B" saved gearset, all gear slots
    rendered as "undefined" tiles. A page refresh restored the actual gear.

Root cause:
    The simple-travel auto-save block in `ui/app.py` decoded the export
    string and wrote a per-slot blob of the shape:
        slots_json[slot_name] = {"itemId": <UUID>, "quality": <rarity>}
    No name, no rarity tier, no icon_path, no stats.

    The frontend's `loadGearSetFromExport` (state.js) decodes the export
    string into proper catalog-enriched slot objects, then merges
    `extraSlots` (= the saved gearset's `slots_json`) on top. Because the
    blob lacked a `name`, the override clobbered the catalog-enriched slot
    with a useless minimal object — the gear-preview tile rendered
    `${item.name}` → "undefined".

    Page-refresh accidentally healed the slots because
    `_currentGearNormalized` re-enriches `state.gearsets.current` from the
    catalog by UUID lookup, so the user thought "the gear comes back".

Fix:
    Stop writing per-slot {itemId, quality} blobs. The export_string is
    the source of truth for slot contents — slots_json now only carries
    metadata keys (`_alternatives`, `_locked_alternatives`).

This test scrapes the real `ui/app.py` source so that re-introducing the
bug (e.g. someone copies the loop back from the deployment-diff history)
fails CI. The complementary fix in `state.js` (skip override when
slotData lacks `name`) is what self-heals the existing broken saved
gearsets in users' DBs.
"""

import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
APP_PY = os.path.normpath(os.path.join(HERE, "..", "ui", "app.py"))
STATE_JS = os.path.normpath(os.path.join(HERE, "..", "ui", "static", "js", "state.js"))


def _read(path: str) -> str:
    with open(path, "r", encoding="utf-8") as f:
        return f.read()


def _simple_travel_save_block(src: str) -> str:
    """Return the simple-travel auto-save block from app.py.

    The block starts at the marker comment and runs until the next
    top-level `try` for travel_config persistence.
    """
    start_marker = "# For simple A→B travel optimization"
    end_marker = "# Persist result into travel_config so it survives server restarts"
    start = src.find(start_marker)
    end = src.find(end_marker, start)
    assert start != -1, f"Could not find start marker {start_marker!r} in app.py"
    assert end != -1, f"Could not find end marker {end_marker!r} in app.py"
    return src[start:end]


class TestAppPyDoesNotWriteMinimalSlotData:
    """app.py's simple-travel save block must not write {itemId, quality}
    per-slot blobs into slots_json. Doing so causes the loadGearSetFromExport
    override to clobber catalog-enriched slots → 'undefined' tiles.
    """

    def test_save_block_does_not_assign_minimal_slot_blob(self):
        block = _simple_travel_save_block(_read(APP_PY))
        # Reject the exact shape that caused the bug. Allow legitimate keys
        # like `_alternatives` and `_locked_alternatives` (which start with _).
        bad = re.search(r"slots_json\[\s*slot_name\s*\]\s*=", block)
        assert bad is None, (
            "ui/app.py simple-travel save block writes slots_json[slot_name] = ... "
            "again. This regresses bug df8f9b6b: the frontend's loadGearSetFromExport "
            "merges this minimal {itemId, quality} blob over the catalog-enriched "
            "slot, producing 'undefined' tiles in the gear preview.\n"
            "Match: " + bad.group(0)
        )

    def test_save_block_still_writes_alternatives_metadata(self):
        block = _simple_travel_save_block(_read(APP_PY))
        # The metadata keys must still be written — they drive the
        # "Non-owned/Locked Upgrades" sections in the UI.
        assert 'slots_json["_alternatives"]' in block, (
            "ui/app.py simple-travel save block no longer writes _alternatives "
            "metadata. The frontend's item-selection popup needs this to render "
            "non-owned upgrade suggestions for travel gearsets."
        )
        assert 'slots_json["_locked_alternatives"]' in block, (
            "ui/app.py simple-travel save block no longer writes "
            "_locked_alternatives metadata. The frontend uses this to surface "
            "the 'you own X but it's locked behind custom stats' warning."
        )

    def test_export_string_still_persisted(self):
        """The export_string is now the sole source of truth for slot contents.
        It must still be written to the saved gearset row.
        """
        block = _simple_travel_save_block(_read(APP_PY))
        assert 'export_string=task_result["export_string"]' in block, (
            "ui/app.py simple-travel save block no longer persists export_string. "
            "Without it, the frontend has no way to recover the slot contents — "
            "the gearset would load with empty slots."
        )


class TestStateJsSkipsMalformedExtraSlots:
    """state.js loadGearSetFromExport must skip extraSlots entries that lack
    a `name` field, so existing broken saved travel gearsets in users' DBs
    self-heal on the next Equip without requiring a backfill migration.
    """

    def test_gearset1_path_skips_when_no_name(self):
        src = _read(STATE_JS)
        # Find the gearset-1 extraSlots merge loop (right after the locks
        # preservation block, just before `this.state.gearsets.current = slots`).
        idx = src.find("[loadGearSetFromExport] extraSlots keys")
        assert idx != -1, "Could not locate gearset-1 extraSlots merge loop in state.js"
        # Search a window of ~3000 chars after the marker for the guard.
        window = src[idx:idx + 3000]
        assert "if (!slotData.name)" in window, (
            "ui/static/js/state.js gearset-1 extraSlots merge loop no longer "
            "guards against malformed slot blobs (missing `name`). This regresses "
            "bug df8f9b6b: existing broken saved travel gearsets in users' DBs "
            "will render 'undefined' tiles on Equip until they re-run optimization."
        )

    def test_gearset2_path_skips_when_no_name(self):
        src = _read(STATE_JS)
        # Find the gearset-2 extraSlots merge loop in _loadGearSetToSlot2FromExport.
        idx = src.find("_loadGearSetToSlot2FromExport")
        assert idx != -1, "Could not locate _loadGearSetToSlot2FromExport in state.js"
        # The merge loop is within ~6000 chars of the function definition.
        window = src[idx:idx + 6000]
        assert "if (slotData && !slotData.name) continue;" in window, (
            "ui/static/js/state.js gearset-2 (comparison view) extraSlots merge "
            "loop no longer guards against malformed slot blobs. Comparison-mode "
            "loading of broken saved travel gearsets will render 'undefined' "
            "tiles until the underlying gearset is re-optimized."
        )
