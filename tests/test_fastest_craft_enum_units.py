"""fc_enum_units enumerates the SAME (item, variant) work units the serial
run_fastest_craft solves, so the quality-worker scheduler covers identical
cells. Catalog-only; no DB, no solve.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import ui.fastest_craft as fc


def _units_for(refs):
    # only_refs restricts to exactly these craft refs (no auto-expand surprises
    # beyond the intermediates they pull), mirroring a /plan TODO slice.
    return fc.fc_enum_units(only_refs=set(refs))


def test_two_variants_per_item():
    units = fc.fc_enum_units(only_refs={'Item.PINE_TOOLBOX'})
    variants = sorted(u['variant'] for u in units if u['ref'] == 'Item.PINE_TOOLBOX')
    assert variants == ['fine', 'normal']


def test_quality_item_has_five_tails_material_has_none():
    units = fc.fc_enum_units(only_refs={'Item.PINE_TOOLBOX', 'Material.PINE_PLANK'})
    tb = next(u for u in units if u['ref'] == 'Item.PINE_TOOLBOX' and u['variant'] == 'normal')
    pk = next(u for u in units if u['ref'] == 'Material.PINE_PLANK' and u['variant'] == 'normal')
    # Quality-bearing item: base Normal + 5 tail qualities.
    assert tb['is_item'] is True
    assert tb['tail_qualities'] == ['Good', 'Great', 'Excellent', 'Perfect', 'Eternal']
    assert tb['visible'] == 6
    # Quality-inert material: no tails, single visible cell per variant.
    assert pk['is_item'] is False
    assert pk['tail_qualities'] == []
    assert pk['visible'] == 1


def test_unit_visible_count_matches_serial_denominator():
    # Σ visible over units == Σ _visible_cell_count over the expanded refs — the
    # same denominator run_fastest_craft computes.
    refs = {'Item.BAMBOO_TOOLBOX', 'Item.PINE_TOOLBOX'}
    units = fc.fc_enum_units(only_refs=refs)
    from_units = sum(u['visible'] for u in units)
    expanded = set(u['ref'] for u in units)
    from_cells = sum(fc._visible_cell_count(r) for r in expanded)
    assert from_units == from_cells
    # Base + tails per unit also equals its visible count (base counts 1 only
    # when the engine emits it; for fine items the base is a seed, so visible is
    # exactly the 5 tails — the scheduler must not count the fine seed).
    for u in units:
        if u['is_item'] and u['variant'] == 'fine':
            assert u['visible'] == len(u['tail_qualities'])  # 5, no base cell
        elif u['is_item']:
            assert u['visible'] == len(u['tail_qualities']) + 1  # base + 5
        else:
            assert u['visible'] == 1
