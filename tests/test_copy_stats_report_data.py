"""Unit test for DatabaseManager.copy_stats_report_data.

Snapshots / bug reports must copy the goals-report state to the snapshot
session so the report reproduces. Verifies the session-keyed tables are
copied with session_uuid rewritten to the destination.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ui.database import DatabaseManager


def _make_db():
    db = DatabaseManager(':memory:')
    cur = db._get_connection().cursor()
    cur.execute(
        "CREATE TABLE IF NOT EXISTS stats_report_results "
        "(session_uuid TEXT, category TEXT, subcategory TEXT, source_name TEXT, metric_value REAL)"
    )
    cur.execute(
        "CREATE TABLE IF NOT EXISTS stats_report_stale_scopes "
        "(session_uuid TEXT, category TEXT, subcategory TEXT, source_name TEXT, reason TEXT)"
    )
    cur.execute(
        "CREATE TABLE IF NOT EXISTS character_state_snapshot_cache "
        "(session_uuid TEXT PRIMARY KEY, snapshot_json TEXT, captured_at INTEGER)"
    )
    db._get_connection().commit()
    return db


def _count(db, table, session):
    return db._get_connection().cursor().execute(
        f"SELECT COUNT(*) FROM {table} WHERE session_uuid = ?", (session,)
    ).fetchone()[0]


def test_copies_all_session_keyed_tables():
    db = _make_db()
    cur = db._get_connection().cursor()
    cur.execute("INSERT INTO stats_report_results VALUES ('src','chests_recipes','c','Bake bread',1924.0)")
    cur.execute("INSERT INTO stats_report_results VALUES ('src','coins','c','Mine coal',12.5)")
    cur.execute("INSERT INTO stats_report_stale_scopes VALUES ('src','xp','Mining','Mine coal','version_bump')")
    cur.execute("INSERT INTO character_state_snapshot_cache VALUES ('src','{\"a\":1}',123)")
    db._get_connection().commit()

    counts = db.copy_stats_report_data('src', 'dst')

    assert _count(db, 'stats_report_results', 'dst') == 2
    assert _count(db, 'stats_report_stale_scopes', 'dst') == 1
    assert _count(db, 'character_state_snapshot_cache', 'dst') == 1
    # src untouched
    assert _count(db, 'stats_report_results', 'src') == 2
    assert counts['stats_report_results'] == 2


def test_copy_preserves_values_and_rewrites_session():
    db = _make_db()
    cur = db._get_connection().cursor()
    cur.execute("INSERT INTO stats_report_results VALUES ('src','chests','hunting_chest','Bear hunting',3.18)")
    db._get_connection().commit()
    db.copy_stats_report_data('src', 'dst')
    row = cur.execute(
        "SELECT session_uuid, source_name, metric_value FROM stats_report_results WHERE session_uuid='dst'"
    ).fetchone()
    assert row == ('dst', 'Bear hunting', 3.18)


def test_empty_source_is_noop():
    db = _make_db()
    counts = db.copy_stats_report_data('nobody', 'dst')
    assert counts.get('stats_report_results', 0) == 0
    assert _count(db, 'stats_report_results', 'dst') == 0
