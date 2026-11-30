"""Regression tests for bug ab246eaa (2026-06-25).

Report: "Trying to optimize locally gives a 403 error, and then after that I
get a 'optimizer already running' error until I wait for the phantom optimizer
to time out."

Root cause: POST /api/optimize-gearset pre-recorded a server-side
active_optimizations row (with pid=None) BEFORE the run_local handshake branch.
A local (Pyodide) run is executed in the browser and only persists via
/api/optimize-gearset/local-result, which clears the row on success. But ANY
failure of that browser->local-result round trip (the feature-gate 403, a
Pyodide crash, a closed tab, a dropped request) orphaned the row. Because the
row's pid is None, is_optimization_active() cannot reap it via its os.kill
liveness check -- only via the 180s safety-net timeout. So every subsequent
optimize attempt returned 429 "An optimization is already running" for a full
3 minutes.

Fix: only record the active optimization on the server-side background path
(after the run_local branch returns). A local run never creates a server-side
row, so a failed local-result can no longer block retries.

These tests drive the real FastAPI endpoint through a TestClient with an
isolated DB. `_build_worker_request_data` and `run_optimization_background`
are stubbed so we exercise the endpoint's control flow, not worker internals.
"""

import os
import sys
import sqlite3
import uuid

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


@pytest.fixture
def env(tmp_path, monkeypatch):
    """TestClient + isolated DB, mirroring tests/test_gearsets_summary_endpoint.py."""
    from fastapi.testclient import TestClient
    from ui import app as app_module
    from ui.database import DatabaseManager

    db_path = str(tmp_path / "test_ab246eaa.db")
    new_db = DatabaseManager(db_path)

    # Baseline schema predates these columns; get_session() SELECTs them.
    conn = sqlite3.connect(db_path)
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

    # Isolate the endpoint's control flow from worker internals.
    monkeypatch.setattr(
        app_module, "_build_worker_request_data",
        lambda *a, **k: {"stub": True},
    )
    # No-op so the server-side background task neither spawns a subprocess nor
    # clears the active_optimizations row (lets us assert the row was created).
    monkeypatch.setattr(
        app_module, "run_optimization_background",
        lambda *a, **k: None,
    )

    client = TestClient(app_module.app)
    yield client, new_db

    if new_db._persistent_conn is not None:
        new_db._persistent_conn.close()


def _seed_session(db):
    sid = str(uuid.uuid4())
    db.create_session(sid)
    # A non-empty character_config avoids the NO_CHARACTER 400 branch.
    db.update_character_config(sid, {"name": "Tester", "skills": {"mining": 10}})
    return sid


def _optimize(client, sid, run_local):
    return client.post(
        "/api/optimize-gearset",
        json={"type": "recipe", "id": "copper_bar", "run_local": run_local},
        cookies={"session_uuid": sid},
    )


def test_run_local_handshake_does_not_record_active_optimization(env):
    """THE BUG: a local-run handshake must not leave a server-side active row.

    If it did, any failed browser->local-result round trip would orphan a
    pid-less row and block retries with 429 for 3 minutes.
    """
    client, db = env
    sid = _seed_session(db)

    resp = _optimize(client, sid, run_local=True)

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body.get("run_local") is True, body
    # The crux: no phantom active optimization left behind.
    assert db.is_optimization_active(sid) is False, (
        "run_local handshake must NOT record a server-side active optimization"
    )


def test_run_local_failure_does_not_block_immediate_retry(env):
    """After a local run whose result never comes back (simulated by simply not

    POSTing to local-result), the next optimize must succeed immediately
    rather than 429 'optimizer already running'.
    """
    client, db = env
    sid = _seed_session(db)

    first = _optimize(client, sid, run_local=True)
    assert first.status_code == 200, first.text
    # Browser run "fails" -> no local-result POST. Retry must not be blocked.
    second = _optimize(client, sid, run_local=True)
    assert second.status_code == 200, second.text
    assert second.json().get("run_local") is True


def test_server_path_still_records_active_optimization(env):
    """Guard: the server-side (non-local) path must still pre-record the active

    optimization so the SSE event endpoint doesn't race ahead of the worker.
    """
    client, db = env
    sid = _seed_session(db)

    resp = _optimize(client, sid, run_local=False)

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert "run_local" not in body, body
    # run_optimization_background is a no-op here, so a recorded row persists.
    assert db.is_optimization_active(sid) is True, (
        "server-side path must record an active optimization before the worker runs"
    )
