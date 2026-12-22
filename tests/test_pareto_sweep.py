"""Trade-off (Pareto) curve between two recipe goals (feature request 7a7c1e32).

Covers the pure front filter, the sweep driver (globals restored, legacy
weights dict cleared), the floor-bounds cache (parity with a fresh floors
calculation) and the save/equip helpers.
"""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import util.walkscape_constants  # noqa: F401  (initialize order)
from util.walkscape_constants import Sorting, SortingEntry
from util import pareto_sweep as ps

STEPS = SortingEntry(Sorting.STEPS_PER_CRAFT)        # minimize
MATS = SortingEntry(Sorting.MATERIALS_PER_CRAFT)     # minimize
XP = SortingEntry(Sorting.XP_PER_STEP)               # maximize


def _brute_front(points, a_max, b_max):
    """Reference: keep p unless some q is at least as good on both and
    better on one."""
    def ge(x, y, m):
        return x >= y if m else x <= y

    def gt(x, y, m):
        return x > y if m else x < y
    out = []
    for p in points:
        if any(ge(q['a'], p['a'], a_max) and ge(q['b'], p['b'], b_max)
               and (gt(q['a'], p['a'], a_max) or gt(q['b'], p['b'], b_max))
               for q in points):
            continue
        if any((round(o['a'], 9), round(o['b'], 9)) == (round(p['a'], 9), round(p['b'], 9)) for o in out):
            continue
        out.append(p)
    return out


class TestParetoFront(unittest.TestCase):
    def test_drops_dominated_and_duplicates_minimize(self):
        pts = [
            {'a': 20.1, 'b': 0.59}, {'a': 20.8, 'b': 0.51},
            {'a': 26.5, 'b': 0.455},  # dominated by the next one
            {'a': 24.1, 'b': 0.454}, {'a': 29.5, 'b': 0.446},
            {'a': 29.5, 'b': 0.446},  # duplicate
        ]
        front = ps.pareto_front(pts, False, False)
        self.assertEqual([p['a'] for p in front], [20.1, 20.8, 24.1, 29.5])

    def test_mixed_directions(self):
        pts = [{'a': 10, 'b': 5}, {'a': 8, 'b': 3}, {'a': 12, 'b': 9}, {'a': 9, 'b': 2}]
        # a maximized, b minimized: (12,9) (10,5) (9,2) survive, (8,3) loses to (9,2)
        front = ps.pareto_front(pts, True, False)
        self.assertEqual([(p['a'], p['b']) for p in front], [(12, 9), (10, 5), (9, 2)])

    def test_matches_brute_force_on_random_sets(self):
        import random
        rng = random.Random(7)
        for _ in range(200):
            pts = [{'a': rng.randint(0, 6), 'b': rng.randint(0, 6)} for _ in range(rng.randint(1, 9))]
            for a_max in (True, False):
                for b_max in (True, False):
                    got = {(p['a'], p['b']) for p in ps.pareto_front(pts, a_max, b_max)}
                    want = {(p['a'], p['b']) for p in _brute_front(pts, a_max, b_max)}
                    self.assertEqual(got, want)

    def test_ignores_missing_values(self):
        self.assertEqual(ps.pareto_front([{'a': None, 'b': 1}], False, False), [])


class TestSweepPriorities(unittest.TestCase):
    def test_endpoints_and_middle(self):
        steps = dict(ps.sweep_priorities(STEPS, MATS, (0, 60, 100)))
        self.assertEqual([e.sort for e in steps[0]], [Sorting.MATERIALS_PER_CRAFT, Sorting.STEPS_PER_CRAFT])
        self.assertEqual([e.weight for e in steps[0]], [100, 100])
        self.assertEqual([(e.sort, e.weight) for e in steps[60]],
                         [(Sorting.STEPS_PER_CRAFT, 60), (Sorting.MATERIALS_PER_CRAFT, 100)])
        self.assertEqual([e.sort for e in steps[100]], [Sorting.STEPS_PER_CRAFT, Sorting.MATERIALS_PER_CRAFT])

    def test_metric_value_rejects_inf(self):
        self.assertIsNone(ps.metric_value({'expected_steps_per_item': float('inf')}, STEPS))
        self.assertEqual(ps.metric_value({'expected_steps_per_item': 3}, STEPS), 3.0)


class _FakeOpt:
    """Stand-in for optimize_craft_gearsets: the result depends on the
    weight of goal A in the current priority list."""

    def __init__(self):
        self.SORTING_PRIORITY = [STEPS, MATS]
        self.SORTING_WEIGHTS = {Sorting.STEPS_PER_CRAFT: 100}
        self.FLOOR_BOUNDS_CACHE = None
        self.seen = []

    def optimize_for_service(self, recipe, service, character, consumable=None):
        pr = self.SORTING_PRIORITY
        self.seen.append((list(pr), dict(self.SORTING_WEIGHTS), self.FLOOR_BOUNDS_CACHE))
        if pr[0].sort is Sorting.MATERIALS_PER_CRAFT:
            w = 0
        else:
            w = pr[0].weight
        steps = 30 - w / 10.0
        mats = 0.40 + w / 500.0
        return {'w': w}, {'expected_steps_per_item': steps, 'materials_per_craft': mats}, 1


class TestRunParetoSweep(unittest.TestCase):
    def test_traces_curve_and_restores_globals(self):
        opt = _FakeOpt()
        before = (list(opt.SORTING_PRIORITY), opt.SORTING_WEIGHTS, opt.FLOOR_BOUNDS_CACHE)
        out = ps.run_pareto_sweep(opt, None, None, None, STEPS, MATS,
                                  lambda gs, m: {'export': f"E{gs['w']}"},
                                  weights=(0, 50, 100), log=lambda *_: None)
        self.assertEqual([p['export'] for p in out['points']], ['E100', 'E50', 'E0'])
        self.assertEqual(out['a']['label'], 'Expected Steps/Craft')
        self.assertFalse(out['a']['maximize'])
        # Legacy weights dict cleared and cache on during every run.
        for _pr, weights, cache in opt.seen:
            self.assertEqual(weights, {})
            self.assertIsInstance(cache, dict)
        self.assertEqual((list(opt.SORTING_PRIORITY), opt.SORTING_WEIGHTS, opt.FLOOR_BOUNDS_CACHE), before)

    def test_failed_step_is_skipped(self):
        opt = _FakeOpt()
        real = opt.optimize_for_service

        def flaky(*a, **k):
            if opt.SORTING_PRIORITY[0].weight == 50 and opt.SORTING_PRIORITY[0].sort is Sorting.STEPS_PER_CRAFT:
                raise RuntimeError('boom')
            return real(*a, **k)
        opt.optimize_for_service = flaky
        out = ps.run_pareto_sweep(opt, None, None, None, STEPS, MATS,
                                  lambda gs, m: {'export': 'x'}, weights=(0, 50, 100), log=lambda *_: None)
        self.assertEqual(len(out['points']), 2)

    def test_extra_point_joins_front(self):
        opt = _FakeOpt()
        cur = {'a': 19.0, 'b': 0.70, 'current': True, 'export': 'CUR'}
        out = ps.run_pareto_sweep(opt, None, None, None, STEPS, MATS,
                                  lambda gs, m: {'export': 'x'}, weights=(100,),
                                  extra_points=[cur], log=lambda *_: None)
        self.assertEqual(out['points'][0]['export'], 'CUR')


class TestFloorBoundsCache(unittest.TestCase):
    """Cached floors must equal a fresh floors calculation for the same
    bounds, and the expensive body must run once per context."""

    def setUp(self):
        import optimize_craft_gearsets as ocg
        self.ocg = ocg
        self._saved = (ocg.SORTING_PRIORITY, ocg.SORTING_WEIGHTS, ocg.FLOOR_BOUNDS_CACHE)

    def tearDown(self):
        self.ocg.SORTING_PRIORITY, self.ocg.SORTING_WEIGHTS, self.ocg.FLOOR_BOUNDS_CACHE = self._saved

    def test_parity_and_single_body_call(self):
        ocg = self.ocg
        baseline = {'expected_steps_per_item': 40.0, 'materials_per_craft': 0.6}
        maxes = {'expected_steps_per_item': 20.0, 'materials_per_craft': 0.6}
        calls = []

        def body(recipe, service, character, consumable=None):
            calls.append(1)
            fl = Sorting.calculate_floors(ocg.SORTING_PRIORITY, ocg.SORTING_WEIGHTS, dict(baseline), dict(maxes))
            return fl, dict(baseline), dict(maxes)

        recipe = mock.Mock(); recipe.name = 'R'
        ocg.SORTING_WEIGHTS = {}
        ocg.FLOOR_BOUNDS_CACHE = {}
        with mock.patch.object(ocg, '_calculate_optimization_floors_body', side_effect=body):
            for w in (50, 80, 95):
                ocg.SORTING_PRIORITY = [SortingEntry(Sorting.STEPS_PER_CRAFT, weight=w),
                                        SortingEntry(Sorting.MATERIALS_PER_CRAFT)]
                floors, _, _ = ocg.calculate_optimization_floors(recipe, None, None, None)
                want = Sorting.calculate_floors(ocg.SORTING_PRIORITY, {}, dict(baseline), dict(maxes))
                self.assertEqual(floors, want)
                self.assertAlmostEqual(floors['expected_steps_per_item'], 40.0 - 20.0 * w / 100.0)
        self.assertEqual(len(calls), 1)

    def test_cache_off_by_default(self):
        self.assertIsNone(self._saved[2])


class TestSaveHelpers(unittest.TestCase):
    def test_pareto_slots_builds_per_point_slots(self):
        from ui.optimize_worker import _pareto_slots
        data = {'a': {}, 'b': {}, 'points': [
            {'a': 1, 'b': 2, 'export': 'X', 'consumable': {'name': 'Beer'}},
            {'a': 2, 'b': 1, 'export': 'Y'},
        ]}
        out = _pareto_slots(data)
        self.assertNotIn('consumable', out['points'][0])
        self.assertEqual(out['points'][0]['slots']['consumable']['name'], 'Beer')
        self.assertEqual(out['points'][1]['slots'], {})
        self.assertIsNone(_pareto_slots({'points': []}))

    def test_point_gearset_from_parent(self):
        from ui.app import _pareto_point_gearset
        parent = {'name': 'Steel arrows - 2026', 'slots_json': {
            '_optimized_service': {'grouped_id': 'g'},
            '_pareto': {'points': [{'export': 'E0', 'slots': {'pet': {'name': 'P'}}}]},
        }}
        name, slots, export = _pareto_point_gearset(parent, 0)
        self.assertEqual(export, 'E0')
        self.assertEqual(slots['pet'], {'name': 'P'})
        self.assertEqual(slots['_optimized_service'], {'grouped_id': 'g'})
        self.assertTrue(name.endswith('[trade-off]'))
        self.assertIsNone(_pareto_point_gearset(parent, 1))
        self.assertIsNone(_pareto_point_gearset(parent, -1))
        self.assertIsNone(_pareto_point_gearset({'slots_json': {}}, 0))


class TestParetoFac(unittest.TestCase):
    def test_flag_listed_and_server_gated(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        fac = open(os.path.join(root, 'ui/static/js/admin/feature-access-control.js')).read()
        self.assertIn("key: 'pareto_sweep'", fac)
        app_src = open(os.path.join(root, 'ui/app.py')).read()
        self.assertIn('"pareto_sweep": get_db().has_feature(session_uuid, "pareto_sweep")', app_src)
        self.assertIn("has_feature(request.state.session_uuid, 'pareto_sweep')", app_src)
        btn = open(os.path.join(root, 'ui/static/js/components/optimize-button.js')).read()
        self.assertIn('this.selectedRecipe && this._paretoEnabled()', btn)


if __name__ == '__main__':
    unittest.main()
