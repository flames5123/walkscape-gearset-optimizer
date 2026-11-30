"""
Bug d9272bd4 (final layer): after the route-resolution and serialization fixes,
the crafting tree surfaced an "optimization error" in the logs:

    LP fallback: ... error=action vector error: maximum recursion depth exceeded

Root cause: `extract_node_action_vector` resolves a Best(auto) node by
enumerating its non-shop candidates. A shop-only Best(auto) node under
skip_shops (e.g. Simple wrench) has NO non-shop candidate, so it hits the
fallback that recurses on `underlying_source_type`. For that node the
underlying was the degenerate 'best' / '__best__', so the recursive call
re-entered the exact same 'best' branch forever -> RecursionError, which
aborts the whole LP solve (it falls back to the non-LP path and logs an error
the user sees).

Fix: the fallback only recurses into a CONCRETE underlying source; a 'best' /
'__best__' underlying is treated as bank-like (owned/free — a shop-only item
is bought, not farmed).

This test guards the pure resolver against that recursion.
"""
from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from ui import crafting_tree as CT  # noqa: E402


def test_shop_only_best_node_does_not_recurse_in_action_vector():
    gd = CT._load_game_data()
    # A Best(auto) node whose only real sources are shops, with a degenerate
    # 'best' underlying — the exact shape that recursed forever.
    node = {
        "node_id": "wrench",
        "item_id": "Item.SIMPLE_WRENCH",
        "source_type": "best",
        "underlying_source_type": "best",
        "underlying_source_id": "__best__",
        "available_sources": [
            {"type": "best", "source_id": "__best__"},
            {"type": "bank"},
            {"type": "shop", "source_id": "Northstar Mercantile"},
            {"type": "shop", "source_id": "Tool Market Stall"},
        ],
    }
    # Must NOT raise RecursionError (or any exception) under skip_shops.
    vec = CT.extract_node_action_vector(node, gd, None, {"skip_shops": True})
    # With no farmable source it resolves to a bank-like (owned/free) node.
    assert vec["source_type"] == "bank"
    assert vec["cost"] == 0.0


def test_best_node_with_concrete_underlying_still_resolves():
    """Guard the fix didn't break the normal case: a Best(auto) node with a
    concrete recipe/activity underlying must still resolve through it (not be
    forced bank-like)."""
    gd = CT._load_game_data()
    # KELP has a real activity source (Kelp foraging); it must resolve to it.
    node = {
        "node_id": "kelp",
        "item_id": "Material.KELP",
        "source_type": "best",
        "available_sources": [
            {"type": "best", "source_id": "__best__"},
            {"type": "bank"},
            {"type": "activity", "source_id": "Kelp foraging"},
        ],
    }
    vec = CT.extract_node_action_vector(node, gd, None, {"skip_shops": True})
    assert vec["source_type"] == "activity"
    assert vec["cost"] > 0
