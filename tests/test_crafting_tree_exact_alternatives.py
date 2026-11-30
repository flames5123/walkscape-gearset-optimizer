"""Regression: the EXACT crafting-tree optimizer must compute slot
alternatives (item upgrades) for each node.

Bug: When the crafting tree is optimized with the exact optimizer
(global_settings['exact_tree'] on), the tree-node slot popup's
"Non-owned/Locked Upgrades" section was empty — alternatives were never
calculated. Only the heuristic per-node worker computed them
(via compute_slot_alternatives); the exact driver
(ui/crafting_tree_exact_driver.py) solves gearsets with the exact optimizers
and never set node.gear_config.slot_alternatives.

Fix:
  1. ui/optimize_worker.py: new reusable ``compute_tree_node_slot_alternatives``
     wrapper sets up the optimizer module globals (SORTING_PRIORITY /
     SELECTED_LOCATION / INPUT_ITEM / TARGET_ITEM / TARGET_QUALITY) the scorer
     reads, delegates to compute_slot_alternatives, and RESTORES the globals.
  2. ui/crafting_tree_exact_driver.py: _solve_node calls the wrapper after
     solving each node's gearset and persists the {alternatives,
     locked_alternatives, hidden_alternatives} wrapper onto
     gear_config.slot_alternatives (skipped during route-selection trials via
     compute_alternatives=False).
  3. ui/crafting_tree_optimize.py: the exact-delegation block includes
     slot_alternatives in each completed_nodes entry so the frontend's
     optimize-status poll overlays it onto the local node.gear_config
     (crafting-tree-view.js ~L2497).

These tests pin the source wiring AND exercise the wrapper's global
save/restore contract behaviorally so the bug can't silently regress.
"""

import os
import sys
import unittest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)


# ---------------------------------------------------------------------------
# Source pins — cheap, fast, catch "someone deleted the alternatives call".
# ---------------------------------------------------------------------------

class TestExactDriverSourceComputesAlternatives(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = os.path.join(_ROOT, 'ui', 'crafting_tree_exact_driver.py')
        with open(path, encoding='utf-8') as fh:
            cls.src = fh.read()

    def test_solve_node_calls_wrapper(self):
        self.assertIn('compute_tree_node_slot_alternatives(', self.src,
                      'exact driver must call compute_tree_node_slot_alternatives')

    def test_persists_wrapper_with_three_keys(self):
        self.assertIn("gc['slot_alternatives'] = {", self.src,
                      'exact driver must persist the slot_alternatives wrapper')
        self.assertIn("'alternatives':", self.src)
        self.assertIn("'locked_alternatives':", self.src)
        self.assertIn("'hidden_alternatives':", self.src)

    def test_has_sorting_priority_and_location_helpers(self):
        self.assertIn('def _node_sorting_priority(', self.src)
        self.assertIn('def _resolve_alt_location(', self.src)

    def test_route_trials_skip_alternatives(self):
        # The route-selection trial passes are throwaway; they must NOT pay the
        # (expensive) alternatives compute. The final pass computes them.
        self.assertIn('compute_alternatives=False', self.src,
                      'route-selection trial _run_bottom_up must pass '
                      'compute_alternatives=False')

    def test_both_source_types_covered(self):
        # Activity/chest branch and recipe branch both call the wrapper.
        self.assertIn("'activity', activity=act", self.src)
        self.assertIn("'recipe', recipe=r", self.src)


class TestOptimizeTreeExactThreadsHiddenItems(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = os.path.join(_ROOT, 'ui', 'crafting_tree_exact_driver.py')
        with open(path, encoding='utf-8') as fh:
            cls.src = fh.read()

    def test_builds_hidden_items(self):
        self.assertIn('build_hidden_items_set', self.src,
                      'exact entry point must build the hidden-items set for '
                      'alternatives bucketing')

    def test_hidden_items_threaded_to_final_pass(self):
        self.assertIn('hidden_items=hidden_items', self.src)


class TestExactBlockCompletedNodesCarriesAlternatives(unittest.TestCase):
    """The frontend poll (crafting-tree-view.js ~L2497) overlays
    completed.slot_alternatives onto the local node.gear_config. The exact
    delegation block in crafting_tree_optimize.py must therefore include it in
    each completed_nodes entry."""

    @classmethod
    def setUpClass(cls):
        path = os.path.join(_ROOT, 'ui', 'crafting_tree_optimize.py')
        with open(path, encoding='utf-8') as fh:
            cls.src = fh.read()

    def test_exact_completed_nodes_includes_slot_alternatives(self):
        # Find the exact-delegation block and confirm the completed_nodes
        # entry carries slot_alternatives.
        idx = self.src.find('"exact": True,')
        self.assertGreater(idx, 0, 'exact completed_nodes entry marker missing')
        # Look at a window around the exact completed_nodes append.
        start = self.src.rfind('task["completed_nodes"].append(', 0, idx)
        self.assertGreater(start, 0)
        block = self.src[start:idx + len('"exact": True,')]
        self.assertIn('"slot_alternatives": _gc.get("slot_alternatives")', block,
                      'exact completed_nodes entry must carry slot_alternatives '
                      'from gear_config so the frontend poll can overlay it')


class TestWorkerWrapperSourceRestoresGlobals(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = os.path.join(_ROOT, 'ui', 'optimize_worker.py')
        with open(path, encoding='utf-8') as fh:
            cls.src = fh.read()

    def test_wrapper_defined(self):
        self.assertIn('def compute_tree_node_slot_alternatives(', self.src)

    def test_wrapper_saves_and_restores_globals(self):
        # Both branches must save the pre-existing globals and restore them in a
        # finally block so the exact driver doesn't leak scoring state across
        # nodes (which would corrupt the next node's heuristic-metric scoring).
        wrapper_idx = self.src.find('def compute_tree_node_slot_alternatives(')
        self.assertGreater(wrapper_idx, 0)
        end = self.src.find('\ndef save_result_to_db(', wrapper_idx)
        body = self.src[wrapper_idx:end]
        self.assertIn('_saved = (opt_mod.SORTING_PRIORITY', body)
        self.assertEqual(body.count('finally:'), 2,
                         'both activity and recipe branches must restore globals '
                         'in a finally block')
        self.assertIn('compute_slot_alternatives(', body)


# ---------------------------------------------------------------------------
# Behavioral — exercise the wrapper's contract without full game data:
#   * unknown / None inputs return ({}, {}, {}) and never raise
#   * globals are set during the delegated call and restored afterward
# ---------------------------------------------------------------------------

class TestWrapperContractBehavioral(unittest.TestCase):
    def setUp(self):
        from ui import optimize_worker as ow
        self.ow = ow

    def test_unknown_type_returns_three_empty_dicts(self):
        out = self.ow.compute_tree_node_slot_alternatives(
            {}, object(), 'travel', sorting_priority=[['steps_per_reward_roll', 100]])
        self.assertEqual(out, ({}, {}, {}))

    def test_none_activity_short_circuits(self):
        out = self.ow.compute_tree_node_slot_alternatives(
            {}, object(), 'activity', activity=None,
            sorting_priority=[['steps_per_reward_roll', 100]])
        self.assertEqual(out, ({}, {}, {}))

    def test_none_recipe_short_circuits(self):
        out = self.ow.compute_tree_node_slot_alternatives(
            {}, object(), 'recipe', recipe=None,
            sorting_priority=[['expected_steps_per_item', 100]])
        self.assertEqual(out, ({}, {}, {}))

    def test_activity_branch_sets_then_restores_globals(self):
        """With a real (fake) activity object, the wrapper must set the
        optimize_activity_gearsets module globals for the delegated
        compute_slot_alternatives call and restore them afterward."""
        import optimize_activity_gearsets as oag

        # Capture originals.
        orig = (oag.SORTING_PRIORITY, oag.SORTING_WEIGHTS,
                oag.SELECTED_LOCATION, oag.INPUT_ITEM, oag.TARGET_ITEM)

        seen = {}
        sentinel_loc = object()
        sentinel_input = object()

        def _fake_compute_slot_alternatives(*a, **k):
            # Record the globals visible to the (real) scorer at call time.
            seen['sorting_priority'] = list(oag.SORTING_PRIORITY)
            seen['selected_location'] = oag.SELECTED_LOCATION
            seen['input_item'] = oag.INPUT_ITEM
            return ({'head': [{'name': 'X'}]}, {}, {})

        real = self.ow.compute_slot_alternatives
        self.ow.compute_slot_alternatives = _fake_compute_slot_alternatives
        try:
            out = self.ow.compute_tree_node_slot_alternatives(
                {'head': None}, object(), 'activity',
                activity=object(), location=sentinel_loc,
                input_item=sentinel_input,
                sorting_priority=[['steps_per_reward_roll', 100]])
        finally:
            self.ow.compute_slot_alternatives = real

        # Return value passes through.
        self.assertEqual(out, ({'head': [{'name': 'X'}]}, {}, {}))
        # Globals were set for the call.
        self.assertEqual(seen['selected_location'], sentinel_loc)
        self.assertEqual(seen['input_item'], sentinel_input)
        self.assertTrue(seen['sorting_priority'],
                        'SORTING_PRIORITY must be populated for the call')
        # Globals restored to originals afterward.
        self.assertEqual(
            (oag.SORTING_PRIORITY, oag.SORTING_WEIGHTS,
             oag.SELECTED_LOCATION, oag.INPUT_ITEM, oag.TARGET_ITEM),
            orig,
            'optimize_activity_gearsets globals must be restored after the call')

    def test_recipe_branch_sets_then_restores_globals(self):
        import optimize_craft_gearsets as ocg

        orig = (ocg.SORTING_PRIORITY, ocg.SORTING_WEIGHTS,
                ocg.SELECTED_LOCATION, ocg.TARGET_QUALITY)
        seen = {}

        def _fake_compute_slot_alternatives(*a, **k):
            seen['target_quality'] = ocg.TARGET_QUALITY
            return ({}, {'neck': [{'name': 'Y'}]}, {})

        real = self.ow.compute_slot_alternatives
        self.ow.compute_slot_alternatives = _fake_compute_slot_alternatives
        try:
            out = self.ow.compute_tree_node_slot_alternatives(
                {'neck': None}, object(), 'recipe',
                recipe=object(), target_quality='Perfect',
                sorting_priority=[['steps_for_target', 100, 'Perfect']])
        finally:
            self.ow.compute_slot_alternatives = real

        self.assertEqual(out, ({}, {'neck': [{'name': 'Y'}]}, {}))
        self.assertEqual(seen['target_quality'], 'Perfect')
        self.assertEqual(
            (ocg.SORTING_PRIORITY, ocg.SORTING_WEIGHTS,
             ocg.SELECTED_LOCATION, ocg.TARGET_QUALITY),
            orig,
            'optimize_craft_gearsets globals must be restored after the call')

    def test_wrapper_never_raises_on_scorer_exception(self):
        """If the delegated compute_slot_alternatives raises, the wrapper must
        swallow it (return empties) AND still restore globals."""
        import optimize_activity_gearsets as oag
        orig = (oag.SORTING_PRIORITY, oag.SORTING_WEIGHTS,
                oag.SELECTED_LOCATION, oag.INPUT_ITEM, oag.TARGET_ITEM)

        def _boom(*a, **k):
            raise RuntimeError('scorer blew up')

        real = self.ow.compute_slot_alternatives
        self.ow.compute_slot_alternatives = _boom
        try:
            out = self.ow.compute_tree_node_slot_alternatives(
                {'head': None}, object(), 'activity', activity=object(),
                sorting_priority=[['steps_per_reward_roll', 100]])
        finally:
            self.ow.compute_slot_alternatives = real

        self.assertEqual(out, ({}, {}, {}))
        self.assertEqual(
            (oag.SORTING_PRIORITY, oag.SORTING_WEIGHTS,
             oag.SELECTED_LOCATION, oag.INPUT_ITEM, oag.TARGET_ITEM),
            orig,
            'globals must be restored even when the scorer raises')


if __name__ == '__main__':
    unittest.main()
