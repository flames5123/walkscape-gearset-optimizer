"""Variant-level sharding: FC now splits an item's normal/fine materials across
workers (the shard unit is (item, variant), not the whole item). This must be a
pure scheduling change — the union of the shards' cells equals an unsharded run,
cell-for-cell. Runs the real optimizer on one shallow ring.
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


def _run(shard_index=None, shard_count=None):
    return fc.run_fastest_craft(
        "val", {"gear:rings"}, _CFG, {}, max_items=1,
        log=lambda *a, **k: None, expand_intermediates=False,
        shard_index=shard_index, shard_count=shard_count)


def _cells(res):
    """(item_ref, variant, quality) -> steps, for every non-None cell."""
    out = {}
    for it in res["items"]:
        ref = it["output_ref"]
        for v, qmap in (it.get("variants") or {}).items():
            for q, val in (qmap or {}).items():
                if val is not None:
                    out[(ref, v, q)] = val
    return out


class TestVariantShardEquivalence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.serial = _cells(_run())
        cls.shard0 = _cells(_run(0, 2))   # owns (item, normal)
        cls.shard1 = _cells(_run(1, 2))   # owns (item, fine)

    def test_shards_both_carry_work(self):
        # The shard unit is now (item, variant, QUALITY), not (item, variant),
        # so a 2-way split no longer maps cleanly to normal-vs-fine — each shard
        # carries a round-robin slice of the cells. The real invariants are
        # no-overlap + union==serial (below); here just assert both shards did
        # work, so the split actually parallelises.
        self.assertTrue(self.shard0)
        self.assertTrue(self.shard1)

    def test_no_overlap(self):
        self.assertEqual(set(self.shard0) & set(self.shard1), set())

    def test_union_equals_serial(self):
        union = dict(self.shard0)
        union.update(self.shard1)
        self.assertEqual(set(union), set(self.serial))
        for k, v in self.serial.items():
            self.assertAlmostEqual(union[k], v, places=6,
                                   msg=f"cell {k} differs sharded vs serial")


if __name__ == "__main__":
    unittest.main(verbosity=2)
