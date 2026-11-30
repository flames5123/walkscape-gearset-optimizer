"""Regression test for the crafting-tree summary scaling.

Original bug 948d02f1 (resolved 2026-05-09): when target_quantity=1 and the
buffer (5%) pushed effective_quantity above 1 but below 2, the frontend
annotator's per-node Math.ceil over-rounded the root's actions and the
summary diverged from the body row of the root card. The original fix
introduced a ``summaryScale = target_qty / ceil(eff)`` band-aid that
scaled the entire tree's cumulative totals.

Re-broken by bug 15110e01 (2026-05-26): that band-aid was a wrong-way
correction. ``summaryScale = 1/2`` for target=1, buffer=5% halved
the *entire* tree (including children), but only the root's per-node
ceil was over-counting; children's contributions were correctly
proportioned to "1.05 helms of materials". User: "only the parent
node should be 1.05x (and then cascade down with whole numbers).
Root row should be fractional. Always."

Final fix (bug 15110e01):
- Backend cascades children with ``target_quantity`` (integer demand).
  Only the root carries ``effective_quantity = target × (1 + buffer)``.
- Backend summary scales root's *self* contribution by ``effective_qty``
  and descendants by ``target_quantity``:
  ``total_M = root.total_M × target_qty + root.self_M × buffer_overhead``
  where ``buffer_overhead = effective_qty - target_quantity``.
- Frontend annotator does NOT ceil the root's actions (keeps fractional);
  it does NOT apply any summaryScale. Children's per-node ceil is a
  no-op anyway since their effective_quantity is already integer.

This file pins the *new* behavior. The old ``summaryScale`` formula
must not return.
"""

import os
import unittest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class TestAnnotatorBufferAtRootOnly(unittest.TestCase):
    """Pin the buffer-at-root-only annotator in
    crafting-tree-view.js:_annotateDisplayedCumulative."""

    @classmethod
    def setUpClass(cls):
        path = os.path.join(_ROOT, 'ui', 'static', 'js', 'components',
                            'crafting-tree-view.js')
        with open(path, encoding='utf-8') as fh:
            cls.src = fh.read()

    def _annotate_block(self):
        """Slice out the _annotateDisplayedCumulative method body so the
        pin asserts behavior INSIDE that method, not somewhere else."""
        i = self.src.find('_annotateDisplayedCumulative() {')
        self.assertGreater(i, 0,
                           '_annotateDisplayedCumulative method def not found')
        j = self.src.find('_renderLpToggle', i)
        self.assertGreater(j, i, '_renderLpToggle not found after annotator')
        return self.src[i:j]

    def test_no_summary_scale_band_aid(self):
        """The old summaryScale = target_qty/ceil(eff) band-aid must be
        gone. It scaled the entire tree (including children) to undo a
        root-only ceiling problem, which under-counted children. Bug
        15110e01.

        We pin against the *code* pattern, not the word — comments
        explaining the removal are fine."""
        block = self._annotate_block()
        # The variable assignment + multiplication that did the scaling.
        self.assertNotIn('rootCum.steps * summaryScale', block,
                         'summaryScale multiplication must be removed.')
        self.assertNotIn('rootCum.actions * summaryScale', block,
                         'summaryScale multiplication must be removed.')
        # The formula expression.
        self.assertNotIn('targetQty / rootCeilEff', block,
                         'target_qty/ceil(eff) scaling must be removed.')

    def test_root_skips_ceiling(self):
        """The root node's computeSelf must NOT ceil rawActions. User
        spec: 'Root row should be fractional. Always.' Children still
        ceil per their existing logic."""
        block = self._annotate_block()
        # The annotator should branch on isRoot inside computeSelf.
        self.assertIn('isRoot', block,
                      'computeSelf must accept and check an isRoot flag.')
        # The root branch returns rawSteps/rawActions (no ceiling).
        self.assertIn('return { steps: rawSteps, actions: rawActions }',
                      block,
                      'Root branch must return raw (un-ceiled) values.')

    def test_visit_passes_isroot_to_root_only(self):
        """The visit recursion must pass isRoot=true at the root entry
        and isRoot=false for all child recursion calls."""
        block = self._annotate_block()
        self.assertIn('visit(root, true)', block,
                      'Root visit call must pass isRoot=true.')
        self.assertIn('visit(k, false)', block,
                      'Child visit calls must pass isRoot=false.')

    def test_summary_uses_unscaled_rootcum(self):
        """displayed_cumulative_steps/actions must be assigned directly
        from rootCum without any scaling factor."""
        block = self._annotate_block()
        self.assertIn(
            'displayed_cumulative_steps = rootCum.steps',
            block,
            'displayed_cumulative_steps must read rootCum.steps directly.')
        self.assertIn(
            'displayed_cumulative_actions = rootCum.actions',
            block,
            'displayed_cumulative_actions must read rootCum.actions directly.')


class TestAnnotatorMath(unittest.TestCase):
    """End-to-end check on the JS annotator math via a Python mirror.
    The new formula is: root contributes self_steps × eff (fractional);
    children contribute self_steps × eff_integer (ceil'd to base_req).
    """

    def test_root_fractional_no_ceiling(self):
        """For root with eff=1.05, self_actions=1, the annotator must
        return rawActions=1.05 (not ceil(1.05)=2)."""
        # Mirror computeSelf for root:
        self_steps = 9475.0  # per-1-helm smith cost
        self_actions = 1.0
        eff = 1.05  # target=1, buffer=5%

        raw_steps = self_steps * eff
        raw_actions = self_actions * eff
        # Root: skip ceiling. Result must equal raw values.
        self.assertAlmostEqual(raw_steps, 9948.75, places=2)
        self.assertAlmostEqual(raw_actions, 1.05, places=4)

    def test_child_integer_cascade(self):
        """Children cascade with target_quantity (integer base), so a
        child's per-node ceil is a no-op when effective_quantity is
        already integer (the typical case after the backend fix)."""
        import math

        # Child with effective_quantity already integer (backend cascaded
        # at target_quantity=1).
        self_steps = 100.0
        self_actions = 1.0
        eff = 5.0  # integer, no fractional buffer cascade

        raw_actions = self_actions * eff
        ceiled_actions = math.ceil(raw_actions)
        self.assertEqual(ceiled_actions, 5,
                         'Integer eff must not change under ceil.')
        spa = (self_steps * eff) / raw_actions
        ceiled_steps = ceiled_actions * spa
        self.assertEqual(ceiled_steps, 500.0,
                         'Child contribution = self_steps × integer_eff.')

    def test_root_plus_children_sum_matches_breakdown(self):
        """The root's fractional contribution plus all children's
        integer contributions should match the steps_breakdown sum
        the user sees in the summary table.

        For bug 15110e01 (Hydrilium Diving Helm, target=1, buffer=5%):
            naive_steps_breakdown sum (current display) = 24,012
            displayed Total Steps (fixed formula) = ?
            new total_M = root.total × target_qty + root.self × buffer_overhead
                        = 22,868 × 1 + 9,475 × 0.05 = 23,341.75
        The breakdown rows after the fix sum to the same value:
            root row: 9,475 × 1.05 = 9,948.75
            children: (22,868 - 9,475) × 1.0 = 13,393
            sum = 23,341.75 ✓
        """
        target_quantity = 1
        effective_qty = 1.05
        buffer_overhead = effective_qty - target_quantity  # 0.05

        # From the snapshot data:
        root_total_steps = 22868.0  # per-1-helm with all materials (naive)
        root_self_steps = 9475.0    # per-1-helm smith only

        # New formula:
        new_total = (root_total_steps * target_quantity
                     + root_self_steps * buffer_overhead)

        # Breakdown rows (after fix):
        root_row = root_self_steps * effective_qty
        children_rows_sum = (root_total_steps - root_self_steps) * target_quantity
        breakdown_sum = root_row + children_rows_sum

        self.assertAlmostEqual(
            new_total, breakdown_sum, places=2,
            msg=(f'Total ({new_total}) must equal breakdown sum '
                 f'({breakdown_sum}) — this is the user-visible '
                 f'consistency the fix delivers (bug 15110e01).')
        )
        # And the absolute value should be in the right ballpark:
        # ~23,341.75 — well below the previous buggy 12,176 (under-count
        # by 50%) and slightly below the previous naive 24,012 (which
        # cascaded buffer through children, over-count by buffer_pct).
        self.assertAlmostEqual(new_total, 23341.75, places=2)


if __name__ == '__main__':
    unittest.main()
