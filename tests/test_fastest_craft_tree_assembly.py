"""_assemble_tree_from_stored pins the opened crafting tree from stored FC
cells with NO re-solve, and is ATOMIC: if any craft node lacks a stored
gearset it pins nothing and returns False (caller then re-solves, so a node
never renders blank or with wrong gear).
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ui.fastest_craft import _assemble_tree_from_stored


class _FakeDB:
    def __init__(self, by_ref):
        self._by_ref = by_ref

    def get_fastest_craft_results(self, session_uuid, refs=None):
        out = []
        for r in (refs or []):
            out.extend(self._by_ref.get(r, []))
        return out


def _nodes():
    # Root toolbox (recipe) -> branch plank (recipe). No gather leaves.
    return [
        {'node_id': 'n0', 'parent_id': None, 'item_id': 'Item.PINE_TOOLBOX',
         'source_type': 'recipe'},
        {'node_id': 'n1', 'parent_id': 'n0', 'item_id': 'Material.PINE_PLANK',
         'source_type': 'recipe'},
    ]


def test_pins_all_craft_nodes_no_resolve():
    db = _FakeDB({
        'Item.PINE_TOOLBOX': [{'item_ref': 'Item.PINE_TOOLBOX', 'variant': 'normal',
                               'quality': 'Normal', 'base_gearset_export': 'EXPORT_TOOLBOX',
                               'node_services': {
                                   'Item.PINE_TOOLBOX': {'service_id': 'svc_tb', 'location_id': 'loc_tb',
                                                         'pet': {'itemId': 'frog', 'type': 'pet'},
                                                         'consumable': {'itemId': 'tea', 'type': 'consumable'}},
                                   'Material.PINE_PLANK': {'service_id': 'svc_pk', 'location_id': 'loc_pk',
                                                           'pet': {'itemId': 'frog2', 'type': 'pet'}}}}],
        'Material.PINE_PLANK': [{'item_ref': 'Material.PINE_PLANK', 'variant': 'normal',
                                 'quality': 'Normal', 'base_gearset_export': 'EXPORT_PLANK',
                                 'node_services': {}}],
    })
    nodes = _nodes()
    ok = _assemble_tree_from_stored(nodes, db, 'sess', 'normal', 'Normal',
                                    gather_exports=None, use_fine=False,
                                    log=lambda *a, **k: None)
    assert ok is True
    assert nodes[0]['gear_config']['optimized_export'] == 'EXPORT_TOOLBOX'
    assert nodes[0]['selected_service_id'] == 'svc_tb'
    # Pet + consumable restored onto the overlay fields the view reads.
    assert nodes[0]['gear_config']['optimized_pet'] == {'itemId': 'frog', 'type': 'pet'}
    assert nodes[0]['gear_config']['optimized_consumable'] == {'itemId': 'tea', 'type': 'consumable'}
    assert nodes[1]['gear_config']['optimized_export'] == 'EXPORT_PLANK'
    assert nodes[1]['selected_service_id'] == 'svc_pk'
    # Plank loadout comes from the ROOT cell's whole-tree node_services map.
    assert nodes[1]['gear_config']['optimized_pet'] == {'itemId': 'frog2', 'type': 'pet'}


def test_missing_cell_pins_nothing_and_returns_false():
    # Plank has no stored cell -> not eligible, atomic: toolbox must NOT be pinned.
    db = _FakeDB({
        'Item.PINE_TOOLBOX': [{'item_ref': 'Item.PINE_TOOLBOX', 'variant': 'normal',
                               'quality': 'Normal', 'base_gearset_export': 'EXPORT_TOOLBOX',
                               'node_services': {}}],
    })
    nodes = _nodes()
    ok = _assemble_tree_from_stored(nodes, db, 'sess', 'normal', 'Normal',
                                    gather_exports=None, use_fine=False,
                                    log=lambda *a, **k: None)
    assert ok is False
    assert 'gear_config' not in nodes[0] or not nodes[0].get('gear_config', {}).get('optimized_export')
    assert 'gear_config' not in nodes[1] or not nodes[1].get('gear_config', {}).get('optimized_export')


def test_degenerate_export_missing_returns_false():
    db = _FakeDB({
        'Item.PINE_TOOLBOX': [{'item_ref': 'Item.PINE_TOOLBOX', 'variant': 'normal',
                               'quality': 'Normal', 'base_gearset_export': None,
                               'node_services': {}}],
        'Material.PINE_PLANK': [{'item_ref': 'Material.PINE_PLANK', 'variant': 'normal',
                                 'quality': 'Normal', 'base_gearset_export': 'EXPORT_PLANK',
                                 'node_services': {}}],
    })
    nodes = _nodes()
    ok = _assemble_tree_from_stored(nodes, db, 'sess', 'normal', 'Normal',
                                    gather_exports=None, use_fine=False,
                                    log=lambda *a, **k: None)
    assert ok is False
