#!/usr/bin/env python3
"""
Tests for the crafting tree backend (ui/crafting_tree.py).

Covers: build_crafting_tree, calculate_node_metrics, calculate_tree,
on_source_change, _get_best_service_stats, _resolve_service_stats,
_sanitize_for_json, chest source variants, material group structure.
"""

import math
import sys
import os
import pytest

# Ensure project root is on path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


@pytest.fixture(scope="module")
def game_data():
    """Load game data once for all tests."""
    from ui.crafting_tree import _load_game_data
    return _load_game_data()


@pytest.fixture(scope="module")
def session_data():
    """Minimal session data with some skill levels."""
    return {
        'skills': {
            'carpentry': 50,
            'smithing': 50,
            'cooking': 50,
            'trinketry': 50,
            'fishing': 50,
            'mining': 50,
            'agility': 50,
        },
        'reputation': {},
        'collectibles': [],
    }


# ============================================================================
# _load_game_data
# ============================================================================

class TestLoadGameData:
    def test_game_data_has_required_keys(self, game_data):
        assert 'recipes' in game_data
        assert 'activities' in game_data
        assert 'services' in game_data
        assert 'containers' in game_data
        assert 'materials' in game_data

    def test_recipes_not_empty(self, game_data):
        assert len(game_data['recipes']) > 100

    def test_services_not_empty(self, game_data):
        assert len(game_data['services']) > 10

    def test_activities_not_empty(self, game_data):
        assert len(game_data['activities']) > 50


# ============================================================================
# get_craftable_items
# ============================================================================

class TestGetCraftableItems:
    def test_returns_items(self, game_data):
        from ui.crafting_tree import get_craftable_items
        items = get_craftable_items(game_data)
        assert len(items) > 100
        assert all('item_id' in i for i in items)
        assert all('name' in i for i in items)


# ============================================================================
# build_crafting_tree
# ============================================================================

class TestBuildCraftingTree:
    def test_builds_tree_for_recipe_output(self, game_data, session_data):
        from ui.crafting_tree import build_crafting_tree
        # Find a recipe that outputs a material (simple case)
        for rname, recipe in game_data['recipes'].items():
            if recipe.output_item and recipe.output_item.startswith('Material.'):
                nodes = build_crafting_tree(recipe.output_item, game_data, session_data)
                assert len(nodes) >= 1
                root = nodes[0]
                assert root['item_id'] == recipe.output_item
                assert root['source_type'] in ('recipe', 'activity', 'chest', 'bank', 'best')
                break

    def test_root_node_has_required_fields(self, game_data, session_data):
        from ui.crafting_tree import build_crafting_tree
        recipe = list(game_data['recipes'].values())[0]
        nodes = build_crafting_tree(recipe.output_item, game_data, session_data)
        root = nodes[0]
        assert 'node_id' in root
        assert 'item_id' in root
        assert 'source_type' in root
        assert 'available_sources' in root
        assert 'gear_config' in root
        assert 'depth' in root
        assert root['depth'] == 0

    def test_children_have_parent_id(self, game_data, session_data):
        from ui.crafting_tree import build_crafting_tree
        # Find a recipe with materials (will have children)
        for rname, recipe in game_data['recipes'].items():
            if recipe.materials and len(recipe.materials) > 0 and len(recipe.materials[0]) > 0:
                nodes = build_crafting_tree(recipe.output_item, game_data, session_data)
                if len(nodes) > 1:
                    root = nodes[0]
                    children = [n for n in nodes if n.get('parent_id') == root['node_id']]
                    assert len(children) > 0
                    for child in children:
                        assert child['depth'] == 1
                    break

    def test_cycle_detection(self, game_data, session_data):
        """Tree should not infinite-loop on circular dependencies."""
        from ui.crafting_tree import build_crafting_tree
        # Just verify it completes without hanging for any recipe
        for rname, recipe in list(game_data['recipes'].items())[:5]:
            nodes = build_crafting_tree(recipe.output_item, game_data, session_data)
            assert len(nodes) >= 1
            assert all(n['depth'] <= 10 for n in nodes)


# ============================================================================
# _get_best_service_stats
# ============================================================================

class TestGetBestServiceStats:
    def test_finds_service_for_carpentry_recipe(self, game_data, session_data):
        from ui.crafting_tree import _get_best_service_stats
        # Find a carpentry recipe
        for rname, recipe in game_data['recipes'].items():
            if recipe.skill and recipe.skill.lower() == 'carpentry':
                stats, name = _get_best_service_stats(
                    recipe, recipe.skill, game_data, session_data
                )
                # Should find at least one sawmill
                assert name is not None, f"No service found for {recipe.name}"
                assert isinstance(stats, dict)
                break

    def test_returns_empty_for_no_matching_service(self, game_data, session_data):
        from ui.crafting_tree import _get_best_service_stats
        # Create a fake recipe with a skill that has no services
        class FakeRecipe:
            skill = 'nonexistent_skill'
            service = 'Nonexistent Service'
        stats, name = _get_best_service_stats(
            FakeRecipe(), 'nonexistent_skill', game_data, session_data
        )
        assert name is None
        assert stats == {}

    def test_selected_service_id_overrides_auto(self, game_data, session_data):
        from ui.crafting_tree import _get_best_service_stats
        # Find a carpentry recipe and a specific service
        for rname, recipe in game_data['recipes'].items():
            if recipe.skill and recipe.skill.lower() == 'carpentry':
                # Find a compatible service
                for svc_id, svc in game_data['services'].items():
                    if svc.is_valid_for_recipe(recipe):
                        stats, name = _get_best_service_stats(
                            recipe, recipe.skill, game_data, session_data,
                            selected_service_id=svc_id
                        )
                        assert name is not None
                        assert svc.name in name
                        return
        pytest.skip("No carpentry recipe with service found")


# ============================================================================
# calculate_node_metrics
# ============================================================================

class TestCalculateNodeMetrics:
    def _make_recipe_node(self, game_data, recipe_name):
        """Helper to create a minimal recipe node."""
        recipe = game_data['recipes'][recipe_name]
        return {
            'node_id': 'test-node-1',
            'item_id': recipe.output_item,
            'source_type': 'recipe',
            'source_id': recipe_name,
            'parent_id': None,
            'depth': 0,
            'base_requirement_amount': 1,
            'gear_config': {'mode': 'auto', 'gearset_id': None, 'optimized_export': None, 'optimized_stats': None},
            'selected_service_id': None,
            'selected_location_id': None,
            'available_sources': [],
            'chest_source': 'activity',
            'parent_activity_id': None,
            'parent_recipe_id': None,
        }

    def test_recipe_node_returns_finite_steps(self, game_data, session_data):
        from ui.crafting_tree import calculate_node_metrics
        # Find a simple recipe (material output, no children needed)
        for rname, recipe in game_data['recipes'].items():
            if recipe.output_item and recipe.output_item.startswith('Material.'):
                node = self._make_recipe_node(game_data, rname)
                metrics = calculate_node_metrics(
                    node=node, children_nodes=[], children_metrics=[],
                    game_data=game_data, session_data=session_data,
                    global_settings={'target_quality': 'Normal', 'buffer_percentage': 0.05},
                    is_root=True,
                )
                assert metrics['steps_per_item'] is not None
                assert metrics['steps_per_item'] > 0
                assert metrics['steps_per_item'] != float('inf')
                break

    def test_recipe_node_populates_available_services(self, game_data, session_data):
        from ui.crafting_tree import calculate_node_metrics
        for rname, recipe in game_data['recipes'].items():
            if recipe.skill and recipe.skill.lower() == 'carpentry':
                node = self._make_recipe_node(game_data, rname)
                calculate_node_metrics(
                    node=node, children_nodes=[], children_metrics=[],
                    game_data=game_data, session_data=session_data,
                    global_settings={'target_quality': 'Normal', 'buffer_percentage': 0.05},
                    is_root=True,
                )
                assert 'available_services' in node
                assert len(node['available_services']) >= 2  # At least __best__ + one service
                assert node['available_services'][0]['id'] == '__best__'
                break

    def test_recipe_node_stats_include_service(self, game_data, session_data):
        from ui.crafting_tree import calculate_node_metrics
        for rname, recipe in game_data['recipes'].items():
            if recipe.skill and recipe.skill.lower() == 'carpentry':
                node = self._make_recipe_node(game_data, rname)
                metrics = calculate_node_metrics(
                    node=node, children_nodes=[], children_metrics=[],
                    game_data=game_data, session_data=session_data,
                    global_settings={'target_quality': 'Normal', 'buffer_percentage': 0.05},
                    is_root=True,
                )
                assert 'service_name' in metrics['stats_used']
                assert metrics['stats_used']['service_name'] is not None
                break

    def test_bank_node_returns_zero_steps(self, game_data, session_data):
        from ui.crafting_tree import calculate_node_metrics
        node = {
            'node_id': 'bank-1',
            'item_id': 'Material.COPPER_ORE',
            'source_type': 'bank',
            'source_id': None,
            'parent_id': None,
            'depth': 0,
            'base_requirement_amount': 1,
            'banked_quantity': 5,
            'gear_config': {'mode': 'auto', 'gearset_id': None, 'optimized_export': None, 'optimized_stats': None},
            'selected_service_id': None,
            'selected_location_id': None,
            'available_sources': [],
        }
        metrics = calculate_node_metrics(
            node=node, children_nodes=[], children_metrics=[],
            game_data=game_data, session_data=session_data,
            global_settings={'target_quality': 'Normal', 'buffer_percentage': 0.05},
            is_root=False,
        )
        assert metrics['steps_per_item'] == 0.0
        assert metrics['total_steps'] == 0.0


# ============================================================================
# calculate_tree
# ============================================================================

class TestCalculateTree:
    def test_full_tree_calculation(self, game_data, session_data):
        from ui.crafting_tree import build_crafting_tree, calculate_tree
        # Build and calculate a simple tree
        for rname, recipe in game_data['recipes'].items():
            if recipe.output_item and recipe.output_item.startswith('Material.'):
                nodes = build_crafting_tree(recipe.output_item, game_data, session_data)
                result = calculate_tree(
                    nodes,
                    {'target_quantity': 1, 'daily_steps': 10000, 'target_quality': 'Normal', 'buffer_percentage': 0.05},
                    game_data, session_data,
                )
                assert 'nodes' in result
                assert 'summary' in result
                # Root should have metrics
                root = result['nodes'][0]
                assert root.get('metrics') is not None
                break

    def test_no_inf_in_result(self, game_data, session_data):
        """Verify _sanitize_for_json removes all inf/nan values."""
        from ui.crafting_tree import build_crafting_tree, calculate_tree
        import json
        for rname, recipe in list(game_data['recipes'].items())[:3]:
            nodes = build_crafting_tree(recipe.output_item, game_data, session_data)
            result = calculate_tree(
                nodes,
                {'target_quantity': 1, 'daily_steps': 10000, 'target_quality': 'Normal', 'buffer_percentage': 0.05},
                game_data, session_data,
            )
            # Should be JSON-serializable without inf/nan
            json_str = json.dumps(result)
            assert 'Infinity' not in json_str
            assert 'NaN' not in json_str

    def test_skip_recompute_is_deterministic(self, game_data, session_data):
        """Rerun-summary path: same input -> same summary, repeatedly.

        This is the property the user complained about ('not deterministic
        at all'). The skip_recompute path bypasses _calc_recursive (which
        has per-node best-source picks for Best(auto) etc.) and just
        re-aggregates from existing node['metrics']. Identical inputs
        must produce identical summaries on every call.
        """
        from ui.crafting_tree import build_crafting_tree, calculate_tree
        import json
        for rname, recipe in game_data['recipes'].items():
            if recipe.output_item and recipe.output_item.startswith('Material.'):
                nodes = build_crafting_tree(recipe.output_item, game_data, session_data)
                gs = {'target_quantity': 5, 'daily_steps': 10000,
                      'target_quality': 'Normal', 'buffer_percentage': 0.05}
                # Prime nodes with metrics from a normal calculate.
                primed = calculate_tree(nodes, gs, game_data, session_data)
                primed_nodes = primed['nodes']
                # Two independent rerun-summary calls.
                r1 = calculate_tree(primed_nodes, gs, game_data, session_data,
                                    skip_recompute=True)
                r2 = calculate_tree(primed_nodes, gs, game_data, session_data,
                                    skip_recompute=True)
                assert r1['summary'] == r2['summary']
                # And it should be JSON-serializable.
                json.dumps(r1)
                break

    def test_skip_recompute_does_not_run_lp(self, game_data, session_data):
        """skip_recompute must NOT invoke the LP solver even if the
        feature flag is on. lp_mode should stay 'off'."""
        from ui.crafting_tree import build_crafting_tree, calculate_tree
        for rname, recipe in game_data['recipes'].items():
            if recipe.output_item and recipe.output_item.startswith('Material.'):
                nodes = build_crafting_tree(recipe.output_item, game_data, session_data)
                gs = {'target_quantity': 1, 'daily_steps': 10000,
                      'target_quality': 'Normal', 'buffer_percentage': 0.0}
                sd = dict(session_data)
                sd['_lp_enabled'] = True
                primed = calculate_tree(nodes, gs, game_data, sd)
                result = calculate_tree(primed['nodes'], gs, game_data, sd,
                                        skip_recompute=True)
                assert result['summary'].get('lp_mode') == 'off'
                break

    def test_skip_recompute_does_not_mutate_node_metrics(self, game_data, session_data):
        """skip_recompute must NOT touch existing node.metrics — it only
        aggregates. Sentinel: we tag a metric, run skip_recompute, and
        the tag must survive. (The non-skip path overwrites metrics so
        the tag would be gone.)"""
        from ui.crafting_tree import build_crafting_tree, calculate_tree
        for rname, recipe in game_data['recipes'].items():
            if recipe.output_item and recipe.output_item.startswith('Material.'):
                nodes = build_crafting_tree(recipe.output_item, game_data, session_data)
                gs = {'target_quantity': 1, 'daily_steps': 10000,
                      'target_quality': 'Normal', 'buffer_percentage': 0.0}
                primed = calculate_tree(nodes, gs, game_data, session_data)
                primed_nodes = primed['nodes']
                # Tag every node's metrics so we can detect overwrite.
                for n in primed_nodes:
                    if n.get('metrics') is not None:
                        n['metrics']['__sentinel__'] = 'preserved'
                calculate_tree(primed_nodes, gs, game_data, session_data,
                               skip_recompute=True)
                # Sentinel survives in skip_recompute mode.
                tagged_root = next(n for n in primed_nodes if not n.get('parent_id'))
                assert tagged_root['metrics'].get('__sentinel__') == 'preserved'
                break


# ============================================================================
# _sanitize_for_json
# ============================================================================

class TestSanitizeForJson:
    def test_replaces_inf(self):
        from ui.crafting_tree import _sanitize_for_json
        assert _sanitize_for_json(float('inf')) is None
        assert _sanitize_for_json(float('-inf')) is None

    def test_replaces_nan(self):
        from ui.crafting_tree import _sanitize_for_json
        assert _sanitize_for_json(float('nan')) is None

    def test_preserves_normal_values(self):
        from ui.crafting_tree import _sanitize_for_json
        assert _sanitize_for_json(42.0) == 42.0
        assert _sanitize_for_json(0.0) == 0.0
        assert _sanitize_for_json('hello') == 'hello'
        assert _sanitize_for_json(None) is None

    def test_nested_dict(self):
        from ui.crafting_tree import _sanitize_for_json
        data = {'a': float('inf'), 'b': {'c': float('nan'), 'd': 5.0}}
        result = _sanitize_for_json(data)
        assert result == {'a': None, 'b': {'c': None, 'd': 5.0}}

    def test_nested_list(self):
        from ui.crafting_tree import _sanitize_for_json
        data = [float('inf'), 1.0, [float('nan'), 2.0]]
        result = _sanitize_for_json(data)
        assert result == [None, 1.0, [None, 2.0]]


# ============================================================================
# on_source_change
# ============================================================================

class TestOnSourceChange:
    def test_change_to_bank(self, game_data, session_data):
        from ui.crafting_tree import build_crafting_tree, on_source_change
        for rname, recipe in game_data['recipes'].items():
            if recipe.output_item:
                nodes = build_crafting_tree(recipe.output_item, game_data, session_data)
                root_id = nodes[0]['node_id']
                bank_source = {'type': 'bank', 'source_id': None}
                updated = on_source_change(nodes, root_id, bank_source, game_data, session_data)
                root = next(n for n in updated if n['node_id'] == root_id)
                assert root['source_type'] == 'bank'
                # Bank nodes should have no children
                children = [n for n in updated if n.get('parent_id') == root_id]
                assert len(children) == 0
                break

    def test_change_preserves_node_id(self, game_data, session_data):
        from ui.crafting_tree import build_crafting_tree, on_source_change
        for rname, recipe in game_data['recipes'].items():
            if recipe.output_item:
                nodes = build_crafting_tree(recipe.output_item, game_data, session_data)
                root_id = nodes[0]['node_id']
                original_sources = nodes[0].get('available_sources', [])
                if len(original_sources) > 1:
                    new_source = original_sources[1]
                    updated = on_source_change(nodes, root_id, new_source, game_data, session_data)
                    root = next(n for n in updated if n['node_id'] == root_id)
                    assert root['node_id'] == root_id
                break


# ============================================================================
# Chest source variants
# ============================================================================

class TestChestSources:
    def test_skill_chest_has_recipe_sources(self, game_data, session_data):
        """Skill chests should have 'Chest from Recipe' sources."""
        from ui.crafting_tree import get_available_sources
        containers = game_data.get('containers', {})
        for cont_name, container in containers.items():
            if getattr(container, 'container_type', '') == 'skill_chest':
                # Find an item in this chest
                drops = container.get_all_drops() if hasattr(container, 'get_all_drops') else []
                for drop in drops:
                    item_ref = drop.item_ref if hasattr(drop, 'item_ref') else None
                    if item_ref:
                        sources = get_available_sources(item_ref, game_data, session_data)
                        chest_sources = [s for s in sources if s['type'] == 'chest']
                        recipe_chest = [s for s in chest_sources if s.get('chest_source') == 'recipe']
                        # Should have at least one recipe-based chest source
                        if recipe_chest:
                            assert len(recipe_chest) > 0
                            return
        pytest.skip("No skill chest items found with recipe sources")

    def test_chest_best_option_exists(self, game_data, session_data):
        """When multiple chest sources exist, 'Best (auto)' should be present."""
        from ui.crafting_tree import get_available_sources
        containers = game_data.get('containers', {})
        for cont_name, container in containers.items():
            if getattr(container, 'container_type', '') == 'skill_chest':
                drops = container.get_all_drops() if hasattr(container, 'get_all_drops') else []
                for drop in drops:
                    item_ref = drop.item_ref if hasattr(drop, 'item_ref') else None
                    if item_ref:
                        sources = get_available_sources(item_ref, game_data, session_data)
                        chest_sources = [s for s in sources if s['type'] == 'chest']
                        best_sources = [s for s in chest_sources if s.get('chest_source') == 'best']
                        if len(chest_sources) > 1 and best_sources:
                            assert best_sources[0]['label'].endswith('Best (auto)')
                            return
        pytest.skip("No items with multiple chest sources found")


# ============================================================================
# Collectible double-count regression (bug 3c7ae3c8)
# ============================================================================

class TestCollectibleDoubleCount:
    """Regression for bug 3c7ae3c8.

    The per-node optimizer worker BAKES collectible bonuses into the cached
    ``gear_config.optimized_stats`` (aggregate_gearset_stats() and
    calculate_gearset_metrics() both default include_collectibles=True). But
    calculate_node_metrics and extract_node_action_vector then add collectibles
    a SECOND time via _get_collectible_stats, so auto-optimized nodes displayed
    collectible bonuses twice (character "oranges" saw +1% WE / +1% DA extra on
    the auto-optimized "Mine ectoplasm rocks" node from ancient_ankh + marks).

    The fix makes the cached-stats path in _get_gear_stats gear-only — matching
    the _decode_gearset_stats path — so the single downstream add counts
    collectibles exactly once.
    """

    def _mining_node(self, optimized_stats):
        # "Mine ectoplasm rocks" is a Mining activity located at Wraithwater;
        # ancient_ankh grants mining work_efficiency +1% globally.
        return {
            'node_id': 'ct_bug3',
            'item_id': 'Material.ECTOPLASM_ROCK',
            'source_type': 'activity',
            'source_id': 'Mine ectoplasm rocks',
            'selected_location_id': 'Wraithwater',
            'gear_config': {
                'mode': 'auto',
                'gearset_id': None,
                'optimized_export': None,
                'optimized_stats': optimized_stats,
            },
        }

    def test_ankh_gives_mining_we_one_percent(self, game_data):
        """Sanity: the collectible we rely on grants exactly +1% mining WE."""
        from ui.crafting_tree import _get_collectible_stats, _resolve_node_stat_location
        session = {'skills': {'mining': 1}, 'reputation': {}, 'collectibles': ['ancient_ankh']}
        node = self._mining_node({'work_efficiency': 0.20})
        loc = _resolve_node_stat_location(node, game_data, session)
        coll = _get_collectible_stats(session, 'Mining', location=loc)
        assert coll.get('work_efficiency') == pytest.approx(0.01)

    def test_get_gear_stats_strips_baked_collectibles(self, game_data):
        """Cached optimized_stats path must return gear-only stats."""
        from ui.crafting_tree import _get_gear_stats
        session = {'skills': {'mining': 1}, 'reputation': {}, 'collectibles': ['ancient_ankh']}
        # optimized_stats = gear 0.19 + baked collectible 0.01
        node = self._mining_node({'work_efficiency': 0.20, 'double_action': 0.05})
        gear = _get_gear_stats(node, session, game_data)
        # WE stripped of the +1% collectible; DA (no mining collectible) untouched.
        assert gear['work_efficiency'] == pytest.approx(0.19)
        assert gear['double_action'] == pytest.approx(0.05)

    def test_no_collectibles_leaves_cached_untouched(self, game_data):
        """With no collectibles owned, the cached dict is returned unchanged."""
        from ui.crafting_tree import _get_gear_stats
        session = {'skills': {'mining': 1}, 'reputation': {}, 'collectibles': []}
        node = self._mining_node({'work_efficiency': 0.20, 'double_action': 0.05})
        gear = _get_gear_stats(node, session, game_data)
        assert gear['work_efficiency'] == pytest.approx(0.20)
        assert gear['double_action'] == pytest.approx(0.05)

    def test_calculate_node_metrics_counts_collectibles_once(self, game_data):
        """End-to-end: displayed WE must not double-count the collectible.

        mining=1 keeps the level-based WE bonus at 0 (activity requires 55), so
        the displayed WE is exactly gear + collectibles-once = 0.20. Before the
        fix this was 0.21 (collectible added twice).
        """
        from ui.crafting_tree import calculate_node_metrics
        session = {'skills': {'mining': 1}, 'reputation': {}, 'collectibles': ['ancient_ankh']}
        node = self._mining_node({'work_efficiency': 0.20, 'double_action': 0.05})
        res = calculate_node_metrics(
            node=node, children_nodes=[], children_metrics=[],
            game_data=game_data, session_data=session,
            global_settings={}, is_root=False,
        )
        assert res['stats_used']['WE'] == pytest.approx(0.20)
        assert res['stats_used']['DA'] == pytest.approx(0.05)

    def test_calculate_node_metrics_matches_no_collectible_baseline(self, game_data):
        """A node whose optimized_stats already fold in the +1% collectible must
        display the SAME WE as an equivalent node with no collectibles and the
        collectible already removed from gear — i.e. collectibles land once."""
        from ui.crafting_tree import calculate_node_metrics
        with_coll = {'skills': {'mining': 1}, 'reputation': {}, 'collectibles': ['ancient_ankh']}
        no_coll = {'skills': {'mining': 1}, 'reputation': {}, 'collectibles': []}
        node_baked = self._mining_node({'work_efficiency': 0.20})   # gear 0.19 + coll 0.01
        node_gearonly = self._mining_node({'work_efficiency': 0.20})  # pure gear 0.20
        r_baked = calculate_node_metrics(
            node=node_baked, children_nodes=[], children_metrics=[],
            game_data=game_data, session_data=with_coll,
            global_settings={}, is_root=False,
        )
        r_gearonly = calculate_node_metrics(
            node=node_gearonly, children_nodes=[], children_metrics=[],
            game_data=game_data, session_data=no_coll,
            global_settings={}, is_root=False,
        )
        # Both resolve to 0.20 effective WE: the collectible is credited exactly
        # once in the first (0.19 gear + 0.01 coll) and absent in the second.
        assert r_baked['stats_used']['WE'] == pytest.approx(r_gearonly['stats_used']['WE'])
        assert r_baked['stats_used']['WE'] == pytest.approx(0.20)


# ============================================================================
# explore_realm custom-stat gated gear display (bug 64eae6fa)
# ============================================================================

class TestExploreRealmGatedGearDisplay:
    """Regression for bug 64eae6fa.

    Quickdraw map's +16% WE / +4% DA are gated behind the character-wide
    custom stat `explored_realm_<region>` (gated_stats['explore_realm']). The
    crafting-tree node stat display aggregates item.get_stats_for_skill()
    inside _decode_gearset_stats WITHOUT a character, so the gate defaulted to
    False and the bonus was silently dropped (node showed 30.75% WE instead of
    46.75% at Cursed Forge / Wraithwater, which is in Wallisia). The fix builds
    a _CTCharacterContext shim from session_data.custom_stats and passes it to
    get_stats_for_skill so the gate is evaluated like the optimizer does.
    """

    _REGIONS = ['jarvonia', 'gdte', 'wallisia', 'trellin', 'erdwise',
                'syrenthia', 'wrentmark']

    def _quickdraw_export(self):
        from util.walkscape_constants import Item
        from util.gearset_utils import encode_gearset
        # tool0 (not 'tools') is the export slot key for tool items.
        return encode_gearset({'tool0': Item.QUICKDRAW_MAP})

    def _ecto_node(self, export):
        # "Smelt into ectoplasm" is a Smithing recipe served by Cursed Forge
        # (Wraithwater, region wallisia).
        return {
            'node_id': 'ct_bug2', 'item_id': 'Material.ECTOPLASM',
            'source_type': 'recipe', 'source_id': 'Smelt into ectoplasm',
            'selected_service_id': '__best__',
            'gear_config': {'mode': 'auto', 'optimized_export': export,
                            'optimized_stats': None},
        }

    def _session(self, explored):
        return {
            'skills': {'smithing': 99}, 'reputation': {}, 'collectibles': [],
            'region_unlocks': self._REGIONS,
            'custom_stats': {'explored_realm_wallisia': True} if explored else {},
        }

    def test_quickdraw_credited_when_realm_explored(self, game_data):
        from ui.crafting_tree import _decode_gearset_stats
        export = self._quickdraw_export()
        # Sanity: the gearset actually round-trips to the map.
        from util.gearset_utils import Gearset
        assert any(i and i.name == 'Quickdraw map'
                   for _, i in Gearset(export).get_all_items())
        stats = _decode_gearset_stats(export, self._ecto_node(export), game_data,
                                      session_data=self._session(True))
        assert stats.get('work_efficiency') == pytest.approx(0.16)
        assert stats.get('double_action') == pytest.approx(0.04)

    def test_quickdraw_dropped_when_realm_not_explored(self, game_data):
        from ui.crafting_tree import _decode_gearset_stats
        export = self._quickdraw_export()
        stats = _decode_gearset_stats(export, self._ecto_node(export), game_data,
                                      session_data=self._session(False))
        # Gate not satisfied -> no WE/DA from the map.
        assert not stats.get('work_efficiency')
        assert not stats.get('double_action')

    def test_char_context_shim_exposes_gate_inputs(self):
        from ui.crafting_tree import _CTCharacterContext
        ctx = _CTCharacterContext({
            'custom_stats': {'explored_realm_wallisia': True},
            'reputation': {'faction_x': 5},
            'skills': {'mining': 71},
        })
        assert ctx.custom_stats == {'explored_realm_wallisia': True}
        assert ctx.reputation == {'faction_x': 5}
        assert ctx.get_skill_level('mining') == 71
        assert ctx.get_skill_level('Mining') == 71   # capitalized resolves
        assert ctx.get_skill_level('unknown') == 99   # DEFAULT_SKILL_LEVEL
        # No custom_stats -> None (per-gate my_config fallback, pre-fix behavior)
        assert _CTCharacterContext({}).custom_stats is None


# ============================================================================
# Locked slots applied without an optimized_export (bug 865e0944)
# ============================================================================

class TestLockedSlotsWithoutExport:
    """Regression for bug 865e0944.

    Pinning slots — via the slot popup, an Unequip, or by selecting a REGULAR
    (non-optimized) saved gearset — on a node that has no optimized_export was
    ignored: _get_gear_stats only applied locked_slots inside the
    optimized_export branch, so with locks-but-no-export it returned {} and the
    node fell back to base stats that never changed when the user swapped gear
    (node stuck at the -6.25% base WE). The locks-only branch now decodes an
    empty gearset with the pins applied so the equipped items' stats show.
    """

    _SESSION = {
        'skills': {'smithing': 99}, 'reputation': {}, 'collectibles': [],
        'region_unlocks': ['jarvonia', 'gdte', 'wallisia'],
        'custom_stats': {'explored_realm_wallisia': True},
    }

    def _node(self, gear_config, locked_slots=None):
        n = {'node_id': 'ct_bug1', 'item_id': 'Material.ECTOPLASM',
             'source_type': 'recipe', 'source_id': 'Smelt into ectoplasm',
             'selected_service_id': '__best__', 'gear_config': gear_config}
        if locked_slots is not None:
            n['locked_slots'] = locked_slots
        return n

    def test_locked_slot_applies_without_export(self, game_data):
        from ui.crafting_tree import _get_gear_stats
        from util.walkscape_constants import Item
        locks = {'tool0': {'itemId': Item.QUICKDRAW_MAP.uuid, 'quality': 'epic'}}
        node = self._node({'optimized_stats': None, 'optimized_export': None}, locks)
        stats = _get_gear_stats(node, self._SESSION, game_data)
        # The pinned Quickdraw map's Wallisia bonus is honored (was {} pre-fix).
        assert stats.get('work_efficiency') == pytest.approx(0.16)
        assert stats.get('double_action') == pytest.approx(0.04)

    def test_no_locks_no_export_stays_empty(self, game_data):
        from ui.crafting_tree import _get_gear_stats
        node = self._node({'optimized_stats': None, 'optimized_export': None})
        assert _get_gear_stats(node, self._SESSION, game_data) == {}

    def test_cached_stats_short_circuit_unaffected(self, game_data):
        from ui.crafting_tree import _get_gear_stats
        # optimized_stats present + no locks -> cached short-circuit (unchanged).
        node = self._node({'optimized_stats': {'work_efficiency': 0.31}, 'optimized_export': None})
        assert _get_gear_stats(node, self._SESSION, game_data).get('work_efficiency') == pytest.approx(0.31)

    def test_calculate_node_metrics_reflects_pinned_gear(self, game_data):
        from ui.crafting_tree import calculate_node_metrics
        from util.walkscape_constants import Item
        locks = {'tool0': {'itemId': Item.QUICKDRAW_MAP.uuid, 'quality': 'epic'}}
        pinned = calculate_node_metrics(
            node=self._node({'optimized_stats': None, 'optimized_export': None}, locks),
            children_nodes=[], children_metrics=[], game_data=game_data,
            session_data=self._SESSION, global_settings={}, is_root=False,
        )
        base = calculate_node_metrics(
            node=self._node({'optimized_stats': None, 'optimized_export': None}),
            children_nodes=[], children_metrics=[], game_data=game_data,
            session_data=self._SESSION, global_settings={}, is_root=False,
        )
        # Pinning the map must move the displayed WE up by its +16% (was
        # identical to base pre-fix because the lock was dropped).
        assert pinned['stats_used']['WE'] > base['stats_used']['WE']
        assert pinned['stats_used']['WE'] - base['stats_used']['WE'] == pytest.approx(0.16)


# ============================================================================
# Unequip a slot removes the export's item (bug: unequip did nothing)
# ============================================================================

class TestUnequipSlot:
    """Regression: unequipping a slot writes locked_slots[slot] = None. The
    decode path must CLEAR that slot on the gearset so the optimizer's packed
    export item is removed. Previously _decode_gearset_stats did
    `if not slot_info: continue`, skipping the null sentinel, so the export's
    item stayed and unequip had no effect on the displayed stats (user:
    "unequipped the diving torso and the stats didn't change")."""

    def _mining_ring(self):
        from util.walkscape_constants import Item
        for a in dir(Item):
            if a.startswith('_'):
                continue
            it = getattr(Item, a)
            st = getattr(it, '_stats', {}) or {}
            mn = (st.get('mining', {}) or {}).get('global', {}) if isinstance(st.get('mining', {}), dict) else {}
            if getattr(it, 'slot', '') == 'ring' and mn.get('work_efficiency'):
                return it
        return None

    def test_unequip_removes_item_from_export(self, game_data):
        from ui.crafting_tree import _decode_gearset_stats
        from util.gearset_utils import encode_gearset
        ring = self._mining_ring()
        assert ring is not None, "expected a mining-WE ring in the catalog"
        export = encode_gearset({'ring1': ring})
        node = {'node_id': 'n', 'item_id': 'Material.X', 'source_type': 'activity',
                'source_id': 'Mine ectoplasm rocks'}
        sess = {'skills': {'mining': 99}, 'reputation': {}, 'collectibles': []}
        equipped = _decode_gearset_stats(export, node, game_data, session_data=sess)
        assert equipped.get('work_efficiency', 0) > 0  # ring contributes WE
        # Unequip (null sentinel) must drop the ring's contribution entirely.
        after = _decode_gearset_stats(export, node, game_data,
                                      locked_slots={'ring1': None}, session_data=sess)
        assert after.get('work_efficiency', 0) == 0
        assert after.get('double_rewards', 0) == 0

    def test_unequip_one_slot_keeps_others(self, game_data):
        from ui.crafting_tree import _decode_gearset_stats
        from util.gearset_utils import encode_gearset
        ring = self._mining_ring()
        assert ring is not None
        # Same ring in both ring slots; unequip only ring1 -> ring2 remains.
        export = encode_gearset({'ring1': ring, 'ring2': ring})
        node = {'node_id': 'n', 'item_id': 'Material.X', 'source_type': 'activity',
                'source_id': 'Mine ectoplasm rocks'}
        sess = {'skills': {'mining': 99}, 'reputation': {}, 'collectibles': []}
        both = _decode_gearset_stats(export, node, game_data, session_data=sess)
        one = _decode_gearset_stats(export, node, game_data,
                                    locked_slots={'ring1': None}, session_data=sess)
        # Exactly one ring's worth of WE remains (half of the two-ring total).
        assert one.get('work_efficiency', 0) == pytest.approx(both.get('work_efficiency', 0) / 2)
        assert one.get('work_efficiency', 0) > 0


# ============================================================================
# Manual slot picks send a slug, not a UUID (bug: pick kept the old item)
# ============================================================================

class TestManualPickSlugResolution:
    """Regression: the slot popup sends the catalog SLUG (e.g.
    'merfolk_dance_circlet') as locked_slots[slot].itemId for a manual pick.
    _decode_gearset_stats only did Item.by_uuid(item_id), which returns None
    for a slug, so the pick was dropped and the slot kept its prior item
    (user: "equipping any other item picks the item that was there"). The slug
    fallback (get_item_from_export_name) now resolves it."""

    def _sess(self):
        return {'skills': {'smithing': 99}, 'reputation': {}, 'collectibles': [],
                'region_unlocks': ['jarvonia', 'gdte', 'wallisia']}

    def _node(self, gear_config, locks):
        return {'node_id': 'n', 'item_id': 'Material.ECTOPLASM', 'source_type': 'recipe',
                'source_id': 'Smelt into ectoplasm', 'selected_service_id': '__best__',
                'gear_config': gear_config, 'locked_slots': locks}

    def test_slug_lock_resolves_without_export(self, game_data):
        from ui.crafting_tree import _get_gear_stats
        node = self._node({'optimized_stats': None, 'optimized_export': None},
                          {'head': {'itemId': 'merfolk_dance_circlet', 'quality': 'epic'}})
        stats = _get_gear_stats(node, self._sess(), game_data)
        # Merfolk dance circlet grants +6% WE / +2% DR globally.
        assert stats.get('work_efficiency') == pytest.approx(0.06)
        assert stats.get('double_rewards') == pytest.approx(0.02)

    def test_uuid_lock_still_resolves(self, game_data):
        from ui.crafting_tree import _get_gear_stats
        from util.walkscape_constants import Item
        circlet = [getattr(Item, a) for a in dir(Item)
                   if not a.startswith('_') and getattr(getattr(Item, a), 'name', '') == 'Merfolk dance circlet'][0]
        node = self._node({'optimized_stats': None, 'optimized_export': None},
                          {'head': {'itemId': circlet.uuid, 'quality': 'epic'}})
        stats = _get_gear_stats(node, self._sess(), game_data)
        assert stats.get('work_efficiency') == pytest.approx(0.06)
        assert stats.get('double_rewards') == pytest.approx(0.02)
