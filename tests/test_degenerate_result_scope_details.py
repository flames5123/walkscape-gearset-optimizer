"""Unit tests for DatabaseManager.get_degenerate_result_scope_details.

The stale-check endpoint unions these full scope dicts into its stale_scopes
output (reason='newly_unlocked') so a stored goals-report result row with a
degenerate metric (metric_value <= 0) gets a "new activity" stale badge on
the exact WTO chip -- telling the user a plain re-run will heal the stuck 0
(the worker's stale-only filter already recomputes these).

Unlike get_degenerate_result_scopes (coarse (category, source_name) pairs for
the recompute union), this returns the full
(category, subcategory, source_name, location, service) per row so the badge
attaches to the right chest chip.

The real stats_report_results table is created by SQL migrations; the test
builds the minimal schema it needs on the in-memory DB connection.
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
        "(session_uuid TEXT, category TEXT, subcategory TEXT, source_name TEXT, "
        " location TEXT, service TEXT, metric_value REAL)"
    )
    conn.commit()
    return db


def _insert(db, session, category, source, metric,
            subcategory='sub', location='global', service='NONE'):
    conn = db._get_connection()
    conn.cursor().execute(
        "INSERT INTO stats_report_results VALUES (?,?,?,?,?,?,?)",
        (session, category, subcategory, source, location, service, metric),
    )
    conn.commit()


def test_returns_full_scope_dict_for_zero_row():
    db = _make_db()
    _insert(db, 's1', 'chests_recipes', 'Prepare a kelp roll', 0.0,
            subcategory='cooking_chest', location='global', service='NONE')
    details = db.get_degenerate_result_scope_details('s1')
    assert details == [{
        'category': 'chests_recipes',
        'subcategory': 'cooking_chest',
        'source_name': 'Prepare a kelp roll',
        'location': 'global',
        'service': 'NONE',
    }]


def test_negative_metric_flagged():
    db = _make_db()
    _insert(db, 's1', 'coins', 'Some activity', -3.0,
            subcategory='mining', location='red_coast', service='NONE')
    details = db.get_degenerate_result_scope_details('s1')
    assert len(details) == 1
    assert details[0]['subcategory'] == 'mining'
    assert details[0]['location'] == 'red_coast'


def test_healthy_rows_not_flagged():
    db = _make_db()
    _insert(db, 's1', 'chests', 'Mine coal', 1924.0)
    _insert(db, 's1', 'new_items', 'Fish a trout', 8000.0)
    assert db.get_degenerate_result_scope_details('s1') == []


def test_distinct_subcategories_kept_separate():
    # Same recipe drops into two chest types -> two 0 rows with distinct
    # subcategories. Both must be returned so BOTH chest chips badge (unlike
    # the coarse get_degenerate_result_scopes which dedups to one pair).
    db = _make_db()
    _insert(db, 's1', 'chests_recipes', 'Prepare a kelp roll', 0.0,
            subcategory='cooking_chest')
    _insert(db, 's1', 'chests_recipes', 'Prepare a kelp roll', 0.0,
            subcategory='fishing_chest')
    subs = sorted(d['subcategory'] for d in db.get_degenerate_result_scope_details('s1'))
    assert subs == ['cooking_chest', 'fishing_chest']


def test_other_session_not_included():
    db = _make_db()
    _insert(db, 's1', 'chests_recipes', 'Recipe A', 0.0)
    _insert(db, 's2', 'chests_recipes', 'Recipe B', 0.0)
    details = db.get_degenerate_result_scope_details('s1')
    assert [d['source_name'] for d in details] == ['Recipe A']
