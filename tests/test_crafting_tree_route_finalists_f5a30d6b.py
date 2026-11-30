"""
Bug f5a30d6b: "Crafting tree optimization always times out now for various
recipes."

Root cause: the gear-aware Best(auto) route resolution (bug 9b3527ef) ran a
FULL deep gear optimize for EVERY candidate route of EVERY ambiguous Best(auto)
node, then a main pass on top. On trees with several multi-route material nodes
(e.g. a spectral-sickle tree whose ectoplasm node can be Smelt or Cut) the
optimize blew past the client's 120s poll budget and surfaced as a timeout.

Fix: rank routes with a CHEAP gear-aware estimate first, then run the FULL
optimize only on the best route plus any route within 10% of it on the cheap
estimate (`_select_route_finalists`), and pick the winner by full steps/item.
This keeps the gear-aware route choice (9b3527ef) and the final gear quality
while removing the redundant full optimizations.

This test guards the pure within-10% selection rule. The full orchestration in
`optimize_crafting_tree` needs the optimizer subprocess and is exercised in
integration / manually against the reporter's tree.
"""
from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from ui.crafting_tree_optimize import _select_route_finalists  # noqa: E402

INF = float("inf")


def test_clear_winner_returns_single_finalist():
    # Smelt 21.7 vs Cut 19.2 -> Smelt is ~13% worse, outside the 10% band, so
    # only the cheaper Cut route gets a full optimize. (The reported ectoplasm
    # case: the cheap rank alone should already isolate the right route.)
    cheap = [(21.7, "Smelt"), (19.2, "Cut")]
    assert _select_route_finalists(cheap, band=1.10) == ["Cut"]


def test_near_tie_keeps_both_for_full_optimize():
    # Within 10% (19.2 vs 20.5 -> +6.8%): both are finalists so a full optimize
    # decides the winner, protecting route correctness on close calls.
    cheap = [(20.5, "Smelt"), (19.2, "Cut")]
    assert _select_route_finalists(cheap, band=1.10) == ["Smelt", "Cut"]


def test_exact_band_edge_is_inclusive():
    # Exactly +10% is kept (<= best * 1.10).
    cheap = [(10.0, "A"), (11.0, "B"), (11.01, "C")]
    assert _select_route_finalists(cheap, band=1.10) == ["A", "B"]


def test_input_order_preserved():
    cheap = [(19.2, "Cut"), (20.0, "Smelt"), (19.5, "Forge")]
    # best = 19.2; band 19.2*1.10 = 21.12 -> all three within band, original order
    assert _select_route_finalists(cheap, band=1.10) == ["Cut", "Smelt", "Forge"]


def test_non_finite_estimates_dropped():
    cheap = [(INF, "Failed"), (None, "AlsoFailed"), (19.2, "Cut")]
    assert _select_route_finalists(cheap, band=1.10) == ["Cut"]


def test_all_non_finite_returns_empty():
    cheap = [(INF, "A"), (None, "B")]
    assert _select_route_finalists(cheap, band=1.10) == []


def test_empty_returns_empty():
    assert _select_route_finalists([], band=1.10) == []
