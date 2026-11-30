#!/usr/bin/env python3
"""Regression test for report 65a22653 (exact optimizer route feasibility).

The EXACT crafting-tree route resolver (_resolve_best_routes_exact in
ui/crafting_tree_exact_driver.py) picked the lowest-cum candidate route but
never excluded routes the character CAN'T actually perform by skill level —
its leaf optimizer only filters tool keyword-level requirements. So for a
character who is only leveled for one route, the exact optimizer would pick a
cheaper-looking but infeasible recipe route instead of the sole feasible one.

Concretely: target Material.ECTOPLASM with a character who has Agility 58 but
Fishing 45 / Hunting 52 and owns no WC50/Mining50 hatchet/pickaxe. Every recipe
route is infeasible (Cut needs a WC50 hatchet, Smelt a Mining50 pickaxe, Cook
needs Fishing 55, Weave needs Hunting 55). Only "Ghost tag" (Agility 55, no
tool) is doable. The exact resolver must choose Ghost tag.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import util.walkscape_constants  # noqa: F401,E402  (bootstraps circular imports)
from ui.crafting_tree import build_crafting_tree  # noqa: E402
from ui.crafting_tree_exact_driver import optimize_tree_exact  # noqa: E402


def _infeasible_character():
    # Only Ghost tag (Agility 55) is doable; all four recipe routes are gated
    # out (tool tier for Cut/Smelt, skill level for Cook/Weave).
    return {
        "name": "Tester",
        "skills": {
            "agility": 58,
            "fishing": 45,
            "hunting": 52,
            "cooking": 55,
            "smithing": 55,
            "tailoring": 55,
            "carpentry": 55,
            "woodcutting": 57,
            "mining": 58,
        },
        # No WC50/Mining50 tools owned -> Cut/Smelt infeasible either way.
        "owned_items": ["tarsilium_hatchet", "tarsilium_pickaxe"],
    }


def test_exact_picks_only_feasible_route_ghost_tag():
    sd = _infeasible_character()
    gs = {
        "target_quality": "Perfect", "skip_shops": True, "skip_chests": True,
        "spoiler_protection": False, "use_fine": False,
        "optimize_pets": False, "optimize_consumables": False, "exact_tree": True,
    }
    nodes = build_crafting_tree("Material.ECTOPLASM", None, sd, False)
    optimize_tree_exact("test", nodes, gs, sd, {}, node_budget=40000, log=None)
    root = [n for n in nodes if n.get("depth") == 0][0]
    chosen = root.get("underlying_source_id") or root.get("source_id")
    assert chosen == "Ghost tag", (
        f"exact resolver must pick the only feasible route (Ghost tag), got {chosen!r}"
    )


if __name__ == "__main__":
    test_exact_picks_only_feasible_route_ghost_tag()
    print("all tests passed")
