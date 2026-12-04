#!/usr/bin/env python3
"""
Tests for the static-API ETag / 304 conditional-GET fix.

The static-ish endpoints (/api/items, /api/skills, /api/activities,
/api/recipes, /api/locations, /api/services, /api/catalog,
/api/item-sources, /api/item-finding-categories) all return data that
is fully determined by DATA_VERSION. Before this fix they set ETag
headers but never honored If-None-Match — every page load on mobile
ate ~1 second per endpoint. This suite pins the new behavior.
"""

import os
import sys
import sqlite3
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


@pytest.fixture
def client(tmp_path, monkeypatch):
    """Same fixture pattern as test_gearsets_summary_endpoint.py — patches the
    singleton DatabaseManager so we don't pollute the real sessions.db."""
    db_path = str(tmp_path / "test_cache.db")

    from fastapi.testclient import TestClient
    from ui import app as app_module
    from ui.database import DatabaseManager

    new_db = DatabaseManager(db_path)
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
    yield TestClient(app_module.app)
    if new_db._persistent_conn is not None:
        new_db._persistent_conn.close()


# Endpoints that should all be cacheable by DATA_VERSION (no per-session content).
# Note: /api/activities weights level-based drop rates by the caller's session
# skills, so it is tested separately below for private + skill-hashed ETag.
STATIC_ENDPOINTS = [
    ("/api/items", "items"),
    ("/api/catalog", "catalog"),
    ("/api/skills", "skills"),
    ("/api/locations", "locations"),
    ("/api/recipes", "recipes"),
    ("/api/services", "services"),
    ("/api/item-sources", "item-sources"),
    ("/api/item-finding-categories", "item-finding-categories"),
]


@pytest.mark.parametrize("endpoint,etag_prefix", STATIC_ENDPOINTS)
def test_endpoint_sets_etag_and_cache_control(client, endpoint, etag_prefix):
    """Every static endpoint must set an ETag with the right prefix and a
    sensible Cache-Control header on first hit."""
    r = client.get(endpoint)
    assert r.status_code == 200, f"{endpoint} returned {r.status_code}"
    etag = r.headers.get("ETag", "")
    assert etag.startswith(f'"{etag_prefix}-'), (
        f"{endpoint} ETag should start with {etag_prefix!r}-: {etag!r}"
    )
    assert etag.endswith('"'), f"{endpoint} ETag should be a quoted string: {etag!r}"
    cache_control = r.headers.get("Cache-Control", "")
    assert "max-age=" in cache_control, (
        f"{endpoint} Cache-Control should include max-age=: {cache_control!r}"
    )
    assert "must-revalidate" in cache_control, (
        f"{endpoint} Cache-Control should include must-revalidate: {cache_control!r}"
    )
    assert "public" in cache_control, (
        f"{endpoint} Cache-Control should include public: {cache_control!r}"
    )


@pytest.mark.parametrize("endpoint,etag_prefix", STATIC_ENDPOINTS)
def test_endpoint_returns_304_on_matching_etag(client, endpoint, etag_prefix):
    """If-None-Match equal to the server's ETag → 304 with empty body."""
    r1 = client.get(endpoint)
    assert r1.status_code == 200
    etag = r1.headers["ETag"]

    r2 = client.get(endpoint, headers={"If-None-Match": etag})
    assert r2.status_code == 304, (
        f"{endpoint} should return 304 when If-None-Match matches; got {r2.status_code}"
    )
    # 304 must have no body
    assert r2.content in (b"", b"null", b"{}"), (
        f"{endpoint} 304 response should have no body, got {r2.content[:80]!r}"
    )
    # ETag should still come back so the client keeps using it
    assert r2.headers.get("ETag") == etag


@pytest.mark.parametrize("endpoint,etag_prefix", STATIC_ENDPOINTS)
def test_endpoint_returns_200_on_mismatched_etag(client, endpoint, etag_prefix):
    """If-None-Match with a stale ETag → 200 + full body + new ETag."""
    r = client.get(endpoint, headers={"If-None-Match": '"stale-etag-from-old-deploy"'})
    assert r.status_code == 200
    assert r.headers.get("ETag", "").startswith(f'"{etag_prefix}-')
    # Body should be the actual data, not empty
    body = r.json()
    assert body  # truthy — dict or list with content


@pytest.mark.parametrize("endpoint,_etag_prefix", STATIC_ENDPOINTS)
def test_endpoint_no_if_none_match_returns_full(client, endpoint, _etag_prefix):
    """Sanity: a request with no If-None-Match header always returns 200."""
    r = client.get(endpoint)
    assert r.status_code == 200
    assert r.json()


def test_activities_private_cache_and_skill_hashed_etag(client):
    """/api/activities personalizes level-based drop rates using session skills,
    so it MUST be cached `private` (never `public`) with an ETag that changes
    when the session's skills change."""
    from ui import app as app_module

    r1 = client.get("/api/activities")
    assert r1.status_code == 200
    etag1 = r1.headers.get("ETag", "")
    cc = r1.headers.get("Cache-Control", "")
    assert etag1.startswith('"activities-') and etag1.endswith('"')
    assert "private" in cc and "public" not in cc
    assert "must-revalidate" in cc
    assert "Cookie" in r1.headers.get("Vary", "")

    # Unchanged skills → 304
    r2 = client.get("/api/activities", headers={"If-None-Match": etag1})
    assert r2.status_code == 304
    assert r2.headers.get("ETag") == etag1
    assert "private" in r2.headers.get("Cache-Control", "")

    # Update this session's skills → ETag changes, matching old ETag gets 200
    sid = r1.cookies.get("session_uuid")
    assert sid
    db = app_module.get_db()
    db.create_session(sid)
    db.update_character_config(
        sid,
        {"name": "Skilled", "skills": {"mining": 99, "fishing": 99}},
    )
    r3 = client.get("/api/activities", headers={"If-None-Match": etag1})
    assert r3.status_code == 200
    etag3 = r3.headers.get("ETag", "")
    assert etag3 != etag1
    assert etag3.startswith('"activities-')

    # Matching new ETag → 304
    r4 = client.get("/api/activities", headers={"If-None-Match": etag3})
    assert r4.status_code == 304
    assert r4.headers.get("ETag") == etag3  # truthy
