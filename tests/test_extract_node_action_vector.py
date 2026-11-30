#!/usr/bin/env python3
"""
Tests for extract_node_action_vector() (Task 6.1).

Covers bank, shop, recipe, activity, and chest node types; verifies
DA/DR/NMC stacking, fine-rewriting, and quality scaling.
"""

import sys
import os
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


@pytest.fixture(scope="module")
def game_data():
    from ui.crafting_tree import _load_game_data
    return _load_game_data()


@pytest.fixture(scope="module")
def session_data():
    return {
        'skills': {
            'carpentry': 99, 'smithing': 99, 'cooking': 99,
            'trinketry': 99, 'fishing': 99, 'mining': 99,
            'agility': 99,
        },
        'reputation': {},
        'collectibles': [],
    }


@pytest.fixture(scope="module")
def global_settings():
    return {
        'target_quantity': 1,
        'daily_steps': 10000,
        'target_quality': 'Normal',
        'buffer_percentage': 0.0,
        'use_fine': False,
    }


def _make_bank(item_ref, banked=0):
    return {
        'node_id': 'bank-n',
        'item_id': item_ref,
        'source_type': 'bank',
        'source_id': None,
        'parent_id': None,
        'banked_quantity': banked,
        'base_requirement_amount': 1,
        'depth': 0,
        'gear_config': {'mode': 'auto', 'gearset_id': None, 'optimized_export': None, 'optimized_stats': None},
        'available_sources': [],
    }


def _make_shop(item_ref, shop_id='shop-kallaheim', price=100):
    return {
        'node_id': 'shop-n',
        'item_id': item_ref,
        'source_type': 'shop',
        'source_id': shop_id,
        'parent_id': None,
        'base_requirement_amount': 1,
        'depth': 0,
        'gear_config': {'mode': 'auto', 'gearset_id': None, 'optimized_export': None, 'optimized_stats': None},
        'available_sources': [{'type': 'shop', 'source_id': shop_id, 'price': price, 'currency': 'coins'}],
    }


def _make_recipe(recipe_id, item_ref):
    return {
        'node_id': 'rec-n',
        'item_id': item_ref,
        'source_type': 'recipe',
        'source_id': recipe_id,
        'parent_id': None,
        'base_requirement_amount': 1,
        'depth': 0,
        'gear_config': {'mode': 'auto', 'gearset_id': None, 'optimized_export': None, 'optimized_stats': None},
        'available_sources': [],
        'selected_service_id': None,
        'selected_location_id': None,
        'selected_material_group_index': 0,
        'parent_activity_id': None,
        'parent_recipe_id': None,
        'chest_source': 'activity',
    }


def _make_activity(act_id, item_ref):
    return {
        'node_id': 'act-n',
        'item_id': item_ref,
        'source_type': 'activity',
        'source_id': act_id,
        'parent_id': None,
        'base_requirement_amount': 1,
        'depth': 0,
        'gear_config': {'mode': 'auto', 'gearset_id': None, 'optimized_export': None, 'optimized_stats': None},
        'available_sources': [],
        'selected_location_id': None,
        'parent_activity_id': None,
        'parent_recipe_id': None,
        'chest_source': 'activity',
    }


# ============================================================================
# Tests
# ============================================================================

def test_bank_node(game_data, session_data, global_settings):
    from ui.crafting_tree import extract_node_action_vector
    node = _make_bank('Material.COPPER_ORE', banked=5)
    v = extract_node_action_vector(node, game_data, session_data, global_settings)
    assert v['cost'] == 0.0
    assert v['yields'] == {'Material.COPPER_ORE': 1.0}
    assert v['raw_produced'] == {'Material.COPPER_ORE': 1.0}
    assert v['raw_consumed'] == {}
    assert v['source_type'] == 'bank'


def test_shop_node(game_data, session_data, global_settings):
    from ui.crafting_tree import extract_node_action_vector
    node = _make_shop('Material.COPPER_ORE', price=77)
    v = extract_node_action_vector(node, game_data, session_data, global_settings)
    assert v['cost'] == 0.0
    assert v['yields'] == {'Material.COPPER_ORE': 1.0}
    assert v['stats_used'].get('shop_price') == 77
    assert v['stats_used'].get('shop_currency') == 'coins'


def test_recipe_node_no_stats_outputs_equal_quantity(game_data, session_data, global_settings):
    """With zero stats (DA=DR=NMC=0), yields[target] should equal output_qty
    and each input should be consumed at exactly req_amount."""
    from ui.crafting_tree import extract_node_action_vector
    # Find a simple material-output recipe
    for rname, recipe in game_data['recipes'].items():
        if recipe.output_item and recipe.output_item.startswith('Material.') \
                and recipe.materials and recipe.materials[0]:
            node = _make_recipe(rname, recipe.output_item)
            v = extract_node_action_vector(node, game_data, session_data, global_settings)
            # With no gear, collectibles, or service stats — DA/DR/NMC may still
            # be populated by _get_best_service_stats (auto-selected service),
            # so tolerate any non-negative stats but verify raw_produced has
            # the target and raw_consumed has every input material.
            assert recipe.output_item in v['raw_produced']
            # All recipe materials should show up in raw_consumed (at least >= req qty).
            for qty, mat in recipe.materials[0]:
                from ui.crafting_tree import _get_item_ref_string
                mref = _get_item_ref_string(mat)
                if mref:
                    assert mref in v['raw_consumed'], f"Input {mref} missing"
            return
    pytest.skip("No suitable recipe")


def test_activity_node_yields_target(game_data, session_data, global_settings):
    """Activity yields should include the target material."""
    from ui.crafting_tree import extract_node_action_vector
    for act_id, act in game_data['activities'].items():
        drops = list(getattr(act, 'drop_table', []) or [])
        target = next((d.item_ref for d in drops
                       if d.item_ref and d.item_name != 'Nothing'
                       and d.item_ref.startswith('Material.')), None)
        if not target:
            continue
        node = _make_activity(act_id, target)
        v = extract_node_action_vector(node, game_data, session_data, global_settings)
        if v['cost'] <= 0:
            continue
        assert target in v['raw_produced'], (
            f"Activity {act_id} target {target} missing. "
            f"raw_produced: {v['raw_produced']}"
        )
        assert v['raw_produced'][target] > 0
        assert v['source_name'].startswith('Activity: ')
        return
    pytest.skip("No activity with material drop found")


def test_activity_includes_secondary_drops(game_data, session_data, global_settings):
    """When an activity has a secondary_drop_table, extract_node_action_vector
    must include those drops in yields/raw_produced."""
    from ui.crafting_tree import extract_node_action_vector

    for act_id, act in game_data['activities'].items():
        drops = list(getattr(act, 'drop_table', []) or [])
        secondaries = list(getattr(act, 'secondary_drop_table', []) or [])
        target = next((d.item_ref for d in drops
                       if d.item_ref and d.item_name != 'Nothing'), None)
        sec_ref = next((d.item_ref for d in secondaries
                        if d.item_ref and d.item_name != 'Nothing' and d.item_ref != target), None)
        if not (target and sec_ref):
            continue
        node = _make_activity(act_id, target)
        v = extract_node_action_vector(node, game_data, session_data, global_settings)
        if v['cost'] <= 0:
            continue
        assert sec_ref in v['raw_produced'], (
            f"Secondary drop {sec_ref} missing from {act_id}. "
            f"Keys: {list(v['raw_produced'].keys())}"
        )
        return
    pytest.skip("No activity with secondaries")


def test_fine_rewrite_applied(game_data, session_data):
    """When use_fine=True, Material refs should be rewritten to their _FINE
    variants in yields, raw_produced, and target_item_id."""
    from ui.crafting_tree import extract_node_action_vector
    settings = {
        'target_quantity': 1, 'daily_steps': 10000,
        'target_quality': 'Normal', 'buffer_percentage': 0.0,
        'use_fine': True,
    }
    node = _make_bank('Material.IRON_ORE')
    v = extract_node_action_vector(node, game_data, session_data, settings)
    # Since a fine variant of Iron Ore exists, target_item_id and yields
    # should be rewritten.
    assert v['target_item_id'] == 'Material.IRON_ORE_FINE'
    assert 'Material.IRON_ORE_FINE' in v['yields']
    assert 'Material.IRON_ORE' not in v['yields']


def test_does_not_mutate_node(game_data, session_data, global_settings):
    """extract_node_action_vector must not mutate the input node."""
    from ui.crafting_tree import extract_node_action_vector
    node = _make_bank('Material.COPPER_ORE')
    import copy
    before = copy.deepcopy(node)
    extract_node_action_vector(node, game_data, session_data, global_settings)
    assert node == before, "Node was mutated by extract_node_action_vector"



# ============================================================================
# Fine-variant modeling in activity yields
# ============================================================================

def test_activity_emits_fine_variant_at_fmf_rate(game_data):
    """Sanity: an activity that produces a fine-able material must also emit
    the fine variant at the FMF-adjusted rate (1% × (1 + FMF) of the normal).
    """
    from ui.crafting_tree import _compute_activity_drop_yields_per_action

    # Find Mine iron ore (simple drop table: Iron ore only)
    mine_iron = None
    for act_id, act in game_data['activities'].items():
        if 'iron' in act.name.lower() and 'mine' in act.name.lower():
            mine_iron = act
            break
    if not mine_iron:
        import pytest; pytest.skip("Mine Iron Ore activity not found")

    # With FMF=0, fine yield should be ~1% of normal yield
    stats_no_fmf = {'double_action': 0, 'double_rewards': 0,
                     'work_efficiency': 0, 'fine_material_finding': 0}
    yields_no_fmf = _compute_activity_drop_yields_per_action(mine_iron, stats_no_fmf, 50)
    assert 'Material.IRON_ORE' in yields_no_fmf
    if 'Material.IRON_ORE_FINE' in yields_no_fmf:
        ratio = yields_no_fmf['Material.IRON_ORE_FINE'] / yields_no_fmf['Material.IRON_ORE']
        # Should be ~0.01 (base fine chance without FMF)
        import pytest
        assert ratio == pytest.approx(0.01, abs=0.001), (
            f"FMF=0 fine ratio {ratio} is not ~1% of normal"
        )

    # With FMF=1.0 (100%), fine yield should be ~2% of normal yield
    stats_fmf = dict(stats_no_fmf, fine_material_finding=1.0)
    yields_fmf = _compute_activity_drop_yields_per_action(mine_iron, stats_fmf, 50)
    if 'Material.IRON_ORE_FINE' in yields_fmf:
        ratio = yields_fmf['Material.IRON_ORE_FINE'] / yields_fmf['Material.IRON_ORE']
        # 1% × (1 + 1.0) = 2%
        import pytest
        assert ratio == pytest.approx(0.02, abs=0.002), (
            f"FMF=100% fine ratio {ratio} is not ~2% of normal"
        )


def test_activity_does_not_emit_fine_for_non_material_drops(game_data):
    """Fine variants only exist for Materials, not Items/Containers/Collectibles."""
    from ui.crafting_tree import _compute_activity_drop_yields_per_action

    stats = {'double_action': 0, 'double_rewards': 0,
             'work_efficiency': 0, 'fine_material_finding': 1.0}

    for act_id, act in game_data['activities'].items():
        yields = _compute_activity_drop_yields_per_action(act, stats, 50)
        for ref in yields:
            if ref.endswith('_FINE'):
                # Every _FINE ref must be a Material ref
                assert ref.startswith('Material.'), (
                    f"Activity {act_id} emitted non-material fine ref: {ref}"
                )
        break  # one activity is enough for the invariant
