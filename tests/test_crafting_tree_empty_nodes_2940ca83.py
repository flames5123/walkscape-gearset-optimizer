"""Regression test for bug report 2940ca83-8689-4ebc-b61b-de1e187ba32b.

User opened the crafting tree, the recipe picker auto-opened but the picker
init had a timing race (loadRecipes() XHR vs the 100ms auto-open setTimeout).
The user picked a recipe but selectRecipe was still bound to the prototype
column3-update method, so loadTree() never fired and the tree stayed empty
(nodes=[]).

Then every "Calculate & Optimize All" click POSTed nodes=[] to
/api/crafting-tree/calculate, which raised 400 "nodes is required" — the
frontend caught this and showed a generic "Failed to calculate crafting tree"
toast. The user reported "It says 'failed to optimize crafting tree'. I tried
switching options but i cant get it work."

The frontend now guards against the empty-tree case (skips the API call
entirely and shows "Add a goal to your tree first."). This test guards the
backend half: the API should treat empty `nodes` as a valid empty state and
return an empty result, NOT a 400. That way any future frontend regression
that re-introduces an empty-nodes POST won't surface as a confusing error
toast.
"""

import pytest


def _get_test_client():
    """Lazy-import TestClient + app so the test is skipped on environments
    where the FastAPI app can't be loaded (e.g. missing optional deps)."""
    from fastapi.testclient import TestClient
    try:
        from ui.app import app
    except Exception as e:  # pragma: no cover - environment-dependent
        pytest.skip(f"Cannot import ui.app: {e}")
    return TestClient(app)


def test_calculate_with_empty_nodes_returns_200_empty_result():
    """POST /api/crafting-tree/calculate with nodes=[] must return 200 with
    an empty result, not 400. Empty tree (no goal selected yet) is a valid
    state — see bug 2940ca83."""
    client = _get_test_client()

    payload = {
        "nodes": [],
        "global_settings": {
            "target_quantity": 1,
            "daily_steps": 10000,
            "target_quality": "Perfect",
        },
        # No session_uuid — empty trees don't need session validation.
    }

    response = client.post("/api/crafting-tree/calculate", json=payload)

    assert response.status_code == 200, (
        f"Expected 200 for empty nodes (bug 2940ca83), got "
        f"{response.status_code}: {response.text}"
    )
    data = response.json()
    assert data == {"nodes": [], "summary": None}, (
        f"Expected empty result for empty nodes, got: {data}"
    )


def test_calculate_with_missing_nodes_key_returns_200_empty_result():
    """Body without `nodes` key (defaults to []) should also short-circuit
    to an empty result, not 400."""
    client = _get_test_client()

    response = client.post(
        "/api/crafting-tree/calculate",
        json={"global_settings": {"target_quantity": 1}},
    )

    assert response.status_code == 200, (
        f"Expected 200 for missing nodes key, got "
        f"{response.status_code}: {response.text}"
    )
    data = response.json()
    assert data == {"nodes": [], "summary": None}


def test_calculate_with_null_nodes_returns_200_empty_result():
    """`nodes: null` — falsy — should also be treated as empty, not 400."""
    client = _get_test_client()

    response = client.post(
        "/api/crafting-tree/calculate",
        json={"nodes": None, "global_settings": {}},
    )

    assert response.status_code == 200, (
        f"Expected 200 for null nodes, got "
        f"{response.status_code}: {response.text}"
    )
    data = response.json()
    assert data == {"nodes": [], "summary": None}
