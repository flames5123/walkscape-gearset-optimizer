"""Side-by-side checks for optimizer shortcuts that skip work.

A shortcut that skips candidates (or parts of their evaluation) can't be
checked by comparing traces, because the skipped candidates no longer appear
in them. With ``WS_OPTIMIZER_SHADOW=1`` the shortcut also runs the full
evaluation it skipped and records any disagreement:

    if not pair_compatible(a, b):
        if shadow.ENABLED:
            shadow.same("pair sweep validity", False, lambda: gearset_valid(candidate))
        continue

The full evaluation must not change what the search does next. Mismatches are
recorded rather than raised, because the search swallows exceptions from
scoring and validity checks.
"""

import os

ENABLED = os.environ.get("WS_OPTIMIZER_SHADOW") == "1"

_MAX_EXAMPLES = 5
checks = {}
mismatches = {}
examples = {}


def same(name, fast, full):
    """Record a mismatch under ``name`` unless ``full()`` equals ``fast``."""
    checks[name] = checks.get(name, 0) + 1
    expected = full()
    if expected != fast:
        mismatches[name] = mismatches.get(name, 0) + 1
        found = examples.setdefault(name, [])
        if len(found) < _MAX_EXAMPLES:
            found.append(f"shortcut {fast!r}, full {expected!r}"[:500])


def summary():
    return {
        "checks": dict(sorted(checks.items())),
        "mismatches": {name: {"count": count, "examples": examples[name]}
                       for name, count in sorted(mismatches.items())},
    }
