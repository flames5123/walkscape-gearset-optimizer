#!/usr/bin/env python3
"""Phase 2.5 end-to-end validation: run_fastest_craft solves a selected pill's
item across both material variants and all 6 qualities, with a per-quality
headline = min(normal, fine), per-variant monotonic steps across qualities
(higher quality is never cheaper for the same materials), and a working
progress callback. Runs the real exact optimizer on ONE shallow item.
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


class TestRunFastestCraft(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.progress_calls = []

        def _prog(done, total):
            cls.progress_calls.append((done, total))

        # One shallow ring keeps the solve fast. expand_intermediates=False so
        # this stays a single-item test (auto-expand would add crafted inputs).
        cls.res = fc.run_fastest_craft(
            "val", {"gear:rings"}, _CFG, {}, max_items=1, progress=_prog,
            log=lambda *a, **k: None, expand_intermediates=False)

    def test_structure(self):
        self.assertEqual(self.res["count"], 1)
        it = self.res["items"][0]
        self.assertTrue(it["output_ref"].startswith("Item."))
        self.assertIn("Rings", it["categories"])
        self.assertEqual(set(it["variants"].keys()), set(fc.VARIANTS))
        for v in fc.VARIANTS:
            self.assertEqual(set(it["variants"][v].keys()), set(fc.QUALITIES))
        self.assertEqual(set(it["headline"].keys()), set(fc.QUALITIES))

    def test_headline_is_min_of_variants(self):
        it = self.res["items"][0]
        for q in fc.QUALITIES:
            cands = [it["variants"][v][q] for v in fc.VARIANTS
                     if it["variants"][v][q] is not None]
            if cands:
                self.assertAlmostEqual(it["headline"][q], min(cands), places=6)
            else:
                self.assertIsNone(it["headline"][q])

    def test_per_variant_monotonic_across_quality(self):
        """Within a material variant, a higher target quality is never cheaper
        (quality probability only decreases), so steps are non-decreasing
        Normal→Eternal."""
        it = self.res["items"][0]
        for v in fc.VARIANTS:
            seq = [it["variants"][v][q] for q in fc.QUALITIES]
            seq = [s for s in seq if s is not None]
            for a, b in zip(seq, seq[1:]):
                self.assertLessEqual(a - 1e-6, b,
                                     f"{v} not monotonic across quality: {seq}")

    def test_normal_quality_cheapest(self):
        it = self.res["items"][0]
        self.assertIsNotNone(it["headline"]["Normal"])
        for q in fc.QUALITIES[1:]:
            if it["headline"][q] is not None:
                self.assertLessEqual(it["headline"]["Normal"] - 1e-6, it["headline"][q])

    def test_progress_callback_fired(self):
        # Progress is per VISIBLE cell: a quality-bearing Item = 6 normal + 5
        # fine (fine@Normal dropped) = 11.
        visible = 2 * len(fc.QUALITIES) - 1
        self.assertGreaterEqual(len(self.progress_calls), 2)
        self.assertEqual(self.progress_calls[0], (0, visible))      # 1 item in setUp
        self.assertEqual(self.progress_calls[-1], (visible, visible))


if __name__ == '__main__':
    unittest.main(verbosity=2)
