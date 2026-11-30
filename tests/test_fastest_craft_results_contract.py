#!/usr/bin/env python3
"""Phase 5 read-contract test: group_results_for_ui shapes stored
fastest_craft_results rows into the exact payload the goals-report Fastest
Craft section (ui/static/js/stats-report-page.js) binds to — grouped by item, with display name + categories, a per-quality
headline = min(total / banked) across the normal+fine variants, and a stale flag.
"""
from __future__ import annotations

import os
import sys
import unittest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import util.walkscape_constants  # noqa: E402,F401
from ui import fastest_craft as fc  # noqa: E402


def _row(ref, variant, quality, total, banked):
    return {'item_ref': ref, 'variant': variant, 'quality': quality,
            'total_steps_per_craft': total, 'with_banked_steps': banked,
            'base_gearset_export': f'{variant}:{quality}:export'}


class TestGroupResultsForUI(unittest.TestCase):
    def setUp(self):
        # Two qualities, both variants. Fine wins at Perfect; normal wins at Normal.
        self.rows = [
            _row('Item.X', 'normal', 'Normal', 100.0, 90.0),
            _row('Item.X', 'fine', 'Normal', 120.0, 110.0),
            _row('Item.X', 'normal', 'Perfect', 500.0, 480.0),
            _row('Item.X', 'fine', 'Perfect', 420.0, 400.0),
        ]
        self.name_cats = {'Item.X': ('Fancy Helm', ['Chests', 'Diving Gear'])}

    def test_grouping_and_metadata(self):
        items = fc.group_results_for_ui(self.rows, self.name_cats, stale_refs=set())
        self.assertIn('Item.X', items)
        it = items['Item.X']
        self.assertEqual(it['output_name'], 'Fancy Helm')
        self.assertEqual(it['categories'], ['Chests', 'Diving Gear'])
        self.assertFalse(it['stale'])
        self.assertIn('normal', it['variants'])
        self.assertIn('fine', it['variants'])
        self.assertEqual(it['variants']['normal']['Normal']['total_steps'], 100.0)
        self.assertEqual(it['variants']['fine']['Perfect']['base_gearset_export'],
                         'fine:Perfect:export')

    def test_headline_is_min_across_variants_per_quality(self):
        items = fc.group_results_for_ui(self.rows, self.name_cats)
        h = items['Item.X']['headline']
        # Normal: normal(100) < fine(120)
        self.assertEqual(h['Normal']['total_steps'], 100.0)
        self.assertEqual(h['Normal']['with_banked_steps'], 90.0)
        # Perfect: fine(420) < normal(500) — fine wins at high quality
        self.assertEqual(h['Perfect']['total_steps'], 420.0)
        self.assertEqual(h['Perfect']['with_banked_steps'], 400.0)
        # Unsolved qualities present with None
        self.assertEqual(h['Eternal'], {'total_steps': None, 'with_banked_steps': None})

    def test_stale_flag_set(self):
        items = fc.group_results_for_ui(self.rows, self.name_cats,
                                        stale_refs={'Item.X'})
        self.assertTrue(items['Item.X']['stale'])

    def test_missing_name_cats_falls_back_to_titleized_ref(self):
        items = fc.group_results_for_ui(
            [_row('Item.HYDRILIUM_DIVING_HELM', 'normal', 'Normal', 10.0, 10.0)],
            name_cats={})
        it = items['Item.HYDRILIUM_DIVING_HELM']
        self.assertEqual(it['output_name'], 'Hydrilium Diving Helm')
        self.assertEqual(it['categories'], [])

    def test_none_steps_excluded_from_headline_min(self):
        rows = [
            _row('Item.Y', 'normal', 'Great', None, None),   # failed solve
            _row('Item.Y', 'fine', 'Great', 300.0, 250.0),
        ]
        items = fc.group_results_for_ui(rows, {})
        h = items['Item.Y']['headline']['Great']
        self.assertEqual(h['total_steps'], 300.0)
        self.assertEqual(h['with_banked_steps'], 250.0)


class TestEndToEndThroughDB(unittest.TestCase):
    """Persist via the real DB layer, read back, and shape — proving the stored
    column names line up with group_results_for_ui's expected keys."""

    def test_db_roundtrip_shape(self):
        from ui.database import DatabaseManager
        db = DatabaseManager(':memory:')
        details = {
            'normal': {'Normal': {'total_steps': 100.0, 'root_self': 5.0,
                                  'offsets': {}, 'base_gearset_export': 'n',
                                  'child_quantities': {},
                                  'subtree_scope_keys': []}},
            'fine': {'Normal': {'total_steps': 130.0, 'root_self': 5.0,
                                'offsets': {}, 'base_gearset_export': 'f',
                                'child_quantities': {},
                                'subtree_scope_keys': []}},
        }
        fc.persist_fastest_craft(db, 'sess-1', 'Item.Z', details, owned_counts={})
        rows = db.get_fastest_craft_results('sess-1')
        items = fc.group_results_for_ui(rows, {'Item.Z': ('Zeta', ['Rings'])})
        it = items['Item.Z']
        self.assertEqual(it['output_name'], 'Zeta')
        self.assertEqual(it['headline']['Normal']['total_steps'], 100.0)  # min(100,130)


if __name__ == '__main__':
    unittest.main(verbosity=2)
