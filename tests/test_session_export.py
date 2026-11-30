"""Regression tests for ui.session_export.generate_session_sql.

Bug 261c8504: an exported / cloned session must carry the reporter's owned
inventory (all_items_raw + inventory_value) and the goals-report state
(stats_report_*), otherwise the optimizer runs against an empty inventory and
the reporter's chest-farming options (e.g. tailoring linen) disappear.

Also verifies BLOB columns (dominance_bitmap, added_item_ids) survive the
round-trip via X'<hex>' literals rather than being mangled by str(bytes).
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ui.database import DatabaseManager
from ui.session_export import generate_session_sql, _sql_literal


def _setup_schema(db):
    """Add the columns/tables not present in the bare in-memory schema."""
    cur = db._get_connection().cursor()
    for ddl in (
        "ALTER TABLE sessions ADD COLUMN all_items_raw TEXT",
        "ALTER TABLE sessions ADD COLUMN inventory_value INTEGER",
    ):
        try:
            cur.execute(ddl)
        except Exception:
            pass  # already present
    cur.execute(
        "CREATE TABLE IF NOT EXISTS stats_report_results ("
        "session_uuid TEXT, category TEXT, subcategory TEXT, source_name TEXT, "
        "location TEXT, service TEXT, rank INTEGER, metric_value REAL, "
        "metric_name TEXT, export_string TEXT, dominance_bitmap BLOB, "
        "metric_inputs_hash TEXT, optimization_version INTEGER, computed_at INTEGER)"
    )
    cur.execute(
        "CREATE TABLE IF NOT EXISTS stats_report_stale_scopes ("
        "session_uuid TEXT, category TEXT, subcategory TEXT, source_name TEXT, "
        "location TEXT, service TEXT, reason TEXT, added_item_ids BLOB, "
        "removed_item_ids BLOB, detected_at INTEGER)"
    )
    cur.execute(
        "CREATE TABLE IF NOT EXISTS character_state_snapshot_cache ("
        "session_uuid TEXT PRIMARY KEY, snapshot_json TEXT, captured_at INTEGER)"
    )
    db._get_connection().commit()


def _seed_session(db, uuid):
    cur = db._get_connection().cursor()
    cur.execute(
        "UPDATE sessions SET character_config=?, ui_config=?, all_items_raw=?, inventory_value=? WHERE uuid=?",
        ('{"name": "Azuki"}', '{}', '{"linen_cloth": 1411}', 330029, uuid),
    )
    # A goals-report result row carrying a BLOB dominance bitmap.
    cur.execute(
        "INSERT INTO stats_report_results VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (uuid, 'chests_recipes', 'tailoring_chest', 'Make linen cloth', 'global',
         'basic_loom', 0, 1767.53, 'Steps/chest (Tailoring chest)', 'EXPORT',
         b'\x01\x02\xff\x00', 'abc123', 10, 123456),
    )
    cur.execute(
        "INSERT INTO stats_report_stale_scopes VALUES (?,?,?,?,?,?,?,?,?,?)",
        (uuid, 'chests_recipes', 'tailoring_chest', 'Make linen cloth', 'global',
         'basic_loom', 'newly_unlocked', b'\xde\xad\xbe\xef', None, 999),
    )
    cur.execute(
        "INSERT INTO character_state_snapshot_cache VALUES (?,?,?)",
        (uuid, '{"levels": {"tailoring": 28}}', 111),
    )
    db._get_connection().commit()


def test_sql_literal_handles_blobs_and_types():
    assert _sql_literal(None) == 'NULL'
    assert _sql_literal(b'\x01\x02\xff') == "X'0102ff'"
    assert _sql_literal(bytearray(b'\x00')) == "X'00'"
    assert _sql_literal(330029) == '330029'
    assert _sql_literal("a'b") == "'a''b'"


def test_export_includes_inventory_and_goals_report():
    db = DatabaseManager(':memory:')
    _setup_schema(db)
    db.create_session('s1')
    _seed_session(db, 's1')

    sql = generate_session_sql(db, 's1', db.get_session('s1'))

    # Owned inventory + value present in the sessions INSERT
    assert 'all_items_raw' in sql
    assert 'inventory_value' in sql
    assert 'linen_cloth' in sql
    assert '330029' in sql
    # Goals-report tables exported
    assert 'stats_report_results' in sql
    assert 'stats_report_stale_scopes' in sql
    assert 'character_state_snapshot_cache' in sql
    # BLOB rendered as a hex literal, not a python bytes repr
    assert "X'0102ff00'" in sql
    assert "X'deadbeef'" in sql
    assert "b'\\x01" not in sql  # no mangled bytes repr


def test_export_roundtrips_into_fresh_db():
    src = DatabaseManager(':memory:')
    _setup_schema(src)
    src.create_session('s1')
    _seed_session(src, 's1')
    sql = generate_session_sql(src, 's1', src.get_session('s1'))

    # Import into a fresh DB and confirm the data survived intact.
    dst = DatabaseManager(':memory:')
    _setup_schema(dst)
    dst._get_connection().cursor().executescript(sql)
    dst._get_connection().commit()

    sess = dst.get_session('s1')
    assert sess['all_items_raw'] == '{"linen_cloth": 1411}'
    assert sess['inventory_value'] == 330029

    cur = dst._get_connection().cursor()
    blob = cur.execute(
        "SELECT dominance_bitmap FROM stats_report_results WHERE session_uuid='s1'"
    ).fetchone()[0]
    assert bytes(blob) == b'\x01\x02\xff\x00'
    assert cur.execute(
        "SELECT metric_value FROM stats_report_results WHERE session_uuid='s1'"
    ).fetchone()[0] == 1767.53
    assert cur.execute(
        "SELECT COUNT(*) FROM character_state_snapshot_cache WHERE session_uuid='s1'"
    ).fetchone()[0] == 1
