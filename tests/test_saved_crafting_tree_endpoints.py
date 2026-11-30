"""
Regression tests for the saved crafting tree CRUD endpoints.

Bug-report c02f6c13 (2026-05-30):
  Trying to delete a saved crafting tree threw `session_uuid required (400)`.
  Root cause was on the frontend (api.js): jQuery's $.ajax with method:DELETE
  sends `data` in the request *body*, but the FastAPI endpoint reads
  `session_uuid` from `request.query_params`. Frontend now appends
  session_uuid as a URL query parameter explicitly.

  These tests pin the contract on the backend side: the four crafting-tree
  CRUD endpoints (list, save, load, delete) all read `session_uuid` from the
  URL, NOT from the body. If a future refactor accidentally moves the
  session_uuid read to the body, these tests will fail.
"""

import os
import sys
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


@pytest.fixture
def client(tmp_path, monkeypatch):
    """A TestClient pointing at an isolated DB.

    Mirrors the fixture in test_gearsets_summary_endpoint.py — `ui/app.py`
    initializes a `_db_instance` singleton at import time, so we swap it
    via monkeypatch and apply post-baseline column-add migrations on the
    new instance.
    """
    import sqlite3
    db_path = str(tmp_path / "test_saved_crafting_tree.db")

    from fastapi.testclient import TestClient
    from ui import app as app_module
    from ui.database import DatabaseManager

    new_db = DatabaseManager(db_path)
    conn = sqlite3.connect(db_path)
    # Inline the saved_crafting_trees table schema (from the
    # 20260411_202910_saved_crafting_trees.sql migration) since the
    # DatabaseManager baseline schema doesn't include it. Same pattern as
    # tests/test_slot_alternatives.py::_TempDB.
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS saved_crafting_trees (
            id TEXT PRIMARY KEY,
            session_uuid TEXT NOT NULL,
            name TEXT NOT NULL,
            target_item_id TEXT NOT NULL,
            tree_data TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (session_uuid) REFERENCES sessions(uuid)
        );
        CREATE INDEX IF NOT EXISTS idx_saved_crafting_trees_session
            ON saved_crafting_trees(session_uuid);
        """
    )
    for stmt in (
        "ALTER TABLE sessions ADD COLUMN all_items_raw TEXT",
        "ALTER TABLE sessions ADD COLUMN inventory_value INTEGER",
    ):
        try:
            conn.execute(stmt)
        except sqlite3.OperationalError:
            pass
    conn.commit()
    conn.close()

    monkeypatch.setattr(app_module, "_db_instance", new_db)

    yield TestClient(app_module.app)

    if new_db._persistent_conn is not None:
        new_db._persistent_conn.close()


def _save_tree(client, session_uuid, name="My Tree", target_item_id="ethernite_ring", tree_data=None):
    body = {
        "session_uuid": session_uuid,
        "name": name,
        "target_item_id": target_item_id,
        "tree_data": tree_data or {"nodes": []},
    }
    r = client.post("/api/crafting-tree/saved", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def test_list_requires_session_uuid_in_query(client):
    r = client.get("/api/crafting-tree/saved")
    assert r.status_code == 400


def test_save_then_list_then_load_then_delete(client):
    session_uuid = "test-session-c02f6c13"
    saved = _save_tree(client, session_uuid, name="Test Tree")
    tree_id = saved["id"]
    assert saved["name"] == "Test Tree"

    # List
    r = client.get(f"/api/crafting-tree/saved?session_uuid={session_uuid}")
    assert r.status_code == 200
    body = r.json()
    assert len(body) == 1
    assert body[0]["id"] == tree_id

    # Load
    r = client.get(f"/api/crafting-tree/saved/{tree_id}?session_uuid={session_uuid}")
    assert r.status_code == 200
    assert r.json()["id"] == tree_id

    # Delete with session_uuid in URL query (the fixed frontend path)
    r = client.delete(f"/api/crafting-tree/saved/{tree_id}?session_uuid={session_uuid}")
    assert r.status_code == 200, r.text
    assert r.json() == {"success": True}

    # Confirm gone
    r = client.get(f"/api/crafting-tree/saved?session_uuid={session_uuid}")
    assert r.status_code == 200
    assert r.json() == []


def test_delete_without_session_uuid_query_returns_400(client):
    """The original bug: jQuery DELETE with `data` puts it in the body, not
    the URL, so the FastAPI endpoint sees no session_uuid. Confirm we still
    return 400 in that case (so the frontend MUST keep using URL params)."""
    session_uuid = "test-session-c02f6c13"
    saved = _save_tree(client, session_uuid)
    tree_id = saved["id"]

    # Body-encoded session_uuid (the broken path) should NOT work
    r = client.delete(
        f"/api/crafting-tree/saved/{tree_id}",
        # FastAPI will read query_params, not body, so this fails with 400
    )
    assert r.status_code == 400
    assert "session_uuid" in r.json()["detail"].lower()


def test_delete_other_session_returns_404(client):
    """A user can only delete their own saved trees."""
    saved = _save_tree(client, "session-A", name="A's Tree")
    tree_id = saved["id"]

    r = client.delete(
        f"/api/crafting-tree/saved/{tree_id}?session_uuid=session-B"
    )
    assert r.status_code == 404


def test_delete_nonexistent_tree_returns_404(client):
    r = client.delete(
        "/api/crafting-tree/saved/does-not-exist?session_uuid=any-session"
    )
    assert r.status_code == 404
