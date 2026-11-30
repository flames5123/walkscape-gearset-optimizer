"""route_gather_keys_by_ref (per-craft gather closure, for the OVERLAP scheduler)
MUST union EXACTLY to all_route_gather_keys.

The overlap scheduler releases each craft cell the moment its OWN gathers are
solved, using the per-ref closure. The plan denominator uses the unioned
all_route_gather_keys. If the two ever disagree, the bar and the gating would
diverge — so this pins them equal, and pins the per-ref sets to the materials
each craft actually pulls.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import ui.fastest_craft as fc


def _items(keys):
    return {(k.split('::')[1], k.split('::')[2]) for k in keys}


def test_union_equals_all_route_gather_keys():
    tbs = ['Item.BAMBOO_TOOLBOX', 'Item.PINE_TOOLBOX']
    expanded = sorted(fc.intermediate_crafted_refs(set(tbs)) - set(tbs)) + tbs
    by_ref = fc.route_gather_keys_by_ref(expanded)
    union = set()
    for s in by_ref.values():
        union |= s
    assert union == fc.all_route_gather_keys(expanded)


def test_per_ref_closure_names_its_own_materials():
    by_ref = fc.route_gather_keys_by_ref(['Item.BAMBOO_TOOLBOX'])
    tb = _items(by_ref.get('Item.BAMBOO_TOOLBOX', set()))
    # The bamboo toolbox pulls bamboo logs (base + fine), transitively through
    # bamboo planks — so its closure MUST contain them.
    assert ('log', 'bamboo_logs') in tb
    assert ('log', 'bamboo_logs_(fine)') in tb
    # It must NOT contain an unrelated material (pine).
    assert ('log', 'pine_logs') not in tb


def test_enum_units_carry_gather_keys():
    units = fc.fc_enum_units(only_refs={'Item.BAMBOO_TOOLBOX'})
    assert units, 'expected at least one unit for the bamboo toolbox'
    for u in units:
        assert 'gather_keys' in u
        assert isinstance(u['gather_keys'], list)
    # Its gather keys include bamboo logs (the material it pulls).
    items = _items(set().union(*[set(u['gather_keys']) for u in units]))
    assert ('log', 'bamboo_logs') in items
