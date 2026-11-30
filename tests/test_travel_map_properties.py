#!/usr/bin/env python3
"""
Property-based tests for TravelMap data rendering.

Property 3: Route color reflects assignment and validation status.
Property 4: All routes and locations from data files are rendered.

These tests validate the data contracts that TravelMap.js depends on,
and the color-mapping logic that updateRouteStatuses() must implement.
"""

import json
import os
import pytest
from hypothesis import given, settings
import hypothesis.strategies as st

# ============================================================================
# DATA FILE PATHS
# ============================================================================

_DATA_DIR = os.path.join(
    os.path.dirname(__file__), '..', 'ui', 'static', 'assets', 'map', 'data'
)

def _load_routes():
    with open(os.path.join(_DATA_DIR, 'routes.json'), encoding='utf-8') as f:
        groups = json.load(f)
    routes = []
    for group in groups:
        routes.extend(group.get('markers', []))
    return routes

def _load_locations():
    with open(os.path.join(_DATA_DIR, 'locations.json'), encoding='utf-8') as f:
        groups = json.load(f)
    locations = []
    for group in groups:
        if group.get('name') == 'Locations':
            locations.extend(group.get('markers', []))
    return locations


# ============================================================================
# Property 4: All routes and locations from data files are rendered
# ============================================================================

class TestMapDataRendering:
    """Property 4: All routes and locations from data files are rendered."""

    def test_all_routes_have_required_fields(self):
        """Every route has the fields TravelMap needs to render it."""
        routes = _load_routes()
        assert len(routes) > 0, "routes.json must contain at least one route"

        for route in routes:
            assert 'id' in route, f"Route missing 'id': {route.get('name')}"
            assert 'name' in route, f"Route missing 'name': {route.get('id')}"
            assert 'faction' in route, f"Route {route['id']} missing 'faction'"
            assert 'pathpoints' in route, f"Route {route['id']} missing 'pathpoints'"
            assert 'distance' in route, f"Route {route['id']} missing 'distance'"
            assert isinstance(route['pathpoints'], list), \
                f"Route {route['id']} pathpoints must be a list"
            assert len(route['pathpoints']) >= 2, \
                f"Route {route['id']} needs at least 2 pathpoints"

    def test_all_route_ids_are_unique(self):
        """Route IDs must be unique so routeLayers dict is correct."""
        routes = _load_routes()
        ids = [r['id'] for r in routes]
        assert len(ids) == len(set(ids)), \
            f"Duplicate route IDs found: {[i for i in ids if ids.count(i) > 1]}"

    def test_all_route_pathpoints_are_valid_coords(self):
        """Every pathpoint must be a [row, col] pair of numbers."""
        routes = _load_routes()
        for route in routes:
            for i, pt in enumerate(route['pathpoints']):
                assert len(pt) == 2, \
                    f"Route {route['id']} pathpoint {i} must have 2 elements"
                assert all(isinstance(v, (int, float)) for v in pt), \
                    f"Route {route['id']} pathpoint {i} must be numeric: {pt}"

    def test_all_route_factions_are_known(self):
        """Every route faction must be a known faction color key."""
        known_factions = {
            'jarvonia', 'gdte', 'syrenthia', 'halfling_rebels',
            'erdwise', 'wallisia', 'wrentmark',
        }
        routes = _load_routes()
        unknown = {r['faction'] for r in routes if r['faction'] not in known_factions}
        assert not unknown, f"Unknown factions in routes.json: {unknown}"

    def test_all_locations_have_required_fields(self):
        """Every location has the fields TravelMap needs to render it."""
        locations = _load_locations()
        assert len(locations) > 0, "locations.json must contain at least one location"

        for loc in locations:
            assert 'name' in loc, f"Location missing 'name': {loc}"
            assert 'coords' in loc, f"Location {loc.get('name')} missing 'coords'"
            assert len(loc['coords']) == 2, \
                f"Location {loc['name']} coords must be [row, col]"
            assert all(isinstance(v, (int, float)) for v in loc['coords']), \
                f"Location {loc['name']} coords must be numeric"

    def test_all_location_names_are_unique(self):
        """Location names must be unique for the locationData dict."""
        locations = _load_locations()
        names = [l['name'] for l in locations]
        assert len(names) == len(set(names)), \
            f"Duplicate location names: {[n for n in names if names.count(n) > 1]}"

    def test_kallaheim_exists_for_initial_center(self):
        """Kallaheim must exist so TravelMap can center the initial view."""
        locations = _load_locations()
        names = {l['name'] for l in locations}
        assert 'Kallaheim' in names, "Kallaheim must exist in locations.json"

    @given(st.data())
    @settings(max_examples=30)
    def test_random_route_has_valid_structure(self, data):
        """Randomly sampled routes all have valid structure for rendering."""
        routes = _load_routes()
        route = data.draw(st.sampled_from(routes))

        assert isinstance(route['id'], str) and route['id']
        assert isinstance(route['name'], str) and route['name']
        assert isinstance(route['faction'], str) and route['faction']
        assert isinstance(route['pathpoints'], list)
        assert len(route['pathpoints']) >= 2
        assert isinstance(route['distance'], (int, float))
        assert route['distance'] > 0

    @given(st.data())
    @settings(max_examples=30)
    def test_random_location_has_valid_coords(self, data):
        """Randomly sampled locations all have valid [row, col] coords."""
        locations = _load_locations()
        loc = data.draw(st.sampled_from(locations))

        coords = loc['coords']
        assert len(coords) == 2
        row, col = coords
        # Coords should be within the known map bounds (empirically: ~300-2500)
        assert 0 < row < 3000, f"Row {row} out of expected range for {loc['name']}"
        assert 0 < col < 3000, f"Col {col} out of expected range for {loc['name']}"


# ============================================================================
# Property 3: Route color reflects assignment and validation status
# ============================================================================

# Color constants mirroring travel-map.js
FACTION_COLORS = {
    'jarvonia':        '#bbdefa',
    'gdte':            '#a0e870',
    'syrenthia':       '#c7b6fc',
    'halfling_rebels': '#b8c375',
    'erdwise':         '#fec08d',
    'wallisia':        '#e8a060',
    'wrentmark':       '#f0d080',
}
STATUS_COLOR_UNMET = '#e05050'
STATUS_COLOR_UNASSIGNED = '#555555'


def resolve_route_color(status, gearset_color, faction_color):
    """
    Mirror the color-resolution logic from TravelMap.updateRouteStatuses().

    Returns the fill color that should be applied to the route polyline.
    """
    if status == 'assigned_met':
        return gearset_color or faction_color
    elif status == 'assigned_unmet':
        return STATUS_COLOR_UNMET
    else:  # 'unassigned'
        return STATUS_COLOR_UNASSIGNED


class TestRouteColorStatus:
    """Property 3: Route color reflects assignment and validation status."""

    def test_assigned_met_uses_gearset_color(self):
        """assigned_met → gearset color is used."""
        color = resolve_route_color('assigned_met', '#ff0000', '#bbdefa')
        assert color == '#ff0000'

    def test_assigned_met_falls_back_to_faction_color(self):
        """assigned_met with no gearset color → faction color."""
        color = resolve_route_color('assigned_met', None, '#bbdefa')
        assert color == '#bbdefa'

    def test_assigned_unmet_uses_red(self):
        """assigned_unmet → always red (#e05050), regardless of gearset color."""
        color = resolve_route_color('assigned_unmet', '#00ff00', '#bbdefa')
        assert color == STATUS_COLOR_UNMET

    def test_unassigned_uses_gray(self):
        """unassigned → always gray (#555555)."""
        color = resolve_route_color('unassigned', None, '#bbdefa')
        assert color == STATUS_COLOR_UNASSIGNED

    def test_unassigned_ignores_gearset_color(self):
        """unassigned → gray even if a gearset color is provided."""
        color = resolve_route_color('unassigned', '#ff0000', '#bbdefa')
        assert color == STATUS_COLOR_UNASSIGNED

    @given(
        gearset_color=st.from_regex(r'#[0-9a-f]{6}', fullmatch=True),
        faction=st.sampled_from(list(FACTION_COLORS.keys())),
    )
    @settings(max_examples=50)
    def test_assigned_met_always_uses_gearset_color(self, gearset_color, faction):
        """For any valid gearset color and faction, assigned_met uses gearset color."""
        faction_color = FACTION_COLORS[faction]
        color = resolve_route_color('assigned_met', gearset_color, faction_color)
        assert color == gearset_color

    @given(
        gearset_color=st.one_of(
            st.from_regex(r'#[0-9a-f]{6}', fullmatch=True),
            st.none(),
        ),
        faction=st.sampled_from(list(FACTION_COLORS.keys())),
    )
    @settings(max_examples=50)
    def test_assigned_unmet_always_red(self, gearset_color, faction):
        """For any gearset color and faction, assigned_unmet is always red."""
        faction_color = FACTION_COLORS[faction]
        color = resolve_route_color('assigned_unmet', gearset_color, faction_color)
        assert color == STATUS_COLOR_UNMET

    @given(
        gearset_color=st.one_of(
            st.from_regex(r'#[0-9a-f]{6}', fullmatch=True),
            st.none(),
        ),
        faction=st.sampled_from(list(FACTION_COLORS.keys())),
    )
    @settings(max_examples=50)
    def test_unassigned_always_gray(self, gearset_color, faction):
        """For any gearset color and faction, unassigned is always gray."""
        faction_color = FACTION_COLORS[faction]
        color = resolve_route_color('unassigned', gearset_color, faction_color)
        assert color == STATUS_COLOR_UNASSIGNED

    def test_all_faction_colors_are_valid_hex(self):
        """All faction color constants are valid 6-digit hex colors."""
        import re
        pattern = re.compile(r'^#[0-9a-fA-F]{6}$')
        for faction, color in FACTION_COLORS.items():
            assert pattern.match(color), \
                f"Faction {faction} has invalid color: {color}"

    def test_status_colors_are_valid_hex(self):
        """Status color constants are valid 6-digit hex colors."""
        import re
        pattern = re.compile(r'^#[0-9a-fA-F]{6}$')
        assert pattern.match(STATUS_COLOR_UNMET)
        assert pattern.match(STATUS_COLOR_UNASSIGNED)

    def test_status_colors_are_distinct(self):
        """Unmet and unassigned colors must be visually distinct."""
        assert STATUS_COLOR_UNMET != STATUS_COLOR_UNASSIGNED

    def test_all_routes_have_known_faction_color(self):
        """Every route in routes.json has a resolvable faction color."""
        routes = _load_routes()
        for route in routes:
            faction = route['faction']
            assert faction in FACTION_COLORS, \
                f"Route {route['id']} faction '{faction}' has no color mapping"
            color = resolve_route_color('unassigned', None, FACTION_COLORS[faction])
            assert color == STATUS_COLOR_UNASSIGNED  # unassigned always gray

    @given(st.data())
    @settings(max_examples=40)
    def test_random_route_color_resolution_is_deterministic(self, data):
        """Same inputs always produce the same color (no randomness)."""
        routes = _load_routes()
        route = data.draw(st.sampled_from(routes))
        status = data.draw(st.sampled_from(['assigned_met', 'assigned_unmet', 'unassigned']))
        gearset_color = data.draw(st.one_of(
            st.from_regex(r'#[0-9a-f]{6}', fullmatch=True),
            st.none(),
        ))
        faction_color = FACTION_COLORS.get(route['faction'], '#888888')

        color1 = resolve_route_color(status, gearset_color, faction_color)
        color2 = resolve_route_color(status, gearset_color, faction_color)
        assert color1 == color2
