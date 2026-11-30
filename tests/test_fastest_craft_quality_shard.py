"""Quality-level sharding: FC now splits an item's cells across workers at
(item, variant, QUALITY) granularity so every quality re-solve can run on its
own core. This must stay a pure scheduling change — the union of the shards'
cells equals an unsharded run, cell-for-cell, with no overlap. Runs the real
optimizer on one shallow ring (11 visible cells: 6 normal + 5 fine).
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
    "name": "Q", "game_version": "1.0", "steps": 10_000_000,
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
    out = {}
    for it in res["items"]:
        ref = it["output_ref"]
        for v, qmap in (it.get("variants") or {}).items():
            for q, val in (qmap or {}).items():
                if val is not None:
                    out[(ref, v, q)] = val
    return out


class TestQualityShardEquivalence(unittest.TestCase):
    N = 6

    @classmethod
    def setUpClass(cls):
        cls.serial = _cells(_run())
        cls.shards = [_cells(_run(i, cls.N)) for i in range(cls.N)]

    def test_no_overlap(self):
        seen = set()
        for sh in self.shards:
            self.assertEqual(seen & set(sh), set(), "a cell was solved by two shards")
            seen |= set(sh)

    def test_union_equals_serial_cell_for_cell(self):
        union = {}
        for sh in self.shards:
            union.update(sh)
        self.assertEqual(set(union), set(self.serial),
                         "sharded cell set differs from serial")
        for k, v in self.serial.items():
            self.assertAlmostEqual(union[k], v, places=6,
                                   msg=f"cell {k} differs sharded vs serial")

    def test_work_is_actually_split(self):
        # More than one shard should carry cells (else it isn't parallelising).
        nonempty = sum(1 for sh in self.shards if sh)
        self.assertGreater(nonempty, 1, "quality sharding did not split the work")


if __name__ == "__main__":
    unittest.main(verbosity=2)
