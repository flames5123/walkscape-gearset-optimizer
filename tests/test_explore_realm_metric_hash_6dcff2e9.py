"""Regression tests for explore_realm crediting in the metric-inputs hash
(follow-up to bug report 6dcff2e9, jwbail 2026-09-23).

A regional tool (Quickdraw map, Globetrotter's backpack) carries its entire
WE/double_action bonus under an `explore_realm` gate — credited only once the
character has explored the realm (custom stat `explored_realm_<realm>`) AND only
for activities whose LOCATION is in that realm. compute_metric_inputs_hash's
generic custom-stat handling indexes ONLY `activity_completion` gates, so
`explored_realm_*` was dropped from the hash. Result: a stored result computed
before the realm was explored (tool uncredited) never went stale once it became
credited — new_items / collectible scopes in that realm stayed "fresh" forever.

Fix: compute_metric_inputs_hash now folds the realm toggle(s) matching the
scope's location into the hash, location-precise (flipping one realm re-flags
only its own scopes).
"""
import json

import util.walkscape_constants  # noqa: F401
from util.stats_report.state_snapshot import CharacterStateSnapshot
from util.stats_report.metric_inputs import compute_metric_inputs_hash
from util.stats_report.precompute.build_dominators import _scope_regions


def _state(custom_stats):
    return CharacterStateSnapshot.from_json(json.dumps({
        "owned_items": [],
        "custom_stats": custom_stats,
        "skills_xp": {"crafting": 50_000_000, "hunting": 50_000_000},
        "reputation": {},
        "achievement_points": 100000,
        "coins": 100000000,
        "steps": 0,
    }))


# Sanity: barbantok is in jarvonia; red_coast is in gdte (a DIFFERENT realm).
def test_location_region_fixtures_hold():
    assert "jarvonia" in _scope_regions("barbantok")
    assert "jarvonia" not in _scope_regions("red_coast")
    assert "gdte" in _scope_regions("red_coast")


def test_new_items_hash_reflects_realm_toggle_for_in_realm_scope():
    """A new_items scope IN jarvonia must re-hash when explored_realm_jarvonia
    flips (this is what makes the map's crediting mark the scope stale)."""
    h_on = compute_metric_inputs_hash(_state({"explored_realm_jarvonia": True}),
                                      "new_items", "tools", "Tinkering", "barbantok", "NONE")
    h_off = compute_metric_inputs_hash(_state({"explored_realm_jarvonia": False}),
                                       "new_items", "tools", "Tinkering", "barbantok", "NONE")
    assert h_on != h_off


def test_realm_toggle_is_location_precise():
    """Flipping a DIFFERENT realm (gdte) must NOT change a jarvonia scope's hash
    — the fold-in is scoped to the scope's own location, not global."""
    base = {"explored_realm_jarvonia": True}
    h1 = compute_metric_inputs_hash(_state({**base, "explored_realm_gdte": False}),
                                    "new_items", "tools", "Tinkering", "barbantok", "NONE")
    h2 = compute_metric_inputs_hash(_state({**base, "explored_realm_gdte": True}),
                                    "new_items", "tools", "Tinkering", "barbantok", "NONE")
    assert h1 == h2


def test_out_of_realm_scope_unaffected_by_toggle():
    """A scope whose location is in a DIFFERENT realm (red_coast=gdte) must be
    unaffected by the jarvonia toggle."""
    h_on = compute_metric_inputs_hash(_state({"explored_realm_jarvonia": True}),
                                      "new_items", "gear", "Bodysurfing", "red_coast", "NONE")
    h_off = compute_metric_inputs_hash(_state({"explored_realm_jarvonia": False}),
                                       "new_items", "gear", "Bodysurfing", "red_coast", "NONE")
    assert h_on == h_off


def test_realm_toggle_applies_across_categories():
    """The fold-in is category-agnostic: xp/coins/chests in-realm scopes also
    re-hash on the toggle (new_items is the one the report highlighted, but the
    map speeds up every activity in the realm)."""
    for cat, sub in (("xp", "crafting"), ("coins", "crafting"), ("chests", "crafting_chest")):
        h_on = compute_metric_inputs_hash(_state({"explored_realm_jarvonia": True}),
                                          cat, sub, "Tinkering", "barbantok", "NONE")
        h_off = compute_metric_inputs_hash(_state({"explored_realm_jarvonia": False}),
                                           cat, sub, "Tinkering", "barbantok", "NONE")
        assert h_on != h_off, f"{cat} scope should re-hash on realm toggle"
