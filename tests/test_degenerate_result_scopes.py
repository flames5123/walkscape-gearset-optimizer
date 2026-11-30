"""Unit tests for DatabaseManager.get_degenerate_result_scopes.

The goals-report stale-only filter unions these scopes into its recompute
set so a normal run self-heals stored result rows with a degenerate
metric_value (<= 0) -- e.g. chests_recipes rows stuck showing "0
Steps/chest" across fresh runs because detect_stale_scopes only flags
scopes when the CHARACTER changed.

The real stats_report_results table is created by SQL migrations, so the
test builds the minimal schema it needs on the in-memory DB connection.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ui.database import DatabaseManager


def _make_db():
    db = DatabaseManager(':memory:')
    conn = db._get_connection()
    conn.cursor().execute(
        "CREATE TABLE IF NOT EXISTS stats_report_results "
        "(session_uuid TEXT, category TEXT, subcategory TEXT, source_name TEXT, metric_value REAL)"
    )
    conn.commit()
    return db


def _insert(db, session, category, source, metric, subcategory='sub'):
    conn = db._get_connection()
    conn.cursor().execute(
        "INSERT INTO stats_report_results VALUES (?,?,?,?,?)",
        (session, category, subcategory, source, metric),
    )
    conn.commit()


def test_flags_zero_metric_scope():
    db = _make_db()
    _insert(db, 's1', 'chests_recipes', 'Prepare a kelp roll', 0.0)
    _insert(db, 's1', 'chests_recipes', 'Make a jelly sandwich', 0.0)
    _insert(db, 's1', 'xp', 'Cut a birch log', 12.5)  # healthy, excluded
    scopes = db.get_degenerate_result_scopes('s1')
    assert scopes == {
        ('chests_recipes', 'Prepare a kelp roll'),
        ('chests_recipes', 'Make a jelly sandwich'),
    }


def test_flags_negative_metric():
    db = _make_db()
    _insert(db, 's1', 'coins', 'Some activity', -3.0)
    assert db.get_degenerate_result_scopes('s1') == {('coins', 'Some activity')}


def test_healthy_rows_not_flagged():
    db = _make_db()
    _insert(db, 's1', 'chests', 'Mine coal', 1924.0)
    _insert(db, 's1', 'new_items', 'Fish a trout', 8000.0)
    assert db.get_degenerate_result_scopes('s1') == set()


def test_dedups_multiple_zero_rows_for_same_source():
    db = _make_db()
    # Same recipe can drop multiple chest types -> multiple 0 rows, distinct
    # subcategories. The coarse (category, source) pair must dedup to one.
    _insert(db, 's1', 'chests_recipes', 'Prepare a kelp roll', 0.0, subcategory='Cooking chest')
    _insert(db, 's1', 'chests_recipes', 'Prepare a kelp roll', 0.0, subcategory='Fishing chest')
    assert db.get_degenerate_result_scopes('s1') == {('chests_recipes', 'Prepare a kelp roll')}


def test_other_session_not_included():
    db = _make_db()
    _insert(db, 's1', 'chests_recipes', 'Recipe A', 0.0)
    _insert(db, 's2', 'chests_recipes', 'Recipe B', 0.0)
    assert db.get_degenerate_result_scopes('s1') == {('chests_recipes', 'Recipe A')}


def test_empty_session():
    db = _make_db()
    assert db.get_degenerate_result_scopes('nobody') == set()
