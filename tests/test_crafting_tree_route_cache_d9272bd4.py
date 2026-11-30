"""
Bug d9272bd4: "Why time out still?" — the crafting-tree optimize kept running
and timing out on mobile (in-browser Pyodide). The reported tree
(Hydrilium wrench @ Excellent) contains the SAME Best(auto) material,
`Material.KELP`, at two different depths, each with 15 candidate routes
(1 activity + 14 chests). Route resolution used to run the full Phase-1
candidate ranking for EACH node independently, so the identical KELP nodes
cost 2×15 route trials. On the in-browser path every trial is a real per-node
optimize, and this fan-out blew past the 120s poll budget.

Fix (cross-node route cache): resolve an identical Best(auto) node once and
reuse the winning route for later identical nodes, which only re-runs a single
full optimize for the known winner instead of ranking all candidates again.

This test drives the shared core (`optimize_crafting_tree`) on the reported
snapshot's tree with a fake, counting node_executor (no real optimization —
we only care about HOW MANY times route resolution invokes the per-node
optimizer). It asserts:

  * the total per-node optimize invocations are bounded well below the
    pre-fix count (the pre-fix code makes 38 calls for this tree; the fix
    brings it to ~24), and
  * both `Material.KELP` Best(auto) nodes resolve to the SAME underlying
    source (the cache reuse is correct, not just fewer calls).

If this regresses, the cross-node route cache in
ui/crafting_tree_optimize.py has broken and mobile trees with repeated
Best(auto) materials will time out again.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

FIXTURE = REPO_ROOT / "tests" / "fixtures" / "crafting_tree_route_timeout_d9272bd4.json"

from ui.crafting_tree_optimize import optimize_crafting_tree  # noqa: E402


class _FakeResult:
    returncode = 0
    stderr = ""

    def __init__(self, stdout):
        self.stdout = stdout


def _make_counting_executor(calls):
    """Return a node_executor that records each invocation and returns a
    minimal valid optimizer result (steps_per_item is constant — route ranking
    outcome is irrelevant to the invocation-count invariant we assert)."""
    def _executor(request_data):
        calls.append({
            "source_type": request_data.get("node_source_type"),
            "activity_id": request_data.get("node_activity_id"),
            "recipe_id": request_data.get("node_recipe_id"),
            "fast_rank": request_data.get("fast_rank"),
        })
        payload = {
            "success": True,
            "gearset_export": "",
            "stats": {"work_efficiency": 0.0, "double_rewards": 0.0, "quality_outcome": 0},
            "metrics": {"steps_per_item": 1000.0, "total_steps": 1000.0},
            "items": {},
        }
        return _FakeResult(json.dumps(payload))
    return _executor


def _run(nodes, global_settings, character_config, ui_config):
    calls = []
    task = {"completed_nodes": [], "pending": 0, "total": 0}
    optimize_crafting_tree(
        "test-session", nodes, global_settings, character_config, ui_config, task,
        node_executor=_make_counting_executor(calls), log=lambda *a, **k: None,
    )
    return calls, task


def test_cross_node_route_cache_bounds_trial_count_and_dedupes():
    fixture = json.loads(FIXTURE.read_text())
    ct = fixture["crafting_tree"]
    nodes = ct["nodes"]
    global_settings = ct["global_settings"]
    character_config = fixture["character_config"]
    ui_config = {"crafting_tree": ct}

    # Sanity: the reproducing tree really does have two identical KELP
    # Best(auto) nodes, each with many candidate routes — otherwise this test
    # isn't exercising the fan-out it guards.
    kelp_best = [n for n in nodes
                 if n.get("item_id") == "Material.KELP"
                 and n.get("source_type") == "best"]
    assert len(kelp_best) == 2, "fixture should have two KELP Best(auto) nodes"

    calls, task = _run(nodes, global_settings, character_config, ui_config)

    # The pre-fix code makes 38 per-node optimize calls for this tree. Three
    # fixes bring it to ~11: the cross-node cache skips the 2nd KELP node's
    # ranking, and the candidate cap stops trialing the 14 chest "sources" for
    # each KELP node (a raw material is farmed from its activity, not chests).
    # Guard with a bound that FAILS on the pre-fix count and on cache-only (24).
    assert len(calls) <= 14, (
        f"route-trial fan-out not bounded: {len(calls)} per-node optimize calls "
        f"(pre-fix 38; cache-only 24; cache+cap should be ~11)"
    )

    # Correctness: both KELP nodes must resolve to the SAME underlying source —
    # the cache reused the first node's winning route for the second.
    kelp_after = [n for n in task.get("final_nodes", nodes)
                  if n.get("item_id") == "Material.KELP"
                  and n.get("source_type") == "best"]
    assert len(kelp_after) == 2
    underlyings = {(n.get("underlying_source_type"), n.get("underlying_source_id"))
                   for n in kelp_after}
    assert len(underlyings) == 1, (
        f"identical KELP nodes resolved to different routes: {underlyings}"
    )
    # And they must resolve to a DIRECT source (activity/recipe), never a chest
    # — a raw material is best farmed from its activity, and the chest fan-out
    # is exactly what caused the timeout.
    assert all(n.get("underlying_source_type") in ("activity", "recipe")
               for n in kelp_after), (
        f"KELP resolved to a non-direct source: {underlyings}"
    )
    assert all(n.get("underlying_source_id") for n in kelp_after)


def test_run_local_handshake_routes_ambiguous_tree_to_server():
    """Fix B: the run_local handshake must detect route-ambiguous Best(auto)
    nodes and route them to the native server path (route resolution can't
    finish in Pyodide on mobile). A tree with no route ambiguity still runs
    fully local."""
    import ui.app as app
    fixture = json.loads(FIXTURE.read_text())
    ct = fixture["crafting_tree"]
    nodes = ct["nodes"]
    global_settings = ct["global_settings"]

    # The reported tree has ambiguous KELP Best(auto) nodes → must go server-side.
    assert app._crafting_tree_has_ambiguous_best_nodes(nodes, global_settings) is True

    # Strip the Best(auto) nodes → no ambiguity → stays on the local path.
    no_best = [n for n in nodes if n.get("source_type") != "best"]
    assert app._crafting_tree_has_ambiguous_best_nodes(no_best, global_settings) is False

    # node_ids scoping: a scope that excludes the ambiguous nodes stays local.
    non_best_ids = [n["node_id"] for n in no_best]
    assert app._crafting_tree_has_ambiguous_best_nodes(
        nodes, global_settings, node_ids=non_best_ids) is False


# The 5ada5cbc snapshot (skip_shops=True) leaves a shop-only Best(auto) node
# (Simple wrench) unresolvable, so its steps_per_item is inf. That inf reached
# the /crafting-tree/optimize-status completion response, and FastAPI's JSON
# encoder rejects out-of-range floats ("Out of range float values are not JSON
# compliant"). The failure happens during response serialization — after the
# endpoint's try/except — so the completion poll 500s on every tick and the
# client hangs forever ("optimization never finishes", bug d9272bd4).
INF_FIXTURE = REPO_ROOT / "tests" / "fixtures" / "crafting_tree_status_inf_5ada5cbc.json"


def test_optimize_status_response_survives_inf_node_metrics():
    from ui.crafting_tree import _sanitize_for_json
    fixture = json.loads(INF_FIXTURE.read_text())
    ct = fixture["crafting_tree"]
    calls, task = _run(ct["nodes"], ct["global_settings"],
                       fixture["character_config"], {"crafting_tree": ct})

    # Build the same response shape the optimize-status endpoint returns.
    resp = {
        "status": task.get("status"),
        "completed_nodes": task.get("completed_nodes", []),
        "pending": task.get("pending", 0),
        "total": task.get("total", 0),
        "nodes": task.get("final_nodes"),
    }

    # The "Skip Shops (auto)" forced-fallback feature ([AI][feat:crafttree-
    # skip-chests]) now RESOLVES the shop-only Simple wrench node instead of
    # leaving its steps_per_item at inf — it emits a source_warning and treats
    # the item as shop-sourced. So this fixture no longer produces an ORGANIC
    # inf, and its response is already JSON-compliant on its own.
    json.dumps(resp, allow_nan=False)  # must not raise

    # Confirm the fixture now exercises the forced-source path (this is WHY the
    # organic inf disappeared): the Simple wrench node carries a source_warning.
    final_nodes = task.get("final_nodes") or []
    wrench_warns = [
        (n.get("gear_config") or {}).get("source_warning")
        for n in final_nodes
        if "simple_wrench" in str(n.get("item_id", "")).lower()
    ]
    assert any(w and "shop" in w.lower() for w in wrench_warns), (
        "shop-only Simple wrench should now carry a Skip-Shops source_warning"
    )

    # The sanitizer is still used by the endpoint for any OTHER inf/nan (e.g. a
    # nan from a degenerate metric). Guard that it remains robust by poisoning
    # the response with a synthetic inf/nan and confirming it's neutralized.
    poisoned = dict(resp)
    poisoned["completed_nodes"] = list(resp["completed_nodes"]) + [{
        "node_id": "synthetic-inf",
        "metrics": {"steps_per_item": float("inf"), "self_steps": float("nan")},
    }]
    raised = False
    try:
        json.dumps(poisoned, allow_nan=False)
    except ValueError:
        raised = True
    assert raised, "synthetic inf/nan must make the raw response non-JSON-compliant"
    # The fix: sanitizing the response (what the endpoint now does) makes it
    # JSON-compliant so the completion poll returns 200 instead of 500.
    json.dumps(_sanitize_for_json(poisoned), allow_nan=False)  # must not raise


def test_optimize_status_endpoint_sanitizes_response():
    """Guard that the endpoint itself routes its response through the sanitizer
    (not just that the sanitizer exists)."""
    import inspect
    import ui.app as app
    src = inspect.getsource(app.crafting_tree_optimize_status)
    assert "_sanitize_for_json(resp)" in src, (
        "optimize-status endpoint must sanitize its response or inf/nan metrics "
        "will 500 the completion poll (bug d9272bd4)"
    )


def test_main_pass_skips_unresolved_best_node():
    """A shop-only Best(auto) node under skip_shops (Simple wrench) never
    resolves to a concrete source — its underlying_source_type stays 'best'.
    The main optimize pass must SKIP it, not send source_type=best to the
    per-node worker (which fails 'Invalid crafting_tree_node config:
    source_type=best' and surfaces as an optimization error, bug d9272bd4)."""
    fixture = json.loads(INF_FIXTURE.read_text())  # 5ada5cbc: skip_shops=True
    ct = fixture["crafting_tree"]
    assert ct["global_settings"].get("skip_shops") is True

    calls, task = _run(ct["nodes"], ct["global_settings"],
                       fixture["character_config"], {"crafting_tree": ct})

    # No per-node optimize request may carry the unresolved 'best' source type.
    best_calls = [c for c in calls if c.get("source_type") == "best"]
    assert not best_calls, f"main pass sent {len(best_calls)} best-node(s) to the worker"

    # And no node should have completed with an error.
    errored = [c for c in task.get("completed_nodes", []) if c.get("error")]
    assert not errored, f"completed nodes with errors: {[e.get('error') for e in errored]}"

