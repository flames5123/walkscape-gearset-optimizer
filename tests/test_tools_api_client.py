"""Tests for util/scrapers/tools_api_client.py.

Hermetic: every test either stubs the HTTP layer via a fake session or
points cache_dir at a test fixture directory. Nothing hits the network.
"""

from __future__ import annotations

import json
import os
import sys
import threading
import time
from pathlib import Path
from unittest import mock

import pytest

# Ensure repo root is on sys.path for `util.*` imports
REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from util.scrapers.tools_api_client import (
    AuthenticationError,
    MissingAPIKeyError,
    NotFoundError,
    RateLimitError,
    ToolsAPIClient,
    ToolsAPIError,
    _TokenBucket,
)


FIXTURES = REPO_ROOT / 'tests' / 'fixtures' / 'tools_api'


# ────────────────────────────────────────────────────────────────────────
# Helpers
# ────────────────────────────────────────────────────────────────────────

class FakeResponse:
    def __init__(self, status_code: int, payload, headers=None):
        self.status_code = status_code
        self._payload = payload
        self.headers = headers or {}
        self.text = json.dumps(payload) if isinstance(payload, (dict, list)) else str(payload)

    def json(self):
        if isinstance(self._payload, (dict, list)):
            return self._payload
        raise ValueError('not JSON')


class FakeSession:
    """Drop-in replacement for requests.Session with a scripted response list."""

    def __init__(self, responses):
        # responses: list of (status_code, payload, headers) tuples, or a single
        # response repeated, or a callable(url)->FakeResponse
        self.responses = list(responses) if isinstance(responses, list) else responses
        self.headers = {}
        self.calls = []

    def get(self, url, timeout=None):
        self.calls.append(url)
        if callable(self.responses):
            return self.responses(url)
        if not self.responses:
            raise AssertionError(f'Unexpected extra request to {url}')
        status, payload, headers = self.responses.pop(0)
        return FakeResponse(status, payload, headers=headers)


@pytest.fixture
def tmp_cache(tmp_path):
    """Throwaway cache dir."""
    cache = tmp_path / 'cache'
    cache.mkdir()
    return cache


@pytest.fixture
def base_client(tmp_cache):
    """A client that hits a FakeSession returning a simple list."""
    session = FakeSession([
        (200, [{'id': 'a', 'name': 'A'}, {'id': 'b', 'name': 'B'}], {}),
    ])
    return ToolsAPIClient(
        api_key='test-key',
        cache_dir=tmp_cache,
        max_requests_per_minute=10_000,
        session=session,
    ), session


# ────────────────────────────────────────────────────────────────────────
# Key loading
# ────────────────────────────────────────────────────────────────────────

class TestKeyLoading:
    def test_explicit_key_takes_priority(self, tmp_cache):
        client = ToolsAPIClient(api_key='  key-from-arg  ', cache_dir=tmp_cache)
        assert client.api_key == 'key-from-arg'

    def test_env_var_used_when_no_explicit(self, tmp_cache, monkeypatch):
        monkeypatch.setenv('WALKSCAPE_TOOLS_API_KEY', 'env-key')
        client = ToolsAPIClient(cache_dir=tmp_cache, key_file=Path('/nonexistent'))
        assert client.api_key == 'env-key'

    def test_key_file_used_when_no_env(self, tmp_path, monkeypatch):
        monkeypatch.delenv('WALKSCAPE_TOOLS_API_KEY', raising=False)
        key_file = tmp_path / 'keyfile'
        key_file.write_text('file-key-abc\n')
        client = ToolsAPIClient(cache_dir=tmp_path / 'c', key_file=key_file)
        assert client.api_key == 'file-key-abc'

    def test_missing_key_raises(self, tmp_path, monkeypatch):
        monkeypatch.delenv('WALKSCAPE_TOOLS_API_KEY', raising=False)
        with pytest.raises(MissingAPIKeyError):
            ToolsAPIClient(
                cache_dir=tmp_path,
                key_file=tmp_path / 'nope_does_not_exist',
            )

    def test_auth_header_set_on_session(self, tmp_cache):
        client = ToolsAPIClient(api_key='xyz', cache_dir=tmp_cache)
        assert client._session.headers['Authorization'] == 'Bearer xyz'


# ────────────────────────────────────────────────────────────────────────
# Endpoint validation
# ────────────────────────────────────────────────────────────────────────

class TestEndpointValidation:
    def test_unknown_endpoint_rejected(self, base_client):
        client, _ = base_client
        with pytest.raises(ValueError, match='Unknown endpoint'):
            client.list('not_a_real_endpoint')

    def test_known_endpoints_include_core_entities(self, base_client):
        client, _ = base_client
        for name in ('services', 'locations', 'items', 'activities',
                     'pets', 'routes', 'shops', 'recipes'):
            assert name in client.LIST_ENDPOINTS


# ────────────────────────────────────────────────────────────────────────
# Caching
# ────────────────────────────────────────────────────────────────────────

class TestCaching:
    def test_list_caches_to_disk_and_hits_on_second_call(self, tmp_cache):
        session = FakeSession([(200, [{'id': 'a'}], {})])
        client = ToolsAPIClient(
            api_key='k', cache_dir=tmp_cache,
            max_requests_per_minute=10_000, session=session,
        )
        first = client.list('services')
        second = client.list('services')
        assert first == second == [{'id': 'a'}]
        # Only one network call — second was served from cache
        assert len(session.calls) == 1
        assert (tmp_cache / 'services' / '_list.json').exists()

    def test_get_caches_to_disk(self, tmp_cache):
        session = FakeSession([(200, {'id': 'svc-1', 'name': 'x'}, {})])
        client = ToolsAPIClient(
            api_key='k', cache_dir=tmp_cache,
            max_requests_per_minute=10_000, session=session,
        )
        client.get('services', 'svc-1')
        client.get('services', 'svc-1')
        assert len(session.calls) == 1
        cached = tmp_cache / 'services' / 'svc-1.json'
        assert cached.exists()
        assert json.loads(cached.read_text()) == {'id': 'svc-1', 'name': 'x'}

    def test_stale_cache_is_refetched(self, tmp_cache):
        session = FakeSession([
            (200, [{'id': 'a'}], {}),
            (200, [{'id': 'b'}], {}),  # second fetch after expiry
        ])
        client = ToolsAPIClient(
            api_key='k', cache_dir=tmp_cache, cache_ttl_seconds=0.05,
            max_requests_per_minute=10_000, session=session,
        )
        assert client.list('services') == [{'id': 'a'}]
        time.sleep(0.1)
        assert client.list('services') == [{'id': 'b'}]
        assert len(session.calls) == 2

    def test_use_cache_false_bypasses_disk(self, tmp_cache):
        session = FakeSession([
            (200, [{'id': 'a'}], {}),
            (200, [{'id': 'b'}], {}),
        ])
        client = ToolsAPIClient(
            api_key='k', cache_dir=tmp_cache,
            max_requests_per_minute=10_000, session=session,
        )
        client.list('services')
        client.list('services', use_cache=False)
        assert len(session.calls) == 2

    def test_clear_cache_removes_files(self, tmp_cache):
        session = FakeSession([
            (200, [{'id': 'a'}], {}),
            (200, {'id': 'a'}, {}),
        ])
        client = ToolsAPIClient(
            api_key='k', cache_dir=tmp_cache,
            max_requests_per_minute=10_000, session=session,
        )
        client.list('services')
        client.get('services', 'a')
        removed = client.clear_cache('services')
        assert removed == 2
        assert not any((tmp_cache / 'services').glob('*.json'))


# ────────────────────────────────────────────────────────────────────────
# Error handling
# ────────────────────────────────────────────────────────────────────────

class TestErrorHandling:
    def test_401_raises_auth_error(self, tmp_cache):
        session = FakeSession([(401, {'error': 'nope'}, {})])
        client = ToolsAPIClient(
            api_key='bad', cache_dir=tmp_cache,
            max_requests_per_minute=10_000, session=session,
        )
        with pytest.raises(AuthenticationError):
            client.list('services')

    def test_403_raises_auth_error(self, tmp_cache):
        session = FakeSession([(403, {'error': 'forbidden'}, {})])
        client = ToolsAPIClient(
            api_key='bad', cache_dir=tmp_cache,
            max_requests_per_minute=10_000, session=session,
        )
        with pytest.raises(AuthenticationError):
            client.list('services')

    def test_404_raises_not_found(self, tmp_cache):
        session = FakeSession([(404, 'nope', {})])
        client = ToolsAPIClient(
            api_key='k', cache_dir=tmp_cache,
            max_requests_per_minute=10_000, session=session,
        )
        with pytest.raises(NotFoundError):
            client.get('services', 'ghost')

    def test_429_retries_then_succeeds(self, tmp_cache):
        session = FakeSession([
            (429, 'slow down', {'Retry-After': '0'}),
            (429, 'slow down', {'Retry-After': '0'}),
            (200, [{'id': 'a'}], {}),
        ])
        client = ToolsAPIClient(
            api_key='k', cache_dir=tmp_cache, max_retries=5,
            max_requests_per_minute=10_000, session=session,
        )
        result = client.list('services')
        assert result == [{'id': 'a'}]
        assert len(session.calls) == 3

    def test_429_exhausts_retries_raises(self, tmp_cache):
        session = FakeSession([(429, 'no', {'Retry-After': '0'})] * 3)
        client = ToolsAPIClient(
            api_key='k', cache_dir=tmp_cache, max_retries=2,
            max_requests_per_minute=10_000, session=session,
        )
        with pytest.raises(RateLimitError):
            client.list('services')
        assert len(session.calls) == 3

    def test_500_retries_then_raises(self, tmp_cache):
        session = FakeSession([(500, 'oops', {'Retry-After': '0'})] * 3)
        client = ToolsAPIClient(
            api_key='k', cache_dir=tmp_cache, max_retries=2,
            max_requests_per_minute=10_000, session=session,
        )
        with pytest.raises(ToolsAPIError):
            client.list('services')

    def test_list_endpoint_returning_dict_raises(self, tmp_cache):
        session = FakeSession([(200, {'not': 'a list'}, {})])
        client = ToolsAPIClient(
            api_key='k', cache_dir=tmp_cache,
            max_requests_per_minute=10_000, session=session,
        )
        with pytest.raises(ToolsAPIError, match='Expected list'):
            client.list('services')

    def test_get_returning_list_raises(self, tmp_cache):
        session = FakeSession([(200, ['not', 'a', 'dict'], {})])
        client = ToolsAPIClient(
            api_key='k', cache_dir=tmp_cache,
            max_requests_per_minute=10_000, session=session,
        )
        with pytest.raises(ToolsAPIError, match='Expected dict'):
            client.get('services', 'x')


# ────────────────────────────────────────────────────────────────────────
# Rate limiter
# ────────────────────────────────────────────────────────────────────────

class TestRateLimiter:
    def test_token_bucket_allows_up_to_max(self):
        bucket = _TokenBucket(max_per_window=3, window_seconds=10.0)
        start = time.monotonic()
        for _ in range(3):
            bucket.acquire()
        # All three acquires within the window → no wait
        assert time.monotonic() - start < 0.1

    def test_token_bucket_blocks_when_full(self):
        bucket = _TokenBucket(max_per_window=2, window_seconds=0.3)
        bucket.acquire()
        bucket.acquire()
        start = time.monotonic()
        bucket.acquire()  # must wait until one expires
        elapsed = time.monotonic() - start
        assert elapsed >= 0.25, f'expected ~0.3s wait, got {elapsed:.3f}'

    def test_token_bucket_thread_safe(self):
        bucket = _TokenBucket(max_per_window=50, window_seconds=10.0)
        errors = []

        def worker():
            try:
                for _ in range(5):
                    bucket.acquire()
            except Exception as e:  # pragma: no cover
                errors.append(e)

        threads = [threading.Thread(target=worker) for _ in range(10)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert not errors


# ────────────────────────────────────────────────────────────────────────
# Integration with fixture cache (no network)
# ────────────────────────────────────────────────────────────────────────

class TestFixtureIntegration:
    """These tests pre-seed the cache with the real API snapshots in
    tests/fixtures/tools_api/ and verify the client serves from cache
    without ever calling the network.
    """

    def test_list_services_from_fixtures(self, tmp_path):
        # Copy fixtures into a fresh cache dir so we don't mutate the repo
        cache = tmp_path / 'cache'
        import shutil
        shutil.copytree(FIXTURES, cache)

        # A session that raises if called → guarantees no network
        class ExplodingSession:
            headers = {}
            def get(self, *a, **kw):
                raise AssertionError('Unexpected network call')

        client = ToolsAPIClient(
            api_key='k', cache_dir=cache,
            cache_ttl_seconds=10**9,   # effectively forever
            session=ExplodingSession(),
        )
        services = client.list('services')
        assert isinstance(services, list)
        assert len(services) == 28

    def test_get_service_detail_from_fixtures(self, tmp_path):
        import shutil
        cache = tmp_path / 'cache'
        shutil.copytree(FIXTURES, cache)

        class ExplodingSession:
            headers = {}
            def get(self, *a, **kw):
                raise AssertionError('Unexpected network call')

        client = ToolsAPIClient(
            api_key='k', cache_dir=cache,
            cache_ttl_seconds=10**9,
            session=ExplodingSession(),
        )
        detail = client.get('services', 'basic_forge')
        assert detail['id'] == 'basic_forge'
        assert detail['tier'] == 'basic'
        assert 'forge' in detail['keywords']
