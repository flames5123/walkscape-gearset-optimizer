"""Base-once + per-quality split: solve_item_variant_base solves a variant's
base ONCE, then solve_item_variant_quality re-solves each higher quality from
that shared base (the parallel-quality-workers pipeline). This must be CPU-
neutral AND numerically identical to the bundled serial solve — the whole point
is "no extra work." Runs the real optimizer on one shallow ring.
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

_SKILLS = ("cooking", "crafting", "smithing", "tailoring", "foraging",
           "fishing", "mining", "woodcutting", "agility", "trinketry")
_CFG = {
    "name": "V", "game_version": "1.0", "steps": 10_000_000,
    "achievement_points": 400, "coins": 1_000_000,
    "skills": {s: 99 for s in _SKILLS},
    "owned_items": [], "item_qualities": {}, "pets": [],
    "reputation": {}, "region_unlocks": [], "collectibles": [],
}
_LOG = lambda *a, **k: None  # noqa: E731


def _ref():
    for r in fc.enumerate_craftable_items({"gear:rings"}):
        if r["output_ref"].startswith("Item."):
            return r["output_ref"]
    raise AssertionError("no ring item found")


class TestBaseQualitySplit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ref = _ref()
        # Serial baseline (one worker solves the whole item, both variants).
        cls.serial = fc.solve_item_all_qualities(
            cls.ref, _CFG, {}, log=_LOG, with_details=False)

    def _split_variant(self, variant):
        """Cells for one variant via base-once + per-quality re-solves."""
        base = fc.solve_item_variant_base(
            self.ref, _CFG, {}, variant=variant, with_details=False, log=_LOG)
        cells = {}
        if base["emit_base"]:
            cells[fc.QUALITIES[0]] = base["total"]
        for q in fc.QUALITIES[1:]:
            r = fc.solve_item_variant_quality(
                self.ref, base["nodes"], base["cum"], _CFG, {},
                variant=variant, quality=q, with_details=False, log=_LOG)
            cells[q] = r["total"]
        return cells

    def test_matches_serial_each_variant(self):
        for variant in fc.VARIANTS:
            split = self._split_variant(variant)
            serial_v = self.serial["variants"][variant]
            for q in fc.QUALITIES:
                sv = serial_v.get(q)
                pv = split.get(q)
                if sv is None:
                    self.assertIsNone(pv, f"{variant}/{q}: serial None, split {pv}")
                else:
                    self.assertIsNotNone(pv, f"{variant}/{q}: split None, serial {sv}")
                    self.assertAlmostEqual(
                        pv, sv, places=6,
                        msg=f"{variant}/{q}: split {pv} != serial {sv}")

    def test_base_carries_nodes_and_cum(self):
        base = fc.solve_item_variant_base(
            self.ref, _CFG, {}, variant="normal", with_details=False, log=_LOG)
        self.assertTrue(base["nodes"])          # solved tree to hand to tails
        self.assertTrue(base["emit_base"])      # normal base IS a visible cell


if __name__ == "__main__":
    unittest.main(verbosity=2)
