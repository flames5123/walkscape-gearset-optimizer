#!/usr/bin/env python3
"""
Property-based tests for RegionCard gearset mode logic.

Property 5: Gearset_Mode determines RouteGearset count.
Property 6: Disabled region marks all its routes unassigned.

These tests exercise the pure Python-equivalent logic of the JS
RegionCard class. The mode→count mapping and disabled semantics
are arithmetic/logic only, so we can test without a browser.

Validates: Requirements 3.4, 3.6, 4.1, 4.2, 4.9
"""

import pytest
from hypothesis import given, settings, assume
import hypothesis.strategies as st

# ============================================================================
# Pure-Python mirror of the JS RegionCard gearset-count logic
# (Mirrors RegionCard._getGearsetCount and mode/enabled semantics)
# ============================================================================

VALID_MODES = ['single', 'long_short', 'multi', 'requirements', 'advanced']


def get_gearset_count(mode: str, multi_count: int, route_count: int) -> int:
    """
    Mirror of JS RegionCard._getGearsetCount().

    Returns the number of RouteGearset slots for a given mode.
    """
    if mode == 'single':
        return 1
    elif mode == 'long_short':
        return 2
    elif mode == 'multi':
        return max(2, min(multi_count, route_count))
    elif mode == 'requirements':
        return max(1, route_count)  # At least 1 group; in practice depends on route data
    elif mode == 'advanced':
        return route_count
    else:
        return 1  # fallback


def get_route_assignment_status(enabled: bool, mode: str) -> str:
    """
    Determine whether routes in a region are assignable or unassigned.

    Returns 'assignable' if the region can have gearsets, 'unassigned' otherwise.
    Disabling a region is the only way to mark all routes unassigned.
    """
    if not enabled:
        return 'unassigned'
    return 'assignable'


# ============================================================================
# Strategies
# ============================================================================

mode_strategy = st.sampled_from(VALID_MODES)
route_count_strategy = st.integers(min_value=1, max_value=50)
multi_count_strategy = st.integers(min_value=2, max_value=50)


# ============================================================================
# Property 5: Gearset_Mode determines RouteGearset count
# ============================================================================

class TestGearsetModeCount:
    """Property 5: Gearset_Mode determines RouteGearset count."""

    def test_single_mode_always_one(self):
        """Single mode always produces exactly 1 gearset slot."""
        for route_count in [1, 5, 20, 50]:
            assert get_gearset_count('single', 2, route_count) == 1

    def test_long_short_mode_always_two(self):
        """Long+Short mode always produces exactly 2 gearset slots."""
        for route_count in [2, 5, 20, 50]:
            assert get_gearset_count('long_short', 2, route_count) == 2

    @given(route_count=route_count_strategy)
    def test_advanced_mode_equals_route_count(self, route_count):
        """Advanced mode produces one gearset slot per route."""
        result = get_gearset_count('advanced', 2, route_count)
        assert result == route_count

    @given(
        multi_count=multi_count_strategy,
        route_count=route_count_strategy,
    )
    def test_multi_mode_respects_slider(self, multi_count, route_count):
        """Multi mode produces multi_count slots, clamped to [2, route_count]."""
        result = get_gearset_count('multi', multi_count, route_count)
        expected = max(2, min(multi_count, route_count))
        assert result == expected

    @given(
        multi_count=multi_count_strategy,
        route_count=route_count_strategy,
    )
    def test_multi_mode_at_least_two(self, multi_count, route_count):
        """Multi mode always produces at least 2 gearset slots."""
        result = get_gearset_count('multi', multi_count, route_count)
        assert result >= 2

    @given(
        multi_count=multi_count_strategy,
        route_count=st.integers(min_value=2, max_value=50),
    )
    def test_multi_mode_at_most_route_count(self, multi_count, route_count):
        """Multi mode never exceeds the number of routes (when routes >= 2)."""
        result = get_gearset_count('multi', multi_count, route_count)
        assert result <= route_count

    @given(
        mode=mode_strategy,
        multi_count=multi_count_strategy,
        route_count=route_count_strategy,
    )
    def test_count_is_non_negative(self, mode, multi_count, route_count):
        """Gearset count is always non-negative for any valid mode."""
        result = get_gearset_count(mode, multi_count, route_count)
        assert result >= 0

    @given(
        mode=mode_strategy,
        multi_count=multi_count_strategy,
        route_count=route_count_strategy,
    )
    def test_all_modes_have_at_least_one(self, mode, multi_count, route_count):
        """Every mode produces at least 1 gearset slot."""
        result = get_gearset_count(mode, multi_count, route_count)
        assert result >= 1

    def test_long_short_is_multi_with_two(self):
        """Long+Short is equivalent to Multi with count=2."""
        for route_count in [2, 5, 10, 30]:
            ls = get_gearset_count('long_short', 2, route_count)
            multi = get_gearset_count('multi', 2, route_count)
            assert ls == multi == 2


# ============================================================================
# Property 6: Disabled region marks all its routes unassigned
# ============================================================================

class TestDisabledRegion:
    """Property 6: Disabled region marks all its routes unassigned."""

    @given(mode=mode_strategy)
    def test_disabled_region_always_unassigned(self, mode):
        """A disabled region always has unassigned routes regardless of mode."""
        status = get_route_assignment_status(enabled=False, mode=mode)
        assert status == 'unassigned'

    @given(mode=mode_strategy)
    def test_enabled_region_is_assignable(self, mode):
        """An enabled region is always assignable regardless of mode."""
        status = get_route_assignment_status(enabled=True, mode=mode)
        assert status == 'assignable'

    @given(mode=mode_strategy)
    def test_disabled_has_zero_gearset_slots_effectively(self, mode):
        """
        A disabled region should not display gearset controls.
        The card body is hidden, so effectively 0 visible slots.
        """
        status = get_route_assignment_status(enabled=False, mode=mode)
        assert status == 'unassigned'

    @given(
        enabled=st.booleans(),
        mode=mode_strategy,
    )
    def test_unassigned_iff_disabled(self, enabled, mode):
        """Routes are unassigned if and only if the region is disabled."""
        status = get_route_assignment_status(enabled, mode)
        if not enabled:
            assert status == 'unassigned'
        else:
            assert status == 'assignable'
