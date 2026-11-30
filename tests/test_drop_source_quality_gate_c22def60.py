"""
Regression guard for bug c22def60 (prod, 2026-08-24):

    "If you use the beta exact solver on the crafting tree for an eternal
     copper pickaxe with fine materials, it recommends doing 500k steps in
     magnet fishing. It's impossible to get an other quality copper pickaxe
     over there."

Root cause: activity/chest DROPS in WalkScape are always Normal quality — you
cannot fish up or loot a Good/Great/.../Eternal copper pickaxe. But both the
naive Pass-1 (`calculate_node_metrics`) and the LP exact solver
(`extract_node_action_vector`) applied the CRAFTING quality-outcome
distribution (`calculate_quality_weights`) to drop sources. That produced a
tiny-but-nonzero probability, which:
  - Pass-1: made `steps_per_item = steps_from_drops / quality_prob` a huge but
    FINITE number (~500k+ steps of magnet fishing), and
  - LP: gave the fished target item a tiny nonzero yield, so the solver could
    "satisfy" an Eternal demand from fishing at an absurd action count.

Fix: the crafting quality distribution only applies to RECIPE sources. For an
activity/chest drop source targeting equipment above Normal quality, the target
yield is zero (LP) / steps are infinite (naive) — i.e. the source is infeasible
and demand routes to the recipe instead.

Copper pickaxe is a good fixture: `Craft a copper pickaxe` outputs
`Item.COPPER_PICKAXE`, and Magnet fishing's drop table also contains
`Item.COPPER_PICKAXE`, so both a recipe and a drop source exist for it.
"""

import os
import sys
import unittest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import ui.crafting_tree as ct  # noqa: E402

ITEM = 'Item.COPPER_PICKAXE'
FISHING = 'Magnet fishing'
RECIPE = 'Craft a copper pickaxe'


class DropSourceQualityGateTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.gd = ct._load_game_data()
        # Sanity: the fixture only holds if both sources exist for the item.
        assert RECIPE in cls.gd['recipes'], "recipe fixture missing"
        act = cls.gd['activities'].get(FISHING)
        assert act is not None, "magnet fishing fixture missing"
        assert any(ct._match_item_ref(d.item_ref, ITEM) for d in act.drop_table), \
            "magnet fishing must drop the copper pickaxe for this fixture"

    def _node(self, source_type, source_id):
        return {
            'node_id': 'root',
            'item_id': ITEM,
            'source_type': source_type,
            'source_id': source_id,
            'is_root': True,
            '_lp_is_root': True,
            'available_sources': [],
        }

    # ---- Naive Pass-1 (calculate_node_metrics) ----

    def _steps(self, source_type, source_id, target_quality):
        gs = {'target_quality': target_quality, 'use_fine': True}
        r = ct.calculate_node_metrics(
            self._node(source_type, source_id), [], [], self.gd,
            session_data=None, global_settings=gs, is_root=True,
        )
        return r.get('steps_per_item')

    def test_naive_fishing_infeasible_above_normal(self):
        """A fished copper pickaxe at Eternal must be infeasible (inf steps),
        NOT a finite ~500k-step recommendation."""
        self.assertEqual(self._steps('activity', FISHING, 'Eternal'), float('inf'))

    def test_naive_fishing_normal_still_valid(self):
        """Normal-quality fishing is a legitimate (if slow) finite source —
        the fix must not break it."""
        s = self._steps('activity', FISHING, 'Normal')
        self.assertTrue(0 < s < float('inf'), f"expected finite steps, got {s}")

    def test_naive_recipe_above_normal_still_finite(self):
        """Crafting an Eternal copper pickaxe stays finite — recipes CAN roll
        quality."""
        s = self._steps('recipe', RECIPE, 'Eternal')
        self.assertTrue(0 < s < float('inf'), f"expected finite steps, got {s}")

    # ---- LP exact solver (extract_node_action_vector) ----

    def _target_yield(self, source_type, source_id, target_quality):
        gs = {'target_quality': target_quality, 'use_fine': True}
        r = ct.extract_node_action_vector(
            self._node(source_type, source_id), self.gd, None, gs,
        )
        return r['yields'].get(ITEM, 0.0)

    def test_lp_fishing_target_yield_zero_above_normal(self):
        """The LP must see ZERO valid-quality target yield from fishing at
        Eternal, so it can't satisfy the demand from a drop source."""
        self.assertEqual(self._target_yield('activity', FISHING, 'Eternal'), 0.0)

    def test_lp_fishing_normal_yield_nonzero(self):
        """Normal-quality fishing still yields the target for the LP."""
        self.assertGreater(self._target_yield('activity', FISHING, 'Normal'), 0.0)

    def test_lp_recipe_above_normal_yield_nonzero(self):
        """The recipe still yields the target at Eternal for the LP."""
        self.assertGreater(self._target_yield('recipe', RECIPE, 'Eternal'), 0.0)


if __name__ == '__main__':
    unittest.main()
