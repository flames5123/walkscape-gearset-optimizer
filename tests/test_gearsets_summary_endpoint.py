#!/usr/bin/env python3
"""
Tests for the gearsets summary mode + per-id endpoint.

Performance fix from bug-report de07755c (2026-05-17):
  - GET /api/session/{uuid}/gearsets?summary=true omits the heavy
    `slots_json` and `export_string` fields so the gear-set list page-load
    is fast even when a user has 200+ saved gearsets.
  - GET /api/session/{uuid}/gearsets/{id} returns a single gearset's full
    payload, used by the frontend to lazy-load on first use.

These tests exercise the FastAPI route handlers directly through a
TestClient so we cover the request/response shape, not just the DB layer.
"""

import os
import sys
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


@pytest.fixture
def client(tmp_path, monkeypatch):
    """A TestClient pointing at an isolated DB.

    `ui/app.py` hardcodes DATABASE_PATH and initializes a `_db_instance`
    singleton at import time, so we can't redirect with an env var. Instead
    we swap the singleton out via monkeypatch and apply the post-baseline
    column-add migrations on the new instance's persistent connection
    (mirrors `tests/test_slot_alternatives.py::_TempDB`).
    """
    import sqlite3
    db_path = str(tmp_path / "test_summary.db")

    from fastapi.testclient import TestClient
    from ui import app as app_module
    from ui.database import DatabaseManager

    # Build a fresh DB at our temp path.
    new_db = DatabaseManager(db_path)
    # The baseline schema in DatabaseManager._init_db_with_conn doesn't
    # include `all_items_raw` / `inventory_value` (added by later
    # migrations). get_session() SELECTs them, so add them inline. For
    # file-based DBs `_persistent_conn` is None — each call opens a new
    # connection — so we patch the file directly via a one-shot connection.
    conn = sqlite3.connect(db_path)
    for stmt in (
        "ALTER TABLE sessions ADD COLUMN all_items_raw TEXT",
        "ALTER TABLE sessions ADD COLUMN inventory_value INTEGER",
    ):
        try:
            conn.execute(stmt)
        except sqlite3.OperationalError:
            pass  # column may already exist on a future baseline
    conn.commit()
    conn.close()

    monkeypatch.setattr(app_module, "_db_instance", new_db)

    yield TestClient(app_module.app)

    if new_db._persistent_conn is not None:
        new_db._persistent_conn.close()


def _post_gearset(client, uuid, name, slots):
    r = client.post(f"/api/session/{uuid}/gearsets", json={"name": name, "slots": slots})
    assert r.status_code == 200, r.text
    return r.json()


def test_default_list_includes_slots_json(client):
    uuid = "test-default"
    _post_gearset(client, uuid, "Set A", {"head": {"itemId": "meltdown_mask"}})

    r = client.get(f"/api/session/{uuid}/gearsets")
    assert r.status_code == 200
    body = r.json()
    assert len(body) == 1
    assert "slots_json" in body[0]
    assert body[0]["slots_json"], "default slots_json should be populated"
    assert body[0]["name"] == "Set A"


def test_summary_mode_omits_heavy_fields(client):
    uuid = "test-summary"
    _post_gearset(client, uuid, "Set X", {"head": {"itemId": "mining_helmet"}})
    _post_gearset(client, uuid, "Set Y", {"cape": {"itemId": "leaf_cape"}})

    r = client.get(f"/api/session/{uuid}/gearsets?summary=true")
    assert r.status_code == 200
    body = r.json()
    assert len(body) == 2

    for entry in body:
        assert "slots_json" not in entry, (
            f"summary mode must NOT return slots_json, got keys={list(entry.keys())}"
        )
        assert "export_string" not in entry, (
            f"summary mode must NOT return export_string, got keys={list(entry.keys())}"
        )
        # But the metadata MUST be present
        for required in ("id", "session_uuid", "name", "is_optimized", "created_at", "updated_at"):
            assert required in entry, f"summary entry missing field {required!r}: {entry}"


def test_summary_mode_size_savings(client):
    """Quantitative check: summary response is dramatically smaller than full."""
    uuid = "test-size"
    big_slots = {f"slot_{i}": {"itemId": f"item_{i}", "quality": "Perfect", "padding": "x" * 200}
                 for i in range(15)}
    for n in range(20):
        _post_gearset(client, uuid, f"Big set {n}", big_slots)

    r_full = client.get(f"/api/session/{uuid}/gearsets")
    r_summary = client.get(f"/api/session/{uuid}/gearsets?summary=true")
    assert r_full.status_code == 200
    assert r_summary.status_code == 200

    full_size = len(r_full.content)
    summary_size = len(r_summary.content)
    # Summary should be at least 10x smaller for this shape
    assert summary_size * 10 < full_size, (
        f"summary={summary_size}b should be <10% of full={full_size}b"
    )


def test_per_id_endpoint_returns_full_payload(client):
    uuid = "test-perid"
    created = _post_gearset(client, uuid, "Specific Set",
                             {"head": {"itemId": "treasure_hunter_hat"}, "cape": {"itemId": "cape_of_achiever"}})
    gs_id = created["id"]

    r = client.get(f"/api/session/{uuid}/gearsets/{gs_id}")
    assert r.status_code == 200
    body = r.json()
    assert body["id"] == gs_id
    assert body["name"] == "Specific Set"
    assert "slots_json" in body and body["slots_json"], "per-id endpoint must populate slots_json"
    assert body["slots_json"]["head"]["itemId"] == "treasure_hunter_hat"


def test_per_id_endpoint_404_on_unknown_gearset(client):
    uuid = "test-404gs"
    _post_gearset(client, uuid, "Existing", {"head": {"itemId": "mining_helmet"}})

    r = client.get(f"/api/session/{uuid}/gearsets/00000000-0000-0000-0000-000000000000")
    assert r.status_code == 404


def test_per_id_endpoint_404_on_unknown_session(client):
    # Don't create the session at all.
    r = client.get("/api/session/never-existed/gearsets/some-id")
    assert r.status_code == 404


def test_default_list_unchanged_for_existing_clients(client):
    """Backwards-compat: clients that don't pass ?summary still get the full payload."""
    uuid = "test-compat"
    _post_gearset(client, uuid, "Compat Set",
                   {"head": {"itemId": "meltdown_mask"}, "ring1": {"itemId": "old_silver_ring"}})

    r = client.get(f"/api/session/{uuid}/gearsets")
    assert r.status_code == 200
    body = r.json()
    assert len(body) == 1
    entry = body[0]
    # All the original fields must still be there
    for required in ("id", "session_uuid", "name", "slots_json", "is_optimized", "created_at", "updated_at"):
        assert required in entry, f"default response regression: missing {required!r}"
    # export_string is optional — present when the gearset was saved with one
    assert entry["slots_json"]["head"]["itemId"] == "meltdown_mask"


def test_limit_caps_returned_results(client):
    """`?limit=N` should return at most N gearsets, ordered by updated_at DESC."""
    uuid = "test-limit"
    # Insert 8 gearsets in a known order. updated_at is set on insert, so the
    # ones inserted later sort first (DESC).
    for i in range(8):
        _post_gearset(client, uuid, f"Set {i:02d}", {"head": {"itemId": f"item_{i}"}})

    r = client.get(f"/api/session/{uuid}/gearsets?summary=true&limit=3")
    assert r.status_code == 200
    body = r.json()
    assert len(body) == 3
    # Most-recent first — the last 3 we inserted
    names = [gs["name"] for gs in body]
    assert names == ["Set 07", "Set 06", "Set 05"], f"unexpected order: {names}"


def test_limit_zero_or_missing_returns_all(client):
    """`limit=0` and missing limit both behave like 'no cap'."""
    uuid = "test-limit-none"
    for i in range(5):
        _post_gearset(client, uuid, f"Set {i}", {"head": {"itemId": "x"}})

    # No param
    r1 = client.get(f"/api/session/{uuid}/gearsets?summary=true")
    assert r1.status_code == 200
    assert len(r1.json()) == 5
    # limit=0 explicitly
    r2 = client.get(f"/api/session/{uuid}/gearsets?summary=true&limit=0")
    assert r2.status_code == 200
    assert len(r2.json()) == 5


def test_x_total_count_header_set_correctly(client):
    """X-Total-Count must always reflect the full saved-gearset count, even
    when `limit` truncates the response body."""
    uuid = "test-totalcount"
    for i in range(7):
        _post_gearset(client, uuid, f"Set {i}", {"head": {"itemId": "x"}})

    r_full = client.get(f"/api/session/{uuid}/gearsets?summary=true")
    assert r_full.status_code == 200
    assert r_full.headers.get("X-Total-Count") == "7"
    assert len(r_full.json()) == 7

    r_paginated = client.get(f"/api/session/{uuid}/gearsets?summary=true&limit=3")
    assert r_paginated.status_code == 200
    # The header reports the total, not the page size
    assert r_paginated.headers.get("X-Total-Count") == "7"
    # But the body is truncated
    assert len(r_paginated.json()) == 3


def test_offset_pagination(client):
    """`offset` skips the first N rows in the order. Used by potential future
    'page 2' UI, but the contract should be defended now."""
    uuid = "test-offset"
    for i in range(6):
        _post_gearset(client, uuid, f"Set {i:02d}", {"head": {"itemId": "x"}})

    r1 = client.get(f"/api/session/{uuid}/gearsets?summary=true&limit=3&offset=0")
    r2 = client.get(f"/api/session/{uuid}/gearsets?summary=true&limit=3&offset=3")
    assert r1.status_code == 200 and r2.status_code == 200
    names1 = [gs["name"] for gs in r1.json()]
    names2 = [gs["name"] for gs in r2.json()]
    assert names1 == ["Set 05", "Set 04", "Set 03"]
    assert names2 == ["Set 02", "Set 01", "Set 00"]
    # No overlap between pages
    assert set(names1).isdisjoint(set(names2))


def test_count_zero_for_unknown_session(client):
    """Empty session -> 0 total count, empty list."""
    r = client.get("/api/session/never-existed-session/gearsets?summary=true&limit=50")
    assert r.status_code == 200
    assert r.headers.get("X-Total-Count") == "0"
    assert r.json() == []


def test_select_existing_lazy_fetch_contract_76f604c8(client):
    """Regression for bug 76f604c8: "'Select existing' gear set button on the
    crafting tree optimizer has stopped working."

    Root cause was frontend: the gearset picker fed the SUMMARY-mode list entry
    (no slots_json, no export_string) straight to its onSelect callback. The
    crafting-tree node select callback gates on `export_string` then `slots`,
    so with BOTH undefined `pinnedSlots` stayed null and picking a gearset was
    a silent no-op — the same symptom as bonez565 424b34f7, resurfaced through
    the lazy-load code path. The fix makes the picker resolve the full payload
    via store._ensureGearSetFull(id) -> GET /gearsets/{id} before calling
    onSelect.

    This test defends the backend half of that contract: the exact id shown in
    the summary list MUST be resolvable to a payload that carries slots_json,
    so the frontend lazy-fetch has something usable to hand to onSelect. If a
    future change drops slots_json from the per-id endpoint, "Select Existing"
    silently breaks again.
    """
    uuid = "test-select-existing-76f604c8"
    created = _post_gearset(
        client, uuid, "Materials per perfect",
        {"ring1": {"itemId": "silver_ruby_ring"}, "head": {"itemId": "treasure_hunter_hat"}},
    )
    gs_id = created["id"]

    # 1) Summary list (what the picker renders) omits the heavy fields — this
    #    is precisely why the naive stub was unusable.
    summary = client.get(f"/api/session/{uuid}/gearsets?summary=true")
    assert summary.status_code == 200
    entry = next(g for g in summary.json() if g["id"] == gs_id)
    assert "slots_json" not in entry and "export_string" not in entry

    # 2) The lazy-fetch the picker now performs MUST resolve usable slots for
    #    that same id, so onSelect receives non-empty pinnedSlots.
    full = client.get(f"/api/session/{uuid}/gearsets/{gs_id}")
    assert full.status_code == 200
    body = full.json()
    assert body["slots_json"], "lazy-fetch must return non-empty slots_json"
    assert body["slots_json"]["ring1"]["itemId"] == "silver_ruby_ring"
