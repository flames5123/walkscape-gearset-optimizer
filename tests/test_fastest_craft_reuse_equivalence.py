#!/usr/bin/env python3
"""Equivalence gate for the Fastest Craft sub-tree reuse path.

solve_item_all_qualities solves each variant's tree once at Normal and then
re-solves only the root per quality, reusing the quality-invariant child solves.
This must be numerically identical to the full-resolve reference
(_solve_item_all_qualities_full: a full exact solve for every variant × quality
cell). Covered: a toolbox, a multi-level material, a deep crafted gear Item and
Best(auto) Item/Material roots, for a gearless and a quality-geared character.
"""
from __future__ import annotations

import math
import os
import sys
import unittest
from unittest import mock

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import util.walkscape_constants  # noqa: E402,F401
from ui import fastest_craft as fc  # noqa: E402
from ui import crafting_tree_exact_driver as drv  # noqa: E402

OUTPUT_REFS = [
    "Item.BAMBOO_TOOLBOX",
    "Material.HYDRILIUM",
    "Item.HYDRILIUM_DIVING_HELM",
    # Best(auto) roots: an Item (quality-dependent route -> full solve per cell)
    # and a Material (quality-invariant -> reused).
    "Item.BIRCH_HUNTING_BOW",
    "Material.BIRCH_PLANK",
]
BEST_ITEM_ROOT_REF = "Item.BIRCH_HUNTING_BOW"

_SKILLS = ("cooking", "crafting", "smithing", "tailoring", "foraging",
           "fishing", "mining", "woodcutting", "agility", "trinketry", "carpentry")


def _cfg(owned):
    return {
        "name": "Equiv", "game_version": "1.0", "steps": 10_000_000,
        "achievement_points": 400, "coins": 1_000_000,
        "skills": {s: 99 for s in _SKILLS},
        "owned_items": list(owned), "item_qualities": {}, "pets": [],
        "reputation": {}, "region_unlocks": [], "collectibles": [],
    }


CONFIGS = {
    "gearless": _cfg([]),
    # Quality-Outcome + efficiency gear for the carpentry/smithing roots, so the
    # root's optimal gearset genuinely differs across target qualities and a
    # root re-solved at the wrong quality would be caught.
    "quality_geared": _cfg([
        "hookhat", "protective_glasses", "spectral_chisel", "spectral_saw",
        "adventuring_saw", "amulet_of_beaver", "bogwood_gloves", "bogwood_shorts",
        "bronze_chisel", "handsaw", "protractor", "sharp_chisel", "tarsilium_saw",
        "protective_pants", "protective_shirt", "adventuring_hammer",
        "meltdown_mask", "smelting_goggles", "smiths_apron", "smiths_pants",
        "spectral_hammer", "tarsilium_hammer", "wolf_jaw_tongs", "bronze_hammer",
        "forge_bellows", "steel_toe_boots", "blacksmithing_guidebook",
        "jarvonian_smiths_hammer",
    ]),
}
QUALITY_SENSITIVE_REFS = ["Item.BAMBOO_TOOLBOX", "Item.HYDRILIUM_DIVING_HELM"]

TOL = 1e-6


def _nolog(*_a, **_k):
    pass


def _close(a, b):
    if a is None or b is None:
        return a is None and b is None
    return math.isclose(float(a), float(b), rel_tol=0.0, abs_tol=TOL)


def _expected_cells(ref):
    """The (variant, quality) cells that are actually solved + shown for a ref:
      • quality-bearing Item: all 6 qualities for 'normal', Good..Eternal for
        'fine' (fine@Normal is dropped — fine never beats normal at Normal).
      • material/consumable (quality-inert): only the base (Normal) cell per
        variant (the 6 qualities are identical, so the loop is collapsed)."""
    is_item = ref.startswith('Item.')
    quals = fc.QUALITIES if is_item else [fc.QUALITIES[0]]
    for v in fc.VARIANTS:
        for q in quals:
            if is_item and v == 'fine' and q == fc.QUALITIES[0]:
                continue
            yield v, q


class TestReuseEquivalence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.results = {}
        for cname, cfg in CONFIGS.items():
            for ref in OUTPUT_REFS:
                reuse_ticks, full_ticks = [], []
                reuse = fc.solve_item_all_qualities(
                    ref, cfg, {}, log=_nolog, with_details=True,
                    solve_progress=lambda: reuse_ticks.append(1))
                full = fc._solve_item_all_qualities_full(
                    ref, cfg, {}, log=_nolog, with_details=True,
                    solve_progress=lambda: full_ticks.append(1))
                cls.results[(cname, ref)] = (reuse, full, len(reuse_ticks),
                                             len(full_ticks))

    def _cases(self):
        for (cname, ref), payload in self.results.items():
            yield f"{cname}/{ref}", payload

    def test_totals_identical(self):
        for (cname, ref), (reuse, full, _r, _f) in self.results.items():
            label = f"{cname}/{ref}"
            for v, q in _expected_cells(ref):
                a, b = reuse["variants"][v][q], full["variants"][v][q]
                self.assertTrue(_close(a, b), f"{label} {v}/{q}: reuse={a} full={b}")

    def test_headline_identical(self):
        for label, (reuse, full, _r, _f) in self._cases():
            for q in fc.QUALITIES:
                a, b = reuse["headline"][q], full["headline"][q]
                self.assertTrue(_close(a, b), f"{label} headline {q}: reuse={a} full={b}")

    def test_details_identical(self):
        for (cname, ref), (reuse, full, _r, _f) in self.results.items():
            label = f"{cname}/{ref}"
            for v, q in _expected_cells(ref):
                    a = reuse["details"][v][q]
                    b = full["details"][v][q]
                    where = f"{label} {v}/{q}"
                    if a is None or b is None:
                        self.assertEqual(a, b, where)
                        continue
                    self.assertEqual(a["base_gearset_export"], b["base_gearset_export"], where)
                    self.assertEqual(a["subtree_scope_keys"], b["subtree_scope_keys"], where)
                    self.assertTrue(_close(a["total_steps"], b["total_steps"]), where)
                    self.assertTrue(_close(a["root_self"], b["root_self"]), where)
                    self.assertEqual(set(a["offsets"]), set(b["offsets"]), where)
                    for ref, off in a["offsets"].items():
                        self.assertTrue(_close(off["needed"], b["offsets"][ref]["needed"]),
                                        f"{where} offsets[{ref}].needed")
                        self.assertTrue(_close(off["cum"], b["offsets"][ref]["cum"]),
                                        f"{where} offsets[{ref}].cum")
                    self.assertEqual(set(a["child_quantities"]), set(b["child_quantities"]), where)
                    for ref, qty in a["child_quantities"].items():
                        self.assertTrue(_close(qty, b["child_quantities"][ref]),
                                        f"{where} child_quantities[{ref}]")

    def test_every_cell_solved(self):
        for (cname, ref), (reuse, _full, _r, _f) in self.results.items():
            for v, q in _expected_cells(ref):
                self.assertIsNotNone(reuse["variants"][v][q], f"{cname}/{ref} {v}/{q}")
            if ref.startswith('Item.'):
                # fine@Normal is intentionally dropped for quality Items
                # (fine materials never beat normal at a Normal target).
                self.assertIsNone(reuse["variants"]['fine'][fc.QUALITIES[0]],
                                  f"{cname}/{ref} fine/Normal should be skipped")

    def test_root_gearset_varies_with_quality(self):
        """Keeps the gate discriminating: the reference root gearset must differ
        across qualities, otherwise a wrong-quality root re-solve could pass."""
        for ref in QUALITY_SENSITIVE_REFS:
            _reuse, full, _r, _f = self.results[("quality_geared", ref)]
            exports = {full["details"][v][q]["base_gearset_export"]
                       for v in fc.VARIANTS for q in fc.QUALITIES
                       if full["details"][v][q] is not None}
            self.assertGreater(len(exports), 1, ref)

    def test_progress_ticks_once_per_cell(self):
        for (cname, ref), (_reuse, _full, r_ticks, f_ticks) in self.results.items():
            expected = sum(1 for _ in _expected_cells(ref))
            self.assertEqual(r_ticks, expected, f"{cname}/{ref}")
            self.assertEqual(f_ticks, expected, f"{cname}/{ref}")


class TestReuseMechanics(unittest.TestCase):
    REF = "Item.BAMBOO_TOOLBOX"

    @staticmethod
    def _count_full_solves(ref):
        real = drv.optimize_tree_exact
        calls = []

        def _counting(*a, **k):
            calls.append(1)
            return real(*a, **k)

        with mock.patch.object(drv, "optimize_tree_exact", _counting):
            res = fc.solve_item_all_qualities(ref, CONFIGS["gearless"], {},
                                              log=_nolog)
        return len(calls), res

    def test_one_full_solve_per_variant(self):
        n_calls, res = self._count_full_solves(self.REF)
        self.assertEqual(n_calls, len(fc.VARIANTS))
        self.assertTrue(all(res["variants"][v][q] is not None
                            for v in fc.VARIANTS for q in fc.QUALITIES
                            if not (v == 'fine' and q == fc.QUALITIES[0])))

    def test_best_item_root_solves_every_cell_fully(self):
        n_calls, _res = self._count_full_solves(BEST_ITEM_ROOT_REF)
        self.assertEqual(n_calls, len(fc.VARIANTS) * len(fc.QUALITIES))

    def test_failed_root_resolve_falls_back_to_full_solve(self):
        full = fc._solve_item_all_qualities_full(self.REF, CONFIGS["gearless"], {},
                                                 log=_nolog, with_details=True)
        with mock.patch.object(drv, "optimize_root_only", lambda *a, **k: None):
            res = fc.solve_item_all_qualities(self.REF, CONFIGS["gearless"], {},
                                              log=_nolog, with_details=True)
        for v in fc.VARIANTS:
            for q in fc.QUALITIES:
                if v == 'fine' and q == fc.QUALITIES[0]:
                    # fine@Normal is intentionally dropped for quality Items.
                    self.assertIsNone(res["variants"][v][q], f"{v}/{q}")
                    self.assertIsNone(full["variants"][v][q], f"{v}/{q}")
                    continue
                self.assertTrue(_close(res["variants"][v][q], full["variants"][v][q]),
                                f"{v}/{q}")
                self.assertEqual(res["details"][v][q]["base_gearset_export"],
                                 full["details"][v][q]["base_gearset_export"], f"{v}/{q}")

    def test_root_resolve_rejects_missing_child_cum(self):
        from ui.crafting_tree import build_crafting_tree, _load_game_data
        nodes = build_crafting_tree(self.REF, _load_game_data(), CONFIGS["gearless"])
        fc._force_auto(nodes)
        gs = fc._fc_settings("Good", False)
        self.assertIsNone(drv.optimize_root_only("t", nodes, gs, CONFIGS["gearless"],
                                                 {}, {}, log=_nolog))

    def test_optimize_tree_exact_contract_unchanged_by_default(self):
        from ui.crafting_tree import build_crafting_tree, _load_game_data
        nodes = build_crafting_tree(self.REF, _load_game_data(), CONFIGS["gearless"])
        fc._force_auto(nodes)
        gs = fc._fc_settings("Normal", False)
        diag = drv.optimize_tree_exact("t", nodes, gs, CONFIGS["gearless"], {}, log=_nolog)
        self.assertNotIn("cum", diag)
        self.assertEqual(set(diag), {"per_node", "routes_resolved", "wall_time"})


class TestCrossItemSeeding(unittest.TestCase):
    """Cross-item cum-seeding: solving a child (plank) first and seeding its
    cumulative steps into the parent (toolbox) must produce numerically
    identical results to a full parent solve. Engages for a single-route child
    (bamboo plank) and falls back cleanly for multi-route children."""
    REF_CHILD = "Material.BAMBOO_PLANK"
    REF_PARENT = "Item.BAMBOO_TOOLBOX"

    @classmethod
    def setUpClass(cls):
        cfg = CONFIGS["gearless"]
        fc._SEED_ENGAGED.clear()
        memo = {}
        child = fc.solve_item_all_qualities(cls.REF_CHILD, cfg, {}, log=_nolog,
                                            with_details=True, capture_reuse=True)
        for v, r in (child.get("reuse") or {}).items():
            memo[(cls.REF_CHILD, v)] = r
        cls.seeded = fc.solve_item_all_qualities(
            cls.REF_PARENT, cfg, {}, log=_nolog, with_details=True, child_memo=memo)
        cls.full = fc.solve_item_all_qualities(
            cls.REF_PARENT, cfg, {}, log=_nolog, with_details=True)
        cls.engaged = cls.REF_PARENT in fc._SEED_ENGAGED

    def test_seeding_engaged(self):
        self.assertTrue(self.engaged,
                        "cross-item seeding should engage for a single-route child")

    def test_seeded_totals_match_full(self):
        for v, q in _expected_cells(self.REF_PARENT):
            a, b = self.seeded["variants"][v][q], self.full["variants"][v][q]
            self.assertTrue(_close(a, b), f"{v}/{q}: seeded={a} full={b}")

    def test_seeded_headline_matches_full(self):
        for q in fc.QUALITIES:
            self.assertTrue(_close(self.seeded["headline"][q], self.full["headline"][q]), q)

    def test_seeded_details_match_full(self):
        for v, q in _expected_cells(self.REF_PARENT):
            a = self.seeded["details"][v][q]
            b = self.full["details"][v][q]
            where = f"{v}/{q}"
            if a is None or b is None:
                self.assertEqual(a, b, where)
                continue
            self.assertEqual(a["base_gearset_export"], b["base_gearset_export"], where)
            self.assertTrue(_close(a["total_steps"], b["total_steps"]), where)
            self.assertTrue(_close(a["root_self"], b["root_self"]), where)
            self.assertEqual(set(a["offsets"]), set(b["offsets"]), where)
            for ref, off in a["offsets"].items():
                self.assertTrue(_close(off["cum"], b["offsets"][ref]["cum"]),
                                f"{where} offsets[{ref}].cum")
            self.assertEqual(a["subtree_scope_keys"], b["subtree_scope_keys"], where)


class TestLeafMemo(unittest.TestCase):
    """Within-run gather-leaf memo: a gather activity is solved once per run and
    reused across items/variants/route-trials, with byte-identical results."""

    def test_memo_is_result_neutral(self):
        """Solving WITH a leaf_memo must match solving WITHOUT one exactly."""
        for ref in ("Item.BAMBOO_TOOLBOX", "Material.HYDRILIUM",
                    "Item.HYDRILIUM_DIVING_HELM"):
            with_memo = fc.solve_item_all_qualities(
                ref, CONFIGS["gearless"], {}, log=_nolog, with_details=True,
                leaf_memo={})
            no_memo = fc.solve_item_all_qualities(
                ref, CONFIGS["gearless"], {}, log=_nolog, with_details=True)
            for v, q in _expected_cells(ref):
                a, b = with_memo["variants"][v][q], no_memo["variants"][v][q]
                self.assertTrue(_close(a, b), f"{ref} {v}/{q}: memo={a} no_memo={b}")
                da, db = with_memo["details"][v][q], no_memo["details"][v][q]
                if da is not None and db is not None:
                    self.assertEqual(da["base_gearset_export"],
                                     db["base_gearset_export"], f"{ref} {v}/{q}")

    def test_second_solve_reuses_cached_gathers(self):
        """Re-solving the SAME item with a populated memo must hit the cache and
        stay numerically identical."""
        memo = {}
        drv._LEAF_MEMO_HITS.clear()
        first = fc.solve_item_all_qualities(
            "Item.BAMBOO_TOOLBOX", CONFIGS["gearless"], {}, log=_nolog,
            with_details=True, leaf_memo=memo)
        hits_after_first = len(drv._LEAF_MEMO_HITS)
        self.assertTrue(memo, "memo should be populated after the first solve")
        second = fc.solve_item_all_qualities(
            "Item.BAMBOO_TOOLBOX", CONFIGS["gearless"], {}, log=_nolog,
            with_details=True, leaf_memo=memo)
        self.assertGreater(len(drv._LEAF_MEMO_HITS), hits_after_first,
                           "second solve of the same item must reuse cached leaves")
        for v, q in _expected_cells("Item.BAMBOO_TOOLBOX"):
            self.assertTrue(_close(first["variants"][v][q],
                                   second["variants"][v][q]), f"{v}/{q}")

    def test_memo_shared_across_items(self):
        """A gather solved for one item (bamboo under a plank) is reused by a
        later item that gathers the same material — WITHOUT cross-item subtree
        seeding (no child_memo), isolating the leaf memo."""
        memo = {}
        drv._LEAF_MEMO_HITS.clear()
        fc.solve_item_all_qualities("Material.BAMBOO_PLANK", CONFIGS["gearless"],
                                    {}, log=_nolog, leaf_memo=memo)
        hits_before = len(drv._LEAF_MEMO_HITS)
        fc.solve_item_all_qualities("Item.BAMBOO_TOOLBOX", CONFIGS["gearless"],
                                    {}, log=_nolog, leaf_memo=memo)
        self.assertGreater(len(drv._LEAF_MEMO_HITS), hits_before,
                           "the toolbox should reuse the plank run's bamboo gather solve")


class TestGatherScopeKeysExposed(unittest.TestCase):
    """run_fastest_craft exposes gather_scope_keys for EVERY gather the run
    evaluated (via leaf_memo), which must be a superset of the chosen trees'
    own subtree_scope_keys (losing route candidates may add more)."""

    def test_superset_of_tree_keys(self):
        cfg = CONFIGS["gearless"]
        orig = fc.enumerate_craftable_items
        tb = [it for it in orig(None) if it["output_ref"] == "Item.BAMBOO_TOOLBOX"]
        fc.enumerate_craftable_items = lambda sel: (orig(None) if sel is None else tb)
        try:
            res = fc.run_fastest_craft("sid", {"x"}, cfg, {}, with_details=True,
                                       db=None, log=_nolog)
        finally:
            fc.enumerate_craftable_items = orig
        gks = set(res.get("gather_scope_keys") or [])
        self.assertTrue(gks, "run_fastest_craft must expose gather_scope_keys")
        tree_keys = set()
        for it in res["items"]:
            for by_q in (it.get("details") or {}).values():
                for cell in (by_q or {}).values():
                    if isinstance(cell, dict):
                        for k in (cell.get("subtree_scope_keys") or []):
                            if isinstance(k, str) and k.startswith("target_items::"):
                                tree_keys.add(k)
        self.assertTrue(tree_keys <= gks,
                        f"gather_scope_keys must be a superset; missing={tree_keys - gks}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
