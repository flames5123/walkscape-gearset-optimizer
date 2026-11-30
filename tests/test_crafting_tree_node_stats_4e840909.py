#!/usr/bin/env python3
"""Regression test for bug 4e840909.

User report (2026-06-26): for a "Brew saltrum" crafting-tree node with a
brewing/diving gearset at the Underwater Kitchen (Vastalume), the activity
bonuses on the crafting-tree optimizer disagreed with the normal activity
output screen ("equip"). The activity screen correctly showed
WE 95%, DA 6.5%, DR 51%, NMC 52%, steps +2, but the crafting-tree node showed
the wrong WE and DR.

Three independent root causes, all in ui/crafting_tree.py, made the
crafting-tree node-stat path diverge from the canonical activity-output path
(util.gearset_utils.aggregate_gearset_stats + service stats):

1. Collectible bonuses were dropped. session_data stores collectibles as raw
   export-name strings, but _get_collectible_stats fed them straight into
   calculate_collectible_stats (which expects CollectibleInstance objects).
   Every entry raised AttributeError, the bare except returned {}, and the
   location-gated collectible double_rewards (+0.02) never reached the node.

2. Collectibles were aggregated with location=None, so even once parsed the
   location-gated bonuses would not apply. They must be evaluated at the same
   location as gear/service stats (the node's resolved stat location).

3. The locked Fruit cake consumable's +18% double_rewards was dropped. The
   Gearset class gained a `_consumable` attribute that get_all_items() does
   NOT return, so _decode_gearset_stats' `setattr(gearset, '_consumable', ...)`
   silently discarded the consumable instead of folding it via
   extra_locked_items.

And one display issue:

4. The displayed WE was capped at the recipe's max_efficiency (0.9), while the
   activity-output screen shows the full effective WE (0.95). The cap only
   limits the steps benefit, not the displayed stat.

The fix makes calculate_node_metrics' stats_used match the activity-output
screen exactly: WE 0.95, DR 0.51, NMC 0.52, DA 0.065, steps +2.
"""

import json
import os
import sys

import pytest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

_FIXTURE = os.path.join(
    _ROOT, 'tests', 'fixtures', 'crafting_tree_node_stats_4e840909.json'
)


@pytest.fixture(scope="module")
def game_data():
    from ui.crafting_tree import _load_game_data
    return _load_game_data()


@pytest.fixture(scope="module")
def fixture():
    with open(_FIXTURE) as f:
        return json.load(f)


def _resolved_recipe_node(node):
    """Mirror the way calculate_node_metrics resolves a 'best (auto)' node to
    its chosen underlying recipe before computing the displayed stats."""
    n = dict(node)
    if n.get('source_type') == 'best':
        n['source_type'] = n.get('underlying_source_type')
        n['source_id'] = n.get('underlying_source_id')
    return n


def test_node_stats_match_activity_output(game_data, fixture):
    """The crafting-tree node's displayed bonuses must equal the activity
    output screen: WE 0.95, DR 0.51, NMC 0.52, DA 0.065, steps +2."""
    import ui.crafting_tree as ct

    node = _resolved_recipe_node(fixture['node'])
    res = ct.calculate_node_metrics(
        node, [], [], game_data, fixture['session_data'],
        fixture['global_settings'], is_root=True,
    )
    su = res['stats_used']
    exp = fixture['expected_stats_used']

    assert su['WE'] == pytest.approx(exp['WE'], abs=1e-4), (
        f"WE {su['WE']:.4f} != expected {exp['WE']} — the activity-output "
        f"screen shows the full effective WE (level bonus included, not "
        f"capped at max_efficiency)"
    )
    assert su['DR'] == pytest.approx(exp['DR'], abs=1e-4), (
        f"DR {su['DR']:.4f} != expected {exp['DR']} — location-gated "
        f"collectible double_rewards + the locked consumable must be included"
    )
    assert su['NMC'] == pytest.approx(exp['NMC'], abs=1e-4)
    assert su['DA'] == pytest.approx(exp['DA'], abs=1e-4)
    assert int(su['flat']) == int(exp['flat'])


def test_displayed_we_not_capped_at_max_efficiency(game_data, fixture):
    """WE display regression: effective WE (0.95) exceeds the recipe's
    max_efficiency (0.9) and must be shown uncapped."""
    import ui.crafting_tree as ct

    node = _resolved_recipe_node(fixture['node'])
    recipe = game_data['recipes'].get(node['source_id'])
    assert recipe is not None and recipe.max_efficiency == pytest.approx(0.9)

    res = ct.calculate_node_metrics(
        node, [], [], game_data, fixture['session_data'],
        fixture['global_settings'], is_root=True,
    )
    assert res['stats_used']['WE'] > recipe.max_efficiency, (
        "displayed WE must not be capped at max_efficiency"
    )


def test_get_collectible_stats_parses_export_name_strings(fixture):
    """_get_collectible_stats must resolve raw export-name strings into
    CollectibleInstance objects instead of silently returning {}."""
    import ui.crafting_tree as ct

    session_data = fixture['session_data']
    collectibles = session_data.get('collectibles', [])
    assert collectibles and all(isinstance(c, str) for c in collectibles), (
        "fixture must carry raw string collectibles to exercise the bug"
    )

    # At the node's underwater location the collectible set grants
    # double_rewards; with the pre-fix code this came back empty.
    stats = ct._get_collectible_stats(session_data, 'Cooking', location='Vastalume')
    assert stats, "expected non-empty collectible stats from string names"
    assert stats.get('double_rewards', 0.0) == pytest.approx(0.02, abs=1e-4)


def test_locked_consumable_folds_into_decoded_stats(game_data, fixture):
    """A locked consumable (Fruit cake, +18% DR) must be folded into the
    decoded gearset stats — it used to be dropped because the Gearset class
    exposes a `_consumable` attr that get_all_items() does not return."""
    import ui.crafting_tree as ct

    node = _resolved_recipe_node(fixture['node'])
    gc = node['gear_config']
    locked = dict(node.get('locked_slots') or {})
    assert (locked.get('consumable') or {}).get('itemId') == 'fruit_cake', (
        "fixture must lock the Fruit cake consumable"
    )

    with_consumable = ct._decode_gearset_stats(
        gc['optimized_export'], node, game_data,
        locked_slots=locked, session_data=fixture['session_data'],
    )
    no_locks = ct._decode_gearset_stats(
        gc['optimized_export'], node, game_data,
        locked_slots=None, session_data=fixture['session_data'],
    )
    # Fruit cake contributes +0.18 double_rewards globally.
    assert with_consumable.get('double_rewards', 0.0) - \
        no_locks.get('double_rewards', 0.0) == pytest.approx(0.18, abs=1e-4)
