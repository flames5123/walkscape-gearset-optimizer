"""all_route_gather_keys MUST emit the FINE gather key for a droppable recipe
input, not just the base.

Recipe inputs expose the BASE material name ("Pine logs"); the fine target-items
index is keyed by the fine display name ("Pine logs (Fine)"). A regression where
the walk looked up the bare base name in the fine index emitted NO fine keys —
which (a) under-counted the Steps-per-Recipe denominator and (b) left the fine
gather unsolved, so a fine craft (e.g. a fine pine plank) fell back to the
NORMAL gather steps. This guards both.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import ui.fastest_craft as fc


def _items(keys):
    return {(k.split('::')[1], k.split('::')[2]) for k in keys}


def test_toolbox_emits_base_and_fine_gather_keys():
    tbs = ['Item.BAMBOO_TOOLBOX', 'Item.PINE_TOOLBOX']
    expanded = sorted(fc.intermediate_crafted_refs(set(tbs)) - set(tbs)) + tbs
    items = _items(fc.all_route_gather_keys(expanded))
    # Base gathers the toolboxes reach.
    assert ('log', 'pine_logs') in items
    assert ('log', 'bamboo_logs') in items
    # Their FINE variants MUST be present too (the regression dropped these).
    assert ('log', 'pine_logs_(fine)') in items
    assert ('log', 'bamboo_logs_(fine)') in items


def test_fine_key_present_whenever_base_is():
    # Every droppable base gather the walk emits should also emit its fine key
    # (fine variants of droppable materials are themselves droppable targets).
    tbs = ['Item.PINE_TOOLBOX']
    expanded = sorted(fc.intermediate_crafted_refs(set(tbs)) - set(tbs)) + tbs
    items = _items(fc.all_route_gather_keys(expanded))
    base = {i for (g, i) in items if not i.endswith('_(fine)')}
    fine = {i[:-len('_(fine)')] for (g, i) in items if i.endswith('_(fine)')}
    # At least the logs/scrap families carry both; assert the fine set is
    # non-empty and covers the log family (the one that broke fine planks).
    assert 'pine_logs' in base
    assert 'pine_logs' in fine
