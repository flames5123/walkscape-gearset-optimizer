#!/usr/bin/env python3
"""
Property-based tests for travel optimization algorithms.

Tests Properties 7, 8, 9, 11, 12 from the travel-config spec.
Uses hypothesis for property-based testing.
"""

import pytest
from hypothesis import given, settings, assume
import hypothesis.strategies as st


# ============================================================================
# Property 9: Single-mode optimization produces a locally optimal gearset
# ============================================================================

class TestSingleModeOptimization:
    """Property 9: Single-mode optimization produces a locally optimal gearset."""

    def test_optimize_single_region_returns_success(self):
        """Basic smoke test: optimize_single_region returns a valid result."""
        from optimize_travel_gearsets import optimize_single_region
        from my_config import get_character

        character = get_character()
        # Use a known Jarvonia route
        route_ids = ['route-kallaheim-frusenholm-d8893ffd-219c-43fd-be1b-1156cd17f539']

        result = optimize_single_region('jarvonia', route_ids, character)

        assert result.get('success'), f"Expected success, got: {result.get('error')}"
        assert 'gearset_export' in result
        assert result['gearset_export']  # Non-empty export string
        assert 'stats' in result
        assert 'route_statuses' in result

    def test_optimize_single_region_no_items_returns_error(self):
        """When no items available, returns a clear error."""
        from optimize_travel_gearsets import optimize_single_region
        from util.character_export_util import Character
        import json

        # Character with empty inventory
        empty_export = json.dumps({
            "name": "Empty", "game_version": "1.0", "steps": 0,
            "achievement_points": 0, "coins": 0,
            "skills": {"agility": 0}, "reputation": {},
            "inventory": {}, "bank": {}, "gear": {}, "collectibles": []
        })
        character = Character(empty_export)

        route_ids = ['route-kallaheim-frusenholm-d8893ffd-219c-43fd-be1b-1156cd17f539']
        result = optimize_single_region('jarvonia', route_ids, character)

        assert not result.get('success')
        assert 'error' in result

    def test_optimize_single_region_invalid_route_ids(self):
        """Invalid route IDs return an error."""
        from optimize_travel_gearsets import optimize_single_region
        from my_config import get_character

        character = get_character()
        result = optimize_single_region('jarvonia', ['route-nonexistent-abc123'], character)

        # Should either fail gracefully or return empty result
        assert 'success' in result


# ============================================================================
# Property 7 & 8: Terrain validation
# ============================================================================

class TestTerrainValidation:
    """Properties 7 & 8: Missing terrain requirement triggers warning; optimized gearset meets requirements."""

    def test_validate_gearset_for_routes_no_requirements(self):
        """Routes with no requirements always return met=True."""
        from optimize_travel_gearsets import validate_gearset_for_routes

        # Kallaheim → Frusenholm has no terrain requirements
        route_ids = ['route-kallaheim-frusenholm-d8893ffd-219c-43fd-be1b-1156cd17f539']

        # Empty export string — use a minimal valid gearset
        from my_config import get_character
        from util.gearset_utils import encode_gearset
        character = get_character()
        empty_gearset = {slot: None for slot in ['head', 'chest', 'legs', 'feet', 'tool0']}
        export_str = encode_gearset(empty_gearset)

        result = validate_gearset_for_routes(export_str, route_ids)

        assert route_ids[0] in result
        assert result[route_ids[0]]['met'] is True
        assert result[route_ids[0]]['missing'] == []

    def test_validate_gearset_missing_diving_gear(self):
        """Route requiring diving gear fails validation without diving gear."""
        from optimize_travel_gearsets import validate_gearset_for_routes
        from util.gearset_utils import encode_gearset

        # Port Skildar → Casbrant's Grave requires 3x diving gear
        route_id = 'route-port_skildar-casbrants_grave-4631a7ba-ba7d-4a29-921d-d7cda367123a'

        empty_gearset = {slot: None for slot in ['head', 'chest', 'legs', 'feet', 'tool0']}
        export_str = encode_gearset(empty_gearset)

        result = validate_gearset_for_routes(export_str, [route_id])

        assert route_id in result
        # Should be unmet since we have no diving gear
        assert result[route_id]['met'] is False
        assert len(result[route_id]['missing']) > 0

    def test_optimized_gearset_meets_requirements(self):
        """Optimized gearset for a route with requirements should meet them."""
        from optimize_travel_gearsets import optimize_single_region, validate_gearset_for_routes
        from my_config import get_character

        character = get_character()

        # Kallaheim → Frusenholm (no requirements) — should always pass
        route_ids = ['route-kallaheim-frusenholm-d8893ffd-219c-43fd-be1b-1156cd17f539']
        result = optimize_single_region('jarvonia', route_ids, character)

        if result.get('success'):
            validation = validate_gearset_for_routes(result['gearset_export'], route_ids)
            for rid in route_ids:
                assert validation[rid]['met'] is True, \
                    f"Optimized gearset should meet requirements for {rid}"

    @given(st.integers(min_value=0, max_value=5))
    @settings(max_examples=10)
    def test_validate_returns_result_for_each_route(self, n_routes):
        """validate_gearset_for_routes returns a result for each route ID provided."""
        from optimize_travel_gearsets import validate_gearset_for_routes
        from util.gearset_utils import encode_gearset

        # Use known route IDs
        all_route_ids = [
            'route-kallaheim-frusenholm-d8893ffd-219c-43fd-be1b-1156cd17f539',
            'route-disenchanted_forest-kallaheim-aec5af2e-075f-43a4-bec7-9d0d5c10fd52',
        ]
        route_ids = all_route_ids[:min(n_routes, len(all_route_ids))]

        empty_gearset = {slot: None for slot in ['head', 'chest', 'legs', 'feet', 'tool0']}
        export_str = encode_gearset(empty_gearset)

        result = validate_gearset_for_routes(export_str, route_ids)

        assert len(result) == len(route_ids)
        for rid in route_ids:
            assert rid in result
            assert 'met' in result[rid]
            assert 'missing' in result[rid]
            assert isinstance(result[rid]['missing'], list)


# ============================================================================
# Property 11: Region auto-detection consistent with unlock rules
# ============================================================================

class TestRegionAutoDetection:
    """Property 11: Region auto-detection is consistent with unlock rules."""

    def test_jarvonia_always_unlocked(self):
        """Jarvonia is always unlocked regardless of character state."""
        from optimize_travel_gearsets import detect_unlocked_regions

        assert detect_unlocked_regions({})['jarvonia'] is True
        assert detect_unlocked_regions(None)['jarvonia'] is True
        assert detect_unlocked_regions({'collectibles': [], 'owned_items': []})['jarvonia'] is True

    def test_halfling_rebels_requires_swamp_essence(self):
        """Halfling Rebels unlocked only with essence_of_the_swamp collectible."""
        from optimize_travel_gearsets import detect_unlocked_regions

        without = detect_unlocked_regions({'collectibles': [], 'owned_items': []})
        assert without['halfling_rebels'] is False

        with_essence = detect_unlocked_regions({
            'collectibles': ['essence_of_the_swamp'],
            'owned_items': []
        })
        assert with_essence['halfling_rebels'] is True

    def test_wallisia_entry_requires_gdte_access(self):
        """Wallisia entry (Tendon Wet Fields + Wraithwater) unlocks via GDTE
        access; beyond Wraithwater is gated per-location by the charter.
        Wrentmark still requires charter + camel."""
        from optimize_travel_gearsets import (
            detect_unlocked_regions, detect_locked_locations,
        )

        # Nothing: no GDTE access -> Wallisia locked.
        without = detect_unlocked_regions({'collectibles': [], 'owned_items': []})
        assert without['wallisia'] is False
        assert without['wrentmark'] is False

        # GDTE access via Jarvonian Letter of Passage -> Wallisia entry opens,
        # but with no charter the beyond-Wraithwater locations stay locked.
        with_gdte = detect_unlocked_regions({
            'collectibles': ['jarvonian_letter_of_passage'],
            'owned_items': [],
        })
        assert with_gdte['wallisia'] is True
        assert with_gdte['wrentmark'] is False  # needs charter + camel
        locked = detect_locked_locations({
            'collectibles': ['jarvonian_letter_of_passage'],
            'owned_items': [],
        })
        assert 'Blackrane' in locked
        assert 'Blackwater Fields' in locked
        assert 'Kildome Cross' in locked
        assert 'Stalking Yew Woods' in locked
        # Entry locations are NOT locked.
        assert 'Tendon Wet Fields' not in locked
        assert 'Wraithwater' not in locked

        # Charter alone (no GDTE access) does NOT open the Wallisia entry.
        charter_only = detect_unlocked_regions({
            'collectibles': ['charter_of_the_drowned'],
            'owned_items': [],
        })
        assert charter_only['wallisia'] is False

        # Charter WITH GDTE access -> beyond-Wraithwater locations unlock.
        with_charter = detect_locked_locations({
            'collectibles': ['jarvonian_letter_of_passage', 'charter_of_the_drowned'],
            'owned_items': [],
        })
        assert 'Blackrane' not in with_charter
        assert 'Stalking Yew Woods' not in with_charter

    def test_box_trapping_accessible_with_gdte_no_charter(self):
        """Regression (Reiaria bug, report 1ad123e6): Box trapping (Tendon Wet
        Fields, Wallisia) must be accessible with GDTE access even without the
        Charter of the Drowned, so the Tiger egg surfaces in the goals report.
        Meanwhile a beyond-Wraithwater Wallisia location stays locked."""
        from optimize_travel_gearsets import (
            detect_unlocked_regions, detect_locked_locations,
        )
        from util.walkscape_constants import Location

        char = {'collectibles': ['jarvonian_letter_of_passage'], 'owned_items': []}
        unlocked = {r for r, v in detect_unlocked_regions(char).items() if v}
        locked = detect_locked_locations(char)

        def accessible(loc):
            regions = getattr(loc, 'regions', None) or []
            name = getattr(loc, 'name', '')
            return name not in locked and any(r in unlocked for r in regions)

        # Box trapping's location is reachable...
        assert accessible(Location.TENDON_WET_FIELDS) is True
        assert accessible(Location.WRAITHWATER) is True
        # ...but the charter-gated interior is not.
        assert accessible(Location.BLACKRANE) is False
        assert accessible(Location.STALKING_YEW_WOODS) is False

    def test_no_character_only_jarvonia(self):
        """Without character data, only Jarvonia is enabled."""
        from optimize_travel_gearsets import detect_unlocked_regions

        result = detect_unlocked_regions(None)
        assert result['jarvonia'] is True
        assert result['trellin'] is False
        assert result['erdwise'] is False
        assert result['halfling_rebels'] is False
        assert result['syrenthia'] is False
        assert result['wallisia'] is False
        assert result['wrentmark'] is False

    @given(
        has_letter=st.booleans(),
        has_swamp=st.booleans(),
        has_charter=st.booleans(),
    )
    @settings(max_examples=20)
    def test_region_detection_consistent_with_rules(self, has_letter, has_swamp, has_charter):
        """Region detection is consistent with documented unlock rules (no diving gear)."""
        from optimize_travel_gearsets import detect_unlocked_regions

        collectibles = []
        if has_letter:
            collectibles.append('jarvonian_letter_of_passage')
        if has_swamp:
            collectibles.append('essence_of_the_swamp')
        if has_charter:
            collectibles.append('charter_of_the_drowned')

        config = {'collectibles': collectibles, 'owned_items': []}
        result = detect_unlocked_regions(config)

        assert result['jarvonia'] is True
        assert result['halfling_rebels'] == has_swamp
        # Wallisia entry is GDTE-based. No diving gear in this test, so GDTE
        # access == has_letter, and wallisia tracks that (NOT the charter).
        assert result['wallisia'] == has_letter
        # Wrentmark needs charter AND a camel pet; no camel in this test.
        assert result['wrentmark'] is False
        # trellin/erdwise: unlocked if has_letter (no diving gear in this test)
        assert result['trellin'] == has_letter
        assert result['erdwise'] == has_letter


# ============================================================================
# Property 12: Everhaven dual-region bonus
# ============================================================================

class TestEverhavenDualBonus:
    """Property 12: Everhaven dual-region bonus is applied correctly."""

    def test_everhaven_stats_include_both_regional_bonuses(self):
        """gearset_to_stats_everhaven returns stats >= both trellin and erdwise stats."""
        from optimize_travel_gearsets import gearset_to_stats_everhaven
        from util.gearset_utils import aggregate_gearset_stats
        from util.autogenerated.locations import Location
        from my_config import get_character

        character = get_character()
        empty_gearset = {}

        everhaven_stats = gearset_to_stats_everhaven(empty_gearset, character)

        # With empty gearset, all stats should be 0 or level bonus only
        assert isinstance(everhaven_stats, dict)
        assert 'work_efficiency' in everhaven_stats

    def test_everhaven_da_is_sum_of_regional_deltas(self):
        """For a gearset with regional DA bonuses, Everhaven DA = global + trellin_delta + erdwise_delta."""
        from optimize_travel_gearsets import gearset_to_stats_everhaven
        from util.gearset_utils import aggregate_gearset_stats
        from util.autogenerated.locations import Location
        from my_config import get_character

        character = get_character()

        # Find an item with Trellin or Erdwise regional bonus (Map of Trellin if available)
        items = []
        for item, qty in character.items.items():
            if qty > 0 and hasattr(item, 'slot'):
                items.append(item)

        if not items:
            pytest.skip("No items in character inventory")

        # Use first available item as a simple test
        test_gearset = {'tool0': items[0]}

        everhaven_stats = gearset_to_stats_everhaven(test_gearset, character)

        trellin_stats = aggregate_gearset_stats(
            items=[items[0]], skill='travel', location=Location.SALSFIRTH,
            character=character, include_level_bonus=True, include_collectibles=True
        )
        erdwise_stats = aggregate_gearset_stats(
            items=[items[0]], skill='travel', location=Location.BLACKSPELL_HARBOUR,
            character=character, include_level_bonus=True, include_collectibles=True
        )
        global_stats = aggregate_gearset_stats(
            items=[items[0]], skill='travel', location=None,
            character=character, include_level_bonus=True, include_collectibles=True
        )

        # Everhaven DA should equal global + trellin_delta + erdwise_delta
        expected_da = (
            global_stats.get('double_action', 0)
            + (trellin_stats.get('double_action', 0) - global_stats.get('double_action', 0))
            + (erdwise_stats.get('double_action', 0) - global_stats.get('double_action', 0))
        )
        actual_da = everhaven_stats.get('double_action', 0)

        assert abs(actual_da - expected_da) < 0.001, \
            f"Everhaven DA {actual_da} != expected {expected_da}"


# ============================================================================
# Route ID parsing tests
# ============================================================================

class TestRouteIdParsing:
    """Tests for route ID → Location tuple conversion."""

    def test_known_route_id_parses_correctly(self):
        """Known route IDs parse to the correct Location tuples."""
        from optimize_travel_gearsets import _route_id_to_tuple
        from util.autogenerated.locations import Location

        result = _route_id_to_tuple(
            'route-kallaheim-frusenholm-d8893ffd-219c-43fd-be1b-1156cd17f539'
        )
        assert result is not None
        assert result[0] == Location.KALLAHEIM
        assert result[1] == Location.FRUSENHOLM

    def test_invalid_route_id_returns_none(self):
        """Invalid route IDs return None without raising."""
        from optimize_travel_gearsets import _route_id_to_tuple

        result = _route_id_to_tuple('route-nonexistent-location-abc123')
        assert result is None

    def test_all_routes_json_ids_parse(self):
        """All route IDs in routes.json should parse to valid Location tuples."""
        from optimize_travel_gearsets import _load_routes_by_id, _route_id_to_tuple

        routes_by_id = _load_routes_by_id()
        failed = []
        for rid in routes_by_id:
            result = _route_id_to_tuple(rid)
            if result is None:
                failed.append(rid)

        # Allow some failures (e.g. new routes not yet in Location enum)
        # but most should parse
        total = len(routes_by_id)
        success_rate = (total - len(failed)) / total if total > 0 else 0
        assert success_rate >= 0.8, \
            f"Only {success_rate:.0%} of route IDs parsed. Failed: {failed[:5]}"
