"""
Smoke/regression test for the crafting-tree route-resolution loop
(bug f5a30d6b).

The route loop in `optimize_crafting_tree` (cheap-rank -> within-10% finalists
-> full optimize -> splice) is otherwise only exercised via the real optimizer
subprocess, so a structural bug in it (e.g. a NameError) can ship undetected.
This drives the loop end-to-end with a STUB executor (no real optimization) on
a real built tree that has an ambiguous Best(auto) ectoplasm node, and asserts
it runs to completion without raising and leaves the tree intact.

It does NOT assert which route wins (that needs the real gear optimizer) — its
job is to guard the loop's control flow.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from ui.crafting_tree import _load_game_data, build_crafting_tree  # noqa: E402
from ui.crafting_tree_optimize import optimize_crafting_tree  # noqa: E402


class _StubResult:
    """Mimics subprocess.CompletedProcess for the injected node_executor."""
    def __init__(self):
        self.returncode = 0
        self.stdout = json.dumps({
            "success": True,
            "gearset_export": "",
            "stats": {},
            "metrics": {},
            "items": {},
        })
        self.stderr = ""


def test_route_loop_runs_without_error_on_ambiguous_tree():
    gd = _load_game_data()
    nodes = build_crafting_tree("Item.SPECTRAL_HANDWEAR", gd, session_data=None,
                                spoiler_protection=False)
    # Sanity: the tree must contain the ambiguous Best(auto) ectoplasm node so
    # the route-resolution loop actually executes.
    assert any(n.get("item_id") == "Material.ECTOPLASM" and n.get("source_type") == "best"
               for n in nodes), "expected a Best(auto) ectoplasm node"

    calls = {"n": 0}

    def _stub_executor(request_data):
        calls["n"] += 1
        return _StubResult()

    task = {"completed_nodes": [], "pending": 0, "total": 0,
            "final_nodes": [], "status": "running"}

    # Must not raise (this is what would have caught the NameError regression).
    optimize_crafting_tree(
        "test-session", nodes, {}, None, {}, task,
        node_ids=None, depth_optimize=False,
        node_executor=_stub_executor, log=lambda *a, **k: None,
    )

    # The loop ran the executor at least once and didn't corrupt the tree.
    assert calls["n"] > 0
    assert isinstance(nodes, list) and nodes
    assert any(n.get("item_id") == "Material.ECTOPLASM" for n in nodes)
