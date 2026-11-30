"""Regression test for the crafting-tree summary day count (bug 61f25e7e).

Bug report 61f25e7e:
    "Day count is off, i have my daily steps in as 10,000 and the total
     result is 20,192 and its saying 0.9 days"

Root cause:
  ``ui/static/js/components/crafting-tree-summary.js`` render(): when the
  Holistic toggle is OFF (the default), the summary's ``total_steps`` is
  overridden to ``rawSummary.displayed_cumulative_steps`` (the post-order
  ceiled cumulative total shown on the cards, e.g. 20,192) so the headline
  matches what the user can add up from the cards. But ``time_days`` was
  left as ``naive_time_days`` (e.g. 0.88 -> "0.9 days"), which is derived
  from ``naive_total_steps`` (8,839), NOT from the displayed total. So the
  headline read "20,192 steps / 0.9 days" when 20,192 / 10,000 daily_steps
  is ~2.0 days.

Fix:
  When overriding ``total_steps`` with ``displayed_cumulative_steps``, also
  recompute ``time_days = displayed_cumulative_steps / stepsPerDay`` where
  ``stepsPerDay`` is derived from a known-consistent (steps, days) pair on
  the raw summary (the backend always computes time_days = total_steps /
  daily_steps, so the ratio equals daily_steps).

This file has two layers:
  1. Source-pinning of the JS fix (cheap, catches "someone reverted the
     recompute" directly). Mirrors tests/test_crafting_tree_popup_alternatives.py.
  2. A behavioral re-implementation of the exact ``!useLp`` branch run
     against the real bug fixture, asserting the displayed day count is
     ~2.0 (and that the pre-fix value would have been ~0.9).
"""

import json
import os
import re
import sys
import unittest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

_SUMMARY_JS = os.path.join(
    _ROOT, 'ui', 'static', 'js', 'components', 'crafting-tree-summary.js')
_FIXTURE = os.path.join(
    _ROOT, 'tests', 'fixtures', 'bug_61f25e7e_summary.json')


# ---------------------------------------------------------------------------
# Source-pinning — the !useLp override block must recompute time_days when
# it overrides total_steps with displayed_cumulative_steps.
# ---------------------------------------------------------------------------
class TestSummaryRecomputesDays(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(_SUMMARY_JS, encoding='utf-8') as fh:
            cls.src = fh.read()

    def _uselp_block(self):
        idx = self.src.find('if (!useLp) {')
        self.assertGreater(idx, 0, '`if (!useLp) {` override block not found')
        # End at the debug log marker that follows the block.
        end = self.src.find("[CT-SUMMARY]", idx)
        self.assertGreater(end, idx, '[CT-SUMMARY] marker not found after block')
        return self.src[idx:end]

    def test_block_overrides_total_steps_with_displayed(self):
        block = self._uselp_block()
        self.assertIn('displayed_cumulative_steps', block,
                      'Override block must still use displayed_cumulative_steps '
                      'for total_steps.')

    def test_block_recomputes_time_days(self):
        """The fix: time_days must be reassigned inside the displayed-steps
        override so the day count tracks the displayed total. Without this
        the headline shows displayed steps next to the naive day count."""
        block = self._uselp_block()
        self.assertIn('time_days', block,
                      'The !useLp override block must recompute time_days '
                      '(bug 61f25e7e). Leaving time_days as naive_time_days '
                      'while overriding total_steps to '
                      'displayed_cumulative_steps re-introduces the '
                      '"20,192 steps / 0.9 days" mismatch.')
        # Derive a steps-per-day ratio rather than hardcoding a divisor.
        self.assertIn('stepsPerDay', block,
                      'time_days must be recomputed from a derived '
                      'steps-per-day ratio, not a hardcoded daily_steps.')
        # The recompute must divide the displayed steps by the ratio.
        self.assertTrue(
            re.search(r'time_days\s*=\s*\w+\s*/\s*stepsPerDay', block),
            'Expected `time_days = <displayedSteps> / stepsPerDay` in the '
            'override block.')

    def test_references_bug_id(self):
        block = self._uselp_block()
        self.assertIn('61f25e7e', block,
                      'Leave the bug id as a breadcrumb so the recompute '
                      "isn't innocently removed later.")


# ---------------------------------------------------------------------------
# Behavioral — replicate the exact !useLp branch logic in Python against the
# real bug fixture and assert the displayed day count is correct.
# ---------------------------------------------------------------------------
class TestDisplayedDaysBehavior(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(_FIXTURE, encoding='utf-8') as fh:
            cls.raw = json.load(fh)

    @staticmethod
    def _steps_per_day(raw):
        """Mirror of the JS stepsPerDay derivation."""
        for st, dy in ((raw.get('naive_total_steps'), raw.get('naive_time_days')),
                       (raw.get('total_steps'), raw.get('time_days'))):
            if isinstance(st, (int, float)) and isinstance(dy, (int, float)) \
                    and st > 0 and dy > 0:
                return st / dy
        return None

    @classmethod
    def _displayed(cls, raw):
        """Mirror of crafting-tree-summary.js render() for the default
        toggle-OFF (useNaive, !useLp) path: total_steps becomes
        displayed_cumulative_steps and time_days is recomputed."""
        # useNaive seed
        total_steps = raw['naive_total_steps']
        time_days = raw['naive_time_days']
        steps_per_day = cls._steps_per_day(raw)
        disp = raw['displayed_cumulative_steps']
        if isinstance(disp, (int, float)):
            total_steps = disp
            if steps_per_day:
                time_days = disp / steps_per_day
        return total_steps, time_days

    def test_steps_per_day_matches_daily_steps(self):
        self.assertAlmostEqual(self._steps_per_day(self.raw),
                               self.raw['daily_steps'], places=6)

    def test_displayed_steps_is_the_cumulative_total(self):
        steps, _ = self._displayed(self.raw)
        # Rendered as a rounded integer in the UI.
        self.assertEqual(round(steps), 20192)

    def test_displayed_days_matches_displayed_steps(self):
        steps, days = self._displayed(self.raw)
        # The day count must equal displayed steps / daily_steps.
        self.assertAlmostEqual(days, steps / self.raw['daily_steps'], places=9)
        # Rendered to 1 decimal in the UI: "2.0 days", not "0.9 days".
        self.assertEqual(f'{days:.1f}', '2.0')

    def test_old_buggy_value_was_naive_days(self):
        """Document the pre-fix behavior: time_days stayed at naive_time_days
        (0.9) while total_steps showed 20,192 — the exact mismatch the user
        reported. Guards against re-introduction."""
        buggy_days = self.raw['naive_time_days']
        self.assertEqual(f'{buggy_days:.1f}', '0.9')
        _, fixed_days = self._displayed(self.raw)
        self.assertNotEqual(f'{fixed_days:.1f}', f'{buggy_days:.1f}')


if __name__ == '__main__':
    unittest.main()
