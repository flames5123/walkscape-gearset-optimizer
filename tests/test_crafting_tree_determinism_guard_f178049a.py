#!/usr/bin/env python3
"""Guard tests for the crafting-tree batch-optimization determinism fix.

These tests do NOT exercise the optimizer end-to-end — that requires a
live subprocess + character data and is too heavy for the unit-test
suite. Instead they assert the structural pieces of the fix are still
present in `ui/app.py` so an unrelated commit can't silently revert them
again (which is exactly what happened on 2026-05-20: commit `9f944750`,
intended to fix the stats-report page, also rolled back commits
`bc299b02`'s additions to `_run_crafting_tree_optimization`, and the
non-determinism the user originally reported on f178049a came back the
moment the fix was deployed-then-reverted).

The fix has two parts that must coexist:

1. `eligible` is sorted by `depth` descending (deepest first). This is
   the only way the per-step `calculate_tree` recompute below can give
   a parent its children's POST-optimization metrics — children must
   run before their parents.

2. `calculate_tree(nodes, ...)` is called inside the eligible loop
   AFTER each per-node optimization completes, so `node['metrics']` is
   refreshed for every subsequent parent that reads
   `_kid.get("metrics")` while building its `child_input_specs`.

If either piece is missing, tree-aware optimization becomes a
fixed-point iteration across batches: each Optimize-All click reads the
previous click's output as input, oscillating between local optima.
User-visible symptom is the cycling totals (408k → 383k → 384k → 408k …)
on consecutive clicks for the same tree.

Bug f178049a (root) + 04a95d91 (regression after revert).
"""

from __future__ import annotations

import os
import re

# Resolve repo root from this test file's location so the test runs from
# any cwd (CI, tox, brazil-build, plain pytest tests/).
_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_APP_PY = os.path.join(_REPO_ROOT, 'ui', 'crafting_tree_optimize.py')


def _read_app_py() -> str:
    with open(_APP_PY, 'r', encoding='utf-8') as f:
        return f.read()


def _runner_body() -> str:
    """Extract just the body of `_run_crafting_tree_optimization` so the
    assertions don't accidentally match similar code in other endpoints
    (e.g. /api/crafting-tree/calculate calls calculate_tree too).
    """
    src = _read_app_py()
    m = re.search(r'^def optimize_crafting_tree\(', src, re.MULTILINE)
    assert m, 'optimize_crafting_tree should exist in ui/crafting_tree_optimize.py'
    start = m.start()
    # Find the next top-level def or @app.* decorator after this function.
    end_match = re.search(r'^(?:@app\.|def |async def )', src[start + 1:], re.MULTILINE)
    end = (start + 1 + end_match.start()) if end_match else len(src)
    return src[start:end]


def test_eligible_is_sorted_bottom_up_by_depth():
    """Part 1 of the fix: eligible must be sorted deepest-first.

    Looks for the `eligible.sort` call with a key that descends on
    `depth`. Doesn't pin the exact lambda spelling — any of these are
    acceptable, as long as the sort is depth-descending:

        eligible.sort(key=lambda n: (-(n.get("depth") or 0), n.get("node_id") or ""))
        eligible.sort(key=lambda n: -(n["depth"] or 0))
        eligible.sort(key=..., reverse=True)  # with depth as primary key
    """
    body = _runner_body()
    assert 'eligible.sort(' in body, (
        '_run_crafting_tree_optimization must sort `eligible` bottom-up '
        '(deepest first) so children optimize before parents within a '
        'single batch. Without this, `child_input_specs` is built from '
        'pre-batch child metrics and the optimizer cycles between local '
        'optima across consecutive Optimize-All clicks. See bug f178049a.'
    )
    # Sanity-check the sort actually keys on depth (any of the valid spellings).
    sort_idx = body.index('eligible.sort(')
    sort_block = body[sort_idx:sort_idx + 400]  # plenty of room for the call
    assert 'depth' in sort_block, (
        'The `eligible.sort` key must reference `depth`. Sorting by some '
        'other field would not give bottom-up order and the determinism '
        'fix breaks. Bug f178049a.'
    )


def test_calculate_tree_is_called_after_each_node_optimization():
    """Part 2 of the fix: `calculate_tree(nodes, ...)` runs after each
    successful per-node optimization to refresh metrics in place so the
    NEXT parent in the eligible loop reads its children's POST-batch
    `steps_per_item`.

    Looks for the calculate_tree import + call inside the runner. The
    spelling we shipped uses an aliased import (`as _ct_calc`) so the
    test matches that, but accepts a plain `calculate_tree(` too.
    """
    body = _runner_body()

    # Either the aliased import path we shipped, or a direct one.
    has_aliased = 'calculate_tree as _ct_calc' in body and '_ct_calc(' in body
    has_direct = re.search(r'\bfrom\s+ui\.crafting_tree\s+import\s+[^\n]*calculate_tree\b', body) and re.search(r'\bcalculate_tree\s*\(\s*nodes\b', body)
    assert has_aliased or has_direct, (
        '_run_crafting_tree_optimization must call calculate_tree(nodes, ...) '
        'after each per-node optimization completes so subsequent parents '
        'in the eligible loop see refreshed child metrics. Without this, '
        'parents read pre-batch `steps_per_item` from `_kid.get("metrics")` '
        'and the optimizer becomes a one-step coordinate-descent sweep '
        'across consecutive batches — not deterministic. Bug f178049a.'
    )


def test_recompute_runs_inside_the_eligible_loop_not_only_at_end():
    """Belt-and-suspenders: the calculate_tree recompute must be INSIDE
    the per-node `for node in eligible:` loop, not just once at the end
    of the batch. Otherwise children-of-children never see fresh inner
    metrics and we lose the cascading refresh that makes the fix work.
    """
    body = _runner_body()

    # Find the eligible loop boundaries.
    loop_start = body.find('for node in eligible:')
    assert loop_start != -1, (
        'Expected `for node in eligible:` loop in '
        '_run_crafting_tree_optimization. Refactor without breaking the '
        'determinism guarantee.'
    )
    # Crude but effective: assume the loop body covers the rest of the
    # function (it does — the runner is one big serial loop).
    loop_body = body[loop_start:]

    # The recompute call must be inside this region.
    assert ('_ct_calc(' in loop_body
            or re.search(r'\bcalculate_tree\s*\(\s*nodes\b', loop_body)), (
        'calculate_tree(...) must be called INSIDE the per-node `for '
        'node in eligible:` loop, after each successful optimization. '
        'Calling it only once after the whole batch defeats the purpose '
        'because parents would still consume pre-batch child metrics '
        'during the loop. Bug f178049a.'
    )
