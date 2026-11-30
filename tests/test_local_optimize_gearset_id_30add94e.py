"""Regression test for bug 30add94e symptom #1 — gear optimizer "stuck
optimizing, gears generated but not shown until a manual press".

Root cause: DatabaseManager.save_gear_set UPSERTS optimized gearsets BY NAME, so
re-optimizing the same activity reuses the SAME gearset id. The frontend's
completion detection (OptimizeButton.startPollingForGearset) only fires
_handleOptimizationResult for a gearset id it did NOT already know — so a reused
id was never detected. The local (Pyodide) path now reads the saved gearset id
returned by /api/optimize-gearset/local-result (which surfaces
save_gear_set()'s return) and renders it directly instead of relying on the
"new id" poll.

These tests pin the two invariants the fix depends on:
  1. save_gear_set upserts by name (same name -> same id) — this is exactly why
     the "new id" poll detection failed and why we must render by known id.
  2. save_gear_set returns a dict carrying 'id' and 'name' so the endpoint can
     hand the id to the browser.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

from ui.database import DatabaseManager


def test_save_gear_set_upserts_by_name_reusing_id():
    """Re-optimizing (same generated name) reuses the same gearset id."""
    db = DatabaseManager(':memory:')
    first = db.save_gear_set(
        session_uuid='s1', name='Best XP - Mining',
        slots_json={'head': {'itemId': 'a'}}, is_optimized=True, export_string='x',
    )
    second = db.save_gear_set(
        session_uuid='s1', name='Best XP - Mining',
        slots_json={'head': {'itemId': 'b'}}, is_optimized=True, export_string='y',
    )
    assert isinstance(first, dict) and isinstance(second, dict)
    assert first['id'] == second['id']              # same name -> reused id
    # And the update actually took effect (not a silent no-op).
    assert second['slots_json']['head']['itemId'] == 'b'


def test_save_gear_set_return_carries_id_and_name():
    """The return value exposes the fields the local-result endpoint forwards."""
    db = DatabaseManager(':memory:')
    saved = db.save_gear_set(
        session_uuid='s1', name='Best Coins - Fishing',
        slots_json={'neck': {'itemId': 'z'}}, is_optimized=True, export_string='e',
    )
    assert isinstance(saved, dict)
    assert saved.get('id')                          # non-empty id present
    assert saved.get('name') == 'Best Coins - Fishing'


def test_distinct_names_get_distinct_ids():
    """Sanity: different gearset names are independent rows/ids."""
    db = DatabaseManager(':memory:')
    a = db.save_gear_set(session_uuid='s1', name='Best XP - Mining',
                         slots_json={}, is_optimized=True, export_string='')
    b = db.save_gear_set(session_uuid='s1', name='Best XP - Fishing',
                         slots_json={}, is_optimized=True, export_string='')
    assert a['id'] != b['id']


if __name__ == '__main__':
    sys.exit(pytest.main([__file__, '-v']))
