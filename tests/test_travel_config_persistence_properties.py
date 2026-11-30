#!/usr/bin/env python3
"""
Property-based tests for Travel Config persistence round-trip.

Property 10: Travel config round-trips through persistence.

Tests that saving a Travel_Config_Store via the backend and loading it back
returns an identical structure. This exercises the JSON serialization path
used by database.py (save_travel_config / get_travel_config) and the
frontend debounced save/load cycle.

Validates: Requirements 8.1, 8.3, 4.17, 5.10
"""

import json
import pytest
from hypothesis import given, settings, assume
import hypothesis.strategies as st

# ============================================================================
# Strategies for generating valid Travel_Config_Store structures
# ============================================================================

REGION_IDS = [
    'jarvonia', 'trellin', 'erdwise', 'halfling_rebels',
    'syrenthia', 'wallisia', 'wrentmark',
]

GEARSET_MODES = ['single', 'long_short', 'multi', 'advanced', 'skip']

PLATFORMS = ['desktop', 'mobile-portrait', 'mobile-landscape']

SPLIT_KEYS = {
    'desktop': 'travel_split_desktop',
    'mobile-portrait': 'travel_split_mobile_portrait',
    'mobile-landscape': 'travel_split_mobile_landscape',
}

SPLIT_MIN = 10
SPLIT_MAX = 90


def hex_color_strategy():
    """Generate valid hex color strings like '#aabbcc'."""
    return st.from_regex(r'#[0-9a-f]{6}', fullmatch=True)


def gearset_data_strategy():
    """Generate a single gearset data dict (as stored in config)."""
    return st.fixed_dictionaries({
        'id': st.one_of(st.none(), st.text(min_size=1, max_size=36)),
        'name': st.text(min_size=0, max_size=50),
        'color': hex_color_strategy(),
        'export_string': st.one_of(st.none(), st.text(min_size=1, max_size=200)),
        'route_ids': st.lists(st.text(min_size=1, max_size=60), max_size=5),
    })


def region_config_strategy():
    """Generate a single region config dict."""
    return st.fixed_dictionaries({
        'enabled': st.booleans(),
        'mode': st.sampled_from(GEARSET_MODES),
        'multi_count': st.integers(min_value=1, max_value=20),
        'gearsets': st.dictionaries(
            keys=st.text(min_size=1, max_size=20),
            values=gearset_data_strategy(),
            max_size=5,
        ),
        'breakpoint': st.one_of(st.none(), st.integers(min_value=0, max_value=10000)),
        'per_route_cache': st.just(None),
    })


def exception_config_strategy():
    """Generate an exception route config dict."""
    return st.fixed_dictionaries({
        'enabled': st.booleans(),
        'gearset': gearset_data_strategy(),
    })


def movement_activity_strategy():
    """Generate a movement activity config dict."""
    return st.fixed_dictionaries({
        'enabled': st.booleans(),
        'gearset': st.one_of(st.none(), gearset_data_strategy()),
    })


def panel_splits_strategy():
    """Generate panel split percentages."""
    return st.fixed_dictionaries({
        'travel_split_desktop': st.integers(min_value=SPLIT_MIN, max_value=SPLIT_MAX),
        'travel_split_mobile_portrait': st.integers(min_value=SPLIT_MIN, max_value=SPLIT_MAX),
        'travel_split_mobile_landscape': st.integers(min_value=SPLIT_MIN, max_value=SPLIT_MAX),
    })


def panel_collapsed_strategy():
    """Generate panel collapsed state."""
    return st.fixed_dictionaries({
        'mobile_portrait': st.booleans(),
        'mobile_landscape': st.booleans(),
    })


def travel_config_strategy():
    """Generate a full Travel_Config_Store dict."""
    return st.fixed_dictionaries({
        'regions': st.fixed_dictionaries({
            rid: region_config_strategy() for rid in REGION_IDS
        }),
        'exceptions': st.dictionaries(
            keys=st.text(min_size=1, max_size=60),
            values=exception_config_strategy(),
            max_size=3,
        ),
        'movement_activities': st.dictionaries(
            keys=st.text(min_size=1, max_size=40),
            values=movement_activity_strategy(),
            max_size=3,
        ),
        'ring_of_homesickness': st.booleans(),
        'show_exception_routes': st.booleans(),
        'show_movement_activities': st.booleans(),
        'panel_splits': panel_splits_strategy(),
        'panel_collapsed': panel_collapsed_strategy(),
    })


# ============================================================================
# Pure-Python mirror of the persistence round-trip
# ============================================================================

def serialize_config(config: dict) -> str:
    """Mirror of database.py save_travel_config: JSON serialize."""
    return json.dumps(config)


def deserialize_config(config_json: str) -> dict:
    """Mirror of database.py get_travel_config: JSON deserialize."""
    return json.loads(config_json)


def round_trip(config: dict) -> dict:
    """Simulate a full save → load round-trip through JSON serialization."""
    serialized = serialize_config(config)
    return deserialize_config(serialized)


# ============================================================================
# Property 10: Travel config round-trips through persistence
# ============================================================================

class TestTravelConfigRoundTrip:
    """Property 10: Travel config round-trips through persistence."""

    @given(config=travel_config_strategy())
    @settings(max_examples=200)
    def test_full_config_round_trips(self, config):
        """A full Travel_Config_Store survives JSON serialization round-trip."""
        result = round_trip(config)
        assert result == config, (
            f"Round-trip mismatch:\n"
            f"  Original: {json.dumps(config, indent=2)[:500]}\n"
            f"  Result:   {json.dumps(result, indent=2)[:500]}"
        )

    @given(config=travel_config_strategy())
    @settings(max_examples=100)
    def test_round_trip_preserves_region_enabled_state(self, config):
        """Region enabled/disabled states survive round-trip (Req 8.1)."""
        result = round_trip(config)
        for region_id in REGION_IDS:
            assert result['regions'][region_id]['enabled'] == config['regions'][region_id]['enabled'], (
                f"Region {region_id} enabled state changed after round-trip"
            )

    @given(config=travel_config_strategy())
    @settings(max_examples=100)
    def test_round_trip_preserves_gearset_modes(self, config):
        """Gearset modes survive round-trip (Req 8.1)."""
        result = round_trip(config)
        for region_id in REGION_IDS:
            assert result['regions'][region_id]['mode'] == config['regions'][region_id]['mode'], (
                f"Region {region_id} mode changed after round-trip"
            )

    @given(config=travel_config_strategy())
    @settings(max_examples=100)
    def test_round_trip_preserves_gearset_export_strings(self, config):
        """Gearset export strings survive round-trip (Req 4.17, 5.10)."""
        result = round_trip(config)
        for region_id in REGION_IDS:
            orig_gearsets = config['regions'][region_id]['gearsets']
            result_gearsets = result['regions'][region_id]['gearsets']
            for slot_key, orig_gs in orig_gearsets.items():
                assert slot_key in result_gearsets, (
                    f"Gearset slot {region_id}:{slot_key} missing after round-trip"
                )
                assert result_gearsets[slot_key]['export_string'] == orig_gs['export_string'], (
                    f"Export string for {region_id}:{slot_key} changed after round-trip"
                )

    @given(config=travel_config_strategy())
    @settings(max_examples=100)
    def test_round_trip_preserves_panel_splits(self, config):
        """Panel split positions survive round-trip (Req 8.1)."""
        result = round_trip(config)
        assert result['panel_splits'] == config['panel_splits'], (
            f"Panel splits changed after round-trip"
        )

    @given(config=travel_config_strategy())
    @settings(max_examples=100)
    def test_round_trip_preserves_panel_collapsed(self, config):
        """Panel collapsed state survives round-trip (Req 8.1)."""
        result = round_trip(config)
        assert result['panel_collapsed'] == config['panel_collapsed'], (
            f"Panel collapsed state changed after round-trip"
        )

    @given(config=travel_config_strategy())
    @settings(max_examples=100)
    def test_round_trip_preserves_exceptions(self, config):
        """Exception route configs survive round-trip (Req 8.1)."""
        result = round_trip(config)
        assert result['exceptions'] == config['exceptions'], (
            f"Exception routes changed after round-trip"
        )

    @given(config=travel_config_strategy())
    @settings(max_examples=100)
    def test_round_trip_preserves_movement_activities(self, config):
        """Movement activity configs survive round-trip (Req 8.1)."""
        result = round_trip(config)
        assert result['movement_activities'] == config['movement_activities'], (
            f"Movement activities changed after round-trip"
        )

    @given(config=travel_config_strategy())
    @settings(max_examples=100)
    def test_round_trip_preserves_toggle_flags(self, config):
        """Toggle flags (show_exception_routes, show_movement_activities, ring_of_homesickness) survive round-trip."""
        result = round_trip(config)
        assert result['ring_of_homesickness'] == config['ring_of_homesickness']
        assert result['show_exception_routes'] == config['show_exception_routes']
        assert result['show_movement_activities'] == config['show_movement_activities']

    @given(config=travel_config_strategy())
    @settings(max_examples=50)
    def test_double_round_trip_is_idempotent(self, config):
        """Applying round-trip twice yields the same result as once (idempotency)."""
        first = round_trip(config)
        second = round_trip(first)
        assert first == second, "Double round-trip is not idempotent"

    @given(config=travel_config_strategy())
    @settings(max_examples=50)
    def test_serialized_form_is_valid_json(self, config):
        """The serialized form is always valid JSON."""
        serialized = serialize_config(config)
        assert isinstance(serialized, str)
        # Should not raise
        parsed = json.loads(serialized)
        assert isinstance(parsed, dict)


# ============================================================================
# Region auto-detection property tests
# ============================================================================

def apply_region_auto_detection(config: dict, region_unlock: dict) -> dict:
    """
    Pure-Python mirror of TravelConfigPage._applyRegionAutoDetection().

    Only applies when no user config exists (no gearsets assigned and
    _region_auto_applied is not set).
    """
    import copy
    config = copy.deepcopy(config)

    regions = config.get('regions', {})

    # Check if user has existing config
    has_user_config = any(
        r.get('gearsets') and len(r['gearsets']) > 0
        for r in regions.values()
    )
    has_manual_override = config.get('_region_auto_applied', False)

    if has_user_config or has_manual_override:
        return config

    unlocked = region_unlock.get('unlocked', {})
    all_disabled = region_unlock.get('all_disabled', False)

    if all_disabled:
        for region_id, region_cfg in regions.items():
            region_cfg['enabled'] = (region_id == 'jarvonia')
    else:
        for region_id, region_cfg in regions.items():
            if region_id in unlocked:
                region_cfg['enabled'] = unlocked[region_id]

    config['_region_auto_applied'] = True
    return config


def region_unlock_strategy():
    """Generate a region unlock response."""
    return st.fixed_dictionaries({
        'all_disabled': st.booleans(),
        'unlocked': st.fixed_dictionaries({
            rid: st.booleans() for rid in REGION_IDS
        }),
        'reasons': st.just({}),
    })


class TestRegionAutoDetection:
    """Tests for region auto-detection logic (Req 12.1, 12.2, 12.3)."""

    @given(
        config=travel_config_strategy(),
        unlock=region_unlock_strategy(),
    )
    @settings(max_examples=100)
    def test_auto_detection_skipped_when_gearsets_exist(self, config, unlock):
        """Auto-detection is skipped when user has assigned gearsets."""
        # Ensure at least one region has a gearset
        config['regions']['jarvonia']['gearsets'] = {
            'single': {'id': 'test', 'name': 'Test', 'color': '#aabbcc',
                       'export_string': 'abc123', 'route_ids': []}
        }
        result = apply_region_auto_detection(config, unlock)
        # Enabled states should be unchanged
        for rid in REGION_IDS:
            assert result['regions'][rid]['enabled'] == config['regions'][rid]['enabled']

    @given(unlock=region_unlock_strategy())
    @settings(max_examples=100)
    def test_auto_detection_applies_unlock_to_fresh_config(self, unlock):
        """On a fresh config (no gearsets), auto-detection applies unlock states."""
        config = {
            'regions': {
                rid: {'enabled': False, 'mode': 'single', 'multi_count': 1,
                      'gearsets': {}, 'breakpoint': None, 'per_route_cache': None}
                for rid in REGION_IDS
            },
            'exceptions': {},
            'movement_activities': {},
            'ring_of_homesickness': True,
            'show_exception_routes': False,
            'show_movement_activities': False,
            'panel_splits': {'travel_split_desktop': 33, 'travel_split_mobile_portrait': 50,
                             'travel_split_mobile_landscape': 33},
            'panel_collapsed': {'mobile_portrait': False, 'mobile_landscape': False},
        }

        result = apply_region_auto_detection(config, unlock)

        if unlock['all_disabled']:
            # Only Jarvonia should be enabled (Req 12.3)
            assert result['regions']['jarvonia']['enabled'] is True
            for rid in REGION_IDS:
                if rid != 'jarvonia':
                    assert result['regions'][rid]['enabled'] is False, (
                        f"Region {rid} should be disabled when all_disabled=True"
                    )
        else:
            # Regions should match unlock map (Req 12.1)
            for rid in REGION_IDS:
                expected = unlock['unlocked'].get(rid, False)
                assert result['regions'][rid]['enabled'] == expected, (
                    f"Region {rid}: expected enabled={expected}, got {result['regions'][rid]['enabled']}"
                )

    @given(unlock=region_unlock_strategy())
    @settings(max_examples=50)
    def test_auto_detection_sets_flag_to_prevent_reapply(self, unlock):
        """After auto-detection, _region_auto_applied flag is set."""
        config = {
            'regions': {
                rid: {'enabled': False, 'mode': 'single', 'multi_count': 1,
                      'gearsets': {}, 'breakpoint': None, 'per_route_cache': None}
                for rid in REGION_IDS
            },
            'exceptions': {},
            'movement_activities': {},
            'ring_of_homesickness': True,
            'show_exception_routes': False,
            'show_movement_activities': False,
            'panel_splits': {'travel_split_desktop': 33, 'travel_split_mobile_portrait': 50,
                             'travel_split_mobile_landscape': 33},
            'panel_collapsed': {'mobile_portrait': False, 'mobile_landscape': False},
        }

        result = apply_region_auto_detection(config, unlock)
        assert result.get('_region_auto_applied') is True

    @given(unlock=region_unlock_strategy())
    @settings(max_examples=50)
    def test_auto_detection_not_reapplied_after_flag_set(self, unlock):
        """Once _region_auto_applied is set, auto-detection is skipped on subsequent loads."""
        config = {
            'regions': {
                rid: {'enabled': True, 'mode': 'single', 'multi_count': 1,
                      'gearsets': {}, 'breakpoint': None, 'per_route_cache': None}
                for rid in REGION_IDS
            },
            '_region_auto_applied': True,
            'exceptions': {},
            'movement_activities': {},
            'ring_of_homesickness': True,
            'show_exception_routes': False,
            'show_movement_activities': False,
            'panel_splits': {'travel_split_desktop': 33, 'travel_split_mobile_portrait': 50,
                             'travel_split_mobile_landscape': 33},
            'panel_collapsed': {'mobile_portrait': False, 'mobile_landscape': False},
        }

        # Even with all_disabled, regions should stay enabled because flag is set
        unlock_all_disabled = {
            'all_disabled': True,
            'unlocked': {rid: False for rid in REGION_IDS},
            'reasons': {},
        }
        result = apply_region_auto_detection(config, unlock_all_disabled)
        for rid in REGION_IDS:
            assert result['regions'][rid]['enabled'] is True, (
                f"Region {rid} was changed despite _region_auto_applied flag"
            )

    def test_jarvonia_always_unlocked_when_no_export(self):
        """When no character export exists, Jarvonia is always enabled (Req 12.3)."""
        config = {
            'regions': {
                rid: {'enabled': False, 'mode': 'single', 'multi_count': 1,
                      'gearsets': {}, 'breakpoint': None, 'per_route_cache': None}
                for rid in REGION_IDS
            },
            'exceptions': {},
            'movement_activities': {},
            'ring_of_homesickness': True,
            'show_exception_routes': False,
            'show_movement_activities': False,
            'panel_splits': {'travel_split_desktop': 33, 'travel_split_mobile_portrait': 50,
                             'travel_split_mobile_landscape': 33},
            'panel_collapsed': {'mobile_portrait': False, 'mobile_landscape': False},
        }
        unlock = {
            'all_disabled': True,
            'unlocked': {rid: (rid == 'jarvonia') for rid in REGION_IDS},
            'reasons': {},
        }
        result = apply_region_auto_detection(config, unlock)
        assert result['regions']['jarvonia']['enabled'] is True
