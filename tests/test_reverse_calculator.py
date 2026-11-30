#!/usr/bin/env python3
"""
Property-based tests for the reverse step calculator.

Properties tested:
- Property 1: Reverse calculation round-trip (activities)
- Property 2: Reverse calculation round-trip (recipes with service bonuses)
- Property 3: Known base mode pass-through
- Property 5: Ambiguity detection correctness
- Property 6: Calibration two-equation solver
- Property 7: Calibration gearset uses only owned items and relevant stats
"""

import math
import pytest
from hypothesis import given, settings, assume
import hypothesis.strategies as st

import sys
import os

# Ensure project root is on the path so we can import ui modules
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ui.reverse_calculator import (
    forward_calculate,
    reverse_calculate_base_steps,
    reverse_calculate_with_calibration,
    build_calibration_gearset,
)
from ui.generic_definitions import GenericDefinitionManager


# ============================================================================
# STRATEGIES
# ============================================================================

SKILL_NAMES = [
    'agility', 'fishing', 'woodcutting', 'mining', 'foraging',
    'smithing', 'cooking', 'carpentry', 'crafting', 'tailoring',
    'hunting', 'traveling',
]

LOCATION_NAMES = [
    'kallaheim', 'port_skildar', 'salsfirth', 'granfiddich',
    'vastalume', 'everhaven', 'blackspell_harbour', 'witched_woods',
]


# ============================================================================
# PROPERTY 1: Reverse calculation round-trip (activities)
# ============================================================================

class TestReverseCalculationRoundTrip:
    """**Validates: Requirements 1.2, 4.1, 4.2**"""

    @given(
        base_steps=st.integers(min_value=10, max_value=10000),
        skill_level=st.integers(min_value=1, max_value=99),
        max_efficiency=st.floats(min_value=0.01, max_value=1.0, allow_nan=False, allow_infinity=False),
        collectible_we=st.floats(min_value=0.0, max_value=0.25, allow_nan=False, allow_infinity=False),
    )
    @settings(max_examples=200)
    def test_round_trip_activity(self, base_steps, skill_level, max_efficiency, collectible_we):
        """For any valid base_steps, forward-calculating then reverse-calculating
        should produce a candidate set containing the original base_steps.

        **Validates: Requirements 1.2, 4.1, 4.2**
        """
        # required_level must be <= skill_level
        required_level = min(skill_level, max(1, skill_level))

        observed = forward_calculate(
            base_steps=base_steps,
            skill_level=skill_level,
            required_level=required_level,
            max_efficiency=max_efficiency,
            collectible_we=collectible_we,
        )

        result = reverse_calculate_base_steps(
            observed_steps=observed,
            skill_level=skill_level,
            required_level=required_level,
            max_efficiency=max_efficiency,
            collectible_we=collectible_we,
        )

        assert base_steps in result['candidates'], (
            f"base_steps={base_steps} not in candidates={result['candidates']} "
            f"(observed={observed}, skill_level={skill_level}, "
            f"required_level={required_level}, max_eff={max_efficiency}, "
            f"collectible_we={collectible_we})"
        )

    @given(
        base_steps=st.integers(min_value=10, max_value=10000),
        skill_level=st.integers(min_value=1, max_value=99),
        required_level_offset=st.integers(min_value=0, max_value=98),
        max_efficiency=st.floats(min_value=0.01, max_value=1.0, allow_nan=False, allow_infinity=False),
        collectible_we=st.floats(min_value=0.0, max_value=0.25, allow_nan=False, allow_infinity=False),
    )
    @settings(max_examples=200)
    def test_round_trip_with_varied_required_level(self, base_steps, skill_level,
                                                    required_level_offset, max_efficiency,
                                                    collectible_we):
        """Same round-trip but with required_level varying independently.

        **Validates: Requirements 1.2, 4.1, 4.2**
        """
        required_level = max(1, skill_level - (required_level_offset % skill_level))
        assume(required_level <= skill_level)

        observed = forward_calculate(
            base_steps=base_steps,
            skill_level=skill_level,
            required_level=required_level,
            max_efficiency=max_efficiency,
            collectible_we=collectible_we,
        )

        result = reverse_calculate_base_steps(
            observed_steps=observed,
            skill_level=skill_level,
            required_level=required_level,
            max_efficiency=max_efficiency,
            collectible_we=collectible_we,
        )

        assert base_steps in result['candidates'], (
            f"base_steps={base_steps} not in candidates={result['candidates']} "
            f"(observed={observed}, required_level={required_level})"
        )


# ============================================================================
# PROPERTY 2: Reverse calculation round-trip (recipes with service bonuses)
# ============================================================================

class TestReverseCalculationWithServiceBonuses:
    """**Validates: Requirements 2.2**"""

    @given(
        base_steps=st.integers(min_value=10, max_value=10000),
        skill_level=st.integers(min_value=1, max_value=99),
        max_efficiency=st.floats(min_value=0.01, max_value=1.0, allow_nan=False, allow_infinity=False),
        collectible_we=st.floats(min_value=0.0, max_value=0.25, allow_nan=False, allow_infinity=False),
        service_we=st.floats(min_value=0.0, max_value=0.20, allow_nan=False, allow_infinity=False),
    )
    @settings(max_examples=200)
    def test_round_trip_recipe_with_service(self, base_steps, skill_level,
                                             max_efficiency, collectible_we,
                                             service_we):
        """For any valid recipe parameters including service WE, forward-calculating
        then reverse-calculating should produce a candidate set containing the
        original base_steps.

        **Validates: Requirements 2.2**
        """
        required_level = max(1, skill_level)

        observed = forward_calculate(
            base_steps=base_steps,
            skill_level=skill_level,
            required_level=required_level,
            max_efficiency=max_efficiency,
            collectible_we=collectible_we,
            service_we=service_we,
        )

        result = reverse_calculate_base_steps(
            observed_steps=observed,
            skill_level=skill_level,
            required_level=required_level,
            max_efficiency=max_efficiency,
            collectible_we=collectible_we,
            service_we=service_we,
        )

        assert base_steps in result['candidates'], (
            f"base_steps={base_steps} not in candidates={result['candidates']} "
            f"(observed={observed}, service_we={service_we})"
        )

    @given(
        base_steps=st.integers(min_value=10, max_value=10000),
        skill_level=st.integers(min_value=1, max_value=99),
        required_level_offset=st.integers(min_value=0, max_value=50),
        max_efficiency=st.floats(min_value=0.01, max_value=1.0, allow_nan=False, allow_infinity=False),
        collectible_we=st.floats(min_value=0.0, max_value=0.25, allow_nan=False, allow_infinity=False),
        service_we=st.floats(min_value=0.0, max_value=0.20, allow_nan=False, allow_infinity=False),
    )
    @settings(max_examples=200)
    def test_round_trip_recipe_varied_level(self, base_steps, skill_level,
                                             required_level_offset, max_efficiency,
                                             collectible_we, service_we):
        """Recipe round-trip with required_level below skill_level.

        **Validates: Requirements 2.2**
        """
        required_level = max(1, skill_level - (required_level_offset % max(1, skill_level)))
        assume(required_level <= skill_level)

        observed = forward_calculate(
            base_steps=base_steps,
            skill_level=skill_level,
            required_level=required_level,
            max_efficiency=max_efficiency,
            collectible_we=collectible_we,
            service_we=service_we,
        )

        result = reverse_calculate_base_steps(
            observed_steps=observed,
            skill_level=skill_level,
            required_level=required_level,
            max_efficiency=max_efficiency,
            collectible_we=collectible_we,
            service_we=service_we,
        )

        assert base_steps in result['candidates'], (
            f"base_steps={base_steps} not in candidates={result['candidates']} "
            f"(observed={observed}, required_level={required_level}, service_we={service_we})"
        )


# ============================================================================
# PROPERTY 3: Known base mode pass-through
# ============================================================================

class TestKnownBasePassThrough:
    """**Validates: Requirements 1.3, 2.3**"""

    @given(
        base_steps=st.integers(min_value=10, max_value=10000),
        base_xp=st.floats(min_value=0.0, max_value=5000.0, allow_nan=False, allow_infinity=False),
        skill=st.sampled_from(SKILL_NAMES),
        location=st.sampled_from(LOCATION_NAMES),
        max_efficiency=st.floats(min_value=0.01, max_value=1.0, allow_nan=False, allow_infinity=False),
        required_level=st.integers(min_value=1, max_value=99),
    )
    @settings(max_examples=200)
    def test_activity_known_base_pass_through(self, base_steps, base_xp, skill,
                                               location, max_efficiency,
                                               required_level):
        """When a generic activity is created in 'known' mode, the resulting
        object's base_steps and base_xp must exactly equal the input values.

        **Validates: Requirements 1.3**
        """
        data = {
            'name': 'Test Activity',
            'skill': skill,
            'location': location,
            'base_steps': base_steps,
            'base_xp': base_xp,
            'max_efficiency': max_efficiency,
            'required_level': required_level,
        }

        result = GenericDefinitionManager.to_activity_info(data)

        assert result.base_steps == base_steps, (
            f"Expected base_steps={base_steps}, got {result.base_steps}"
        )
        assert result.base_xp == float(base_xp), (
            f"Expected base_xp={float(base_xp)}, got {result.base_xp}"
        )

    @given(
        base_steps=st.integers(min_value=10, max_value=10000),
        base_xp=st.floats(min_value=0.0, max_value=5000.0, allow_nan=False, allow_infinity=False),
        skill=st.sampled_from(SKILL_NAMES),
        max_efficiency=st.floats(min_value=0.01, max_value=1.0, allow_nan=False, allow_infinity=False),
        required_level=st.integers(min_value=1, max_value=99),
    )
    @settings(max_examples=200)
    def test_recipe_known_base_pass_through(self, base_steps, base_xp, skill,
                                             max_efficiency, required_level):
        """When a generic recipe is created in 'known' mode, the resulting
        object's base_steps and base_xp must exactly equal the input values.

        **Validates: Requirements 2.3**
        """
        data = {
            'name': 'Test Recipe',
            'skill': skill,
            'base_steps': base_steps,
            'base_xp': base_xp,
            'max_efficiency': max_efficiency,
            'required_level': required_level,
            'service_id': None,
        }

        result = GenericDefinitionManager.to_recipe_instance(data)

        assert result.base_steps == base_steps, (
            f"Expected base_steps={base_steps}, got {result.base_steps}"
        )
        assert result.base_xp == float(base_xp), (
            f"Expected base_xp={float(base_xp)}, got {result.base_xp}"
        )


# ============================================================================
# PROPERTY 5: Ambiguity detection correctness
# ============================================================================

class TestAmbiguityDetection:
    """**Validates: Requirements 1.5, 4.3**"""

    @given(
        base_steps=st.integers(min_value=10, max_value=10000),
        skill_level=st.integers(min_value=1, max_value=99),
        max_efficiency=st.floats(min_value=0.01, max_value=1.0, allow_nan=False, allow_infinity=False),
        collectible_we=st.floats(min_value=0.0, max_value=0.25, allow_nan=False, allow_infinity=False),
    )
    @settings(max_examples=200)
    def test_unambiguous_forward_calculates_correctly(self, base_steps, skill_level,
                                                       max_efficiency, collectible_we):
        """If the reverse calculator reports unambiguous (single candidate),
        then forward-calculating that candidate must produce the original
        observed_steps.

        **Validates: Requirements 1.5, 4.3**
        """
        required_level = max(1, skill_level)

        observed = forward_calculate(
            base_steps=base_steps,
            skill_level=skill_level,
            required_level=required_level,
            max_efficiency=max_efficiency,
            collectible_we=collectible_we,
        )

        result = reverse_calculate_base_steps(
            observed_steps=observed,
            skill_level=skill_level,
            required_level=required_level,
            max_efficiency=max_efficiency,
            collectible_we=collectible_we,
        )

        if not result['ambiguous']:
            # Single candidate — must forward-calculate back to observed
            recovered = forward_calculate(
                base_steps=result['base_steps'],
                skill_level=skill_level,
                required_level=required_level,
                max_efficiency=max_efficiency,
                collectible_we=collectible_we,
            )
            assert recovered == observed, (
                f"Unambiguous base_steps={result['base_steps']} forward-calculates to "
                f"{recovered}, expected {observed}"
            )

    @given(
        base_steps=st.integers(min_value=10, max_value=10000),
        skill_level=st.integers(min_value=1, max_value=99),
        max_efficiency=st.floats(min_value=0.01, max_value=1.0, allow_nan=False, allow_infinity=False),
        collectible_we=st.floats(min_value=0.0, max_value=0.25, allow_nan=False, allow_infinity=False),
    )
    @settings(max_examples=200)
    def test_ambiguous_has_multiple_valid_candidates(self, base_steps, skill_level,
                                                      max_efficiency, collectible_we):
        """If the reverse calculator reports ambiguous, then at least two
        distinct base_steps values must forward-calculate to the same
        observed_steps.

        **Validates: Requirements 1.5, 4.3**
        """
        required_level = max(1, skill_level)

        observed = forward_calculate(
            base_steps=base_steps,
            skill_level=skill_level,
            required_level=required_level,
            max_efficiency=max_efficiency,
            collectible_we=collectible_we,
        )

        result = reverse_calculate_base_steps(
            observed_steps=observed,
            skill_level=skill_level,
            required_level=required_level,
            max_efficiency=max_efficiency,
            collectible_we=collectible_we,
        )

        if result['ambiguous']:
            assert len(result['candidates']) >= 2, (
                f"Ambiguous but only {len(result['candidates'])} candidate(s): "
                f"{result['candidates']}"
            )
            # All candidates must forward-calculate to the same observed
            for candidate in result['candidates']:
                recovered = forward_calculate(
                    base_steps=candidate,
                    skill_level=skill_level,
                    required_level=required_level,
                    max_efficiency=max_efficiency,
                    collectible_we=collectible_we,
                )
                assert recovered == observed, (
                    f"Candidate {candidate} forward-calculates to {recovered}, "
                    f"expected {observed}"
                )


# ============================================================================
# PROPERTY 6: Calibration two-equation solver
# ============================================================================

class TestCalibrationSolver:
    """**Validates: Requirements 1.6, 4.5**"""

    @given(
        base_steps=st.integers(min_value=10, max_value=10000),
        skill_level=st.integers(min_value=1, max_value=99),
        max_efficiency=st.floats(min_value=0.10, max_value=1.0, allow_nan=False, allow_infinity=False),
        collectible_we=st.floats(min_value=0.0, max_value=0.10, allow_nan=False, allow_infinity=False),
        calibration_we=st.floats(min_value=0.01, max_value=0.05, allow_nan=False, allow_infinity=False),
    )
    @settings(max_examples=200)
    def test_calibration_resolves_exact(self, base_steps, skill_level,
                                         max_efficiency, collectible_we,
                                         calibration_we):
        """For any valid base_steps and calibration_we, computing both
        observations and feeding them into the two-equation solver should
        return exactly the original base_steps with confidence 'exact'.

        IMPORTANT: calibration_we must be small enough that total WE stays
        below max_efficiency, otherwise both observations will be identical.

        **Validates: Requirements 1.6, 4.5**
        """
        required_level = max(1, skill_level)

        # Compute level WE to check total stays below max_efficiency
        levels_above = max(0, skill_level - required_level)
        level_we = min(levels_above, 20) * 0.0125
        total_we_no_gear = level_we + collectible_we
        total_we_with_cal = total_we_no_gear + calibration_we

        # Skip if calibration doesn't change the step count (WE capped)
        assume(total_we_with_cal <= max_efficiency)

        obs_no_gear = forward_calculate(
            base_steps=base_steps,
            skill_level=skill_level,
            required_level=required_level,
            max_efficiency=max_efficiency,
            collectible_we=collectible_we,
        )

        obs_calibration = forward_calculate(
            base_steps=base_steps,
            skill_level=skill_level,
            required_level=required_level,
            max_efficiency=max_efficiency,
            collectible_we=collectible_we,
            gear_we=calibration_we,
        )

        # If both observations are the same, calibration can't disambiguate
        assume(obs_no_gear != obs_calibration)

        calibration_stats = {
            'work_efficiency': calibration_we,
            'steps_add': 0,
            'steps_percent': 0.0,
        }

        result = reverse_calculate_with_calibration(
            observed_steps_no_gear=obs_no_gear,
            observed_steps_calibration=obs_calibration,
            calibration_stats=calibration_stats,
            skill_level=skill_level,
            required_level=required_level,
            max_efficiency=max_efficiency,
            collectible_we=collectible_we,
        )

        assert result['base_steps'] == base_steps, (
            f"Expected base_steps={base_steps}, got {result['base_steps']} "
            f"(confidence={result['confidence']}, obs_no_gear={obs_no_gear}, "
            f"obs_cal={obs_calibration}, cal_we={calibration_we})"
        )
        # Confidence is 'exact' when the base_steps->observations mapping is
        # injective near the solution. Integer-step rounding can make two
        # adjacent base_steps produce identical observations under BOTH gear
        # configs (e.g. 7923 and 7924 both -> (7269, 7203)), in which case the
        # solver correctly returns the lowest candidate (still the right
        # base_steps) with confidence 'high'. Both are valid resolutions.
        assert result['confidence'] in ('exact', 'high'), (
            f"Expected confidence 'exact' or 'high', got '{result['confidence']}' "
            f"for base_steps={base_steps}"
        )


# ============================================================================
# PROPERTY 7: Calibration gearset uses only owned items and relevant stats
# ============================================================================

class MockItem:
    """Mock item for testing build_calibration_gearset."""

    def __init__(self, name, slot, stats):
        self.name = name
        self.slot = slot
        self._stats = stats  # flat dict of stat_name -> value

    def get_stats_for_skill(self, skill, location=None, **kwargs):
        return dict(self._stats)


def mock_item_strategy():
    """Generate a random mock item with various stats."""
    STAT_KEYS = [
        'work_efficiency', 'double_action', 'double_rewards',
        'steps_add', 'steps_percent', 'quality_outcome',
        'no_material_consumed', 'bonus_xp_percent',
    ]
    SLOTS = ['head', 'chest', 'legs', 'feet', 'hands', 'tool', 'ring', 'cape']

    return st.fixed_dictionaries({
        'name': st.text(min_size=1, max_size=20, alphabet=st.characters(
            whitelist_categories=('L', 'N'),
            min_codepoint=65, max_codepoint=122,
        )),
        'slot': st.sampled_from(SLOTS),
        'stats': st.dictionaries(
            keys=st.sampled_from(STAT_KEYS),
            values=st.floats(min_value=-10.0, max_value=10.0, allow_nan=False, allow_infinity=False),
            min_size=1,
            max_size=4,
        ),
    }).map(lambda d: MockItem(d['name'], d['slot'], d['stats']))


RELEVANT_STATS = {'work_efficiency', 'steps_add', 'steps_percent'}


class TestCalibrationGearsetConstraints:
    """**Validates: Requirements 1.7, 4.4**"""

    @given(
        items=st.lists(mock_item_strategy(), min_size=1, max_size=10),
        skill=st.sampled_from(SKILL_NAMES),
        location=st.sampled_from(LOCATION_NAMES),
    )
    @settings(max_examples=200)
    def test_gearset_items_are_from_inventory(self, items, skill, location):
        """The calibration gearset must contain only items present in the
        character's inventory.

        **Validates: Requirements 1.7, 4.4**
        """
        inventory = {f'item_{i}': item for i, item in enumerate(items)}

        result = build_calibration_gearset(inventory, skill, location)

        if result['error'] is None:
            inventory_names = {item.name for item in items}
            for gearset_item in result['items']:
                assert gearset_item['name'] in inventory_names, (
                    f"Gearset item '{gearset_item['name']}' not in inventory "
                    f"{inventory_names}"
                )

    @given(
        items=st.lists(mock_item_strategy(), min_size=1, max_size=10),
        skill=st.sampled_from(SKILL_NAMES),
        location=st.sampled_from(LOCATION_NAMES),
    )
    @settings(max_examples=200)
    def test_gearset_stats_are_relevant_only(self, items, skill, location):
        """The calibration gearset total stats must only include
        work_efficiency, steps_add, and steps_percent (no DA, DR, etc.).

        **Validates: Requirements 1.7, 4.4**
        """
        inventory = {f'item_{i}': item for i, item in enumerate(items)}

        result = build_calibration_gearset(inventory, skill, location)

        if result['error'] is None:
            # The returned stats should only contain relevant keys
            for gearset_item in result['items']:
                reported_stats = {
                    'work_efficiency': gearset_item.get('work_efficiency', 0.0),
                    'steps_add': gearset_item.get('steps_add', 0.0),
                    'steps_percent': gearset_item.get('steps_percent', 0.0),
                }
                # Verify these are the only stat keys reported
                item_keys = set(gearset_item.keys()) - {'name', 'slot'}
                assert item_keys <= RELEVANT_STATS, (
                    f"Gearset item has non-relevant stat keys: "
                    f"{item_keys - RELEVANT_STATS}"
                )

    @given(
        skill=st.sampled_from(SKILL_NAMES),
        location=st.sampled_from(LOCATION_NAMES),
    )
    @settings(max_examples=50)
    def test_empty_inventory_returns_error(self, skill, location):
        """An empty inventory should return an error, not crash.

        **Validates: Requirements 1.7, 4.4**
        """
        result = build_calibration_gearset({}, skill, location)

        assert result['error'] is not None
        assert result['items'] == []
        assert result['total_we'] == 0.0
        assert result['total_flat'] == 0
        assert result['total_pct'] == 0.0

    @given(
        items=st.lists(mock_item_strategy(), min_size=1, max_size=10),
        skill=st.sampled_from(SKILL_NAMES),
        location=st.sampled_from(LOCATION_NAMES),
    )
    @settings(max_examples=200)
    def test_gearset_totals_match_item_stats(self, items, skill, location):
        """The total_we, total_flat, total_pct must match the sum of the
        selected items' relevant stats.

        **Validates: Requirements 1.7, 4.4**
        """
        inventory = {f'item_{i}': item for i, item in enumerate(items)}

        result = build_calibration_gearset(inventory, skill, location)

        if result['error'] is None and result['items']:
            expected_we = sum(i.get('work_efficiency', 0.0) for i in result['items'])
            expected_flat = sum(int(i.get('steps_add', 0)) for i in result['items'])
            expected_pct = sum(i.get('steps_percent', 0.0) for i in result['items'])

            assert abs(result['total_we'] - expected_we) < 1e-9, (
                f"total_we mismatch: {result['total_we']} vs {expected_we}"
            )
            assert result['total_flat'] == expected_flat, (
                f"total_flat mismatch: {result['total_flat']} vs {expected_flat}"
            )
            assert abs(result['total_pct'] - expected_pct) < 1e-9, (
                f"total_pct mismatch: {result['total_pct']} vs {expected_pct}"
            )
