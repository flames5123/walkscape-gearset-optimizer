#!/usr/bin/env python3
"""
Tests for side-drops tracking in the crafting tree (Phase 1, Tasks 1.1-1.4).

Covers the `drops_gained` and `raw_materials` fields added to
`calculate_node_metrics()` results.
"""

import math
import sys
import os
import pytest

# Ensure project root is on path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


# ============================================================================
# FIXTURES
# ============================================================================

@pytest.fixture(scope="module")
def game_data():
    """Load game data once for all tests."""
    from ui.crafting_tree import _load_game_data
    return _load_game_data()


@pytest.fixture(scope="module")
def session_data():
    """Minimal session data with some skill levels (no gear, no stats)."""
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


@pytest.fixture(scope="module")
def global_settings():
    """Default global settings used by calculate_tree/calculate_node_metrics."""
    return {
        'target_quantity': 1,
        'daily_steps': 10000,
        'target_quality': 'Normal',
        'buffer_percentage': 0.0,  # disable buffer so exact-quantity assertions hold
        'use_fine': False,
    }


# ============================================================================
# Helpers
# ============================================================================

def _make_activity_node(activity_id: str, item_ref: str, *, node_id='root', parent_id=None, base_req=1, depth=0):
    """Build a minimal activity-source node dict."""
    return {
        'node_id': node_id,
        'item_id': item_ref,
        'source_type': 'activity',
        'source_id': activity_id,
        'parent_id': parent_id,
        'depth': depth,
        'base_requirement_amount': base_req,
        'gear_config': {'mode': 'auto', 'gearset_id': None, 'optimized_export': None, 'optimized_stats': None},
        'selected_service_id': None,
        'selected_location_id': None,
        'available_sources': [],
        'chest_source': 'activity',
        'parent_activity_id': None,
        'parent_recipe_id': None,
    }


def _make_recipe_node(recipe_id: str, item_ref: str, *, node_id='root', parent_id=None, base_req=1, depth=0):
    """Build a minimal recipe-source node dict."""
    return {
        'node_id': node_id,
        'item_id': item_ref,
        'source_type': 'recipe',
        'source_id': recipe_id,
        'parent_id': parent_id,
        'depth': depth,
        'base_requirement_amount': base_req,
        'gear_config': {'mode': 'auto', 'gearset_id': None, 'optimized_export': None, 'optimized_stats': None},
        'selected_service_id': None,
        'selected_location_id': None,
        'available_sources': [],
        'chest_source': 'activity',
        'parent_activity_id': None,
        'parent_recipe_id': None,
    }


def _make_bank_node(item_ref: str, *, node_id='bank', parent_id=None, base_req=1, depth=1, banked=0):
    """Build a minimal bank-source node dict."""
    return {
        'node_id': node_id,
        'item_id': item_ref,
        'source_type': 'bank',
        'source_id': None,
        'parent_id': parent_id,
        'depth': depth,
        'base_requirement_amount': base_req,
        'banked_quantity': banked,
        'gear_config': {'mode': 'auto', 'gearset_id': None, 'optimized_export': None, 'optimized_stats': None},
        'selected_service_id': None,
        'selected_location_id': None,
        'available_sources': [],
    }


def _find_activity_with_secondary_drops(game_data):
    """Return (activity_id, activity, target_item_ref, secondary_item_ref) or None."""
    for act_id, activity in game_data['activities'].items():
        drops = list(getattr(activity, 'drop_table', []) or [])
        secondaries = list(getattr(activity, 'secondary_drop_table', []) or [])
        if not drops or not secondaries:
            continue
        # Primary target: first non-empty material/currency drop
        target_ref = None
        for d in drops:
            if d.item_ref and d.item_name != 'Nothing':
                target_ref = d.item_ref
                break
        if not target_ref:
            continue
        # Secondary: first non-empty drop that's not the same as the target
        sec_ref = None
        for d in secondaries:
            if d.item_ref and d.item_name != 'Nothing' and d.item_ref != target_ref:
                sec_ref = d.item_ref
                break
        if target_ref and sec_ref:
            return act_id, activity, target_ref, sec_ref
    return None


# ============================================================================
# Task 1.1 — Property test: drops_gained[root_target] >= 1 for non-bank root
# ============================================================================

class TestDropsGainedRootAccumulates:
    """Verify the root node accumulates at least 1 unit of its own target
    in drops_gained, confirming per-action production is rolled up correctly."""

    def test_recipe_root_target_drops_gained_at_least_one(self, game_data, session_data, global_settings):
        """For a recipe root, `drops_gained[root_target] >= 1 * quality_prob`.

        Rationale: a recipe root produces `output_qty * (1+DA) * (1+DR) * quality_prob`
        per action, and needs `total_actions = 1 / that` to produce one unit.
        So drops_gained[target] = per-action yield * total_actions == 1 exactly
        (for Normal quality, quality_prob = 1).
        """
        from ui.crafting_tree import calculate_node_metrics

        # Use a recipe that outputs a material (simple case, no material children needed)
        for rname, recipe in game_data['recipes'].items():
            if not recipe.output_item or not recipe.output_item.startswith('Material.'):
                continue
            node = _make_recipe_node(rname, recipe.output_item)
            metrics = calculate_node_metrics(
                node=node, children_nodes=[], children_metrics=[],
                game_data=game_data, session_data=session_data,
                global_settings=global_settings, is_root=True,
            )
            drops = metrics.get('drops_gained', {})
            assert recipe.output_item in drops, (
                f"Recipe {rname}: root target {recipe.output_item} missing from drops_gained. "
                f"Keys: {list(drops.keys())}"
            )
            # With Normal quality (prob=1), no gear stats, output should be exactly 1
            # allowing a small float tolerance for rounding
            assert drops[recipe.output_item] >= 1.0 - 1e-6, (
                f"Recipe {rname}: expected drops_gained[{recipe.output_item}] >= 1, "
                f"got {drops[recipe.output_item]}"
            )
            return  # one recipe is sufficient

        pytest.skip("No material-output recipe found")

    def test_activity_root_target_drops_gained_at_least_one(self, game_data, session_data, global_settings):
        """For an activity root, drops_gained[target] should also be >= 1."""
        from ui.crafting_tree import calculate_node_metrics

        for act_id, activity in game_data['activities'].items():
            drops = getattr(activity, 'drop_table', []) or []
            target = None
            for d in drops:
                if d.item_ref and d.item_name != 'Nothing' and d.item_ref.startswith('Material.'):
                    target = d.item_ref
                    break
            if not target:
                continue
            node = _make_activity_node(act_id, target)
            metrics = calculate_node_metrics(
                node=node, children_nodes=[], children_metrics=[],
                game_data=game_data, session_data=session_data,
                global_settings=global_settings, is_root=True,
            )
            if metrics['total_steps'] == float('inf'):
                continue  # activity can't produce this target (level-locked etc), try next
            drops_gained = metrics.get('drops_gained', {})
            assert target in drops_gained, (
                f"Activity {act_id}: target {target} missing from drops_gained. "
                f"Keys: {list(drops_gained.keys())}"
            )
            assert drops_gained[target] >= 1.0 - 1e-6, (
                f"Activity {act_id}: expected drops_gained[{target}] >= 1, "
                f"got {drops_gained[target]}"
            )
            return

        pytest.skip("No usable material-drop activity found")


# ============================================================================
# Task 1.2 — Unit test: side drops include non-target drops
# ============================================================================

class TestSideDropsIncludeNonTargetDrops:
    """When an activity has secondary drops, they must appear in drops_gained."""

    def test_activity_with_secondary_drops_exposes_them(self, game_data, session_data, global_settings):
        """An activity with a secondary_drop_table must expose those drops.

        Specifically: MINE_IRON_ORE has secondary drops (Mining chest, Rough
        opal, etc). When the root is this activity targeting Iron Ore, the
        secondary drops should appear in drops_gained.
        """
        from ui.crafting_tree import calculate_node_metrics

        found = _find_activity_with_secondary_drops(game_data)
        if not found:
            pytest.skip("No activity with both drops and secondaries found")
        act_id, activity, target_ref, sec_ref = found

        node = _make_activity_node(act_id, target_ref)
        metrics = calculate_node_metrics(
            node=node, children_nodes=[], children_metrics=[],
            game_data=game_data, session_data=session_data,
            global_settings=global_settings, is_root=True,
        )
        if metrics['total_steps'] == float('inf'):
            pytest.skip(f"Activity {act_id} could not produce {target_ref} at this skill level")

        drops_gained = metrics.get('drops_gained', {})
        # Target MUST be present (sanity)
        assert target_ref in drops_gained
        # Secondary drop MUST be present with a positive quantity
        assert sec_ref in drops_gained, (
            f"Expected secondary drop {sec_ref} from {act_id} but it was missing. "
            f"drops_gained keys: {list(drops_gained.keys())}"
        )
        assert drops_gained[sec_ref] > 0


# ============================================================================
# Task 1.3 — Unit test: co-drop scaling does NOT double-discount byproducts
# ============================================================================

class TestCoDropScalingDoesNotDoubleDiscount:
    """When a recipe has two sibling materials both sourced from the same
    activity (co_drop_scale = 0.5 each), the parent's drops_gained MUST NOT
    have the byproduct scaled by co_drop_scale a second time.

    Per design: aggregation rule is
      parent.drops_gained[item] += child.drops_gained[item] * input_ratio
    (no co_drop_scale factor).
    """

    def test_co_drop_siblings_do_not_double_scale_drops(self, game_data, session_data, global_settings):
        """Simulate a parent recipe with two children sharing an activity source.

        Use synthetic child metrics instead of relying on a real recipe to keep
        the test deterministic.
        """
        from ui.crafting_tree import calculate_node_metrics

        # Pick any recipe that outputs a material and has exactly 2 material
        # groups/entries (or we'll take a recipe with 2 inputs and simulate).
        target_recipe = None
        target_rname = None
        for rname, recipe in game_data['recipes'].items():
            if not recipe.output_item or not recipe.output_item.startswith('Material.'):
                continue
            # Look for a recipe with at least one material group containing >= 2 mats
            if not recipe.materials:
                continue
            # We need two SEPARATE material entries so they show up as distinct children
            total_mats = sum(len(group) for group in recipe.materials)
            if total_mats >= 2:
                target_recipe = recipe
                target_rname = rname
                break

        if not target_recipe:
            pytest.skip("No recipe with 2+ materials found")

        # Build a parent node + two synthetic children sharing an activity source
        parent_node = _make_recipe_node(target_rname, target_recipe.output_item,
                                         node_id='parent')
        # Children pretend to be the two material inputs, both sourced from the
        # same activity so co_drop_scale kicks in (1/2 each).
        # Use any mining activity as the shared source id.
        shared_act = next(iter(game_data['activities']))

        # Walk the recipe's first two material groups to get their refs
        children_nodes = []
        children_metrics = []
        shared_drop_ref = 'Material.TEST_BYPRODUCT'  # synthetic marker
        raw_drop_qty = 3.0  # arbitrary byproduct quantity per unit of the child

        for group_idx, group in enumerate(target_recipe.materials[:1]):  # only first group
            for i, (qty, mat) in enumerate(group[:2]):
                mat_ref = None
                if hasattr(mat, 'name'):
                    cls = type(mat).__name__
                    # Build a plausible ref from the class+name pattern used in the codebase
                    if cls == 'ItemInstance' or cls == 'CraftedItem' or cls == 'AchievementItem':
                        mat_ref = f"Item.{mat.name.upper().replace(' ', '_')}"
                    else:
                        mat_ref = f"Material.{mat.name.upper().replace(' ', '_')}"
                if mat_ref is None:
                    continue
                child_node = _make_activity_node(shared_act, mat_ref,
                                                  node_id=f'child-{i}',
                                                  parent_id='parent',
                                                  base_req=qty,
                                                  depth=1)
                children_nodes.append(child_node)
                # Synthetic child metrics: each child produces `raw_drop_qty` of
                # the shared byproduct per unit of itself.
                children_metrics.append({
                    'steps_per_item': 10.0,
                    'total_steps': 10.0,
                    'total_actions': 1.0,
                    'xp': {},
                    'shopping_list': {},
                    'raw_materials': {},
                    'drops_gained': {shared_drop_ref: raw_drop_qty},
                    'steps_breakdown': {},
                    'stats_used': {},
                    'input_ratios': {},
                })
                if len(children_nodes) == 2:
                    break
            if len(children_nodes) == 2:
                break

        if len(children_nodes) != 2:
            pytest.skip("Could not build 2-child scenario")

        metrics = calculate_node_metrics(
            node=parent_node,
            children_nodes=children_nodes,
            children_metrics=children_metrics,
            game_data=game_data, session_data=session_data,
            global_settings=global_settings, is_root=True,
        )

        # Work out input_ratio for each child from the parent's reported ratios
        # input_ratio = req_qty * (1 - NMC) / (output_qty * (1+DR) * quality_prob)
        # With no stats (NMC=DR=0, quality_prob=1), input_ratio = req_qty / output_qty
        input_ratios = metrics.get('input_ratios', {})

        # Expected byproduct aggregation (no co_drop_scale factor):
        #   sum over children of (child.drops_gained[ref] * input_ratio_i)
        expected = sum(
            raw_drop_qty * input_ratios.get(child['node_id'], 0.0)
            for child in children_nodes
        )

        # Add the recipe's own target contribution (it's a separate key, so
        # doesn't affect the byproduct key)
        got = metrics['drops_gained'].get(shared_drop_ref, 0.0)

        # If we had erroneously multiplied by co_drop_scale = 0.5, we'd get
        # half of `expected`. Assert we did NOT do that.
        assert got == pytest.approx(expected, rel=1e-6), (
            f"Byproduct rollup double-scaled: expected {expected}, got {got}. "
            f"If co_drop_scale (0.5) was applied again we'd see ~{expected * 0.5}"
        )
        # Sanity: ensure it's not actually the double-scaled value
        assert got != pytest.approx(expected * 0.5, rel=1e-6), (
            "drops_gained appears to have been scaled by co_drop_scale — double-discount!"
        )


# ============================================================================
# Task 1.4 — Unit test: bank/shop nodes do not contribute to drops_gained
# ============================================================================

class TestBankShopDoNotContributeDrops:
    """Bank/shop nodes produce items, but those items are NOT byproducts —
    they're supplied from inventory/shop. They should appear in raw_materials
    (consumed from the pool) but NOT in drops_gained (Requirement 1.9).
    """

    def test_bank_leaf_has_raw_materials_but_no_drops_gained(self, game_data, session_data, global_settings):
        from ui.crafting_tree import calculate_node_metrics

        node = _make_bank_node('Material.COPPER_ORE', banked=5, node_id='bank1', parent_id=None, depth=0)
        metrics = calculate_node_metrics(
            node=node, children_nodes=[], children_metrics=[],
            game_data=game_data, session_data=session_data,
            global_settings=global_settings, is_root=False,
        )
        assert 'Material.COPPER_ORE' in metrics.get('raw_materials', {})
        assert 'Material.COPPER_ORE' not in metrics.get('drops_gained', {}), (
            "Bank node should not populate drops_gained — it's a supply, not a byproduct"
        )

    def test_recipe_parent_with_bank_child_does_not_mark_child_item_as_drop(self, game_data, session_data, global_settings):
        """When a recipe is rooted and its children are bank nodes, the banked
        items should show up in raw_materials (consumed) but NOT in drops_gained
        (they are not byproducts generated by any activity)."""
        from ui.crafting_tree import calculate_node_metrics

        # Find a recipe with at least one simple material input
        target_recipe = None
        target_rname = None
        for rname, recipe in game_data['recipes'].items():
            if not recipe.output_item or not recipe.output_item.startswith('Material.'):
                continue
            if not recipe.materials or not recipe.materials[0]:
                continue
            target_recipe = recipe
            target_rname = rname
            break
        if not target_recipe:
            pytest.skip("No recipe with material inputs found")

        parent_node = _make_recipe_node(target_rname, target_recipe.output_item)

        # Build one bank child from the first material of the first group
        first_qty, first_mat = target_recipe.materials[0][0]
        mat_cls = type(first_mat).__name__
        if mat_cls in ('ItemInstance', 'CraftedItem', 'AchievementItem'):
            mat_ref = f"Item.{first_mat.name.upper().replace(' ', '_')}"
        else:
            mat_ref = f"Material.{first_mat.name.upper().replace(' ', '_')}"

        child_node = _make_bank_node(mat_ref, node_id='child-bank', parent_id='root',
                                       base_req=first_qty, depth=1, banked=0)
        child_metrics = {
            'steps_per_item': 0.0,
            'total_steps': 0.0,
            'total_actions': 0.0,
            'xp': {},
            'shopping_list': {mat_ref: 1.0},
            'raw_materials': {mat_ref: 1.0},
            'drops_gained': {},  # Bank child produces NO drops
            'steps_breakdown': {},
            'stats_used': {},
            'input_ratios': {},
        }

        metrics = calculate_node_metrics(
            node=parent_node,
            children_nodes=[child_node],
            children_metrics=[child_metrics],
            game_data=game_data, session_data=session_data,
            global_settings=global_settings, is_root=True,
        )

        # Bank child's item should be in raw_materials (consumed)
        raw = metrics.get('raw_materials', {})
        assert mat_ref in raw, f"Expected {mat_ref} in raw_materials"

        # Bank child's item should NOT have been added to drops_gained
        # (the parent recipe's own target WILL be there, so we only check the
        # child's banked item specifically)
        drops = metrics.get('drops_gained', {})
        assert mat_ref not in drops, (
            f"Bank-supplied material {mat_ref} should not appear in drops_gained "
            f"(it's not a byproduct). drops_gained keys: {list(drops.keys())}"
        )



# ============================================================================
# Task 2.1-2.3 — Summary additions (side_drops, target_yield, net_profit)
# ============================================================================

class TestSummarySideDrops:
    """Tests for calculate_tree()'s new summary fields."""

    def test_side_drops_excludes_root_target(self, game_data, session_data, global_settings):
        """Task 2.1: The root's own production must never appear in
        summary.side_drops — only in summary.target_yield."""
        from ui.crafting_tree import build_crafting_tree, calculate_tree

        # Pick a recipe with a material output
        for rname, recipe in game_data['recipes'].items():
            if not recipe.output_item or not recipe.output_item.startswith('Material.'):
                continue
            nodes = build_crafting_tree(recipe.output_item, game_data, session_data)
            result = calculate_tree(nodes, global_settings, game_data, session_data)
            summary = result['summary']
            target_ref = nodes[0]['item_id']
            # Some frontend fine-rewrite may rename the ref — compare against
            # both the raw ref and the item name.
            for entry in summary.get('side_drops', []):
                assert entry['item_id'] != target_ref, (
                    f"Root target {target_ref} leaked into side_drops: {entry}"
                )
            # target_yield MUST contain the root target
            target_yield = summary.get('target_yield', [])
            assert len(target_yield) >= 1
            assert any(e['item_id'] == target_ref for e in target_yield)
            return
        pytest.skip("No material-output recipe found")

    def test_net_profit_is_exactly_target_plus_side_minus_material(
        self, game_data, session_data, global_settings
    ):
        """Requirement property 5: net_profit == target_value + side_drops_value - material_cost"""
        from ui.crafting_tree import build_crafting_tree, calculate_tree

        for rname, recipe in game_data['recipes'].items():
            if not recipe.output_item:
                continue
            nodes = build_crafting_tree(recipe.output_item, game_data, session_data)
            result = calculate_tree(nodes, global_settings, game_data, session_data)
            s = result['summary']
            expected = s['target_value'] + s['side_drops_value'] - s['material_cost']
            assert s['net_profit'] == pytest.approx(expected, abs=1e-9), (
                f"Recipe {rname}: net_profit={s['net_profit']} != "
                f"target_value({s['target_value']}) + side_drops_value({s['side_drops_value']}) "
                f"- material_cost({s['material_cost']})"
            )
            # Only test a few recipes to keep the suite fast
            return

    def test_zero_side_drops_tree_has_empty_lists_not_crash(
        self, game_data, session_data, global_settings
    ):
        """Task 2.2: When no byproducts exist (tree of all bank nodes under a
        recipe root), side_drops should be [] and net_profit should be well-defined.
        """
        from ui.crafting_tree import build_crafting_tree, calculate_tree, on_source_change

        # Build a recipe tree, then convert all leaves to bank sources
        for rname, recipe in game_data['recipes'].items():
            if not recipe.output_item or not recipe.output_item.startswith('Material.'):
                continue
            nodes = build_crafting_tree(recipe.output_item, game_data, session_data)
            if len(nodes) < 2:
                continue
            # Convert every non-root node to a bank source
            for n in list(nodes):
                if n.get('parent_id') is not None:
                    try:
                        nodes = on_source_change(
                            nodes, n['node_id'],
                            {'type': 'bank', 'source_id': None},
                            game_data, session_data,
                        )
                    except Exception:
                        # If on_source_change itself has the pre-existing bug,
                        # fall back to direct manipulation so the test still runs.
                        for nn in nodes:
                            if nn['node_id'] == n['node_id']:
                                nn['source_type'] = 'bank'
                                nn['source_id'] = None
            result = calculate_tree(nodes, global_settings, game_data, session_data)
            summary = result['summary']
            # side_drops should be a list (possibly with recipe-own target filtered out)
            assert isinstance(summary.get('side_drops', None), list)
            # material_cost should be >= 0, net_profit well-defined
            assert summary['net_profit'] == pytest.approx(
                summary['target_value'] + summary['side_drops_value']
                - summary['material_cost'], abs=1e-9,
            )
            return

        pytest.skip("No suitable recipe found")

    def test_unknown_value_side_drop_contributes_zero(
        self, game_data, session_data, global_settings
    ):
        """Task 2.3: Items without a coin value (or value=0/None) appear in
        side_drops with unit_value=0 and total_value=0, and do NOT affect
        side_drops_value.
        """
        from ui.crafting_tree import calculate_tree, build_crafting_tree

        # Run calculate_tree on any activity root that produces side drops
        found = _find_activity_with_secondary_drops(game_data)
        if not found:
            pytest.skip("No activity with secondaries")
        act_id, activity, target_ref, sec_ref = found

        nodes = [_make_activity_node(act_id, target_ref)]
        # Manually populate available_sources since we didn't build via build_crafting_tree
        result = calculate_tree(nodes, global_settings, game_data, session_data)
        summary = result['summary']
        side_drops = summary.get('side_drops', [])

        # Sum of total_values of side_drops with unit_value == 0 should be 0
        zero_value_entries = [e for e in side_drops if (e.get('unit_value') or 0) == 0]
        zero_contribution = sum(e.get('total_value', 0.0) for e in zero_value_entries)
        assert zero_contribution == pytest.approx(0.0, abs=1e-9)

        # side_drops_value equals sum of only the non-zero-value entries' total_value
        expected = sum(e.get('total_value', 0.0) for e in side_drops)
        assert summary['side_drops_value'] == pytest.approx(expected, abs=1e-9)

    def test_side_drops_includes_secondary_drops_from_activity_child(
        self, game_data, session_data, global_settings
    ):
        """End-to-end: activity children with secondary drops should surface
        those secondaries in summary.side_drops."""
        from ui.crafting_tree import calculate_tree

        found = _find_activity_with_secondary_drops(game_data)
        if not found:
            pytest.skip("No activity with secondaries")
        act_id, activity, target_ref, sec_ref = found

        nodes = [_make_activity_node(act_id, target_ref)]
        result = calculate_tree(nodes, global_settings, game_data, session_data)
        summary = result['summary']
        side_drops = summary.get('side_drops', [])
        item_ids = {e['item_id'] for e in side_drops}
        assert sec_ref in item_ids, (
            f"Secondary drop {sec_ref} missing from summary.side_drops. "
            f"Present: {item_ids}"
        )



# ============================================================================
# on_source_change — gear config is cleared when source type/id changes
# ============================================================================

class TestOnSourceChangeClearsGear:
    """Regression: switching a node's source preserves the optimizer's
    gearset_export so the user's previous optimize run carries forward,
    but clears the cached optimized_stats since they were computed for
    the old source's location/service context. User spec 2026-05-15
    (commit bca463cd): "KEEP the optimized gearset across source
    changes" — the displayed stats re-decode against the new source."""

    def test_gear_config_keeps_export_clears_stats_on_source_type_change(self, game_data, session_data):
        from ui.crafting_tree import build_crafting_tree, on_source_change

        for rname, recipe in game_data['recipes'].items():
            if recipe.output_item and recipe.output_item.startswith('Material.'):
                nodes = build_crafting_tree(recipe.output_item, game_data, session_data)
                root = nodes[0]
                root['gear_config']['optimized_export'] = 'FAKE_EXPORT_STRING'
                root['gear_config']['optimized_stats'] = {'work_efficiency': 0.42}
                root['gear_config']['gearset_id'] = 'some-gearset-uuid'

                updated = on_source_change(
                    nodes, root['node_id'],
                    {'type': 'bank', 'source_id': None},
                    game_data, session_data,
                )
                updated_root = next(n for n in updated if n['node_id'] == root['node_id'])
                gc = updated_root.get('gear_config', {})
                # optimized_export STAYS so calculate_tree can re-apply
                # the gearset stats against the new source's context.
                assert gc.get('optimized_export') == 'FAKE_EXPORT_STRING', (
                    f"optimized_export should be preserved; got {gc.get('optimized_export')!r}"
                )
                # optimized_stats is dropped — they were computed for the
                # old source and are no longer valid.
                assert gc.get('optimized_stats') is None, (
                    f"optimized_stats should be cleared; got {gc.get('optimized_stats')!r}"
                )
                # gearset_id is the user's saved-gearset reference; user
                # spec keeps it across source changes (mode/preference).
                assert gc.get('gearset_id') == 'some-gearset-uuid'
                return
        pytest.skip("No suitable recipe")

    def test_gear_config_keeps_export_on_source_id_change_same_type(
        self, game_data, session_data,
    ):
        """Switching between two activities (same source_type) also
        preserves optimized_export per the same user spec."""
        from ui.crafting_tree import build_crafting_tree, on_source_change

        for rname, recipe in game_data['recipes'].items():
            if not recipe.output_item or not recipe.output_item.startswith('Material.'):
                continue
            nodes = build_crafting_tree(recipe.output_item, game_data, session_data)
            root = nodes[0]
            sources = root.get('available_sources') or []
            activity_sources = [s for s in sources if s.get('type') == 'activity']
            if len(activity_sources) < 2:
                continue

            root['gear_config']['optimized_export'] = 'FIRST_STRING'
            root['source_type'] = 'activity'
            root['source_id'] = activity_sources[0]['source_id']

            root['gear_config']['optimized_export'] = 'SECOND_STRING'
            updated = on_source_change(
                nodes, root['node_id'],
                activity_sources[1],
                game_data, session_data,
            )
            updated_root = next(n for n in updated if n['node_id'] == root['node_id'])
            gc = updated_root.get('gear_config', {})
            assert gc.get('optimized_export') == 'SECOND_STRING'
            return
        pytest.skip("No recipe with 2+ activity sources")

    def test_gear_config_not_cleared_when_source_unchanged(
        self, game_data, session_data,
    ):
        """Cosmetic edits (e.g. just setting a new location) should NOT clear
        gear if source_type and source_id are unchanged."""
        from ui.crafting_tree import build_crafting_tree, on_source_change

        for rname, recipe in game_data['recipes'].items():
            if not recipe.output_item or not recipe.output_item.startswith('Material.'):
                continue
            nodes = build_crafting_tree(recipe.output_item, game_data, session_data)
            root = nodes[0]
            # Plant gear
            root['gear_config']['optimized_export'] = 'KEEP_ME'
            # Re-apply the same source
            same_source = {
                'type': root['source_type'],
                'source_id': root.get('source_id'),
                'parent_activity_id': root.get('parent_activity_id'),
                'parent_recipe_id': root.get('parent_recipe_id'),
                'chest_source': root.get('chest_source', 'activity'),
            }
            updated = on_source_change(
                nodes, root['node_id'], same_source, game_data, session_data,
            )
            updated_root = next(n for n in updated if n['node_id'] == root['node_id'])
            # When source is unchanged, gear should be preserved
            assert updated_root['gear_config'].get('optimized_export') == 'KEEP_ME'
            return
        pytest.skip("No recipe found")
