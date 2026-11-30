"""Regression test for bug a69d1fb8: tree-node alts on a Material
recipe (Birch plank, etc.) showed "Materials for Perfect: 264.30 →
263.14" in the popup even after the earlier fixes (1e62f8bf which
rewrites MATERIALS→TOTAL_TREE_STEPS when the user's priority lands on
MATERIALS).

Root cause: app.py sends sorting_priority=[["steps_for_target",100,
"Perfect"]] for a tree-node recipe with target_quality=Perfect. The
worker's filter_sorting_for_non_quality_recipe (line ~1408) drops
this for Material recipes because "steps_for_target" is in
LEGACY_QUALITY_KEYS. priority_entries lands empty, the worker falls
through to the module-level optimize_craft_gearsets.SORTING_PRIORITY
default ([Sorting.MATERIALS]), and alt entries come back with
primary_metric="materials_for_target" (no target). The popup label
code (`metricTarget || targetQuality`) then resolves to the global
"Perfect", yielding "Materials for Perfect: ..." on a Material that
can't be Perfect.

Fix: in the worker's recipe-with-service tree-node path, after
parse_sorting_priority returns empty, if child_input_specs is
populated, seed priority_entries with TOTAL_TREE_STEPS so alts come
back in step units. Existing non-equipment-output enforcement below
rewrites quality targets to "Normal" so the seeded target doesn't
matter.
"""

import os
import sys
import unittest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)


class TestEmptyPriorityTreeAwareSeed(unittest.TestCase):
    """Pin the empty-priority TOTAL_TREE_STEPS seed in the worker's
    recipe-with-service tree-node path."""

    @classmethod
    def setUpClass(cls):
        path = os.path.join(_ROOT, 'ui', 'optimize_worker.py')
        with open(path, encoding='utf-8') as fh:
            cls.src = fh.read()

    def test_seed_present_after_filter_call(self):
        """The seed block must appear in the source after the filter
        call (so it runs only when the filter dropped entries) and
        before the existing rewrite block (so the rewrite doesn't fire
        on stale empty data)."""
        body = self.src
        idx_filter = body.find(
            'sorting_priority = filter_sorting_for_non_quality_recipe(sorting_priority)'
        )
        self.assertGreater(idx_filter, 0,
                           'Expected filter_sorting_for_non_quality_recipe call')
        # The fix lives in the recipe-with-service tree-node path,
        # which is the SECOND filter call (the first is at the
        # standard recipe path, line ~3255).
        idx_filter_tree = body.find(
            'sorting_priority = filter_sorting_for_non_quality_recipe(sorting_priority)',
            idx_filter + 1,
        )
        self.assertGreater(idx_filter_tree, idx_filter,
                           'Expected SECOND filter call in tree-node recipe path')
        # Look for the seed block AFTER the tree-node filter call.
        idx_seed = body.find('Tree-aware default seed', idx_filter_tree)
        self.assertGreater(idx_seed, idx_filter_tree,
                           'Seed block must appear after the tree-node filter call')

    def test_seed_gates_on_child_input_specs(self):
        """The seed must only fire when child_input_specs is populated
        — otherwise tree-aware scoring has no children to consider."""
        body = self.src
        idx = body.find('Tree-aware default seed')
        block = body[idx:idx + 2000]
        self.assertIn('not priority_entries and child_input_specs', block,
                      'Seed must gate on (empty priority_entries AND child_input_specs)')

    def test_seed_uses_total_tree_steps(self):
        body = self.src
        idx = body.find('Tree-aware default seed')
        # Slice the full seed block (extends past the comment + the
        # actual code). Use 4000 chars to safely capture the multi-line
        # comment + the implementation.
        block = body[idx:idx + 4000]
        self.assertIn('TOTAL_TREE_STEPS', block,
                      'Seed must use TOTAL_TREE_STEPS so alt deltas '
                      'stay in step units.')
        self.assertIn('SortingEntry(', block,
                      'Seed must construct a SortingEntry (carries target).')

    def test_seed_logs_for_observability(self):
        body = self.src
        idx = body.find('Tree-aware default seed')
        block = body[idx:idx + 4000]
        self.assertIn('[ct-worker]', block,
                      'Seed must print a [ct-worker] log line so the next '
                      'debug session can confirm the seed fired.')
        self.assertIn('a69d1fb8', block,
                      'Log line must reference the bug ID for traceability.')

    def test_seed_assigns_weights_dict(self):
        """Without weights_dict the SORTING_WEIGHTS module global stays
        whatever was set previously (cross-request leak between cached
        worker invocations is unlikely but possible)."""
        body = self.src
        idx = body.find('Tree-aware default seed')
        block = body[idx:idx + 4000]
        self.assertIn('weights_dict =', block,
                      'Seed must assign weights_dict so the existing '
                      'priority_entries handling has a coherent weights '
                      'mapping.')


if __name__ == '__main__':
    unittest.main()
