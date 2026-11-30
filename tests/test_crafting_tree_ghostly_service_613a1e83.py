"""Regression tests for bug 613a1e83 — ghostly gear stats leaking into a
non-ghostly crafting-tree node.

Reporter (char "The G Word") was crafting an Elderhide tunic with the
**Marked Textiles** loom (Myriadian Arc — a non-ghostly location) and owned a
Spectral sewing needle, whose `tailoring.ghostly` block grants +2.5%
`double_rewards` ONLY when tailoring in a ghostly location. The crafting tree
showed 29% DR (ghostly bonus applied) while labelling the node Myriadian Arc;
the normal column-2 view correctly showed 26.5% (ghostly bonus excluded).
Switching the loom dropdown between Cursed Loom (Wraithwater, ghostly) and
Marked Textiles (Myriadian Arc, non-ghostly) never changed the displayed DR.

Two root causes, two fixes:

  1. `_get_gear_stats`/`_decode_gearset_stats` resolved the gear-stat location
     in auto mode by scanning for the FIRST compatible service in dict order
     (Cursed Loom / Wraithwater) while the service row used the BEST-by-WE
     service (Marked Textiles / Myriadian Arc). The two diverged, so gear
     stats were aggregated at a ghostly location the node wasn't using. Fixed
     by routing both through the shared `_resolve_best_service_for_recipe`
     helper (Python).

  2. The service dropdown handler in tree-node-card.js didn't clear the cached
     `gear_config.optimized_stats` on a service change (the location handler
     does), so `_get_gear_stats` short-circuited to stale ghostly stats. Fixed
     in JS (not covered here — these tests pin the Python resolution layer).

The Spectral sewing needle (Normal quality) grants:
  - tailoring.global  double_rewards = 1.0%  (everywhere)
  - tailoring.ghostly double_rewards = 2.5%  (ghostly locations only)
So gear DR must be 0.01 at Myriadian Arc and 0.035 at Wraithwater.
"""
import os
import sys

import pytest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

# Region set with the elderhide-tunic looms' regions unlocked so neither
# Marked Textiles (Myriadian Arc / gdte) nor Cursed Loom (Wraithwater /
# wallisia) gets filtered out of the auto candidate pool.
_FULL_UNLOCKS = {
    'region_unlocks': [
        'jarvonia', 'trellin', 'erdwise', 'gdte',
        'halfling_rebels', 'syrenthia', 'wallisia', 'wrentmark',
    ],
    'reputation': {},
}

_SPECTRAL_SEWING_NEEDLE_UUID = '21e77af1-87e5-4b8f-8b3f-77c884b08cac'
_RECIPE_NAME = 'Make an elderhide tunic'


def _game_data():
    import ui.crafting_tree as ct
    return ct._load_game_data()


def _service_ids(game_data):
    """Return (marked_textiles_id, cursed_loom_id) from the services dict."""
    ml = cl = None
    for sid, svc in game_data['services'].items():
        if svc.name == 'Marked Textiles':
            ml = sid
        elif svc.name == 'Cursed Loom':
            cl = sid
    return ml, cl


# ---------------------------------------------------------------------------
# Service resolution layer — the two looms and the auto pick.
# ---------------------------------------------------------------------------

def test_looms_have_expected_ghostly_status():
    """Sanity: the two Advanced Loom services sit at the expected locations."""
    import util.walkscape_constants as wc  # noqa: F401  (force import order)
    gd = _game_data()
    looms = {svc.name: svc for svc in gd['services'].values()
             if svc.name in ('Marked Textiles', 'Cursed Loom')}
    assert looms['Marked Textiles'].location.name == 'Myriadian Arc'
    assert looms['Marked Textiles'].location.is_in_region('ghostly') is False
    assert looms['Cursed Loom'].location.name == 'Wraithwater'
    assert looms['Cursed Loom'].location.is_in_region('ghostly') is True


def test_resolve_best_service_auto_picks_non_ghostly_marked_textiles():
    """In auto/__best__ mode the elderhide-tunic node uses Marked Textiles
    (higher WE, non-ghostly) — NOT the first-compatible Cursed Loom."""
    import ui.crafting_tree as ct
    gd = _game_data()
    recipe = gd['recipes'][_RECIPE_NAME]
    svc = ct._resolve_best_service_for_recipe(
        recipe, recipe.skill, gd, _FULL_UNLOCKS, '__best__')
    assert svc is not None
    assert svc.name == 'Marked Textiles'
    assert svc.location.name == 'Myriadian Arc'
    assert svc.location.is_in_region('ghostly') is False


def test_resolve_best_service_honors_explicit_pick():
    """An explicit loom selection wins over the best-WE auto pick."""
    import ui.crafting_tree as ct
    gd = _game_data()
    recipe = gd['recipes'][_RECIPE_NAME]
    ml, cl = _service_ids(gd)

    svc_cursed = ct._resolve_best_service_for_recipe(
        recipe, recipe.skill, gd, _FULL_UNLOCKS, cl)
    assert svc_cursed.name == 'Cursed Loom'
    assert svc_cursed.location.is_in_region('ghostly') is True

    svc_marked = ct._resolve_best_service_for_recipe(
        recipe, recipe.skill, gd, _FULL_UNLOCKS, ml)
    assert svc_marked.name == 'Marked Textiles'
    assert svc_marked.location.is_in_region('ghostly') is False


def test_gear_stat_location_consistent_with_service_row():
    """Invariant that broke in the bug: the location `_get_best_service_stats`
    reports (service row) must equal the location
    `_resolve_best_service_for_recipe` resolves (gear-stat context). They used
    to diverge (first-compatible vs best-WE)."""
    import ui.crafting_tree as ct
    gd = _game_data()
    recipe = gd['recipes'][_RECIPE_NAME]
    for sel in ('__best__', None):
        _, svc_name = ct._get_best_service_stats(
            recipe, recipe.skill, gd, _FULL_UNLOCKS, sel)
        svc = ct._resolve_best_service_for_recipe(
            recipe, recipe.skill, gd, _FULL_UNLOCKS, sel)
        assert svc_name == f"{svc.name} ({svc.location.name})", (
            f"service row says {svc_name!r} but gear-stat context resolves "
            f"to {svc.name} ({svc.location.name}) — they must match"
        )


# ---------------------------------------------------------------------------
# End-to-end gear-stat aggregation through _get_gear_stats. This is the bug
# the user actually saw: the Spectral needle's ghostly +2.5% DR applied at a
# non-ghostly loom.
# ---------------------------------------------------------------------------

def _needle_export():
    from util.gearset_utils import encode_gearset
    from util.autogenerated.equipment import Item
    needle = Item.by_uuid(_SPECTRAL_SEWING_NEEDLE_UUID, 'normal')
    assert needle is not None, "Spectral sewing needle must resolve"
    return encode_gearset({'tool0': needle})


def _tunic_node(selected_service_id, export):
    # No optimized_stats -> forces the optimized_export decode path (which is
    # exactly what the JS fix triggers by nulling optimized_stats on a service
    # change).
    return {
        'source_type': 'recipe',
        'source_id': _RECIPE_NAME,
        'selected_location_id': None,
        'selected_service_id': selected_service_id,
        'gear_config': {'optimized_export': export},
    }


def test_gear_dr_excludes_ghostly_at_marked_textiles():
    """At Marked Textiles (Myriadian Arc, non-ghostly) only the needle's
    global +1.0% DR applies — the ghostly +2.5% must be excluded."""
    import ui.crafting_tree as ct
    gd = _game_data()
    ml, _ = _service_ids(gd)
    stats = ct._get_gear_stats(_tunic_node(ml, _needle_export()), _FULL_UNLOCKS, gd)
    assert stats.get('double_rewards') == pytest.approx(0.01)
    assert not any('ECTOPLASM' in k for k in stats), (
        "ghostly-only ItemFindingCategory.ECTOPLASM must not leak into a "
        "non-ghostly loom"
    )


def test_gear_dr_includes_ghostly_at_cursed_loom():
    """At Cursed Loom (Wraithwater, ghostly) the needle's ghostly +2.5% DR
    stacks on the global +1.0% -> 0.035."""
    import ui.crafting_tree as ct
    gd = _game_data()
    _, cl = _service_ids(gd)
    stats = ct._get_gear_stats(_tunic_node(cl, _needle_export()), _FULL_UNLOCKS, gd)
    assert stats.get('double_rewards') == pytest.approx(0.035)


def test_gear_dr_auto_mode_matches_marked_textiles():
    """Auto/__best__ resolves to the non-ghostly Marked Textiles, so the
    displayed gear DR must match the explicit Marked Textiles value (0.01) —
    NOT the first-compatible Cursed Loom value (0.035)."""
    import ui.crafting_tree as ct
    gd = _game_data()
    stats = ct._get_gear_stats(_tunic_node('__best__', _needle_export()), _FULL_UNLOCKS, gd)
    assert stats.get('double_rewards') == pytest.approx(0.01)


def test_ghostly_toggle_difference_is_exactly_needle_bonus():
    """Switching the loom must move DR by exactly the needle's ghostly
    bonus (2.5%) — the behaviour the user reported as broken (no change)."""
    import ui.crafting_tree as ct
    gd = _game_data()
    ml, cl = _service_ids(gd)
    export = _needle_export()
    dr_marked = ct._get_gear_stats(_tunic_node(ml, export), _FULL_UNLOCKS, gd).get('double_rewards')
    dr_cursed = ct._get_gear_stats(_tunic_node(cl, export), _FULL_UNLOCKS, gd).get('double_rewards')
    assert dr_cursed - dr_marked == pytest.approx(0.025)
