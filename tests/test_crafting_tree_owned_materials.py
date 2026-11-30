"""
Tests for the "Use banked materials" feature (use_owned_quantities).

The feature subtracts the count of items the character already owns from
every NON-ROOT node's needed quantity (materials + intermediate crafts),
reducing the displayed quantity and the steps. The root is never reduced.
Owned counts come from session_data['owned_quantities'] (item-name slug ->
total qty, incl. the fine variant under a '<slug>_fine' key).

Covers:
- net reduction on a non-root node
- root is never reduced
- owned >= needed -> 0
- fine-variant matching (use_fine on)
- setting off -> exact no-op
- total_steps drops when a step-bearing node is owned
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ui.crafting_tree import (  # noqa: E402
    build_crafting_tree,
    calculate_tree,
    _load_game_data,
    _resolve_item_ref,
    _slug_item_name,
)


@pytest.fixture(scope="module")
def game_data():
    return _load_game_data()


def _session(owned=None):
    sd = {
        'skills': {
            'carpentry': 50, 'smithing': 50, 'cooking': 50, 'trinketry': 50,
            'fishing': 50, 'mining': 50, 'agility': 50, 'woodcutting': 50,
            'foraging': 50, 'hunting': 50, 'tailoring': 50, 'crafting': 50,
        },
        'reputation': {},
        'collectibles': [],
    }
    if owned is not None:
        sd['owned_quantities'] = owned
    return sd


def _gs(use_owned=True, use_fine=False, target=10):
    return {
        'target_quantity': target,
        'daily_steps': 10000,
        'target_quality': 'Normal',
        'buffer_percentage': 0.0,   # keep root integer for clean assertions
        'use_owned_quantities': use_owned,
        'use_fine': use_fine,
    }


def _slug_for_ref(item_ref, fine=False):
    ref = item_ref
    if fine and item_ref.startswith('Material.') and not item_ref.endswith('_FINE'):
        ref = item_ref + '_FINE'
    obj = _resolve_item_ref(ref)
    name = getattr(obj, 'name', None) if obj is not None else None
    if not name:
        return None
    return _slug_item_name(name)


def _find_tree_with_leaf(game_data, want_steps=False, want_fine=False):
    """Find a recipe whose tree has a non-root node with finite
    total_quantity >= 2. Returns (target_ref, nodes, leaf_node).

    want_steps: require the leaf to have self_steps > 0 (a real source).
    want_fine:  require the leaf's item to have a resolvable fine variant.
    """
    base_sd = _session()
    gs = _gs(use_owned=False)
    for _rname, recipe in game_data['recipes'].items():
        if not (recipe.output_item and recipe.materials and recipe.materials[0]):
            continue
        nodes = build_crafting_tree(recipe.output_item, game_data, base_sd)
        if len(nodes) < 2:
            continue
        calculate_tree(nodes, gs, game_data, base_sd)
        for n in nodes:
            if n.get('parent_id') is None:
                continue
            tq = n.get('total_quantity')
            if not tq or tq == float('inf') or tq < 2:
                continue
            if want_steps:
                ss = (n.get('metrics') or {}).get('self_steps') or 0.0
                if not ss or ss == float('inf') or ss <= 0:
                    continue
            if want_fine:
                fref = n['item_id'] + '_FINE'
                if not n['item_id'].startswith('Material.') or _resolve_item_ref(fref) is None:
                    continue
            return recipe.output_item, nodes, n
    return None, None, None


def test_owned_reduces_non_root_node(game_data):
    target, nodes, leaf = _find_tree_with_leaf(game_data)
    if leaf is None:
        pytest.skip("no suitable recipe tree found")
    total = int(leaf['total_quantity'])
    slug = _slug_for_ref(leaf['item_id'])
    assert slug, "could not slug leaf item"
    own = max(1, total - 1)

    owned_sd = _session(owned={slug: own})
    fresh = build_crafting_tree(target, game_data, owned_sd)
    calculate_tree(fresh, _gs(use_owned=True), game_data, owned_sd)
    leaf2 = next(n for n in fresh if n.get('parent_id') is not None
                 and n['item_id'] == leaf['item_id'])

    assert leaf2['owned_quantity'] == own
    assert int(leaf2['total_quantity']) == total
    assert abs(leaf2['effective_quantity'] - (total - own)) < 1e-6


def test_root_is_never_reduced(game_data):
    target, nodes, leaf = _find_tree_with_leaf(game_data)
    if leaf is None:
        pytest.skip("no suitable recipe tree found")
    root_slug = _slug_for_ref(target)
    assert root_slug
    # Own a huge amount of the ROOT item — it must NOT reduce the root.
    owned_sd = _session(owned={root_slug: 99999})
    fresh = build_crafting_tree(target, game_data, owned_sd)
    res = calculate_tree(fresh, _gs(use_owned=True, target=10), game_data, owned_sd)
    root = next(n for n in fresh if n.get('parent_id') is None)
    assert root.get('owned_quantity', 0) == 0
    # Root effective_quantity == effective_qty (target * (1+buffer)); buffer 0.
    assert abs(root['effective_quantity'] - 10) < 1e-6


def test_owned_ge_needed_zeroes_node(game_data):
    target, nodes, leaf = _find_tree_with_leaf(game_data)
    if leaf is None:
        pytest.skip("no suitable recipe tree found")
    total = int(leaf['total_quantity'])
    slug = _slug_for_ref(leaf['item_id'])
    owned_sd = _session(owned={slug: total + 500})
    fresh = build_crafting_tree(target, game_data, owned_sd)
    calculate_tree(fresh, _gs(use_owned=True), game_data, owned_sd)
    leaf2 = next(n for n in fresh if n.get('parent_id') is not None
                 and n['item_id'] == leaf['item_id'])
    assert leaf2['owned_quantity'] == total          # clamped at need
    assert leaf2['effective_quantity'] == 0.0


def test_setting_off_is_no_op(game_data):
    target, nodes, leaf = _find_tree_with_leaf(game_data)
    if leaf is None:
        pytest.skip("no suitable recipe tree found")
    slug = _slug_for_ref(leaf['item_id'])
    owned_sd = _session(owned={slug: 99999})
    fresh = build_crafting_tree(target, game_data, owned_sd)
    calculate_tree(fresh, _gs(use_owned=False), game_data, owned_sd)
    # With the setting OFF, every node's effective == total and owned == 0.
    for n in fresh:
        if n.get('parent_id') is None:
            continue
        assert n.get('owned_quantity', 0) == 0
        assert n['effective_quantity'] == n['total_quantity']


def test_fine_variant_matching(game_data):
    target, nodes, leaf = _find_tree_with_leaf(game_data, want_fine=True)
    if leaf is None:
        pytest.skip("no recipe tree with a fine-variant leaf found")
    total = int(leaf['total_quantity'])
    normal_slug = _slug_for_ref(leaf['item_id'], fine=False)
    fine_slug = _slug_for_ref(leaf['item_id'], fine=True)
    assert fine_slug and fine_slug != normal_slug
    own = max(1, total - 1)
    # Own ONLY the fine variant; with use_fine on the node demands fine.
    owned_sd = _session(owned={fine_slug: own})
    fresh = build_crafting_tree(target, game_data, owned_sd)
    calculate_tree(fresh, _gs(use_owned=True, use_fine=True), game_data, owned_sd)
    leaf2 = next(n for n in fresh if n.get('parent_id') is not None
                 and n['item_id'] == leaf['item_id'])
    assert leaf2['owned_quantity'] == own

    # Owning only the NORMAL variant must NOT reduce a fine-demanded node.
    owned_sd2 = _session(owned={normal_slug: own})
    fresh2 = build_crafting_tree(target, game_data, owned_sd2)
    calculate_tree(fresh2, _gs(use_owned=True, use_fine=True), game_data, owned_sd2)
    leaf3 = next(n for n in fresh2 if n.get('parent_id') is not None
                 and n['item_id'] == leaf['item_id'])
    assert leaf3['owned_quantity'] == 0


def test_total_steps_drops_when_owned(game_data):
    target, nodes, leaf = _find_tree_with_leaf(game_data, want_steps=True)
    if leaf is None:
        pytest.skip("no recipe tree with a step-bearing leaf found")
    total = int(leaf['total_quantity'])
    slug = _slug_for_ref(leaf['item_id'])
    own = max(1, total - 1)

    base_sd = _session()
    base_nodes = build_crafting_tree(target, game_data, base_sd)
    base = calculate_tree(base_nodes, _gs(use_owned=True), game_data, base_sd)
    base_steps = base['summary']['total_steps']

    owned_sd = _session(owned={slug: own})
    owned_nodes = build_crafting_tree(target, game_data, owned_sd)
    owned = calculate_tree(owned_nodes, _gs(use_owned=True), game_data, owned_sd)
    owned_steps = owned['summary']['total_steps']

    assert owned_steps < base_steps - 1e-6
    assert owned_steps >= 0.0
