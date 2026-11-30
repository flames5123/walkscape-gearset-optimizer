#!/usr/bin/env python3
"""Regression tests for bug 4a16affa.

The crafting-tree cost breakdown used each material's sell/base value
(``obj.value``) as the unit price for every shopping-list entry. For
materials the tree tells you to *buy from a shop* (e.g. Mahogany plank sold
by Southern Gem for 200 coins) the acquisition cost is the shop's listed
price, not the item's sell value (10). ``material_cost`` was therefore
understated by 20x for that plank.

The fix routes both cost-breakdown builders (the LP-master builder in
``solve_crafting_tree_lp`` and the naive builder in ``calculate_tree``)
through ``_build_shop_price_map``, which extracts each shop node's listed
price keyed by the produced material ref, and prefers it over ``obj.value``.
"""

import os
import sys

# Ensure project root is on path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ui.crafting_tree import _build_shop_price_map  # noqa: E402


def _make_shop_node(item_ref, source_id, price, *, node_id='n_shop'):
    """Minimal shop-source node mirroring the real snapshot shape."""
    return {
        'node_id': node_id,
        'item_id': item_ref,
        'source_type': 'shop',
        'source_id': source_id,
        'available_sources': [
            {'type': 'bank', 'source_id': None, 'label': 'Bank (already owned)'},
            {
                'type': 'shop',
                'source_id': source_id,
                'label': f'{source_id} \u2014 {price} coins',
                'price': price,
                'currency': 'coins',
            },
        ],
    }


def test_shop_node_price_extracted():
    """A shop-sourced material maps to its listed shop price (bug 4a16affa)."""
    nodes = [_make_shop_node('Material.MAHOGANY_PLANK', 'Southern Gem', 200)]
    price_map = _build_shop_price_map(nodes)
    assert price_map == {'Material.MAHOGANY_PLANK': 200.0}


def test_non_shop_nodes_absent():
    """Activity/recipe/bank nodes contribute no shop price (fall back to sell value)."""
    nodes = [
        {'node_id': 'a', 'item_id': 'Material.VIOLITE_ORE', 'source_type': 'activity',
         'source_id': 'Mine violite ore', 'available_sources': []},
        {'node_id': 'r', 'item_id': 'Material.VIOLITE_BAR', 'source_type': 'recipe',
         'source_id': 'Smelt a violite bar', 'available_sources': []},
        {'node_id': 'b', 'item_id': 'Material.CRYSTAL_COAL', 'source_type': 'bank',
         'source_id': None, 'available_sources': []},
    ]
    assert _build_shop_price_map(nodes) == {}


def test_multiple_shops_same_item_keeps_max():
    """If a material is bought at more than one shop node, keep the higher price."""
    nodes = [
        _make_shop_node('Material.MAHOGANY_PLANK', 'Southern Gem', 200, node_id='n1'),
        _make_shop_node('Material.MAHOGANY_PLANK', 'Northern Gem', 250, node_id='n2'),
    ]
    assert _build_shop_price_map(nodes) == {'Material.MAHOGANY_PLANK': 250.0}


def test_zero_or_missing_price_skipped():
    """A shop source with no/zero price is skipped so obj.value fallback applies."""
    node = _make_shop_node('Material.MAHOGANY_PLANK', 'Broke Shop', 0)
    assert _build_shop_price_map([node]) == {}
    node2 = _make_shop_node('Material.MAHOGANY_PLANK', 'No Price', 200)
    del node2['available_sources'][1]['price']
    assert _build_shop_price_map([node2]) == {}


def test_robust_against_bad_input():
    """None / non-dict entries / missing available_sources do not raise."""
    assert _build_shop_price_map(None) == {}
    assert _build_shop_price_map([None, 'garbage', 42]) == {}
    assert _build_shop_price_map([{'source_type': 'shop'}]) == {}


def test_cost_breakdown_selection_prefers_shop_price():
    """Replicates the builders' unit_value selection: shop price wins over sell value.

    Sell value for Mahogany plank is 10; shop price is 200. The builder logic
    is: unit_value = shop_price_map.get(ref) or fall back to obj.value.
    """
    shop_price_map = _build_shop_price_map(
        [_make_shop_node('Material.MAHOGANY_PLANK', 'Southern Gem', 200)]
    )
    sell_value = 10.0  # obj.value fallback

    def resolve_unit_value(item_ref):
        uv = shop_price_map.get(item_ref, 0.0)
        if uv <= 0:
            uv = sell_value
        return uv

    qty = 167.20142602495545
    # Shop-sourced material -> shop price, not sell value.
    assert resolve_unit_value('Material.MAHOGANY_PLANK') == 200.0
    assert abs(qty * resolve_unit_value('Material.MAHOGANY_PLANK') - 33440.285) < 1e-2
    # A material with no shop node falls back to the sell value.
    assert resolve_unit_value('Material.SOME_OTHER') == sell_value


if __name__ == '__main__':
    import pytest
    raise SystemExit(pytest.main([__file__, '-v']))
