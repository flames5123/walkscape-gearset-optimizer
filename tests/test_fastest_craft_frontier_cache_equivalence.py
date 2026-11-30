#!/usr/bin/env python3
"""Equivalence gate for the per-run gear FRONTIER CACHE (fc-preopt Phase 3).

run_fastest_craft threads a run-scoped frontier cache (sentinel
'__fc_frontier_cache__' in leaf_memo) into the gear B&B so the MITM pool
frontier for a (skill, location, reqs, pools) is built ONCE per run and reused
across every item/variant/quality cell. Dominance pruning is loss-less, so the
cache MUST NOT change any output: the cache-ON solve must be numerically
identical (totals, headline, gearset exports, offsets, child quantities) to the
cache-OFF full-resolve oracle.

Mirrors test_fastest_craft_reuse_equivalence.py's real-engine, no-DB pattern,
run on a gearless AND a quality-geared character (so the root/gear pick genuinely
varies and a frontier that dropped a winning piece would be caught).
"""
from __future__ import annotations

import math
import os
import sys
import unittest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import util.walkscape_constants  # noqa: E402,F401
from ui import fastest_craft as fc  # noqa: E402

OUTPUT_REFS = [
    "Item.BAMBOO_TOOLBOX",
    "Material.BAMBOO_PLANK",
    "Material.HYDRILIUM",
    "Item.HYDRILIUM_DIVING_HELM",
    "Item.BIRCH_HUNTING_BOW",
    "Material.BIRCH_PLANK",
]

_SKILLS = ("cooking", "crafting", "smithing", "tailoring", "foraging",
           "fishing", "mining", "woodcutting", "agility", "trinketry", "carpentry")


def _cfg(owned):
    return {
        "name": "FrontierEquiv", "game_version": "1.0", "steps": 10_000_000,
        "achievement_points": 400, "coins": 1_000_000,
        "skills": {s: 99 for s in _SKILLS},
        "owned_items": list(owned), "item_qualities": {}, "pets": [],
        "reputation": {}, "region_unlocks": [], "collectibles": [],
    }


CONFIGS = {
    "gearless": _cfg([]),
    "quality_geared": _cfg([
        "hookhat", "protective_glasses", "spectral_chisel", "spectral_saw",
        "adventuring_saw", "amulet_of_beaver", "bogwood_gloves", "bogwood_shorts",
        "bronze_chisel", "handsaw", "protractor", "sharp_chisel", "tarsilium_saw",
        "protective_pants", "protective_shirt", "adventuring_hammer",
        "meltdown_mask", "smelting_goggles", "smiths_apron", "smiths_pants",
        "spectral_hammer", "tarsilium_hammer", "wolf_jaw_tongs", "bronze_hammer",
        "forge_bellows", "steel_toe_boots",
    ]),
}

TOL = 1e-6


def _nolog(*_a, **_k):
    pass


def _close(a, b):
    if a is None or b is None:
        return a is None and b is None
    return math.isclose(float(a), float(b), rel_tol=0.0, abs_tol=TOL)


def _cells(ref):
    is_item = ref.startswith('Item.')
    quals = fc.QUALITIES if is_item else [fc.QUALITIES[0]]
    for v in fc.VARIANTS:
        for q in quals:
            if is_item and v == 'fine' and q == fc.QUALITIES[0]:
                continue
            yield v, q


class TestFrontierCacheEquivalence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.results = {}
        for cname, cfg in CONFIGS.items():
            for ref in OUTPUT_REFS:
                # cache ON: run-scoped frontier cache engaged via the sentinel.
                on = fc.solve_item_all_qualities(
                    ref, cfg, {}, log=_nolog, with_details=True,
                    leaf_memo={"__fc_frontier_cache__": {}})
                # cache OFF: the full-resolve oracle (no frontier cache).
                off = fc._solve_item_all_qualities_full(
                    ref, cfg, {}, log=_nolog, with_details=True)
                cls.results[(cname, ref)] = (on, off)

    def test_totals_identical(self):
        for (cname, ref), (on, off) in self.results.items():
            for v, q in _cells(ref):
                a, b = on["variants"][v][q], off["variants"][v][q]
                self.assertTrue(_close(a, b),
                                f"{cname}/{ref} {v}/{q}: cache_on={a} oracle={b}")

    def test_headline_identical(self):
        for (cname, ref), (on, off) in self.results.items():
            for q in fc.QUALITIES:
                a, b = on["headline"][q], off["headline"][q]
                self.assertTrue(_close(a, b),
                                f"{cname}/{ref} headline {q}: cache_on={a} oracle={b}")

    def test_gearset_and_offsets_identical(self):
        for (cname, ref), (on, off) in self.results.items():
            for v, q in _cells(ref):
                a = on["details"][v][q]
                b = off["details"][v][q]
                where = f"{cname}/{ref} {v}/{q}"
                if a is None or b is None:
                    self.assertEqual(a, b, where)
                    continue
                self.assertEqual(a["base_gearset_export"],
                                 b["base_gearset_export"], where)
                self.assertTrue(_close(a["total_steps"], b["total_steps"]), where)
                self.assertTrue(_close(a["root_self"], b["root_self"]), where)
                self.assertEqual(set(a["offsets"]), set(b["offsets"]), where)
                for r, off_a in a["offsets"].items():
                    self.assertTrue(_close(off_a["cum"], b["offsets"][r]["cum"]),
                                    f"{where} offsets[{r}].cum")

    def test_no_degenerate_cells(self):
        """Every expected cache-ON cell solves to a positive total (a frontier
        that pruned a required slot would surface as a degenerate 0/None)."""
        for (cname, ref), (on, _off) in self.results.items():
            for v, q in _cells(ref):
                val = on["variants"][v][q]
                self.assertTrue(val is not None and val > 0,
                                f"{cname}/{ref} {v}/{q} degenerate: {val}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
