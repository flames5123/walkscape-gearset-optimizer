"""Unit tests for Database.reset_stats_report_subcategory.

Verifies the per-SUBcategory goals-report reset is correctly scoped:
- deletes only the target subgroup's rows from the three category-owning
  tables (results, gearsets, stale_scopes),
- matches the OVERLOADED gearsets columns category-aware (skill_name for
  xp/coins/new_items and the target_items group; chest_name for
  chests/chests_recipes and the target_items item leaf),
- matches the stale-detector store (results/stale_scopes) on
  (category, subcategory[, source_name=leaf]),
- leaves sibling subgroups, other categories, and other sessions intact,
- supports multi-scope resets (a UI bucket that expands to several skills),
- rejects unknown categories.

Mirrors tests/test_reset_stats_report_category.py: the real stats_report_*
tables are created by SQL migrations, so the test builds the minimal schema
it needs (including the overloaded skill_name/chest_name gearset columns) on
an in-memory DB and exercises the deletion-scoping logic directly.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

from ui.database import DatabaseManager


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
        "(id TEXT, session_uuid TEXT, category TEXT, skill_name TEXT, chest_name TEXT)"
    )
    cur.execute(
        "CREATE TABLE IF NOT EXISTS stats_report_stale_scopes "
        "(session_uuid TEXT, category TEXT, subcategory TEXT, source_name TEXT)"
    )
    conn.commit()
    return db


def _gs(db, session, category, skill_name=None, chest_name=None, rid=None):
    conn = db._get_connection()
    conn.cursor().execute(
        "INSERT INTO stats_report_gearsets VALUES (?,?,?,?,?)",
        (rid or f'{category}:{skill_name}:{chest_name}:{session}', session,
         category, skill_name, chest_name),
    )
    conn.commit()


def _res(db, session, category, subcategory, source_name):
    conn = db._get_connection()
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO stats_report_results VALUES (?,?,?,?,?)",
        (session, category, subcategory, source_name, 1.0),
    )
    cur.execute(
        "INSERT INTO stats_report_stale_scopes VALUES (?,?,?,?)",
        (session, category, subcategory, source_name),
    )
    conn.commit()


def _gs_rows(db, session):
    conn = db._get_connection()
    return conn.cursor().execute(
        "SELECT category, skill_name, chest_name FROM stats_report_gearsets "
        "WHERE session_uuid = ? ORDER BY 1,2,3", (session,),
    ).fetchall()


def _res_rows(db, session, table='stats_report_results'):
    conn = db._get_connection()
    return conn.cursor().execute(
        f"SELECT category, subcategory, source_name FROM {table} "
        f"WHERE session_uuid = ? ORDER BY 1,2,3", (session,),
    ).fetchall()


# ---------------------------------------------------------------------------
# xp / coins -> subgroup key is the skill_name column
# ---------------------------------------------------------------------------

def test_reset_skill_removes_only_that_skill():
    db = _make_db()
    _gs(db, 'A', 'xp', skill_name='Mining')
    _gs(db, 'A', 'xp', skill_name='Fishing')
    _res(db, 'A', 'xp', 'mining', 'Mine coal')
    _res(db, 'A', 'xp', 'fishing', 'Net fish')

    counts = db.reset_stats_report_subcategory('A', 'xp', [{'subcategory': 'mining'}])

    assert counts == {
        'stats_report_results': 1,
        'stats_report_gearsets': 1,
        'stats_report_stale_scopes': 1,
    }
    assert _gs_rows(db, 'A') == [('xp', 'Fishing', None)]
    assert _res_rows(db, 'A') == [('xp', 'fishing', 'Net fish')]
    assert _res_rows(db, 'A', 'stats_report_stale_scopes') == [('xp', 'fishing', 'Net fish')]


def test_reset_skill_is_case_insensitive_on_gearset_skill_name():
    # gearsets store the display-cased skill ("Mining"); the scope key is
    # lowercased ("mining"). The reset must still match.
    db = _make_db()
    _gs(db, 'A', 'coins', skill_name='Mining')
    db.reset_stats_report_subcategory('A', 'coins', [{'subcategory': 'mining'}])
    assert _gs_rows(db, 'A') == []


# ---------------------------------------------------------------------------
# chests -> subgroup key is the chest_name column (normalized)
# ---------------------------------------------------------------------------

def test_reset_chest_normalizes_spaces_and_case():
    db = _make_db()
    _gs(db, 'A', 'chests', chest_name='Mining chest')
    _gs(db, 'A', 'chests', chest_name='Fishing chest')
    _res(db, 'A', 'chests', 'mining_chest', 'Mine coal')
    _res(db, 'A', 'chests', 'fishing_chest', 'Net fish')

    counts = db.reset_stats_report_subcategory('A', 'chests', [{'subcategory': 'mining_chest'}])

    assert counts['stats_report_gearsets'] == 1
    assert _gs_rows(db, 'A') == [('chests', None, 'Fishing chest')]
    assert _res_rows(db, 'A') == [('chests', 'fishing_chest', 'Net fish')]


# ---------------------------------------------------------------------------
# target_items -> group in skill_name, item leaf in chest_name / source_name
# ---------------------------------------------------------------------------

def test_reset_target_group_removes_all_items_in_group():
    db = _make_db()
    _gs(db, 'A', 'target_items', skill_name='ore', chest_name='copper_ore')
    _gs(db, 'A', 'target_items', skill_name='ore', chest_name='iron_ore')
    _gs(db, 'A', 'target_items', skill_name='gems', chest_name='ruby')
    _res(db, 'A', 'target_items', 'ore', 'copper_ore')
    _res(db, 'A', 'target_items', 'ore', 'iron_ore')
    _res(db, 'A', 'target_items', 'gems', 'ruby')

    counts = db.reset_stats_report_subcategory('A', 'target_items', [{'subcategory': 'ore'}])

    assert counts == {
        'stats_report_results': 2,
        'stats_report_gearsets': 2,
        'stats_report_stale_scopes': 2,
    }
    assert _gs_rows(db, 'A') == [('target_items', 'gems', 'ruby')]
    assert _res_rows(db, 'A') == [('target_items', 'gems', 'ruby')]


def test_reset_target_single_item_leaf_narrows_within_group():
    db = _make_db()
    _gs(db, 'A', 'target_items', skill_name='ore', chest_name='copper_ore')
    _gs(db, 'A', 'target_items', skill_name='ore', chest_name='iron_ore')
    _res(db, 'A', 'target_items', 'ore', 'copper_ore')
    _res(db, 'A', 'target_items', 'ore', 'iron_ore')

    counts = db.reset_stats_report_subcategory(
        'A', 'target_items', [{'subcategory': 'ore', 'leaf': 'copper_ore'}])

    assert counts == {
        'stats_report_results': 1,
        'stats_report_gearsets': 1,
        'stats_report_stale_scopes': 1,
    }
    # iron_ore survives; only copper_ore is gone
    assert _gs_rows(db, 'A') == [('target_items', 'ore', 'iron_ore')]
    assert _res_rows(db, 'A') == [('target_items', 'ore', 'iron_ore')]


# ---------------------------------------------------------------------------
# new_items -> kind lives in skill_name
# ---------------------------------------------------------------------------

def test_reset_new_items_kind():
    db = _make_db()
    _gs(db, 'A', 'new_items', skill_name='gear')
    _gs(db, 'A', 'new_items', skill_name='tools')
    _res(db, 'A', 'new_items', 'gear', 'Craft boots')
    _res(db, 'A', 'new_items', 'tools', 'Craft axe')

    db.reset_stats_report_subcategory('A', 'new_items', [{'subcategory': 'gear'}])

    assert _gs_rows(db, 'A') == [('new_items', 'tools', None)]
    assert _res_rows(db, 'A') == [('new_items', 'tools', 'Craft axe')]


# ---------------------------------------------------------------------------
# multi-scope + isolation + validation
# ---------------------------------------------------------------------------

def test_reset_multi_scope_bucket_removes_all_listed_skills():
    db = _make_db()
    for sk in ('Mining', 'Fishing', 'Cooking'):
        _gs(db, 'A', 'xp', skill_name=sk)
        _res(db, 'A', 'xp', sk.lower(), f'{sk} act')

    counts = db.reset_stats_report_subcategory(
        'A', 'xp', [{'subcategory': 'mining'}, {'subcategory': 'fishing'}])

    assert counts['stats_report_gearsets'] == 2
    assert _gs_rows(db, 'A') == [('xp', 'Cooking', None)]


def test_reset_does_not_touch_other_session():
    db = _make_db()
    _gs(db, 'A', 'xp', skill_name='Mining')
    _gs(db, 'B', 'xp', skill_name='Mining')
    _res(db, 'B', 'xp', 'mining', 'Mine coal')

    db.reset_stats_report_subcategory('A', 'xp', [{'subcategory': 'mining'}])

    assert _gs_rows(db, 'A') == []
    assert _gs_rows(db, 'B') == [('xp', 'Mining', None)]
    assert _res_rows(db, 'B') == [('xp', 'mining', 'Mine coal')]


def test_reset_unknown_category_raises():
    db = _make_db()
    _gs(db, 'A', 'xp', skill_name='Mining')
    with pytest.raises(ValueError):
        db.reset_stats_report_subcategory('A', 'bogus', [{'subcategory': 'mining'}])
    assert _gs_rows(db, 'A') == [('xp', 'Mining', None)]


def test_reset_empty_or_blank_scopes_is_noop():
    db = _make_db()
    _gs(db, 'A', 'xp', skill_name='Mining')
    assert db.reset_stats_report_subcategory('A', 'xp', []) == {
        'stats_report_results': 0,
        'stats_report_gearsets': 0,
        'stats_report_stale_scopes': 0,
    }
    # a blank subcategory string is skipped, not treated as "match everything"
    db.reset_stats_report_subcategory('A', 'xp', [{'subcategory': '   '}])
    assert _gs_rows(db, 'A') == [('xp', 'Mining', None)]
