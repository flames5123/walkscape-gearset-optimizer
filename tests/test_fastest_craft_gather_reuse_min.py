"""_fc_gather_reuse_map must pin each gather key to the CHEAPEST steps/item.

A single target item (e.g. "Pine logs (fine)") can be produced by several
activities, each stored as its own target_items gearset row with a different
metric_value (steps/item). FC pins its gather leaf to this map, so the map
must keep the MIN steps per "<group>::<item_slug>" key. The old builder used
`ORDER BY created_at ASC` ("newest wins"), which could pin the leaf to the
WORST activity (the regression this guards: a 7,756 row shadowing a 326 row).
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ui.database import DatabaseManager
from ui.app import _fc_gather_reuse_map


def _make_db():
    db = DatabaseManager(':memory:')
    conn = db._get_connection()
    conn.cursor().execute(
        "CREATE TABLE IF NOT EXISTS stats_report_gearsets "
        "(id TEXT, session_uuid TEXT, category TEXT, skill_name TEXT, "
        " chest_name TEXT, metric_value REAL, created_at TEXT)"
    )
    conn.commit()
    return db


def _row(db, session, skill, chest, value, created_at):
    conn = db._get_connection()
    conn.cursor().execute(
        "INSERT INTO stats_report_gearsets "
        "(id, session_uuid, category, skill_name, chest_name, metric_value, created_at) "
        "VALUES (?,?,?,?,?,?,?)",
        (f'{skill}:{chest}:{value}', session, 'target_items', skill, chest, value, created_at),
    )
    conn.commit()


def test_keeps_cheapest_not_newest():
    db = _make_db()
    s = 'sess-1'
    # Worst activity stored LAST (newest) — old "newest wins" would pick 7756.
    _row(db, s, 'Woodcutting', 'pine-logs-fine', 326.0, '2024-01-01T00:00:00')
    _row(db, s, 'Woodcutting', 'pine-logs-fine', 7756.0, '2024-02-01T00:00:00')
    out = _fc_gather_reuse_map(db, s)
    assert out['woodcutting::pine-logs-fine'] == 326.0


def test_scopes_by_session_and_ignores_nonpositive():
    db = _make_db()
    _row(db, 'sess-1', 'Woodcutting', 'pine-logs', 500.0, '2024-01-01T00:00:00')
    _row(db, 'sess-1', 'Woodcutting', 'pine-logs', 0.0, '2024-01-02T00:00:00')
    _row(db, 'sess-2', 'Woodcutting', 'pine-logs', 10.0, '2024-01-03T00:00:00')
    out = _fc_gather_reuse_map(db, 'sess-1')
    assert out == {'woodcutting::pine-logs': 500.0}
