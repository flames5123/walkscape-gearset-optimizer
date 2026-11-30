"""Feature: "Skip Chests (auto)" + shop-preferred forced fallback.

New crafting-tree global settings:
  - skip_chests (default ON): the auto route resolver drops chest routes, the
    same way skip_shops drops shop routes.
  - fast_chests: chest-source nodes optimize with the fast greedy pass (tested
    at the optimizer layer, not here).

The tricky requirement is the FORCED FALLBACK: some materials are only
reachable via a chest and/or a shop. Those can't be left unresolved, so
route_candidates()/_pick_best_underlying_source() fall back to the skipped
source, PREFERRING SHOP over CHEST. calculate_tree() then flags the node with
a source_warning. These pure helpers are what this test guards.
"""
from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from ui.crafting_tree import (  # noqa: E402
    route_candidates,
    _pick_best_underlying_source,
)


def _keys(cands):
    return [(c["type"], c["source_id"]) for c in cands]


# --------------------------------------------------------------------------
# route_candidates: skip_chests filtering
# --------------------------------------------------------------------------

def test_skip_chests_drops_chest_routes_but_keeps_direct():
    sources = [
        {"type": "activity", "source_id": "A"},
        {"type": "chest", "source_id": "GemPouch", "chest_source": "best"},
    ]
    # skip_chests ON -> chest dropped, direct activity kept.
    assert _keys(route_candidates(sources, skip_shops=True, skip_chests=True)) == [("activity", "A")]
    # skip_chests OFF -> chest included.
    assert ("chest", "GemPouch") in _keys(
        route_candidates(sources, skip_shops=True, skip_chests=False)
    )


def test_skip_chests_default_is_on():
    """route_candidates defaults skip_chests=True (mirrors skip_shops)."""
    sources = [
        {"type": "recipe", "source_id": "R"},
        {"type": "chest", "source_id": "C", "chest_source": "best"},
    ]
    # Not passing skip_chests -> defaults ON -> chest dropped.
    assert _keys(route_candidates(sources, skip_shops=True)) == [("recipe", "R")]


# --------------------------------------------------------------------------
# route_candidates: forced fallback (shop preferred over chest)
# --------------------------------------------------------------------------

def test_forced_fallback_prefers_shop_over_chest():
    """Item only from chest + shop, BOTH skipped -> fall back to SHOP."""
    sources = [
        {"type": "shop", "source_id": "S"},
        {"type": "chest", "source_id": "C", "chest_source": "best"},
    ]
    cands = route_candidates(sources, skip_shops=True, skip_chests=True)
    assert _keys(cands) == [("shop", "S")], "shop must win the forced fallback"


def test_forced_fallback_chest_only():
    """Item only from a chest, skip_chests on -> fall back to the chest."""
    sources = [{"type": "chest", "source_id": "C", "chest_source": "best"}]
    cands = route_candidates(sources, skip_shops=True, skip_chests=True)
    assert _keys(cands) == [("chest", "C")]


def test_forced_fallback_shop_only():
    """Item only from a shop, skip_shops on -> fall back to the shop."""
    sources = [{"type": "shop", "source_id": "S"}]
    cands = route_candidates(sources, skip_shops=True, skip_chests=True)
    assert _keys(cands) == [("shop", "S")]


def test_no_forced_fallback_when_direct_source_exists():
    """A recipe/activity source means no fallback and no warning path."""
    sources = [
        {"type": "recipe", "source_id": "R"},
        {"type": "shop", "source_id": "S"},
        {"type": "chest", "source_id": "C", "chest_source": "best"},
    ]
    assert _keys(route_candidates(sources, skip_shops=True, skip_chests=True)) == [("recipe", "R")]


def test_bank_only_item_has_no_candidates():
    """Owned/bank-only item -> no real candidates, no forced fallback."""
    sources = [{"type": "bank", "source_id": "__bank__"}]
    assert route_candidates(sources, skip_shops=True, skip_chests=True) == []


# --------------------------------------------------------------------------
# _pick_best_underlying_source: build-time shop-over-chest preference
# --------------------------------------------------------------------------

def test_pick_best_prefers_shop_over_inf_cost_chest():
    """When the only scorable candidate is a chest (inf cost) and a shop also
    exists, the build-time picker prefers the shop -- matching route_candidates'
    forced shop-over-chest fallback so the displayed tree and optimizer agree."""
    game_data = {"recipes": {}, "activities": {}}
    sources = [
        {"type": "chest", "source_id": "C", "chest_source": "best"},
        {"type": "shop", "source_id": "S"},
    ]
    picked = _pick_best_underlying_source(sources, game_data, target_item_ref="Item.X")
    assert picked is not None
    assert picked["type"] == "shop"


def test_pick_best_chest_only_returns_chest():
    game_data = {"recipes": {}, "activities": {}}
    sources = [{"type": "chest", "source_id": "C", "chest_source": "best"}]
    picked = _pick_best_underlying_source(sources, game_data, target_item_ref="Item.X")
    assert picked is not None
    assert picked["type"] == "chest"
