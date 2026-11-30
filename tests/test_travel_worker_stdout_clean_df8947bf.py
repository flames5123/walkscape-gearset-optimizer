"""Regression test for bug df8947bf.

Travel optimization on the local (Pyodide) path failed with
"JSON parse error: Expecting value: line 1 column 2 (char 1)".

Root cause: ui/travel_optimize_worker.main() printed the diagnostic lines
`[travel] chosen pet -> ...` / `[travel] chosen consumable -> ...` AFTER it
restored stdout (`sys.stdout = old_stdout`) but BEFORE `print(json.dumps(result))`.
The Pyodide driver captures everything on the restored stdout as the result
JSON, so those lines corrupted it — json.loads saw `[travel]...` and failed at
char 1.

Guard: the `[travel] chosen` diagnostic prints must appear BEFORE the
success-path stdout restore, so they go to stderr (redirected during the run)
and only the result JSON reaches the captured stdout.
"""

import os
import re


def _worker_src():
    path = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        'ui', 'travel_optimize_worker.py',
    )
    with open(path) as f:
        return f.read()


def test_chosen_diagnostics_print_before_stdout_restore():
    src = _worker_src()
    # The success-path restore is the FIRST `sys.stdout = old_stdout` that is
    # immediately followed (within the same try) by `print(json.dumps(result))`.
    restore_idx = src.find('sys.stdout = old_stdout')
    assert restore_idx != -1, "expected a stdout restore in the worker"

    for needle in ('[travel] chosen pet ->', '[travel] chosen consumable ->'):
        idx = src.find(needle)
        assert idx != -1, f"expected diagnostic {needle!r} in the worker"
        assert idx < restore_idx, (
            f"{needle!r} prints AFTER the stdout restore — it will contaminate "
            f"the result JSON on the local Pyodide path (bug df8947bf)"
        )


def test_result_json_is_last_stdout_write():
    """`print(json.dumps(result))` must be the only stdout write after the
    success-path restore (no stray prints between restore and the JSON emit)."""
    src = _worker_src()
    restore_idx = src.find('sys.stdout = old_stdout')
    json_idx = src.find('print(json.dumps(result))', restore_idx)
    assert json_idx != -1, "expected the result JSON print after the restore"
    between = src[restore_idx:json_idx]
    # No `[travel]` diagnostic prints may sit between restore and JSON emit.
    assert '[travel] chosen' not in between, (
        "a [travel] diagnostic print sits between the stdout restore and the "
        "JSON emit — it will corrupt the captured result JSON"
    )
