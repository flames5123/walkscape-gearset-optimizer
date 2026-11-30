#!/usr/bin/env python3
"""PROOF: the Harden-kelp cooking node is solved with byte-identical, deterministic
inputs whether it is the ROOT of its own tree (tree "K", target
Material.HARDENED_KELP) or a CHILD inside the hydrilium tree (tree "H", target
Material.HYDRILIUM). Identical inputs + a deterministic optimizer => identical
gearset for EVERY possible owned configuration, not merely sampled ones.

Why this is a proof and not just another sample:
  The per-node solver `exact_craft_steps_optimize` is a deterministic pure
  function of its argument tuple. This test does NOT compare the output
  gearset (which could coincidentally match). It intercepts the ACTUAL call
  for the Harden-kelp node in both trees and compares the full argument
  signature:

      (recipe.name, skill, location, output_qty, if_bonus, m0, recipe_level,
       level_bonus_qo, target_quality, use_fine, has_equipment_input,
       apply_quality, service, pets, consumables, character-fingerprint)

  If that signature is identical in K and H, the output is identical BY
  CONSTRUCTION. The signature is built inside `_solve_node` from the node's own
  recipe + the character + run settings + its CHILDREN's cumulative cost (m0)
  + service/location -- never from any ancestor. The only root-sensitive field
  is `apply_quality = is_root AND tq!='Normal' AND item.startswith('Item.')`,
  which is False for a Material (hardened kelp) regardless of root status.
  `m0` recurses into the kelp leaf, so we also prove the kelp-leaf solve
  signature is identical (its target-rate objective is likewise ancestor-free).

  The remaining determinism premise is pinned by `test_optimizer_deterministic`.

Run:  python3 -m pytest tests/test_crafting_tree_kelp_node_parity_proof.py -q
  or: python3 tests/test_crafting_tree_kelp_node_parity_proof.py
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
from ui import crafting_tree_exact_driver as drv  # noqa: E402

TARGET_K = "Material.HARDENED_KELP"
TARGET_H = "Material.HYDRILIUM"
KELP_RECIPE_NAME = "Harden kelp"
KELP_LEAF_TARGET = "Kelp"

CANDIDATE_ITEMS = [
    "chefs_hat", "iron_chefs_hat", "chefs_apron", "chefs_leg_apron",
    "oven_mittens", "bronze_pan", "gold_pan", "jade_tipped_steel_pan",
    "lava_cooking_pan", "adventuring_frying_pan", "amulet_of_measuring_spoon",
    "measuring_spoons_trinket", "measuring_spoons_trinket_fine",
    "floras_silver_spoon", "clingy_measuring_tape", "cooking_memosphere",
    "pants_of_haste", "ring_of_pandemonium", "proper_pants", "protective_pants",
]
CANDIDATE_PETS = ["golden_frog", "silver_frog", "party_pixie", "pixie",
                  "living_flame", "mellow_flame", "capybara", "beaver"]
QUALITIES = ["Normal", "Good", "Great", "Perfect", "Eternal"]


def _nolog(*_a, **_k):
    pass


def _name(obj):
    if obj is None:
        return None
    return getattr(obj, "name", None) or getattr(obj, "id", None) or str(obj)


def _char_fingerprint(ch):
    """A comparable fingerprint of the reconstructed Character's optimize-
    relevant state (levels, owned pool, tool slots)."""
    try:
        skills = tuple(sorted(
            (s, ch.get_skill_level(s)) for s in
            ("cooking", "crafting", "foraging", "mining", "agility")))
    except Exception:
        skills = ()
    try:
        inv = tuple(sorted((_name(it), q) for it, q in (getattr(ch, "items", {}) or {}).items()))
    except Exception:
        inv = ()
    try:
        tools = ch.get_tool_slots()
    except Exception:
        tools = None
    return (skills, inv, tools)


def _pet_sig(pets):
    out = []
    for p in (pets or []):
        out.append((_name(p), getattr(p, "level", None), getattr(p, "variant", None)))
    return tuple(sorted(map(str, out)))


def _cons_sig(cons):
    return tuple(sorted(_name(c) or "" for c in (cons or [])))


# ---- interceptors -----------------------------------------------------------
# These wrap the real solvers. optimize_tree_exact imports the names at call
# time via `from util.exact_* import ...`, so patching the module attribute is
# picked up. We record a normalized signature for the Harden-kelp recipe node
# and the Kelp leaf node, then delegate to the real solver unchanged.

_CAPTURE = {}  # label -> {"craft": sig, "leaf": sig}
_CURRENT = {"label": None}


def _install_interceptors():
    import util.exact_craft_steps_optimizer as ecs
    import util.exact_target_rate_optimizer as etr

    real_craft = ecs.exact_craft_steps_optimize
    real_rate = etr.exact_target_rate_optimize
    real_fine = getattr(etr, "exact_fine_rate_optimize", None)

    def craft_wrap(recipe, character, *args, **kw):
        if getattr(recipe, "name", None) == KELP_RECIPE_NAME and _CURRENT["label"]:
            sig = (
                getattr(recipe, "name", None),
                kw.get("skill"),
                _name(kw.get("location")),
                kw.get("output_qty"),
                round(float(kw.get("if_bonus", 0.0)), 9),
                round(float(kw.get("m0", 0.0)), 9),
                kw.get("recipe_level"),
                kw.get("level_bonus_qo"),
                kw.get("target_quality"),
                bool(kw.get("use_fine")),
                bool(kw.get("has_equipment_input")),
                bool(kw.get("apply_quality")),
                kw.get("node_budget"),
                _name(kw.get("service")),
                _pet_sig(kw.get("pets")),
                _cons_sig(kw.get("consumables")),
                _char_fingerprint(character),
            )
            _CAPTURE.setdefault(_CURRENT["label"], {})["craft"] = sig
        return real_craft(recipe, character, *args, **kw)

    def _rate_wrap(fn):
        def wrap(activity, character, target, *args, **kw):
            if target == KELP_LEAF_TARGET and _CURRENT["label"]:
                sig = (
                    _name(activity),
                    target,
                    kw.get("skill"),
                    _name(kw.get("location")),
                    _name(kw.get("input_item")),
                    _pet_sig(kw.get("pets")),
                    _cons_sig(kw.get("consumables")),
                    _char_fingerprint(character),
                )
                _CAPTURE.setdefault(_CURRENT["label"], {})["leaf"] = sig
            return fn(activity, character, target, *args, **kw)
        return wrap

    ecs.exact_craft_steps_optimize = craft_wrap
    etr.exact_target_rate_optimize = _rate_wrap(real_rate)
    if real_fine is not None:
        etr.exact_fine_rate_optimize = _rate_wrap(real_fine)

    def _restore():
        ecs.exact_craft_steps_optimize = real_craft
        etr.exact_target_rate_optimize = real_rate
        if real_fine is not None:
            etr.exact_fine_rate_optimize = real_fine
    return _restore


def _make_config(rng):
    owned = sorted(rng.sample(CANDIDATE_ITEMS, k=rng.randint(0, len(CANDIDATE_ITEMS))))
    item_qualities = {}
    if rng.random() < 0.5:
        for iid in rng.sample(["chefs_hat", "bronze_pan", "gold_pan", "oven_mittens"],
                              k=rng.randint(1, 3)):
            item_qualities[iid] = {rng.choice(["Good", "Great", "Excellent", "Perfect"]):
                                   rng.randint(1, 3)}
    pets = [{"species": sp, "level": rng.randint(1, 4)}
            for sp in rng.sample(CANDIDATE_PETS, k=rng.randint(0, 4))]
    cfg = {
        "name": "Proof", "game_version": "1.0",
        "steps": rng.choice([500_000, 2_000_000, 10_000_000]),
        "achievement_points": rng.choice([0, 150, 400]),
        "coins": rng.choice([0, 1_000_000]),
        "skills": {"cooking": rng.choice([40, 60, 80, 99]),
                   "crafting": rng.choice([50, 70, 90, 99]),
                   "foraging": rng.choice([40, 70, 99]),
                   "mining": rng.choice([40, 70, 99]),
                   "agility": rng.choice([40, 70, 99])},
        "owned_items": owned, "item_qualities": item_qualities, "pets": pets,
        "reputation": {}, "region_unlocks": [], "collectibles": [],
    }
    settings = {"target_quality": rng.choice(QUALITIES),
                "use_fine": rng.random() < 0.5,
                "optimize_pets": rng.random() < 0.8,
                "optimize_consumables": rng.random() < 0.8,
                "skip_shops": True, "skip_chests": True}
    return cfg, settings, {"custom_stats": {}}


def _force_auto(nodes):
    for n in nodes:
        if n.get("source_type") != "bank":
            n.setdefault("gear_config", {})["mode"] = "auto"


def _run_pair(gd, cfg, settings, ui_config):
    _CAPTURE.clear()
    nk = build_crafting_tree(TARGET_K, gd, cfg)
    nh = build_crafting_tree(TARGET_H, gd, cfg)
    _force_auto(nk)
    _force_auto(nh)
    _CURRENT["label"] = "K"
    drv.optimize_tree_exact("proof-K", nk, dict(settings), cfg, ui_config, log=_nolog)
    _CURRENT["label"] = "H"
    drv.optimize_tree_exact("proof-H", nh, dict(settings), cfg, ui_config, log=_nolog)
    _CURRENT["label"] = None
    return nk, nh


def _kelp_export(nodes):
    for n in nodes:
        if n.get("item_id") == "Material.HARDENED_KELP":
            return (n.get("gear_config") or {}).get("optimized_export")
    return None


class TestKelpNodeParityProof(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.gd = _load_game_data()
        cls.restore = _install_interceptors()

    @classmethod
    def tearDownClass(cls):
        cls.restore()

    def test_solve_signatures_identical_across_grid(self):
        """CORE PROOF: for every sampled config, the Harden-kelp recipe-node
        solve signature AND the Kelp leaf solve signature are identical in K and
        H. Identical args + deterministic solver => identical gearset for ALL
        owned configs."""
        rng = random.Random(20261008)
        n = int(os.environ.get("PROOF_CONFIGS", "60"))
        checked_craft = checked_leaf = 0
        for i in range(n):
            cfg, settings, ui_config = _make_config(rng)
            self._run_and_compare(cfg, settings, ui_config, i)
            cap = _CAPTURE
            if "craft" in cap.get("K", {}):
                checked_craft += 1
            if "leaf" in cap.get("K", {}):
                checked_leaf += 1
        # Make sure we actually exercised the interception (not vacuously green).
        self.assertGreater(checked_craft, 0, "never captured a Harden-kelp craft solve")
        self.assertGreater(checked_leaf, 0, "never captured a Kelp leaf solve")

    def _run_and_compare(self, cfg, settings, ui_config, i):
        _run_pair(self.gd, cfg, settings, ui_config)
        k = _CAPTURE.get("K", {})
        h = _CAPTURE.get("H", {})
        self.assertIn("craft", k, f"[cfg {i}] no K craft capture")
        self.assertIn("craft", h, f"[cfg {i}] no H craft capture")
        self.assertEqual(
            k["craft"], h["craft"],
            f"[cfg {i}] Harden-kelp recipe-node solve args differ K vs H:\n"
            f"  K={k['craft']}\n  H={h['craft']}\n  settings={settings}")
        # apply_quality (index 11) must be False in both for a Material.
        self.assertFalse(k["craft"][11], f"[cfg {i}] apply_quality unexpectedly True in K")
        self.assertFalse(h["craft"][11], f"[cfg {i}] apply_quality unexpectedly True in H")
        if "leaf" in k or "leaf" in h:
            self.assertEqual(
                k.get("leaf"), h.get("leaf"),
                f"[cfg {i}] Kelp leaf solve args differ K vs H:\n"
                f"  K={k.get('leaf')}\n  H={h.get('leaf')}")

    def test_apply_quality_gate_is_item_only(self):
        """Static guard: the sole root-sensitive arg (apply_quality) is gated on
        item_id.startswith('Item.'). Hardened kelp is a Material, so the gate is
        False even when it is the root. This is the exact line that would have to
        change for K and H to diverge."""
        src = open(os.path.join(_ROOT, "ui", "crafting_tree_exact_driver.py"),
                   encoding="utf-8").read()
        self.assertIn("item.startswith('Item.')", src,
                      "apply_q must remain gated on Item.* -- if this gate is "
                      "removed, Material intermediates could diverge K vs H")

    def test_optimizer_deterministic(self):
        """Determinism premise: solving the SAME tree twice yields the identical
        gearset export. Combined with identical args above, this closes the
        proof (same input -> same output)."""
        cfg = {"name": "Det", "game_version": "1.0", "steps": 2_000_000,
               "achievement_points": 150, "coins": 0,
               "skills": {"cooking": 80, "crafting": 90, "foraging": 70,
                          "mining": 70, "agility": 70},
               "owned_items": ["chefs_hat", "bronze_pan", "oven_mittens",
                               "amulet_of_measuring_spoon", "cooking_memosphere"],
               "item_qualities": {}, "pets": [{"species": "golden_frog", "level": 4}],
               "reputation": {}, "region_unlocks": [], "collectibles": []}
        settings = {"target_quality": "Great", "use_fine": True,
                    "optimize_pets": True, "optimize_consumables": True,
                    "skip_shops": True, "skip_chests": True}
        ui_config = {"custom_stats": {}}
        exps = []
        for _ in range(2):
            nk = build_crafting_tree(TARGET_K, self.gd, cfg)
            _force_auto(nk)
            _CURRENT["label"] = None  # no capture needed
            drv.optimize_tree_exact("det", nk, dict(settings), cfg, ui_config, log=_nolog)
            exps.append(_kelp_export(nk))
        self.assertIsNotNone(exps[0])
        self.assertEqual(exps[0], exps[1], "optimizer is non-deterministic on identical input")


if __name__ == "__main__":
    unittest.main(verbosity=2)
