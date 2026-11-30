"""Regression tests for rename-orphan pruning in item_ids (2026-08-11,
[fix:stale-detection]).

A pure rename appends the new slug but leaves the old slug as a dead duplicate
row (append-only), so renamed items showed as TWO rows. Covered here:

  1. build_item_ids prunes orphan (slug not in catalog) rows on FULL runs, but
     NOT on scoped (changed_slugs) runs.
  2. The one-time migration's _prune_orphans + _compact helpers dedupe + densify
     and are idempotent.
"""

import importlib.util
import pathlib
import sqlite3

import util.walkscape_constants  # noqa: F401
import util.stats_report.precompute.build_item_ids as bid

ITEM_IDS_DDL = (
    "CREATE TABLE item_ids ("
    "  id INTEGER PRIMARY KEY AUTOINCREMENT,"
    "  import_name TEXT NOT NULL, quality TEXT NOT NULL,"
    "  added_in_migration TEXT NOT NULL, UNIQUE (import_name, quality))"
)


def _rows(conn):
    return sorted(conn.execute("SELECT import_name, quality FROM item_ids").fetchall())


# 1. build_item_ids orphan prune

def test_full_run_prunes_orphan_rows(monkeypatch):
    conn = sqlite3.connect(":memory:")
    conn.execute(ITEM_IDS_DDL)
    for i, nm in [(1, "adventuring_buckler"), (2, "leaf_cape"), (3, "adventurers_guild_buckler")]:
        conn.execute("INSERT INTO item_ids (id,import_name,quality,added_in_migration) "
                     "VALUES (?,?,'normal','seed')", (i, nm))
    conn.commit()
    catalog = [("adventuring_buckler", "normal"), ("leaf_cape", "normal"), ("new_item", "normal")]
    monkeypatch.setattr(bid, "_enumerate_catalog_items", lambda: list(catalog))

    bid.build_item_ids(conn, "m1", changed_slugs=None)

    rows = _rows(conn)
    assert ("adventurers_guild_buckler", "normal") not in rows, "orphan old slug must be pruned"
    assert ("adventuring_buckler", "normal") in rows and ("leaf_cape", "normal") in rows
    assert ("new_item", "normal") in rows, "genuinely new item still inserted"
    assert conn.execute("SELECT id FROM item_ids WHERE import_name='adventuring_buckler'").fetchone()[0] == 1


def test_scoped_run_does_not_prune(monkeypatch):
    conn = sqlite3.connect(":memory:")
    conn.execute(ITEM_IDS_DDL)
    for i, nm in [(1, "adventuring_buckler"), (2, "adventurers_guild_buckler")]:
        conn.execute("INSERT INTO item_ids (id,import_name,quality,added_in_migration) "
                     "VALUES (?,?,'normal','seed')", (i, nm))
    conn.commit()
    catalog = [("adventuring_buckler", "normal")]
    monkeypatch.setattr(bid, "_enumerate_catalog_items", lambda: list(catalog))

    bid.build_item_ids(conn, "m1", changed_slugs={"adventuring_buckler"})

    assert ("adventurers_guild_buckler", "normal") in _rows(conn), "scoped run must not prune orphans"


# 2. migration prune + compact helpers

def _load_mig():
    p = (pathlib.Path(__file__).resolve().parents[1]
         / "ui" / "migrations" / "20260811_080000_prune_orphan_item_ids.py")
    spec = importlib.util.spec_from_file_location("prune_mig", p)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _seq(conn):
    r = conn.execute("SELECT seq FROM sqlite_sequence WHERE name='item_ids'").fetchone()
    return r[0] if r else None


def _setup(conn):
    conn.execute(ITEM_IDS_DDL)
    conn.execute("CREATE TABLE item_applicability_lookup (a TEXT, b BLOB)")
    conn.execute("CREATE TABLE stats_report_precompute_meta (key TEXT PRIMARY KEY, value TEXT)")
    seed = [(1, "keep_a"), (2, "keep_b"), (3, "keep_c"), (4, "old_x"), (9000, "newhi")]
    for i, nm in seed:
        conn.execute("INSERT INTO item_ids (id,import_name,quality,added_in_migration) "
                     "VALUES (?,?,'normal','seed')", (i, nm))
    conn.execute("INSERT INTO sqlite_sequence (name,seq) VALUES ('item_ids',9000)")
    conn.execute("INSERT INTO item_applicability_lookup VALUES ('x', X'00')")
    conn.execute("INSERT INTO stats_report_precompute_meta VALUES ('logic_version','3')")
    conn.commit()


def test_migration_prune_then_compact():
    conn = sqlite3.connect(":memory:")
    _setup(conn)
    m = _load_mig()
    cur = conn.cursor()
    catalog = {("keep_a", "normal"), ("keep_b", "normal"), ("keep_c", "normal"), ("newhi", "normal")}
    assert m._prune_orphans(cur, catalog) == 1
    m._compact(conn, cur)
    conn.commit()

    ids = [r[0] for r in conn.execute("SELECT id FROM item_ids ORDER BY id")]
    assert ids == [1, 2, 3, 4], "after prune(old_x)+compact: dense 1..4"
    nm = dict(conn.execute("SELECT id, import_name FROM item_ids"))
    assert nm[1] == "keep_a" and nm[3] == "keep_c", "live low ids untouched"
    assert nm[4] == "newhi", "straggler moved into freed low slot"
    assert "old_x" not in nm.values()
    assert _seq(conn) == 4
    assert conn.execute("SELECT COUNT(*) FROM item_applicability_lookup").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM stats_report_precompute_meta").fetchone()[0] == 0


def test_migration_idempotent_when_clean():
    conn = sqlite3.connect(":memory:")
    conn.execute(ITEM_IDS_DDL)
    for i, nm in [(1, "a"), (2, "b"), (3, "c")]:
        conn.execute("INSERT INTO item_ids (id,import_name,quality,added_in_migration) "
                     "VALUES (?,?,'normal','seed')", (i, nm))
    conn.execute("INSERT INTO sqlite_sequence (name,seq) VALUES ('item_ids',3)")
    conn.commit()
    m = _load_mig()
    cur = conn.cursor()
    catalog = {("a", "normal"), ("b", "normal"), ("c", "normal")}
    assert m._prune_orphans(cur, catalog) == 0
    m._compact(conn, cur)
    conn.commit()
    ids = [r[0] for r in conn.execute("SELECT id FROM item_ids ORDER BY id")]
    assert ids == [1, 2, 3]
