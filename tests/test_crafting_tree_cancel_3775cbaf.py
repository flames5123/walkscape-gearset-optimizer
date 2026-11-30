#!/usr/bin/env python3
"""Guard tests for the crafting-tree optimizer Cancel button (bug 3775cbaf).

User report (oranges, 2026-07-23): "Crafting tree optimizer is missing a cancel
button like the other optimizers have." The activity / travel / goals-report
optimizers all surface a Cancel while a run is active; the crafting tree did not.

Unlike the activity/travel optimizer (a single long-lived worker subprocess that
/api/optimization-cancel SIGTERMs by PID), the crafting-tree optimizer runs as an
in-process background task that optimizes nodes sequentially, tracked in
`_crafting_tree_optimization_tasks`. So cancellation is COOPERATIVE: the endpoint
flips `task["cancelled"]` on the shared dict and the core loop breaks at the next
node boundary, reporting status="cancelled".

These are source-structure guards (matching the sibling determinism-guard test's
approach) because exercising the optimizer end-to-end needs a live subprocess +
character data. They lock the three pieces that must coexist so an unrelated
commit can't silently revert them:

  1. The per-node loop checks `task["cancelled"]` and breaks.
  2. The final status reports "cancelled" (not "complete") when the flag is set.
  3. The /api/crafting-tree/optimize-cancel endpoint exists and sets the flag.
"""

from __future__ import annotations

import os
import re

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_CORE_PY = os.path.join(_REPO_ROOT, 'ui', 'crafting_tree_optimize.py')
_APP_PY = os.path.join(_REPO_ROOT, 'ui', 'app.py')


def _read(path: str) -> str:
    with open(path, 'r', encoding='utf-8') as f:
        return f.read()


def _core_fn_body() -> str:
    """Body of optimize_crafting_tree so assertions don't match other code."""
    src = _read(_CORE_PY)
    m = re.search(r'^def optimize_crafting_tree\(', src, re.MULTILINE)
    assert m, 'optimize_crafting_tree should exist in ui/crafting_tree_optimize.py'
    start = m.start()
    end_match = re.search(r'^(?:@app\.|def |async def )', src[start + 1:], re.MULTILINE)
    end = (start + 1 + end_match.start()) if end_match else len(src)
    return src[start:end]


def test_core_loop_breaks_on_cancel_flag():
    """Part 1: the per-node loop must bail when task['cancelled'] is set."""
    body = _core_fn_body()
    loop_start = body.find('for node in eligible:')
    assert loop_start != -1, 'Expected `for node in eligible:` loop in optimize_crafting_tree.'
    # The cancel check must appear at the very top of the loop, before the
    # heavy per-node work. Scan a small window right after the loop header.
    window = body[loop_start:loop_start + 600]
    assert re.search(r'task\.get\(\s*["\']cancelled["\']\s*\)', window) and 'break' in window, (
        "The per-node `for node in eligible:` loop must check "
        "task.get('cancelled') and break at the node boundary so "
        "/api/crafting-tree/optimize-cancel actually stops the run. Bug 3775cbaf."
    )


def test_core_reports_cancelled_status_when_flagged():
    """Part 2: don't overwrite a cancellation with 'complete' at the end."""
    body = _core_fn_body()
    # Accept the ternary we shipped or an equivalent guarded assignment.
    shipped = re.search(
        r'task\["status"\]\s*=\s*["\']cancelled["\']\s*if\s*task\.get\(\s*["\']cancelled["\']\s*\)\s*else\s*["\']complete["\']',
        body,
    )
    assert shipped, (
        "optimize_crafting_tree must set task['status'] to 'cancelled' when "
        "task['cancelled'] is set (instead of unconditionally 'complete'), so "
        "the frontend poll shows the cancel toast and stops. Bug 3775cbaf."
    )


def test_cancel_endpoint_exists_and_sets_flag():
    """Part 3: the cancel endpoint exists and flips the shared task flag."""
    src = _read(_APP_PY)
    assert '@app.post("/api/crafting-tree/optimize-cancel")' in src, (
        "Missing POST /api/crafting-tree/optimize-cancel endpoint. The "
        "crafting-tree Cancel button calls it. Bug 3775cbaf."
    )
    m = re.search(r'async def crafting_tree_optimize_cancel\(', src)
    assert m, 'Expected crafting_tree_optimize_cancel handler in ui/app.py.'
    handler = src[m.start():m.start() + 1500]
    assert re.search(r'task\[["\']cancelled["\']\]\s*=\s*True', handler), (
        "crafting_tree_optimize_cancel must set task['cancelled'] = True on the "
        "tracked _crafting_tree_optimization_tasks entry so the core loop sees "
        "the cancel and breaks. Bug 3775cbaf."
    )
