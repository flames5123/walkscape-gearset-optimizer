#!/usr/bin/env python3
"""PROOF: when crafting a quality-bearing Item, changing the target quality
(Normal -> Good/Great/Perfect/Eternal) changes ONLY the base/root node's
gearset. Every child/sub-node is byte-identical across all target qualities.

Mechanism (ui/crafting_tree_exact_driver.py::_solve_node, recipe branch):
    apply_q = is_root AND tq != 'Normal' AND item_id.startswith('Item.')
    exact_craft_steps_optimize(..., target_quality=tq, apply_quality=apply_q, ...)
`target_quality` is passed to every node, but the quality-outcome axis / quality-
probability is only ACTIVATED when apply_quality is True -- which requires the
node to be the root. For any child node apply_quality is False, so tq cannot
affect its objective (qp=1, no QO axis). Therefore only the root responds to a
quality change.

This test exercises a deep quality-Item tree end-to-end:
    Item.HYDRILIUM_DIVING_HELM (root, quality)
      <- Hydrilium (recipe)
           <- Hardened kelp (recipe) <- Kelp (gather)
           <- Volcanic rock (gather)
plus a ring (Gold ruby ring <- Ruby + Gold bar). For a grid of owned configs it
solves at every quality and asserts every NON-root node matches its Normal
gearset exactly.

Run:  python3 -m pytest tests/test_crafting_tree_quality_only_root_changes.py -q
  or: python3 tests/test_crafting_tree_quality_only_root_changes.py
"""
from __future__ import annotations

import os
import random
import sys
import unittest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from ui.crafting_tree import build_crafting_tree, _load_game_data  # noqa: E402
from ui.crafting_tree_exact_driver import optimize_tree_exact  # noqa: E402

TARGETS = ["Item.HYDRILIUM_DIVING_HELM", "Item.GOLD_RUBY_RING"]
QUALITIES = ["Normal", "Good", "Great", "Perfect", "Eternal"]

CANDIDATE_ITEMS = [
    # cross-skill gear so each node has real choices (smithing/crafting/cooking/
    # mining/trinketry/gathering), incl. NMC/DR/WE/QO flavour.
    "chefs_hat", "bronze_pan", "gold_pan", "oven_mittens",
    "amulet_of_measuring_spoon", "measuring_spoons_trinket", "cooking_memosphere",
    "crafting_pants", "extra_crafty_pants", "proper_pants", "protective_pants",
    "pants_of_haste", "ring_of_pandemonium", "miners_pants", "foresters_pants",
    "lumberjack_pants",
]


def _nolog(*_a, **_k):
    pass


def _make_config(rng):
    owned = sorted(rng.sample(CANDIDATE_ITEMS, k=rng.randint(0, len(CANDIDATE_ITEMS))))
    item_qualities = {}
    if rng.random() < 0.5:
        for iid in rng.sample(["chefs_hat", "bronze_pan", "crafting_pants", "proper_pants"],
                              k=rng.randint(1, 3)):
            item_qualities[iid] = {rng.choice(["Good", "Great", "Excellent", "Perfect"]):
                                   rng.randint(1, 3)}
    cfg = {
        "name": "QProof", "game_version": "1.0",
        "steps": rng.choice([2_000_000, 10_000_000]),
        "achievement_points": rng.choice([0, 150, 400]),
        "coins": rng.choice([0, 1_000_000]),
        # High across the board so every node in these trees is craftable/feasible.
        "skills": {s: rng.choice([80, 99]) for s in
                   ("cooking", "crafting", "smithing", "mining", "foraging",
                    "woodcutting", "trinketry", "agility", "fishing")},
        "owned_items": owned, "item_qualities": item_qualities, "pets": [],
        "reputation": {}, "region_unlocks": [], "collectibles": [],
    }
    settings_base = {"use_fine": rng.random() < 0.3,
                     "optimize_pets": False, "optimize_consumables": rng.random() < 0.5,
                     "skip_shops": True, "skip_chests": True}
    return cfg, settings_base, {"custom_stats": {}}


def _force_auto(nodes):
    for n in nodes:
        if n.get("source_type") != "bank":
            n.setdefault("gear_config", {})["mode"] = "auto"


def _solve(gd, target, cfg, settings, quality, ui_config):
    nodes = build_crafting_tree(target, gd, cfg)
    _force_auto(nodes)
    s = dict(settings)
    s["target_quality"] = quality
    optimize_tree_exact(f"q-{quality}", nodes, s, cfg, ui_config, log=_nolog)
    # key each node by (item_id, depth) -- stable across rebuilds; mark root.
    out = {}
    root_key = None
    for n in nodes:
        key = (n.get("item_id"), n.get("depth"))
        exp = (n.get("gear_config") or {}).get("optimized_export")
        is_root = n.get("parent_id") in (None, "")
        out[key] = exp
        if is_root:
            root_key = key
    return out, root_key


class TestQualityOnlyChangesRoot(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.gd = _load_game_data()

    def test_only_root_node_changes_with_quality(self):
        rng = random.Random(99887766)
        n_cfg = int(os.environ.get("QPROOF_CONFIGS", "15"))
        non_root_changes = []
        root_change_count = 0
        checked = 0
        for target in TARGETS:
            for i in range(n_cfg):
                cfg, settings, ui_config = _make_config(rng)
                base, root_key = _solve(self.gd, target, cfg, settings, "Normal", ui_config)
                self.assertIsNotNone(root_key, f"{target} cfg {i}: no root node found")
                for q in QUALITIES:
                    if q == "Normal":
                        continue
                    cur, cur_root = _solve(self.gd, target, cfg, settings, q, ui_config)
                    checked += 1
                    # Root may differ (expected). Count it for reporting.
                    if base.get(root_key) != cur.get(cur_root):
                        root_change_count += 1
                    # Every NON-root node must be byte-identical to Normal.
                    for key, exp in cur.items():
                        if key == cur_root:
                            continue
                        if base.get(key) != exp:
                            non_root_changes.append(
                                {"target": target, "cfg": i, "quality": q,
                                 "node": key, "normal": base.get(key), q: exp,
                                 "settings": settings})
        print("\n" + "=" * 72)
        print("Quality change -> which nodes move?  (exact optimizer)")
        print("=" * 72)
        print(f"targets                 : {TARGETS}")
        print(f"quality transitions run : {checked}")
        print(f"root-node changes       : {root_change_count} (expected / allowed)")
        print(f"NON-root node changes   : {len(non_root_changes)} (must be 0)")
        for d in non_root_changes[:10]:
            print("-" * 72)
            print(f"  {d['target']} cfg#{d['cfg']} {d['quality']} node={d['node']}")
            print(f"    Normal : {d['normal']}")
            print(f"    {d['quality']:7s}: {d[d['quality']]}")
        print("=" * 72)
        self.assertEqual(len(non_root_changes), 0,
                         "a NON-root node changed when only target quality changed")
        self.assertGreater(checked, 0, "no quality transitions were exercised")


if __name__ == "__main__":
    unittest.main(verbosity=2)
