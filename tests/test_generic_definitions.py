#!/usr/bin/env python3
"""
Property-based tests for generic definition interface compatibility.

Property 4: Interface compatibility for all generic types.

For any valid generic activity definition, the converted GenericActivityInfo
object must have all required fields present and correctly typed.  Same for
GenericRecipeInstance and GenericServiceInstance.

Validates: Requirements 1.4, 2.4, 3.4
"""

import json
import math
import pytest
from hypothesis import given, settings, assume
import hypothesis.strategies as st

import sys
import os

# Ensure project root is on the path so we can import ui modules
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ui.generic_definitions import (
    GenericDefinitionManager,
    GenericActivityInfo,
    GenericRecipeInstance,
    GenericServiceInstance,
)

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
    'mangrove_forest', 'farsand_coast',
]

STAT_TYPES = [
    'work_efficiency', 'double_action', 'double_rewards',
    'quality_outcome', 'no_material_consumed',
    'steps_add', 'steps_percent', 'bonus_xp_percent',
]


def generic_activity_strategy():
    """Generate a random valid generic activity dict as stored in the DB."""
    return st.fixed_dictionaries({
        'name': st.text(min_size=1, max_size=50, alphabet=st.characters(
            whitelist_categories=('L', 'N', 'Zs'),
            min_codepoint=32, max_codepoint=126,
        )),
        'skill': st.sampled_from(SKILL_NAMES),
        'location': st.sampled_from(LOCATION_NAMES),
        'base_steps': st.integers(min_value=10, max_value=10000),
        'base_xp': st.floats(min_value=0.0, max_value=5000.0, allow_nan=False, allow_infinity=False),
        'max_efficiency': st.floats(min_value=0.01, max_value=1.0, allow_nan=False, allow_infinity=False),
        'required_level': st.integers(min_value=1, max_value=99),
    })


def generic_recipe_strategy():
    """Generate a random valid generic recipe dict as stored in the DB."""
    return st.fixed_dictionaries({
        'name': st.text(min_size=1, max_size=50, alphabet=st.characters(
            whitelist_categories=('L', 'N', 'Zs'),
            min_codepoint=32, max_codepoint=126,
        )),
        'skill': st.sampled_from(SKILL_NAMES),
        'base_steps': st.integers(min_value=10, max_value=10000),
        'base_xp': st.floats(min_value=0.0, max_value=5000.0, allow_nan=False, allow_infinity=False),
        'max_efficiency': st.floats(min_value=0.01, max_value=1.0, allow_nan=False, allow_infinity=False),
        'required_level': st.integers(min_value=1, max_value=99),
        'service_id': st.one_of(st.none(), st.text(min_size=1, max_size=30, alphabet=st.characters(
            whitelist_categories=('L', 'N'),
            min_codepoint=48, max_codepoint=122,
        ))),
    })


def stat_pair_strategy():
    """Generate a single (stat_type, value) pair."""
    return st.tuples(
        st.sampled_from(STAT_TYPES),
        st.floats(min_value=-50.0, max_value=50.0, allow_nan=False, allow_infinity=False),
    )


def generic_service_strategy():
    """Generate a random valid generic service dict as stored in the DB."""
    return st.fixed_dictionaries({
        'name': st.text(min_size=1, max_size=50, alphabet=st.characters(
            whitelist_categories=('L', 'N', 'Zs'),
            min_codepoint=32, max_codepoint=126,
        )),
        'skill': st.sampled_from(SKILL_NAMES),
        'location': st.sampled_from(LOCATION_NAMES),
        'stats_json': st.lists(stat_pair_strategy(), min_size=0, max_size=5).map(
            lambda pairs: json.dumps({k: v for k, v in pairs})
        ),
    })


# ============================================================================
# PROPERTY 4: Interface compatibility for all generic types
# ============================================================================

class TestActivityInterfaceCompatibility:
    """**Validates: Requirements 1.4**"""

    @given(data=generic_activity_strategy())
    @settings(max_examples=200)
    def test_activity_has_all_required_fields(self, data):
        """For any valid generic activity, the converted object has all
        required ActivityInfo fields present and correctly typed.

        **Validates: Requirements 1.4**
        """
        result = GenericDefinitionManager.to_activity_info(data)

        # Required fields exist
        assert hasattr(result, 'name')
        assert hasattr(result, 'primary_skill')
        assert hasattr(result, 'locations')
        assert hasattr(result, 'base_steps')
        assert hasattr(result, 'base_xp')
        assert hasattr(result, 'max_efficiency')
        assert hasattr(result, 'skill_requirements')
        assert hasattr(result, 'requirements')
        assert hasattr(result, 'drop_table')
        assert hasattr(result, 'secondary_drop_table')

        # Type checks
        assert isinstance(result.name, str)
        assert result.primary_skill is None or isinstance(result.primary_skill, str)
        assert isinstance(result.locations, list)
        assert isinstance(result.base_steps, int)
        assert isinstance(result.base_xp, float)
        assert isinstance(result.max_efficiency, float)
        assert isinstance(result.skill_requirements, dict)
        assert isinstance(result.requirements, dict)
        assert isinstance(result.drop_table, list)
        assert isinstance(result.secondary_drop_table, list)

    @given(data=generic_activity_strategy())
    @settings(max_examples=200)
    def test_activity_field_values_match_input(self, data):
        """Converted activity fields match the input data values.

        **Validates: Requirements 1.4**
        """
        result = GenericDefinitionManager.to_activity_info(data)

        assert result.name == data['name']
        assert result.primary_skill == data['skill']
        # to_activity_info resolves the input location slug into a
        # LocationInfo (the optimizer consumes region info), so compare the
        # resolved location rather than the raw input string.
        expected_loc = GenericDefinitionManager._resolve_location(data['location'])
        assert len(result.locations) == 1
        assert result.locations[0].name == expected_loc.name
        assert result.base_steps == int(data['base_steps'])
        assert result.base_xp == float(data['base_xp'])
        assert result.max_efficiency == float(data['max_efficiency'])

        # skill_requirements populated when required_level > 1
        if data['required_level'] > 1:
            assert data['skill'] in result.skill_requirements
            assert result.skill_requirements[data['skill']] == data['required_level']
        else:
            assert result.skill_requirements == {}

        # Generic activities have empty drop tables. Requirements are now
        # emitted in the structured wiki ActivityInfo format (empty-valued
        # for a generic activity with no extra requirements).
        assert result.drop_table == []
        assert result.secondary_drop_table == []
        assert result.requirements == {
            'keyword_counts': {},
            'reputation': {},
            'achievement_points': 0,
            'activity_completions': {},
        }

    @given(data=generic_activity_strategy())
    @settings(max_examples=200)
    def test_activity_has_get_expected_drop_rate_method(self, data):
        """Converted activity must have the get_expected_drop_rate method.

        **Validates: Requirements 1.4**
        """
        result = GenericDefinitionManager.to_activity_info(data)
        assert callable(getattr(result, 'get_expected_drop_rate', None))


class TestRecipeInterfaceCompatibility:
    """**Validates: Requirements 2.4**"""

    @given(data=generic_recipe_strategy())
    @settings(max_examples=200)
    def test_recipe_has_all_required_fields(self, data):
        """For any valid generic recipe, the converted object has all
        required RecipeInstance fields present and correctly typed.

        **Validates: Requirements 2.4**
        """
        result = GenericDefinitionManager.to_recipe_instance(data)

        # Required fields exist
        assert hasattr(result, 'name')
        assert hasattr(result, 'skill')
        assert hasattr(result, 'level')
        assert hasattr(result, 'service')
        assert hasattr(result, 'base_steps')
        assert hasattr(result, 'base_xp')
        assert hasattr(result, 'max_efficiency')
        assert hasattr(result, 'quantity')
        assert hasattr(result, 'materials')
        assert hasattr(result, 'output_item')

        # Type checks
        assert isinstance(result.name, str)
        assert isinstance(result.skill, str)
        assert isinstance(result.level, int)
        assert isinstance(result.service, str)
        assert isinstance(result.base_steps, int)
        assert isinstance(result.base_xp, float)
        assert isinstance(result.max_efficiency, float)
        assert isinstance(result.quantity, int)
        assert isinstance(result.materials, list)

    @given(data=generic_recipe_strategy())
    @settings(max_examples=200)
    def test_recipe_field_values_match_input(self, data):
        """Converted recipe fields match the input data values.

        **Validates: Requirements 2.4**
        """
        result = GenericDefinitionManager.to_recipe_instance(data)

        assert result.name == data['name']
        assert result.skill == data['skill']
        assert result.level == int(data['required_level'])
        assert result.service == (data.get('service_id') or '')
        assert result.base_steps == int(data['base_steps'])
        assert result.base_xp == float(data['base_xp'])
        assert result.max_efficiency == float(data['max_efficiency'])

        # Generic recipes have default quantity and empty materials
        assert result.quantity == 1
        assert result.materials == []
        assert result.output_item is None

    @given(data=generic_recipe_strategy())
    @settings(max_examples=200)
    def test_recipe_has_get_output_item_object_method(self, data):
        """Converted recipe must have the get_output_item_object method.

        **Validates: Requirements 2.4**
        """
        result = GenericDefinitionManager.to_recipe_instance(data)
        assert callable(getattr(result, 'get_output_item_object', None))
        # Generic recipes return None for output item
        assert result.get_output_item_object() is None


class TestServiceInterfaceCompatibility:
    """**Validates: Requirements 3.4**"""

    @given(data=generic_service_strategy())
    @settings(max_examples=200)
    def test_service_has_all_required_fields(self, data):
        """For any valid generic service, the converted object has all
        required ServiceInstance fields present and correctly typed.

        **Validates: Requirements 3.4**
        """
        result = GenericDefinitionManager.to_service_instance(data)

        # Required fields exist
        assert hasattr(result, 'name')
        assert hasattr(result, 'category')
        assert hasattr(result, 'tier')
        assert hasattr(result, 'location')
        assert hasattr(result, 'requirements')
        assert hasattr(result, '_stats')
        assert hasattr(result, 'gated_stats')

        # Type checks
        assert isinstance(result.name, str)
        assert isinstance(result.category, str)
        assert isinstance(result.tier, str)
        assert isinstance(result.location, str)
        assert isinstance(result.requirements, dict)
        assert isinstance(result._stats, dict)
        assert isinstance(result.gated_stats, dict)

    @given(data=generic_service_strategy())
    @settings(max_examples=200)
    def test_service_field_values_match_input(self, data):
        """Converted service fields match the input data values.

        **Validates: Requirements 3.4**
        """
        result = GenericDefinitionManager.to_service_instance(data)

        assert result.name == data['name']
        assert result.category == data['skill']
        assert result.tier == 'Generic'
        assert result.location == data['location']
        assert result.requirements == {}
        assert result.gated_stats == {}

    @given(data=generic_service_strategy())
    @settings(max_examples=200)
    def test_service_stats_in_nested_format(self, data):
        """Service stats must be in nested format {skill: {location: {stat: value}}}.

        **Validates: Requirements 3.4**
        """
        result = GenericDefinitionManager.to_service_instance(data)

        flat_stats = json.loads(data['stats_json'])

        if flat_stats:
            # Nested stats should have the skill as top-level key
            assert data['skill'] in result._stats
            skill_data = result._stats[data['skill']]

            # Under the skill, the location should be a key
            assert data['location'] in skill_data
            location_data = skill_data[data['location']]

            # Each stat from the flat input should be in the nested structure
            for stat_name, stat_value in flat_stats.items():
                assert stat_name in location_data
                assert location_data[stat_name] == stat_value
        else:
            # Empty stats → empty nested dict
            assert result._stats == {}

    @given(data=generic_service_strategy())
    @settings(max_examples=200)
    def test_service_has_get_stats_for_skill_method(self, data):
        """Converted service must have get_stats_for_skill that returns flat stats.

        **Validates: Requirements 3.4**
        """
        result = GenericDefinitionManager.to_service_instance(data)
        assert callable(getattr(result, 'get_stats_for_skill', None))

        # Call with the service's own skill and location
        flat_result = result.get_stats_for_skill(
            skill=data['skill'],
            location=data['location'],
        )
        assert isinstance(flat_result, dict)

        # The flat result should contain all the original stats
        flat_stats = json.loads(data['stats_json'])
        for stat_name, stat_value in flat_stats.items():
            assert stat_name in flat_result
            assert flat_result[stat_name] == stat_value
