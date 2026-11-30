#!/usr/bin/env python3
"""Auto-expansion + material quality-collapse (user 2026-10-09).

Selecting a craftable also surfaces its intermediate CRAFTED inputs (a toolbox's
planks) as their own output rows. Quality-inert outputs (materials/consumables)
collapse their 6-quality loop to a single Normal solve per variant, so the solve
budget for 2 toolboxes + their 2 planks is 2×11 + 2×2 = 26 visible cells.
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
           "fishing", "mining", "woodcutting", "agility", "trinketry", "carpentry")
_CFG = {
    "name": "AX", "game_version": "1.0", "steps": 10_000_000,
    "achievement_points": 400, "coins": 1_000_000,
    "skills": {s: 99 for s in _SKILLS},
    "owned_items": [], "item_qualities": {}, "pets": [],
    "reputation": {}, "region_unlocks": [], "collectibles": [],
}


class TestVisibleCellCount(unittest.TestCase):
    def test_item_is_eleven(self):
        # 6 normal + 5 fine (fine@Normal dropped).
        self.assertEqual(fc._visible_cell_count("Item.BAMBOO_TOOLBOX"),
                         2 * len(fc.QUALITIES) - 1)
        self.assertEqual(fc._visible_cell_count("Item.BAMBOO_TOOLBOX"), 11)

    def test_material_is_two(self):
        self.assertEqual(fc._visible_cell_count("Material.BAMBOO_PLANK"),
                         len(fc.VARIANTS))
        self.assertEqual(fc._visible_cell_count("Material.BAMBOO_PLANK"), 2)


class TestIntermediateCraftedRefs(unittest.TestCase):
    def test_toolbox_pulls_in_a_plank(self):
        refs = fc.intermediate_crafted_refs({"Item.BAMBOO_TOOLBOX"})
        # Every intermediate is itself craftable and is NOT the seed.
        self.assertNotIn("Item.BAMBOO_TOOLBOX", refs)
        self.assertTrue(refs, "toolbox should pull in at least one crafted input")
        # Its crafted input is a plank (a Material recipe output).
        self.assertTrue(any("PLANK" in r.upper() for r in refs),
                        f"expected a plank among {refs}")

    def test_raw_material_has_no_crafted_inputs(self):
        # A plank's inputs are raw logs (gathered, not crafted) -> empty set.
        refs = fc.intermediate_crafted_refs({"Material.BAMBOO_PLANK"})
        self.assertEqual(refs, set())

    def test_gatherable_base_material_excluded(self):
        # Wood scrap is a plank's deeper input (consumed by the "(Scrap)" plank
        # route), not a DIRECT input of a toolbox — and it's a gatherable base
        # material (in Fastest Target Items). One-level expansion yields the two
        # planks (direct toolbox inputs) and never surfaces wood scrap.
        both = fc.intermediate_crafted_refs({"Item.BAMBOO_TOOLBOX", "Item.PINE_TOOLBOX"})
        self.assertNotIn("Material.WOOD_SCRAP", both)
        self.assertIn("Material.BAMBOO_PLANK", both)
        self.assertIn("Material.PINE_PLANK", both)


class TestMaterialQualityCollapse(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.plank = fc.solve_item_all_qualities(
            "Material.BAMBOO_PLANK", _CFG, {}, log=lambda *a, **k: None,
            with_details=True)

    def test_only_normal_cell_present(self):
        for v in fc.VARIANTS:
            self.assertEqual(set(self.plank["variants"][v].keys()),
                             {fc.QUALITIES[0]}, v)
            self.assertIsNotNone(self.plank["variants"][v][fc.QUALITIES[0]], v)

    def test_headline_only_normal(self):
        self.assertIsNotNone(self.plank["headline"]["Normal"])
        for q in fc.QUALITIES[1:]:
            self.assertIsNone(self.plank["headline"][q], q)

    def test_quality_invariant_justifies_collapse(self):
        """The collapse is only valid because a material solves identically at
        every quality (the solver's quality axis is gated on Item.* roots)."""
        from ui.crafting_tree import _load_game_data
        gd = _load_game_data()
        normal, _ = fc._solve_cell_full("Material.BAMBOO_PLANK", "normal",
                                        "Normal", _CFG, {}, gd,
                                        lambda *a, **k: None, False)
        eternal, _ = fc._solve_cell_full("Material.BAMBOO_PLANK", "normal",
                                         "Eternal", _CFG, {}, gd,
                                         lambda *a, **k: None, False)
        self.assertIsNotNone(normal)
        self.assertAlmostEqual(normal, eternal, places=6)


class TestRunAutoExpands(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tax = fc.fastest_craft_taxonomy()
        chip = next((c["id"] for g in tax["groups"] for c in g["chips"]
                     if "toolbox" in c["id"].lower() or c["label"] == "Toolboxes"),
                    None)
        assert chip, "no toolbox chip in taxonomy"
        cls.calls = []
        cls.res = fc.run_fastest_craft(
            "ax", {chip}, _CFG, {}, max_items=1,  # 1 toolbox + its planks
            progress=lambda d, t: cls.calls.append((d, t)),
            log=lambda *a, **k: None)

    def test_plank_row_auto_added(self):
        refs = {it["output_ref"] for it in self.res["items"]}
        self.assertTrue(any(r.startswith("Item.") for r in refs), refs)
        self.assertTrue(any(r.startswith("Material.") for r in refs),
                        f"a crafted-input material row should be auto-added: {refs}")
        self.assertGreaterEqual(self.res["count"], 2)

    def test_progress_total_is_visible_cells(self):
        expected = sum(fc._visible_cell_count(it["output_ref"])
                       for it in self.res["items"])
        self.assertTrue(self.calls)
        self.assertEqual(self.calls[-1], (expected, expected))

    def test_materials_quality_inert_in_payload(self):
        from ui.fastest_craft import group_results_for_ui
        rows = []
        for it in self.res["items"]:
            for v, qmap in it["variants"].items():
                for q, cell in qmap.items():
                    if cell is None:
                        continue
                    rows.append({"item_ref": it["output_ref"], "variant": v,
                                 "quality": q, "total_steps_per_craft": cell,
                                 "with_banked_steps": cell})
        ui = group_results_for_ui(rows)
        for ref, payload in ui.items():
            if ref.startswith("Material."):
                self.assertFalse(payload["quality_bearing"], ref)


if __name__ == "__main__":
    unittest.main(verbosity=2)
