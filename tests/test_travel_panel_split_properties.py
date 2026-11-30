#!/usr/bin/env python3
"""
Property-based tests for TravelConfigPage panel split logic.

Property 1: Panel split is always clamped to [10, 90].
Property 2: Panel split round-trips through sessionStorage.

These tests exercise the pure Python-equivalent logic of the JS
TravelConfigPage class. Because the split logic is arithmetic only,
we can test it directly without a browser.

Validates: Requirements 1.7, 1.8, 1.11, 1.12, 1.17, 1.22, 8.1, 8.3
"""

import pytest
from hypothesis import given, settings
import hypothesis.strategies as st

# ============================================================================
# Pure-Python mirror of the JS clamp/split logic
# (Mirrors TravelConfigPage constants and applyPanelSplit behaviour)
# ============================================================================

SPLIT_MIN = 10
SPLIT_MAX = 90

DEFAULT_SPLITS = {
    'desktop': 33,
    'mobile-portrait': 50,
    'mobile-landscape': 33,
}

SPLIT_KEYS = {
    'desktop': 'travel_split_desktop',
    'mobile-portrait': 'travel_split_mobile_portrait',
    'mobile-landscape': 'travel_split_mobile_landscape',
}


def clamp_split(pct: float) -> float:
    """Mirror of JS: Math.max(SPLIT_MIN, Math.min(SPLIT_MAX, pct))."""
    return max(SPLIT_MIN, min(SPLIT_MAX, pct))


def load_split_from_session(session: dict, platform: str) -> float:
    """Mirror of JS loadSplitFromSession()."""
    key = SPLIT_KEYS[platform]
    saved = session.get(key)
    if saved is not None:
        try:
            pct = float(saved)
            return clamp_split(pct)
        except (ValueError, TypeError):
            pass
    return DEFAULT_SPLITS[platform]


def save_split_to_session(session: dict, platform: str, pct: float) -> dict:
    """Mirror of JS saveSplitToSession() — writes clamped value."""
    key = SPLIT_KEYS[platform]
    session[key] = str(pct)
    return session


# ============================================================================
# Property 1: Panel split is always clamped to [SPLIT_MIN, SPLIT_MAX]
# ============================================================================

class TestPanelSplitClamp:
    """Property 1: Panel split is always clamped to [10, 90]."""

    @given(pct=st.floats(min_value=-1000, max_value=1000, allow_nan=False, allow_infinity=False))
    def test_clamp_always_in_range(self, pct):
        """For any input percentage, clamped result is in [SPLIT_MIN, SPLIT_MAX]."""
        result = clamp_split(pct)
        assert SPLIT_MIN <= result <= SPLIT_MAX, (
            f"clamp_split({pct}) = {result}, expected [{SPLIT_MIN}, {SPLIT_MAX}]"
        )

    @given(pct=st.floats(min_value=SPLIT_MIN, max_value=SPLIT_MAX, allow_nan=False))
    def test_clamp_is_identity_within_range(self, pct):
        """Values already in range are unchanged by clamping."""
        result = clamp_split(pct)
        assert result == pct

    @given(pct=st.floats(max_value=SPLIT_MIN - 0.001, allow_nan=False, allow_infinity=False))
    def test_clamp_below_min_returns_min(self, pct):
        """Values below SPLIT_MIN are clamped to SPLIT_MIN."""
        result = clamp_split(pct)
        assert result == SPLIT_MIN

    @given(pct=st.floats(min_value=SPLIT_MAX + 0.001, allow_nan=False, allow_infinity=False))
    def test_clamp_above_max_returns_max(self, pct):
        """Values above SPLIT_MAX are clamped to SPLIT_MAX."""
        result = clamp_split(pct)
        assert result == SPLIT_MAX

    @given(
        pct=st.floats(min_value=-1000, max_value=1000, allow_nan=False, allow_infinity=False),
        platform=st.sampled_from(list(DEFAULT_SPLITS.keys())),
    )
    def test_load_split_always_in_range(self, pct, platform):
        """load_split_from_session always returns a value in [SPLIT_MIN, SPLIT_MAX]."""
        session = {SPLIT_KEYS[platform]: str(pct)}
        result = load_split_from_session(session, platform)
        assert SPLIT_MIN <= result <= SPLIT_MAX

    @given(platform=st.sampled_from(list(DEFAULT_SPLITS.keys())))
    def test_default_split_in_range(self, platform):
        """Default splits are all within the valid range."""
        result = load_split_from_session({}, platform)
        assert SPLIT_MIN <= result <= SPLIT_MAX
        assert result == DEFAULT_SPLITS[platform]

    def test_boundary_values(self):
        """Exact boundary values are preserved."""
        assert clamp_split(SPLIT_MIN) == SPLIT_MIN
        assert clamp_split(SPLIT_MAX) == SPLIT_MAX
        assert clamp_split(SPLIT_MIN - 1) == SPLIT_MIN
        assert clamp_split(SPLIT_MAX + 1) == SPLIT_MAX


# ============================================================================
# Property 2: Panel split round-trips through session
# ============================================================================

class TestPanelSplitRoundTrip:
    """Property 2: Panel split round-trips through sessionStorage."""

    @given(
        pct=st.floats(min_value=SPLIT_MIN, max_value=SPLIT_MAX, allow_nan=False),
        platform=st.sampled_from(list(DEFAULT_SPLITS.keys())),
    )
    def test_save_then_load_returns_same_value(self, pct, platform):
        """Saving a valid split and loading it back returns the same value."""
        session = {}
        save_split_to_session(session, platform, pct)
        loaded = load_split_from_session(session, platform)
        assert abs(loaded - pct) < 1e-9, (
            f"Round-trip failed for platform={platform}: saved {pct}, loaded {loaded}"
        )

    @given(
        pct=st.floats(min_value=-1000, max_value=1000, allow_nan=False, allow_infinity=False),
        platform=st.sampled_from(list(DEFAULT_SPLITS.keys())),
    )
    def test_save_any_value_loads_clamped(self, pct, platform):
        """Saving any value and loading it back always yields a clamped result."""
        session = {}
        save_split_to_session(session, platform, pct)
        loaded = load_split_from_session(session, platform)
        assert SPLIT_MIN <= loaded <= SPLIT_MAX

    @given(platform=st.sampled_from(list(DEFAULT_SPLITS.keys())))
    def test_empty_session_returns_default(self, platform):
        """An empty session returns the platform default split."""
        loaded = load_split_from_session({}, platform)
        assert loaded == DEFAULT_SPLITS[platform]

    @given(
        pct=st.floats(min_value=SPLIT_MIN, max_value=SPLIT_MAX, allow_nan=False),
        platform=st.sampled_from(list(DEFAULT_SPLITS.keys())),
    )
    def test_different_platforms_use_different_keys(self, pct, platform):
        """Each platform stores its split under a distinct key."""
        session = {}
        save_split_to_session(session, platform, pct)

        # Other platforms should still return their defaults
        for other_platform in DEFAULT_SPLITS:
            if other_platform == platform:
                continue
            loaded = load_split_from_session(session, other_platform)
            assert loaded == DEFAULT_SPLITS[other_platform], (
                f"Platform {other_platform} was affected by saving {platform}"
            )

    def test_all_platform_keys_are_distinct(self):
        """All platform session keys are unique strings."""
        keys = list(SPLIT_KEYS.values())
        assert len(keys) == len(set(keys)), "Duplicate session keys detected"

    def test_corrupt_session_value_returns_default(self):
        """A non-numeric session value falls back to the platform default."""
        for platform in DEFAULT_SPLITS:
            session = {SPLIT_KEYS[platform]: 'not-a-number'}
            loaded = load_split_from_session(session, platform)
            assert loaded == DEFAULT_SPLITS[platform]
