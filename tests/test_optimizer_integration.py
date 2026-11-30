#!/usr/bin/env python3
"""
Property-based tests for optimizer integration with generic definitions.

Properties tested:
- Property 12: Optimizer accepts generic definitions
- Property 13: Formula equivalence between generic and wiki activities

Validates: Requirements 7.1, 7.2, 7.4
"""

import math
import pytest
from hypothesis import given, settings, assume
import hypothesis.strategies as st

import sys
import os

# Ensure project root is on the path so we can import ui modules
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ui.generic_definitions import GenericActivityInfo, GenericDefinitionManager


# ============================================================================
# STRATEGIES
# ============================================================================

SKILL_NAMES = [
    'Agility', 'Fishing', 'Woodcutting', 'Mining', 'Foraging',
    'Smithing', 'Cooking', 'Carpentry', 'Crafting', 'Tailoring',
    'Hunting', 'Traveling',
]

LOCATION_NAMES = [
    'kallaheim', 'port_skildar', 'salsfirth', 'granfiddich',
    'vastalume', 'everhaven', 'blackspell_harbour', 'witched_woods',
    'mangrove_forest', 'farsand_coast',
]


def stats_strategy():
    """Generate a valid stats dict for get_expected_drop_rate."""
    return st.fixed_dictionaries({
        'work_efficiency': st.floats(min_value=0.0, max_value=0.50, allow_nan=False, allow_infinity=False),
        'double_action': st.floats(min_value=0.0, max_value=0.30, allow_nan=False, allow_infinity=False),
        'double_rewards': st.floats(min_value=0.0, max_value=0.30, allow_nan=False, allow_infinity=False),
        'steps_add': st.integers(min_value=-5, max_value=0),
        'steps_percent': st.floats(min_value=-0.10, max_value=0.0, allow_nan=False, allow_infinity=False),
    })


# ============================================================================
# MOCK CHARACTER
# ============================================================================

class MockCharacter:
    """Minimal character mock for testing get_expected_drop_rate."""

    def __init__(self, skill_levels=None):
        self.collectibles = []
        self.reputation = {}
        self._skill_levels = skill_levels or {}

    def get_skill_level(self, skill: str) -> int:
        return self._skill_levels.get(skill.lower(), 1)


# ============================================================================
# PROPERTY 12: Optimizer accepts generic definitions
# ============================================================================

EXPECTED_DETAIL_KEYS = [
    'current_steps',
    'expected_steps_per_action',
    'steps_per_reward_roll',
    'primary_xp_per_step',
]


class TestOptimizerAcceptsGenericDefinitions:
    """**Validates: Requirements 7.1, 7.2**

    Property 12: Optimizer accepts generic definitions.

    Generate valid generic activities with base_steps >= 10, max_efficiency > 0,
    valid skill, valid location. Call get_expected_drop_rate() with sample stats
    and verify no crash and valid output structure.
    """

    @given(
        base_steps=st.integers(min_value=10, max_value=10000),
        base_xp=st.floats(min_value=1.0, max_value=5000.0, allow_nan=False, allow_infinity=False),
        max_efficiency=st.floats(min_value=0.01, max_value=1.0, allow_nan=False, allow_infinity=False),
        skill=st.sampled_from(SKILL_NAMES),
        location=st.sampled_from(LOCATION_NAMES),
        required_level=st.integers(min_value=1, max_value=99),
        stats=stats_strategy(),
    )
    @settings(max_examples=200)
    def test_generic_activity_produces_valid_output(
        self, base_steps, base_xp, max_efficiency, skill, location,
        required_level, stats,
    ):
        """get_expected_drop_rate returns valid details dict without crashing."""
        activity = GenericActivityInfo(
            name='Test Generic Activity',
            primary_skill=skill,
            locations=[location],
            skill_requirements={skill: required_level},
            requirements={'keyword_counts': {}, 'achievement_points': 0, 'reputation': {}, 'activity_completions': {}},
            drop_table=[],
            secondary_drop_table=[],
            base_steps=base_steps,
            base_xp=base_xp,
            max_efficiency=max_efficiency,
        )

        char = MockCharacter(skill_levels={skill.lower(): max(required_level, 1)})

        # Should not crash
        results, details = activity.get_expected_drop_rate(
            stats, location=location, verbose=True, character=char,
        )

        # Results should be empty dict (no drops for generic)
        assert isinstance(results, dict)
        assert len(results) == 0

        # Details should have all expected keys
        assert isinstance(details, dict)
        for key in EXPECTED_DETAIL_KEYS:
            assert key in details, f"Missing key '{key}' in details"

        # current_steps must be >= 10 (game minimum)
        assert details['current_steps'] >= 10

        # expected_steps_per_action must be positive
        assert details['expected_steps_per_action'] > 0

        # steps_per_reward_roll must be positive
        assert details['steps_per_reward_roll'] > 0

        # primary_xp_per_step must be non-negative
        assert details['primary_xp_per_step'] >= 0

    @given(
        base_steps=st.integers(min_value=10, max_value=10000),
        base_xp=st.floats(min_value=1.0, max_value=5000.0, allow_nan=False, allow_infinity=False),
        max_efficiency=st.floats(min_value=0.01, max_value=1.0, allow_nan=False, allow_infinity=False),
        skill=st.sampled_from(SKILL_NAMES),
        location=st.sampled_from(LOCATION_NAMES),
        stats=stats_strategy(),
    )
    @settings(max_examples=200)
    def test_non_verbose_returns_dict(
        self, base_steps, base_xp, max_efficiency, skill, location, stats,
    ):
        """Non-verbose mode returns a plain dict (no tuple)."""
        activity = GenericActivityInfo(
            name='Test Activity',
            primary_skill=skill,
            locations=[location],
            skill_requirements={skill: 1},
            requirements={'keyword_counts': {}, 'achievement_points': 0, 'reputation': {}, 'activity_completions': {}},
            drop_table=[],
            secondary_drop_table=[],
            base_steps=base_steps,
            base_xp=base_xp,
            max_efficiency=max_efficiency,
        )

        char = MockCharacter(skill_levels={skill.lower(): 50})
        result = activity.get_expected_drop_rate(stats, location=location, character=char)

        assert isinstance(result, dict)
        assert len(result) == 0  # No drops for generic


# ============================================================================
# PROPERTY 13: Formula equivalence between generic and wiki activities
# ============================================================================

class TestFormulaEquivalence:
    """**Validates: Requirements 7.4**

    Property 13: Formula equivalence between generic and wiki activities.

    Pick a real wiki ActivityInfo, create a matching GenericActivityInfo with
    identical parameters, call get_expected_drop_rate() on both with the same
    stats dict and character, and compare the metric values — they should be
    identical.
    """

    def _make_generic_from_wiki(self, wiki_activity):
        """Create a GenericActivityInfo matching a wiki ActivityInfo."""
        return GenericActivityInfo(
            name=wiki_activity.name,
            primary_skill=wiki_activity.primary_skill,
            locations=list(wiki_activity.locations),
            skill_requirements=dict(wiki_activity.skill_requirements),
            requirements=dict(wiki_activity.requirements),
            drop_table=[],
            secondary_drop_table=[],
            base_steps=wiki_activity.base_steps,
            base_xp=wiki_activity.base_xp,
            max_efficiency=wiki_activity.max_efficiency,
        )

    def _compare_metrics(self, wiki_details, generic_details):
        """Compare the core metric values between wiki and generic details."""
        keys_to_compare = [
            'current_steps',
            'expected_steps_per_action',
            'steps_per_reward_roll',
            'primary_xp_per_step',
            'base_steps',
            'base_xp',
            'min_steps',
            'level_bonus_we_pct',
            'work_efficiency_before_max_pct',
            'work_efficiency_pct',
            'work_efficiency_max_pct',
            'double_action_pct',
            'double_rewards_pct',
            'flat_steps',
            'pct_steps_reduction',
            'current_efficiency',
            'steps_with_efficiency',
            'steps_after_min',
            'steps_with_pct',
            'steps_with_flat',
            'expected_paid_actions',
            'rewards_per_completion',
            'primary_xp_per_action',
        ]
        for key in keys_to_compare:
            wiki_val = wiki_details.get(key)
            generic_val = generic_details.get(key)
            if isinstance(wiki_val, float) and isinstance(generic_val, float):
                assert abs(wiki_val - generic_val) < 1e-9, (
                    f"Mismatch on '{key}': wiki={wiki_val}, generic={generic_val}"
                )
            else:
                assert wiki_val == generic_val, (
                    f"Mismatch on '{key}': wiki={wiki_val}, generic={generic_val}"
                )

    def test_skate_skiing_equivalence(self):
        """Skate Skiing: generic matches wiki with zero stats."""
        from util.autogenerated.activities import Activity

        wiki = Activity.SKATE_SKIING
        generic = self._make_generic_from_wiki(wiki)

        stats = {
            'work_efficiency': 0.0,
            'double_action': 0.0,
            'double_rewards': 0.0,
            'steps_add': 0,
            'steps_percent': 0.0,
        }
        char = MockCharacter(skill_levels={'agility': 50})

        _, wiki_details = wiki.get_expected_drop_rate(
            stats, location=None, verbose=True, character=char,
        )
        _, generic_details = generic.get_expected_drop_rate(
            stats, location=None, verbose=True, character=char,
        )

        self._compare_metrics(wiki_details, generic_details)

    def test_skate_skiing_equivalence_with_stats(self):
        """Skate Skiing: generic matches wiki with non-zero gear stats."""
        from util.autogenerated.activities import Activity

        wiki = Activity.SKATE_SKIING
        generic = self._make_generic_from_wiki(wiki)

        stats = {
            'work_efficiency': 0.15,
            'double_action': 0.08,
            'double_rewards': 0.05,
            'steps_add': -2,
            'steps_percent': -0.03,
        }
        char = MockCharacter(skill_levels={'agility': 70})

        _, wiki_details = wiki.get_expected_drop_rate(
            stats, location=None, verbose=True, character=char,
        )
        _, generic_details = generic.get_expected_drop_rate(
            stats, location=None, verbose=True, character=char,
        )

        self._compare_metrics(wiki_details, generic_details)

    def test_skate_skiing_equivalence_at_required_level(self):
        """Skate Skiing: generic matches wiki when skill == required level (no level WE)."""
        from util.autogenerated.activities import Activity

        wiki = Activity.SKATE_SKIING
        generic = self._make_generic_from_wiki(wiki)

        stats = {
            'work_efficiency': 0.10,
            'double_action': 0.0,
            'double_rewards': 0.0,
            'steps_add': 0,
            'steps_percent': 0.0,
        }
        # Skate Skiing requires Agility 20
        char = MockCharacter(skill_levels={'agility': 20})

        _, wiki_details = wiki.get_expected_drop_rate(
            stats, location=None, verbose=True, character=char,
        )
        _, generic_details = generic.get_expected_drop_rate(
            stats, location=None, verbose=True, character=char,
        )

        self._compare_metrics(wiki_details, generic_details)

    def test_soup_kitchen_volunteering_equivalence(self):
        """Soup Kitchen Volunteering: different skill (Cooking), generic matches wiki metrics."""
        from util.autogenerated.activities import Activity

        wiki = Activity.SOUP_KITCHEN_VOLUNTEERING
        generic = self._make_generic_from_wiki(wiki)

        stats = {
            'work_efficiency': 0.20,
            'double_action': 0.10,
            'double_rewards': 0.05,
            'steps_add': -1,
            'steps_percent': -0.02,
        }
        char = MockCharacter(skill_levels={'cooking': 40})

        _, wiki_details = wiki.get_expected_drop_rate(
            stats, location=None, verbose=True, character=char,
        )
        _, generic_details = generic.get_expected_drop_rate(
            stats, location=None, verbose=True, character=char,
        )

        self._compare_metrics(wiki_details, generic_details)

    def test_high_we_capped_at_max_efficiency(self):
        """When WE exceeds max_efficiency, both wiki and generic should cap identically."""
        from util.autogenerated.activities import Activity

        wiki = Activity.SKATE_SKIING  # max_efficiency=0.6
        generic = self._make_generic_from_wiki(wiki)

        # WE that exceeds max_efficiency (0.6): 0.40 gear + 0.25 level (20 levels * 0.0125) = 0.65
        stats = {
            'work_efficiency': 0.40,
            'double_action': 0.0,
            'double_rewards': 0.0,
            'steps_add': 0,
            'steps_percent': 0.0,
        }
        # 40 levels above required (20) = capped at 20 levels = 0.25 level WE
        char = MockCharacter(skill_levels={'agility': 60})

        _, wiki_details = wiki.get_expected_drop_rate(
            stats, location=None, verbose=True, character=char,
        )
        _, generic_details = generic.get_expected_drop_rate(
            stats, location=None, verbose=True, character=char,
        )

        self._compare_metrics(wiki_details, generic_details)
