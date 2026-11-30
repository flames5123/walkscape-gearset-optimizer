"""Regression tests for the 2026-08-11 migration-robustness + item_ids
re-compaction fix ([fix:stale-detection]).

Two properties under test:

  1. apply_migrations no longer aborts the whole pending batch on a single
     migration error. A duplicate-column ("ADD COLUMN of an existing column")
     failure is treated as a benign no-op and RECORDED; a genuine error is
     logged and skipped but does NOT block later migrations. This is what
     unblocks the item_ids compaction migration that silently never ran.

  2. The re-compaction migration compacts any id > N straggler into the free
     low slots, resets sqlite_sequence, clears derived precompute tables, and
     is idempotent.
"""

import importlib.util
import os
import pathlib
import sqlite3
import tempfile

import ui.apply_migrations as am


def _write(d, name, sql):
    (pathlib.Path(d) / name).write_text(sql)


def _applied(db):
    c = sqlite3.connect(db)
    rows = {r[0] for r in c.execute("SELECT filename FROM schema_migrations")}
    c.close()
    return rows


def _table_exists(db, name):
    c = sqlite3.connect(db)
    r = c.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name=?", (name,)
    ).fetchone()
    c.close()
    return r is not None


# ── 1. apply_migrations hardening ────────────────────────────────────────────

def test_duplicate_column_is_benign_and_does_not_block_later_migrations():
    with tempfile.TemporaryDirectory() as root:
        mig = os.path.join(root, "migrations")
        os.makedirs(mig)
        db = os.path.join(root, "sessions.db")
        # 0001 creates the column; 0002 re-adds it (duplicate -> benign);
        # 0003 must still apply despite 0002's error.
        _write(mig, "0001_make.sql",
               "CREATE TABLE bug_reports (id INTEGER);\n"
               "ALTER TABLE bug_reports ADD COLUMN server_logs TEXT;\n")
        _write(mig, "0002_dup.sql",
               "ALTER TABLE bug_reports ADD COLUMN server_logs TEXT;\n")
        _write(mig, "0003_later.sql",
               "CREATE TABLE later_ok (x INTEGER);\n")

        applied = am.run_migrations(db_path=db, migrations_dir=mig)

        recorded = _applied(db)
        assert "0002_dup.sql" in recorded, "duplicate-column migration should be recorded as a benign no-op"
        assert "0003_later.sql" in recorded, "later migration must still apply after a benign error"
        assert _table_exists(db, "later_ok"), "0003 did not run — batch was blocked"
        assert applied == 3


def test_real_error_does_not_block_later_migrations():
    with tempfile.TemporaryDirectory() as root:
        mig = os.path.join(root, "migrations")
        os.makedirs(mig)
        db = os.path.join(root, "sessions.db")
        # 0001 is a genuine error (no such table); 0002 must still apply.
        _write(mig, "0001_bad.sql", "SELECT * FROM nonexistent_table_xyz;\n")
        _write(mig, "0002_good.sql", "CREATE TABLE good_after (x INTEGER);\n")

        am.run_migrations(db_path=db, migrations_dir=mig)

        recorded = _applied(db)
        assert "0001_bad.sql" not in recorded, "a genuine failure must NOT be recorded (so it retries)"
        assert "0002_good.sql" in recorded, "later migration must still apply after a genuine error"
        assert _table_exists(db, "good_after"), "0002 did not run — batch was blocked by 0001"


# ── 2. re-compaction migration ───────────────────────────────────────────────

def _load_recompaction():
    path = (
        pathlib.Path(__file__).resolve().parents[1]
        / "ui" / "migrations" / "20260811_070000_recompact_item_ids.py"
    )
    spec = importlib.util.spec_from_file_location("recompact_mig", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _seq(conn):
    r = conn.execute("SELECT seq FROM sqlite_sequence WHERE name='item_ids'").fetchone()
    return r[0] if r else None


def _setup_gappy_db():
    conn = sqlite3.connect(":memory:")
    conn.execute(
        "CREATE TABLE item_ids (id INTEGER PRIMARY KEY AUTOINCREMENT, "
        "import_name TEXT NOT NULL, quality TEXT NOT NULL, added_in_migration TEXT NOT NULL, "
        "UNIQUE(import_name, quality))"
    )
    conn.execute("CREATE TABLE stats_report_precompute_meta (key TEXT PRIMARY KEY, value TEXT)")
    conn.execute("CREATE TABLE item_static_dominators (item_id INTEGER, x TEXT)")
    conn.execute("CREATE TABLE items_requiring_runtime_eval (item_id INTEGER, reason TEXT)")
    # Dense low block 1..5 plus burned stragglers at 6261+. N = 8.
    low = [(1, "a"), (2, "b"), (3, "c"), (4, "d"), (5, "e")]
    stragglers = [(6261, "new_x"), (6262, "new_y"), (6263, "new_z")]
    for i, name in low + stragglers:
        conn.execute(
            "INSERT INTO item_ids (id, import_name, quality, added_in_migration) "
            "VALUES (?, ?, 'normal', 'seed')", (i, name))
    conn.execute("INSERT INTO sqlite_sequence (name, seq) VALUES ('item_ids', 6263)")
    conn.execute("INSERT INTO item_static_dominators VALUES (6261, 'stale')")
    conn.execute("INSERT INTO items_requiring_runtime_eval VALUES (6263, 'custom_stat')")
    conn.execute("INSERT INTO stats_report_precompute_meta VALUES ('logic_version', '3')")
    conn.commit()
    return conn


def test_recompaction_densifies_resets_seq_and_clears_derived():
    conn = _setup_gappy_db()
    mod = _load_recompaction()
    mod.run(conn)

    ids = [r[0] for r in conn.execute("SELECT id FROM item_ids ORDER BY id")]
    assert ids == [1, 2, 3, 4, 5, 6, 7, 8], "ids must be dense 1..N after re-compaction"

    name_by_id = dict(conn.execute("SELECT id, import_name FROM item_ids"))
    assert name_by_id[1] == "a" and name_by_id[5] == "e", "low ids 1..5 must be untouched"
    assert {name_by_id[6], name_by_id[7], name_by_id[8]} == {"new_x", "new_y", "new_z"}

    assert _seq(conn) == 8, "sqlite_sequence must be reset to N so next append is dense"
    assert conn.execute("SELECT COUNT(*) FROM item_static_dominators").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM items_requiring_runtime_eval").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM stats_report_precompute_meta").fetchone()[0] == 0


def test_recompaction_is_idempotent():
    conn = _setup_gappy_db()
    mod = _load_recompaction()
    mod.run(conn)
    first = [r[0] for r in conn.execute("SELECT id FROM item_ids ORDER BY id")]
    mod.run(conn)  # already dense -> no-op
    second = [r[0] for r in conn.execute("SELECT id FROM item_ids ORDER BY id")]
    assert first == second == [1, 2, 3, 4, 5, 6, 7, 8]
