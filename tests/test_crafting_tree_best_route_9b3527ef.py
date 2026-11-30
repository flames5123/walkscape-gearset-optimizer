"""
Bug 9b3527ef: "When optimising for spectral handwear, the auto-choose-best
activity selector for sourcing ectoplasm picks mining+smithing (Smelt into
ectoplasm), but woodcutting+carpentry (Cut into ectoplasm) has lower total
steps. The auto selector chose the wrong route."

Root cause: a Best(auto) source node only ever had children built for the
ONE underlying source chosen by the gear-independent `_pick_best_underlying_source`
heuristic (`_estimate_item_base_cost`, which ignores the character's gear and
skills). The gear-aware optimize pass then only re-scored that single
pre-picked route, so a route that is cheaper *with the user's actual gear*
could never win.

Fix A re-optimizes each candidate route's subtree and keeps the lowest
optimized steps/item. The full gear-aware comparison lives in
`_run_crafting_tree_optimization` (needs the optimizer subprocess and is
exercised manually / in integration). This test guards the two pure helpers
that drive that orchestration:

  - `route_candidates`  -- must surface the distinct, user-usable routes
    (the bug was that the alternative route was never considered).
  - `descendant_ids`    -- used to splice a winning subtree in/out.

and the build-level invariant that the ectoplasm node under spectral handwear
is route-ambiguous and that BOTH the heuristic pick (Smelt) and the cheaper
route (Cut) are among the candidates the resolver will evaluate.

If this test fails, the route-resolution helpers in ui/crafting_tree.py have
regressed and the gear-aware Best(auto) fix is no longer wired correctly.
"""
from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from ui.crafting_tree import (  # noqa: E402
    _load_game_data,
    build_crafting_tree,
    route_candidates,
    descendant_ids,
    _best_auto_children_ambiguous,
)


def test_descendant_ids_walks_full_subtree():
    nodes = [
        {"node_id": "root", "parent_id": None},
        {"node_id": "a", "parent_id": "root"},
        {"node_id": "b", "parent_id": "root"},
        {"node_id": "a1", "parent_id": "a"},
        {"node_id": "a1x", "parent_id": "a1"},
        {"node_id": "orphan", "parent_id": "elsewhere"},
    ]
    assert descendant_ids(nodes, "root") == {"a", "b", "a1", "a1x"}
    assert descendant_ids(nodes, "a") == {"a1", "a1x"}
    assert descendant_ids(nodes, "a1x") == set()  # leaf


def test_route_candidates_filters_and_dedupes():
    sources = [
        {"type": "best", "source_id": "__best__"},
        {"type": "bank", "source_id": "__bank__"},
        {"type": "recipe", "source_id": "R", "material_group_index": 0},
        {"type": "recipe", "source_id": "R", "material_group_index": 1},
        {"type": "recipe", "source_id": "R", "material_group_index": -1},  # group "Best(auto)"
        {"type": "activity", "source_id": "A"},
        {"type": "recipe", "source_id": "Spoiled", "is_spoiler": True},
        {"type": "shop", "source_id": "S"},
    ]
    cands = route_candidates(sources, skip_shops=True)
    keys = [(c["type"], c["source_id"]) for c in cands]
    # best/bank/spoiler/shop dropped; the multi-group recipe R collapses to ONE
    # candidate, preferring the material_group_index == -1 entry.
    assert keys == [("recipe", "R"), ("activity", "A")]
    r = next(c for c in cands if c["source_id"] == "R")
    assert r["material_group_index"] == -1
    # shops included when not skipping
    assert ("shop", "S") in [(c["type"], c["source_id"])
                             for c in route_candidates(sources, skip_shops=False)]


def test_spectral_handwear_ectoplasm_is_route_ambiguous():
    """The reported scenario: the ectoplasm Best(auto) node must be ambiguous
    and surface BOTH the cheaper Cut route and the heuristic Smelt route so the
    gear-aware resolver can compare them."""
    gd = _load_game_data()
    nodes = build_crafting_tree("Item.SPECTRAL_HANDWEAR", gd, session_data=None,
                                spoiler_protection=False)
    ecto = next((n for n in nodes
                 if n.get("item_id") == "Material.ECTOPLASM"
                 and n.get("source_type") == "best"), None)
    assert ecto is not None, "expected a Best(auto) ectoplasm node in the tree"
    assert _best_auto_children_ambiguous(ecto.get("available_sources") or [])

    cand_ids = {c.get("source_id") for c in route_candidates(ecto.get("available_sources") or [])}
    assert "Cut into ectoplasm" in cand_ids   # woodcutting + carpentry route
    assert "Smelt into ectoplasm" in cand_ids  # mining + smithing route (old heuristic pick)
