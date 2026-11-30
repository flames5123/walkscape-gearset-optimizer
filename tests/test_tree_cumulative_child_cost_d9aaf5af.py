#!/usr/bin/env python3
"""Regression for bug d9aaf5af: crafting-tree recipe optimizer gave a poor
gearset for 'Create a silver ruby ring' — a materials-focused imported gearset
beat it by 200k+ steps.

Root cause: the per-node recipe optimizer scores gear by
total_tree_steps_for_target, whose downstream term is
`input_ratio × child_steps_per_item`. That term was fed each child's LOCAL
`steps_per_item` (the child recipe's own step cost) instead of the child's
CUMULATIVE subtree cost. When a child is produced from a deep/expensive chain
(Ruby <- Shape a ruby <- Rough ruby from a Gem pouch chest at ~28.5k steps
each), the Silver ruby ring recipe only "saw" ~122 steps per ruby instead of
the true ~11.3k, so no_materials_consumed / double_rewards / quality_outcome
gear — which reduces how many rubies (and therefore rough rubies) are needed —
was undervalued by ~90x and the optimizer picked locally-fast work_efficiency
gear.

Fix: ui/crafting_tree_optimize._cumulative_steps_per_item rolls up each node's
full per-item cost bottom-up and the child_input_specs builder feeds that to
the optimizer instead of the local steps_per_item.

The numbers below mirror the real bug-report snapshot node metrics.
"""

import os
import sys
import unittest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from ui.crafting_tree_optimize import _cumulative_steps_per_item  # noqa: E402


def _snapshot_nodes():
    """3-level tree from the d9aaf5af snapshot:
        Silver ruby ring (recipe)  local=36664.97  eff_qty=1
          └─ Ruby (recipe)         local=122.44    eff_qty=74
               └─ Rough ruby (chest leaf) local=28577.91 eff_qty=29
        Silver bar (bank, 0 cost)  eff_qty=74
    """
    return [
        {"node_id": "ring", "parent_id": None, "item_id": "Item.SILVER_RUBY_RING",
         "effective_quantity": 1,
         "metrics": {"steps_per_item": 36664.97195248021, "total_steps": 843995.98}},
        {"node_id": "ruby", "parent_id": "ring", "item_id": "Material.RUBY",
         "base_requirement_amount": 1, "effective_quantity": 74,
         "metrics": {"steps_per_item": 122.44372990353698, "total_steps": 10965.51}},
        {"node_id": "rough", "parent_id": "ruby", "item_id": "Material.ROUGH_RUBY",
         "base_requirement_amount": 1, "effective_quantity": 29,
         "metrics": {"steps_per_item": 28577.91279859508, "total_steps": 28577.91}},
        {"node_id": "bar", "parent_id": "ring", "item_id": "Material.SILVER_BAR",
         "base_requirement_amount": 1, "effective_quantity": 74,
         "metrics": {"steps_per_item": 0.0, "total_steps": 0.0}},
    ]


class CumulativeChildCostTest(unittest.TestCase):
    def test_leaf_cumulative_equals_local(self):
        cum = _cumulative_steps_per_item(_snapshot_nodes())
        # A leaf (chest) node has no children -> cumulative == local.
        self.assertAlmostEqual(cum["rough"], 28577.91279859508, places=2)
        self.assertAlmostEqual(cum["bar"], 0.0, places=6)

    def test_intermediate_rolls_up_deep_chain(self):
        cum = _cumulative_steps_per_item(_snapshot_nodes())
        # Ruby cumulative = local + (rough.eff/ruby.eff) * rough.cumulative
        #                 = 122.44 + (29/74) * 28577.91
        expected_ruby = 122.44372990353698 + (29.0 / 74.0) * 28577.91279859508
        self.assertAlmostEqual(cum["ruby"], expected_ruby, places=1)
        # The whole point: cumulative (~11.3k) is ~90x the LOCAL value (122)
        # that the buggy code fed the optimizer.
        self.assertGreater(cum["ruby"], 11000.0)
        self.assertGreater(cum["ruby"] / 122.44372990353698, 90.0)

    def test_root_reconstructs_tree_total(self):
        cum = _cumulative_steps_per_item(_snapshot_nodes())
        # Ring cumulative = local + 74 * ruby_cumulative (+ 0 for banked bar).
        # Must land in the ballpark of the saved tree total (843,996) — this
        # is the cost the optimizer should have been minimizing.
        self.assertGreater(cum["ring"], 800000.0)
        self.assertLess(cum["ring"], 950000.0)

    def test_missing_quantities_fall_back_to_requirement(self):
        """If effective_quantity is absent/zero the rollup must still credit
        SOME downstream cost via base_requirement_amount rather than silently
        dropping the child (which would reproduce the bug)."""
        nodes = [
            {"node_id": "p", "parent_id": None, "item_id": "Item.P",
             "metrics": {"steps_per_item": 10.0}},
            {"node_id": "c", "parent_id": "p", "item_id": "Material.C",
             "base_requirement_amount": 3,
             "metrics": {"steps_per_item": 100.0}},
        ]
        cum = _cumulative_steps_per_item(nodes)
        # parent = 10 + 3 * 100 = 310  (req_amount fallback)
        self.assertAlmostEqual(cum["p"], 310.0, places=6)


if __name__ == "__main__":
    unittest.main()
