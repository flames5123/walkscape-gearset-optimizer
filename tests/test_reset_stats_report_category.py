"""Unit tests for Database.reset_stats_report_category.

Verifies the per-category goals-report reset is correctly SCOPED:
- deletes only the target category's rows from the three category-owning
  tables (results, gearsets, stale_scopes),
- leaves every OTHER category's rows intact,
- leaves the session-level character_state_snapshot_cache untouched
  (it's a single per-session blob shared by the stale-detector across
  all categories - wiping it would make every category look stale),
- never touches a different session's rows,
- rejects unknown categories.

The real stats_report_* tables are created by SQL migrations rather than
the inline _init_db schema, so the test builds the minimal schema it needs
on the in-memory DB's connection. This keeps the test focused on the
deletion-scoping logic itself.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

from ui.database import DatabaseManager

CATS = ('xp', 'new_items', 'chests', 'chests_recipes', 'coins')


def _make_db():
    db = DatabaseManager(':memory:')
    conn = db._get_connection()
    cur = conn.cursor()
    cur.execute(
        "CREATE TABLE IF NOT EXISTS stats_report_results "
        "(session_uuid TEXT, category TEXT, subcategory TEXT, source_name TEXT, metric_value REAL)"
    )
    cur.execute(
        "CREATE TABLE IF NOT EXISTS stats_report_gearsets "
        "(id TEXT, session_uuid TEXT, category TEXT)"
    )
    cur.execute(
        "CREATE TABLE IF NOT EXISTS stats_report_stale_scopes "
        "(session_uuid TEXT, category TEXT, subcategory TEXT, source_name TEXT)"
    )
    cur.execute(
        "CREATE TABLE IF NOT EXISTS character_state_snapshot_cache "
        "(session_uuid TEXT PRIMARY KEY, snapshot_json TEXT, captured_at INTEGER)"
    )
    conn.commit()
    return db


def _seed(db, session):
    conn = db._get_connection()
    cur = conn.cursor()
    for cat in CATS:
        cur.execute(
            "INSERT INTO stats_report_results VALUES (?,?,?,?,?)",
            (session, cat, 'sub', 'src', 1.0),
        )
        cur.execute(
            "INSERT INTO stats_report_gearsets VALUES (?,?,?)",
            (f'g_{cat}_{session}', session, cat),
        )
        cur.execute(
            "INSERT INTO stats_report_stale_scopes VALUES (?,?,?,?)",
            (session, cat, 'sub', 'src'),
        )
    cur.execute(
        "INSERT INTO character_state_snapshot_cache VALUES (?,?,?)",
        (session, '{}', 0),
    )
    conn.commit()


def _cats_present(db, session, table):
    conn = db._get_connection()
    cur = conn.cursor()
    rows = cur.execute(
        f"SELECT DISTINCT category FROM {table} WHERE session_uuid = ?",
        (session,),
    ).fetchall()
    return {r[0] for r in rows}


def _snapshot_count(db, session):
    conn = db._get_connection()
    cur = conn.cursor()
    return cur.execute(
        "SELECT COUNT(*) FROM character_state_snapshot_cache WHERE session_uuid = ?",
        (session,),
    ).fetchone()[0]


def test_reset_removes_only_target_category():
    db = _make_db()
    _seed(db, 'sess-A')

    counts = db.reset_stats_report_category('sess-A', 'chests_recipes')

    remaining = set(CATS) - {'chests_recipes'}
    for table in ('stats_report_results', 'stats_report_gearsets', 'stats_report_stale_scopes'):
        present = _cats_present(db, 'sess-A', table)
        assert 'chests_recipes' not in present, f'{table} still has chests_recipes'
        assert present == remaining, f'{table} lost other categories: {present}'

    # one row per table was deleted
    assert counts == {
        'stats_report_results': 1,
        'stats_report_gearsets': 1,
        'stats_report_stale_scopes': 1,
    }


def test_reset_preserves_session_snapshot_cache():
    db = _make_db()
    _seed(db, 'sess-A')
    assert _snapshot_count(db, 'sess-A') == 1
    db.reset_stats_report_category('sess-A', 'xp')
    # The session-level snapshot blob must survive a per-category reset.
    assert _snapshot_count(db, 'sess-A') == 1


def test_reset_does_not_touch_other_session():
    db = _make_db()
    _seed(db, 'sess-A')
    _seed(db, 'sess-B')

    db.reset_stats_report_category('sess-A', 'coins')

    # sess-B is fully intact across all categories and tables.
    for table in ('stats_report_results', 'stats_report_gearsets', 'stats_report_stale_scopes'):
        assert _cats_present(db, 'sess-B', table) == set(CATS)
    assert _snapshot_count(db, 'sess-B') == 1


def test_reset_unknown_category_raises():
    db = _make_db()
    _seed(db, 'sess-A')
    with pytest.raises(ValueError):
        db.reset_stats_report_category('sess-A', 'bogus_category')
    # nothing deleted on the rejected call
    assert _cats_present(db, 'sess-A', 'stats_report_results') == set(CATS)


@pytest.mark.parametrize('category', CATS)
def test_reset_each_category_individually(category):
    db = _make_db()
    _seed(db, 'sess-A')
    db.reset_stats_report_category('sess-A', category)
    expected = set(CATS) - {category}
    assert _cats_present(db, 'sess-A', 'stats_report_results') == expected
