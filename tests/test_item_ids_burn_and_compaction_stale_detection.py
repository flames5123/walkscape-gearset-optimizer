"""Regression tests for the item_ids AUTOINCREMENT-burn + stale-detection wedge
fix (2026-08-04, jwbail [fix:stale-detection]).

Covers three independent invariants:

  1. Burn-stop: build_item_ids diff-then-inserts, so re-running it over an
     unchanged catalog burns NO AUTOINCREMENT ids, and a genuinely-new pair
     lands at exactly MAX(id)+1 (no gap). The old `INSERT OR IGNORE` burned an
     id per ignored duplicate against the UNIQUE constraint.

  2. Completion-stamp gate: precompute_is_stale keys off a catalog-signature
     stamp written only after applicability completes — NOT off item_ids
     membership. Appending rows to item_ids (the first rebuild phase) must NOT
     mark the catalog fresh; only writing the stamp does. This is the wedge that
     stranded new items in item_ids but out of applicability.

  3. Surgical compaction migration: moves only id > N stragglers into the free
     low slots, leaves ids 1..N untouched, resets sqlite_sequence, clears the
     derived precompute tables, and is idempotent.
"""

import importlib.util
import pathlib
import sqlite3

import util.walkscape_constants  # noqa: F401
import util.stats_report.precompute.build_item_ids as bid
from util.stats_report.precompute import runner as r


ITEM_IDS_DDL = (
    "CREATE TABLE item_ids ("
    "  id INTEGER PRIMARY KEY AUTOINCREMENT,"
    "  import_name TEXT NOT NULL,"
    "  quality TEXT NOT NULL,"
    "  added_in_migration TEXT NOT NULL,"
    "  UNIQUE (import_name, quality))"
)
META_DDL = (
    "CREATE TABLE stats_report_precompute_meta (key TEXT PRIMARY KEY, value TEXT)"
)


def _seq(conn):
    row = conn.execute(
        "SELECT seq FROM sqlite_sequence WHERE name='item_ids'"
    ).fetchone()
    return row[0] if row else None


# ── 1. Burn-stop ────────────────────────────────────────────────────────────

def test_diff_then_insert_burns_no_ids(monkeypatch):
    conn = sqlite3.connect(":memory:")
    conn.execute(ITEM_IDS_DDL)

    catalog = [("apple", "normal"), ("banana", "normal"), ("cherry", "normal")]
    monkeypatch.setattr(bid, "_enumerate_catalog_items", lambda: list(catalog))

    # First build: all three are new -> ids 1,2,3.
    assert bid.build_item_ids(conn, "m1") == 3
    ids = [r0[0] for r0 in conn.execute("SELECT id FROM item_ids ORDER BY id")]
    assert ids == [1, 2, 3]
    assert _seq(conn) == 3

    # Re-run over the SAME catalog several times: nothing new, and crucially the
    # AUTOINCREMENT counter must NOT advance (the old OR-IGNORE burned one per row).
    for run_id in ("m2", "m3", "m4"):
        assert bid.build_item_ids(conn, run_id) == 0
    assert _seq(conn) == 3, "re-running over an unchanged catalog must not burn ids"
    ids = [r0[0] for r0 in conn.execute("SELECT id FROM item_ids ORDER BY id")]
    assert ids == [1, 2, 3]

    # Add one genuinely-new pair -> it must land at exactly MAX(id)+1 = 4, no gap.
    catalog.append(("date", "normal"))
    assert bid.build_item_ids(conn, "m5") == 1
    new_id = conn.execute(
        "SELECT id FROM item_ids WHERE import_name='date'"
    ).fetchone()[0]
    assert new_id == 4, "new pair must be dense (MAX+1), not burned into a gap"
    assert _seq(conn) == 4


def test_build_item_ids_does_not_commit(monkeypatch):
    """build_item_ids must leave the commit to the caller (atomicity)."""
    conn = sqlite3.connect(":memory:")
    conn.execute(ITEM_IDS_DDL)
    conn.commit()
    monkeypatch.setattr(bid, "_enumerate_catalog_items", lambda: [("x", "normal")])
    bid.build_item_ids(conn, "m1")
    # A second connection to the same in-memory DB can't see uncommitted rows,
    # but rolling back the FIRST connection must discard the insert — proving
    # build_item_ids did not commit internally.
    conn.rollback()
    n = conn.execute("SELECT COUNT(*) FROM item_ids").fetchone()[0]
    assert n == 0, "build_item_ids committed internally; caller lost control of the txn"


# ── 2. Completion-stamp staleness gate ───────────────────────────────────────

def test_stale_gate_uses_completion_stamp_not_item_ids(monkeypatch):
    conn = sqlite3.connect(":memory:")
    conn.execute(ITEM_IDS_DDL)
    conn.execute(META_DDL)
    conn.commit()

    monkeypatch.setattr(r, "_catalog_signature", lambda: "SIG_A")

    # Fresh DB: no logic_version, no stamp -> stale.
    assert r.precompute_is_stale(conn) is True

    # Stamp the current logic_version but NOT the signature -> still stale.
    r._write_precompute_logic_version(conn)
    assert r.precompute_is_stale(conn) is True

    # Simulate the WEDGE: build_item_ids commits new rows as phase 1, before
    # applicability. Populating item_ids must NOT clear staleness on its own.
    monkeypatch.setattr(bid, "_enumerate_catalog_items",
                        lambda: [("a", "normal"), ("b", "normal")])
    bid.build_item_ids(conn, "m1")
    conn.commit()
    assert r.precompute_is_stale(conn) is True, (
        "populating item_ids must not mark the catalog fresh — that was the wedge"
    )

    # Only the completion stamp (written after applicability) clears it.
    r._write_precompute_signature(conn, r._catalog_signature())
    assert r.precompute_is_stale(conn) is False

    # Catalog changes -> signature differs -> stale again.
    monkeypatch.setattr(r, "_catalog_signature", lambda: "SIG_B")
    assert r.precompute_is_stale(conn) is True


def test_stale_gate_logic_version_mismatch_forces_rebuild(monkeypatch):
    conn = sqlite3.connect(":memory:")
    conn.execute(META_DDL)
    conn.commit()
    monkeypatch.setattr(r, "_catalog_signature", lambda: "SIG_A")
    # Stamp a matching signature but a STALE logic_version -> logic bump wins.
    stale_ver = str(r.PRECOMPUTE_LOGIC_VERSION - 1)
    conn.execute(
        "INSERT INTO stats_report_precompute_meta (key, value) VALUES "
        "('logic_version', ?), ('catalog_signature', 'SIG_A')",
        (stale_ver,),
    )
    conn.commit()
    assert r.precompute_is_stale(conn) is True


# ── 3. Surgical high-id compaction migration ─────────────────────────────────

def _load_compaction_migration():
    path = (
        pathlib.Path(__file__).resolve().parents[1]
        / "ui" / "migrations" / "20260804_010000_compact_item_ids.py"
    )
    spec = importlib.util.spec_from_file_location("compact_item_ids_mig", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _bitmap_with_bits(*positions):
    hi = max(positions)
    bm = bytearray((hi + 8) // 8)
    for p in positions:
        bm[p // 8] |= 1 << (p % 8)
    return bytes(bm)


def _setup_gappy_db():
    conn = sqlite3.connect(":memory:")
    conn.execute(ITEM_IDS_DDL)
    conn.execute(META_DDL)
    conn.execute(
        "CREATE TABLE item_static_dominators (item_id INTEGER, skill TEXT, "
        "location TEXT, quality_mode TEXT, dominators_bitmap BLOB, last_computed_at INTEGER)"
    )
    conn.execute(
        "CREATE TABLE item_applicability_lookup (activity_name TEXT, location TEXT, "
        "applicable_item_bitmap BLOB, last_computed_at INTEGER)"
    )
    conn.execute(
        "CREATE TABLE items_requiring_runtime_eval (item_id INTEGER, reason TEXT)"
    )
    conn.execute(
        "CREATE TABLE stats_report_results (session_uuid TEXT, dominance_bitmap BLOB)"
    )
    # Low dense block ids 1..5, plus three stragglers in the 6000s. N = 8.
    low = [(1, "a"), (2, "b"), (3, "c"), (4, "d"), (5, "e")]
    stragglers = [(6001, "new_x"), (6002, "new_y"), (6003, "new_z")]
    for i, name in low + stragglers:
        conn.execute(
            "INSERT INTO item_ids (id, import_name, quality, added_in_migration) "
            "VALUES (?, ?, 'normal', 'seed')",
            (i, name),
        )
    # Force sqlite_sequence to a burned-high value.
    conn.execute("INSERT INTO sqlite_sequence (name, seq) VALUES ('item_ids', 6003)")
    # Derived + per-user rows that reference both a low id (3) and a straggler (6002).
    conn.execute(
        "INSERT INTO item_static_dominators VALUES (6001,'mining','cave','activity',?,0)",
        (b"\x00",),
    )
    conn.execute("INSERT INTO items_requiring_runtime_eval VALUES (6003,'custom_stat')")
    conn.execute(
        "INSERT INTO stats_report_results (session_uuid, dominance_bitmap) VALUES (?, ?)",
        ("sess1", _bitmap_with_bits(3, 6002)),
    )
    conn.execute(
        "INSERT INTO stats_report_precompute_meta (key, value) VALUES "
        "('logic_version', '3'), ('catalog_signature', 'stamped')"
    )
    conn.commit()
    return conn


def test_compaction_densifies_and_preserves_low_ids():
    conn = _setup_gappy_db()
    mod = _load_compaction_migration()
    mod.run(conn)

    ids = [row[0] for row in conn.execute("SELECT id FROM item_ids ORDER BY id")]
    assert ids == [1, 2, 3, 4, 5, 6, 7, 8], "ids must be dense 1..N after compaction"

    # Low ids 1..5 are untouched (same names at same ids).
    name_by_id = dict(conn.execute("SELECT id, import_name FROM item_ids"))
    assert name_by_id[1] == "a" and name_by_id[3] == "c" and name_by_id[5] == "e"

    # The three stragglers moved into the free low slots 6,7,8 (order preserved).
    assert name_by_id[6] == "new_x"
    assert name_by_id[7] == "new_y"
    assert name_by_id[8] == "new_z"

    # sqlite_sequence high-water mark reset to N.
    assert _seq(conn) == 8

    # Derived precompute tables cleared for the rebuild.
    for tbl in ("item_static_dominators", "item_applicability_lookup",
                "recipe_applicability_lookup", "items_requiring_runtime_eval"):
        # recipe_applicability_lookup didn't exist in the fixture; skip absent.
        exists = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name=?", (tbl,)
        ).fetchone()
        if exists:
            cnt = conn.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0]
            assert cnt == 0, f"{tbl} should be cleared for rebuild"

    # Meta cleared so precompute_is_stale is forced True on startup.
    meta = conn.execute("SELECT COUNT(*) FROM stats_report_precompute_meta").fetchone()[0]
    assert meta == 0

    # Per-user dominance_bitmap blobs are intentionally NOT rewritten (the
    # accepted one-time stale for new-item owners); the row still exists.
    assert conn.execute("SELECT COUNT(*) FROM stats_report_results").fetchone()[0] == 1


def test_compaction_is_idempotent():
    conn = _setup_gappy_db()
    mod = _load_compaction_migration()
    mod.run(conn)
    ids_after_first = [row[0] for row in conn.execute("SELECT id FROM item_ids ORDER BY id")]
    # Second run: no ids > N remain -> no-op, ids unchanged.
    mod.run(conn)
    ids_after_second = [row[0] for row in conn.execute("SELECT id FROM item_ids ORDER BY id")]
    assert ids_after_first == ids_after_second == [1, 2, 3, 4, 5, 6, 7, 8]
