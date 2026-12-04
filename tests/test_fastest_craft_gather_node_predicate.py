"""_is_gather_node must treat an AUTO-sourced gather leaf as a gather.

A gather (activity) leaf in the crafting tree can carry source_type='activity'
(pinned) OR source_type='best' with underlying_source_type='activity' (the
optimizer auto-picked the source — the common case). The gather-gearset
transplant + step pin used to match only source_type=='activity', so every
auto-sourced gather leaf was skipped and rendered BLANK. This pins the fix.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import ui.fastest_craft as fc


def test_pinned_activity_is_gather():
    assert fc._is_gather_node({'source_type': 'activity'}) is True


def test_auto_best_over_activity_is_gather():
    # The bug: 'best' (auto) hid the real 'activity' type in underlying_source_type.
    assert fc._is_gather_node(
        {'source_type': 'best', 'underlying_source_type': 'activity'}) is True


def test_auto_best_over_recipe_is_not_gather():
    assert fc._is_gather_node(
        {'source_type': 'best', 'underlying_source_type': 'recipe'}) is False


def test_recipe_is_not_gather():
    assert fc._is_gather_node({'source_type': 'recipe'}) is False


def test_transplant_sets_auto_sourced_leaf():
    # A 'best'/activity leaf whose scope key is in the export map gets its
    # stored gearset transplanted onto gear_config.optimized_export.
    idx = fc._target_items_scope_index()
    ref = next((r for r in idx if idx[r]), None)
    assert ref, 'expected at least one target-items ref in the scope index'
    key = idx[ref]
    nodes = [{'source_type': 'best', 'underlying_source_type': 'activity',
              'item_id': ref, 'gear_config': {}}]
    n = fc._transplant_gather_gearsets(nodes, {key: 'EXPORT_STRING'}, use_fine=False)
    assert n == 1
    assert nodes[0]['gear_config']['optimized_export'] == 'EXPORT_STRING'


def test_transplant_applies_pet_and_consumable_from_loadout():
    # Gather leaf gets gear from the export map AND pet/consumable from the
    # loadout map (the target-items solve's picks, which the export can't carry).
    idx = fc._target_items_scope_index()
    ref = next((r for r in idx if idx[r]), None)
    assert ref
    key = idx[ref]
    nodes = [{'source_type': 'best', 'underlying_source_type': 'activity',
              'item_id': ref, 'gear_config': {}}]
    n = fc._transplant_gather_gearsets(
        nodes, {key: 'EXP'}, use_fine=False,
        loadout_map={key: {'pet': {'name': 'P'}, 'consumable': {'name': 'C'}}})
    assert n == 1
    gc = nodes[0]['gear_config']
    assert gc['optimized_export'] == 'EXP'
    assert gc['optimized_pet'] == {'name': 'P'}
    assert gc['optimized_consumable'] == {'name': 'C'}
