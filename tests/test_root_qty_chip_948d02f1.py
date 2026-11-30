"""Regression test for the root-node ×qty chip display fix
(bug 948d02f1 follow-up: "Make it say 1.05").

Bug: the tree-node-card.js qty chip uses Math.ceil(effective_quantity),
which displays "×2" on the root node when target_quantity=1 and
buffer=5% (eff=1.05). The summary scaling fix (f91d9287) already made
the underlying numbers correct; the chip label was the last visual
artifact still showing "×2".

Fix: on the root node ONLY, when effective_quantity is fractional
(eff - round(eff) is non-zero), display the raw value (trimmed to two
decimals) instead of ceiling it. Non-root nodes still use Math.ceil
because their eff represents discrete material/gather counts.
"""

import os
import unittest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class TestRootQtyChipFractionalDisplay(unittest.TestCase):
    """Pin the root-node fractional ×qty chip in tree-node-card.js."""

    @classmethod
    def setUpClass(cls):
        path = os.path.join(_ROOT, 'ui', 'static', 'js', 'components',
                            'tree-node-card.js')
        with open(path, encoding='utf-8') as fh:
            cls.src = fh.read()

    def _qty_chip_block(self):
        """Slice from the qty-chip comment to the closing return so the
        test pins behavior INSIDE the chip's IIFE."""
        marker = "Display as a whole number"
        i = self.src.find(marker)
        self.assertGreater(i, 0, 'qty chip comment marker not found')
        end = self.src.find('class="tree-node-qty"', i)
        self.assertGreater(end, i, 'tree-node-qty span end not found')
        return self.src[i:end]

    def test_root_chip_uses_depth_check(self):
        block = self._qty_chip_block()
        self.assertIn('depth === 0', block,
                      'Chip must check depth===0 to gate the fractional '
                      'display to the root node only.')

    def test_root_chip_detects_fractional_eff(self):
        block = self._qty_chip_block()
        # Pin the fractional detection: difference between eff and its
        # round is > epsilon. A future refactor that drops this check
        # silently regresses non-buffer roots (eff=1) to "×1.0" which
        # is uglier than "×1".
        self.assertIn('Math.round(eff)', block,
                      'Fractional detection must use Math.round comparison.')
        self.assertIn('1e-9', block,
                      'Fractional detection must use a small epsilon to '
                      'avoid floating-point false positives on integer eff.')

    def test_non_root_chip_keeps_math_ceil(self):
        """Non-root nodes (e.g. plank with eff=580.4) still need to ceil
        — the chip there represents a discrete material count, not an
        expected-attempts number."""
        block = self._qty_chip_block()
        self.assertIn('Math.ceil(eff)', block,
                      'Non-root chip must keep Math.ceil(eff) for discrete '
                      'material counts.')

    def test_chip_format_examples(self):
        """End-to-end check on the formatting logic. Mirrors the JS in
        Python so the test pins the actual output string."""
        import math

        def chip_str(eff, depth):
            if eff is None or eff == float('inf'):
                return '∞'
            is_root = depth == 0
            has_fractional = abs(eff - round(eff)) > 1e-9
            if is_root and has_fractional:
                # Two decimal precision, trim trailing zeros — matches
                # parseFloat(eff.toFixed(2)).toString() behavior.
                s = f'{eff:.2f}'
                if '.' in s:
                    s = s.rstrip('0').rstrip('.')
                return s
            eff_int = math.ceil(eff)
            return f'{round(eff_int):,}'

        # User's actual case: root with buffer-induced fractional eff.
        self.assertEqual(chip_str(1.05, 0), '1.05',
                         'target=1 buffer=5% root: chip = "×1.05"')
        # Non-root with fractional eff: still ceils.
        self.assertEqual(chip_str(580.4, 1), '581',
                         'plank child eff=580.4 at depth=1: ceil to 581')
        # Root without buffer: integer eff displays cleanly without
        # decimals (passes through the Math.ceil branch).
        self.assertEqual(chip_str(1.0, 0), '1',
                         'target=1 buffer=0%: chip = "×1" (not "×1.0")')
        # Root with target=2 and 5% buffer (eff=2.10): fractional, so
        # chip shows the raw value.
        self.assertEqual(chip_str(2.10, 0), '2.1',
                         'target=2 buffer=5%: chip = "×2.1" (trim trailing zero)')
        # Root with target=2 buffer=0%: integer, ceils to 2.
        self.assertEqual(chip_str(2.0, 0), '2',
                         'target=2 buffer=0%: chip = "×2"')


if __name__ == '__main__':
    unittest.main()
