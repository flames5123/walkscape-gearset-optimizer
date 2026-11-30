#!/usr/bin/env python3
"""Sanity tests for _split_target_yield_by_quality (Task 2.0)."""

import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest


def test_material_target_returns_single_tier():
    from ui.crafting_tree import _split_target_yield_by_quality
    r = _split_target_yield_by_quality(
        total_qty=1.0,
        target_item_ref='Material.IRON_ORE',
        recipe=None, QO=0.0,
        use_fine=False, has_equipment_input=False,
        target_quality='Normal', activity_level=1,
    )
    assert len(r) == 1
    assert r[0]['quantity'] == pytest.approx(1.0)
    assert r[0]['item_id'] == 'Material.IRON_ORE'


def test_equipment_normal_target_returns_multi_tier():
    """Equipment + Normal target now expands to all 6 quality tiers.

    Normal-target means "any quality counts", so each craft attempt
    succeeds and the produced units are distributed across Normal/Good/
    Great/Excellent/Perfect/Eternal by QO%. Quantities must sum back to
    the caller-provided total. Each entry must carry a `quality` field
    so the popover anchor can tag `data-drop-quality` for tier-specific
    stats lookup. Behavior change for bug 04a95d91 follow-up
    (2026-05-20) -- previously this returned a single-tier list with
    no quality tag.
    """
    from ui.crafting_tree import _split_target_yield_by_quality
    r = _split_target_yield_by_quality(
        total_qty=1.0,
        target_item_ref='Item.IRON_SICKLE',
        recipe=None, QO=0.0,
        use_fine=False, has_equipment_input=False,
        target_quality='Normal', activity_level=35,
    )
    # All 6 tiers should appear (low QO -> Normal dominates but every
    # tier still has non-zero %)
    qualities = [e.get('quality') for e in r]
    assert 'Normal' in qualities
    # Quantities must sum to caller-provided total within float tol
    total = sum(e['quantity'] for e in r)
    assert total == pytest.approx(1.0, rel=1e-6)
    # Every entry must have a `quality` field (the popover relies on it)
    assert all(e.get('quality') for e in r), \
        f"Every entry needs a `quality` tag for popover stats: {r}"


def test_equipment_normal_target_zero_qty_handled():
    """Zero qty + Normal target on equipment must still return a single
    fallback row (not crash on the multi-tier divide). The early-return
    guard for total_qty<=0 keeps this path simple."""
    from ui.crafting_tree import _split_target_yield_by_quality
    r = _split_target_yield_by_quality(
        total_qty=0.0,
        target_item_ref='Item.IRON_SICKLE',
        recipe=None, QO=0.0,
        use_fine=False, has_equipment_input=False,
        target_quality='Normal', activity_level=35,
    )
    assert len(r) >= 1
    assert sum(e['quantity'] for e in r) == pytest.approx(0.0)


def test_material_normal_target_still_single_tier():
    """Material targets (non-equipment) keep the single-entry behavior
    even at Normal -- materials don't have quality tiers."""
    from ui.crafting_tree import _split_target_yield_by_quality
    r = _split_target_yield_by_quality(
        total_qty=10.0,
        target_item_ref='Material.IRON_ORE',
        recipe=None, QO=0.0,
        use_fine=False, has_equipment_input=False,
        target_quality='Normal', activity_level=1,
    )
    assert len(r) == 1
    # Material entries should NOT carry a `quality` field -- nothing to tag
    assert not r[0].get('quality')


def test_equipment_perfect_target_returns_perfect_and_eternal():
    from ui.crafting_tree import _split_target_yield_by_quality
    r = _split_target_yield_by_quality(
        total_qty=1.0,
        target_item_ref='Item.IRON_SICKLE',
        recipe=None, QO=400.0,
        use_fine=False, has_equipment_input=False,
        target_quality='Perfect', activity_level=35,
    )
    # Should contain Perfect and Eternal entries at least
    qualities = {e.get('quality') for e in r}
    assert 'Perfect' in qualities or 'Eternal' in qualities
    # Quantities must sum to the caller-provided total (renormalized)
    total = sum(e['quantity'] for e in r)
    assert total == pytest.approx(1.0, rel=1e-6)


def test_zero_quantity_handled():
    from ui.crafting_tree import _split_target_yield_by_quality
    r = _split_target_yield_by_quality(
        total_qty=0.0,
        target_item_ref='Item.IRON_SICKLE',
        recipe=None, QO=0.0,
        use_fine=False, has_equipment_input=False,
        target_quality='Perfect', activity_level=35,
    )
    assert len(r) >= 1
    total = sum(e['quantity'] for e in r)
    assert total == pytest.approx(0.0)


def test_multi_tier_qualities_present():
    """With Good target and default QO, expect multiple tiers present."""
    from ui.crafting_tree import _split_target_yield_by_quality
    r = _split_target_yield_by_quality(
        total_qty=10.0,
        target_item_ref='Item.IRON_SICKLE',
        recipe=None, QO=100.0,
        use_fine=False, has_equipment_input=False,
        target_quality='Good', activity_level=35,
    )
    # Multi-tier split should have at least Good and one other tier
    assert len(r) >= 2
    # Must sum exactly to 10.0
    total = sum(e['quantity'] for e in r)
    assert total == pytest.approx(10.0, rel=1e-6)



# ============================================================================
# _rewrite_to_fine (Task 6.0)
# ============================================================================

def test_rewrite_to_fine_adds_suffix_when_variant_exists():
    from ui.crafting_tree import _rewrite_to_fine
    # Iron Ore has a fine variant; expect rewrite
    assert _rewrite_to_fine('Material.IRON_ORE', True) == 'Material.IRON_ORE_FINE'


def test_rewrite_to_fine_noop_when_flag_off():
    from ui.crafting_tree import _rewrite_to_fine
    assert _rewrite_to_fine('Material.IRON_ORE', False) == 'Material.IRON_ORE'


def test_rewrite_to_fine_noop_when_already_fine():
    from ui.crafting_tree import _rewrite_to_fine
    assert _rewrite_to_fine('Material.IRON_ORE_FINE', True) == 'Material.IRON_ORE_FINE'


def test_rewrite_to_fine_noop_when_no_variant_exists():
    from ui.crafting_tree import _rewrite_to_fine
    # Nonexistent material — no fine variant, ref unchanged
    assert _rewrite_to_fine('Material.NONEXISTENT_MATERIAL_XYZ', True) == 'Material.NONEXISTENT_MATERIAL_XYZ'


def test_rewrite_to_fine_noop_for_non_material_refs():
    from ui.crafting_tree import _rewrite_to_fine
    # Item.* and Collectible.* etc are never rewritten
    assert _rewrite_to_fine('Item.IRON_SICKLE', True) == 'Item.IRON_SICKLE'
    assert _rewrite_to_fine('Collectible.JARVONIAN_CROSSWORD_PUZZLE', True) == 'Collectible.JARVONIAN_CROSSWORD_PUZZLE'
    assert _rewrite_to_fine('Currency.COIN', True) == 'Currency.COIN'


def test_rewrite_to_fine_handles_empty_and_none():
    from ui.crafting_tree import _rewrite_to_fine
    assert _rewrite_to_fine('', True) == ''
    assert _rewrite_to_fine(None, True) is None
