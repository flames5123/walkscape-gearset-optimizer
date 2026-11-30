"""The FC solve stores the crafting SERVICE + location it picked per node
(node_services), so the "Crafting tree" button can re-apply them on open
instead of re-resolving. Covers the capture helper + the DB round-trip.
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
from ui.database import DatabaseManager  # noqa: E402


class TestCaptureNodeServices(unittest.TestCase):
    def test_captures_service_and_location(self):
        nodes = [
            {'item_id': 'Item.TOOLBOX', 'selected_service_id': 'CARPENTRY',
             'selected_location_id': 'Workshop'},
            {'item_id': 'Material.PLANK', 'selected_service_id': 'SAWMILL',
             'selected_location_id': None},
            {'item_id': 'Material.LOGS', 'selected_location_id': 'Forest'},  # gather
            {'item_id': 'Material.NONE'},  # no service/location -> skipped
        ]
        svc = fc._capture_node_services(nodes)
        self.assertEqual(svc['Item.TOOLBOX'],
                         {'service_id': 'CARPENTRY', 'location_id': 'Workshop'})
        self.assertEqual(svc['Material.PLANK'],
                         {'service_id': 'SAWMILL', 'location_id': None})
        self.assertEqual(svc['Material.LOGS'],
                         {'service_id': None, 'location_id': 'Forest'})
        self.assertNotIn('Material.NONE', svc)

    def test_empty_when_nothing_resolved(self):
        self.assertEqual(fc._capture_node_services(
            [{'item_id': 'Item.X'}]), {})


class TestNodeServicesRoundTrip(unittest.TestCase):
    def test_persist_and_read_back(self):
        db = DatabaseManager(":memory:")
        sid = "sess-svc"
        details = {'normal': {'Normal': {
            'total_steps': 300.0, 'root_self': 50.0,
            'offsets': {'Material.PLANK': {'needed': 5, 'cum': 10}},
            'base_gearset_export': 'EXP', 'child_quantities': {'Material.PLANK': 5},
            'subtree_scope_keys': ['Material.PLANK'],
            'node_services': {'Item.TOOLBOX': {'service_id': 'CARPENTRY',
                                               'location_id': 'Workshop'}},
        }}}
        n = fc.persist_fastest_craft(db, sid, "Item.TOOLBOX", details, owned_counts={})
        self.assertEqual(n, 1)
        rows = db.get_fastest_craft_results(sid)
        self.assertEqual(len(rows), 1)
        self.assertEqual(
            rows[0]['node_services'],
            {'Item.TOOLBOX': {'service_id': 'CARPENTRY', 'location_id': 'Workshop'}})

    def test_absent_defaults_to_empty_dict(self):
        db = DatabaseManager(":memory:")
        sid = "sess-svc2"
        details = {'normal': {'Normal': {
            'total_steps': 100.0, 'root_self': 10.0, 'offsets': {},
            'base_gearset_export': 'E', 'child_quantities': {},
            'subtree_scope_keys': [],
        }}}
        fc.persist_fastest_craft(db, sid, "Item.Y", details, owned_counts={})
        rows = db.get_fastest_craft_results(sid)
        self.assertEqual(rows[0]['node_services'], {})


if __name__ == '__main__':
    unittest.main(verbosity=2)
