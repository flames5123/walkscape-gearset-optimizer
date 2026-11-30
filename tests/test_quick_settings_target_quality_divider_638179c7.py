#!/usr/bin/env python3
"""Guard test for the Quick Optimization Settings section divider (bug 638179c7).

User report (2026-08-02): filed as "Optimizing steps per quality craft doesnt
take Meltdown Mask into account and only gives treasure hunter hat". That was a
misread, not an optimizer bug. The real problem was UI: in the Quick Optimization
Settings priority list a metric-priority row (e.g. "Steps/Craft #1") sat flush
against the grouped "Target Quality" section with no divider, so the user read
the two as a single combined setting -- "Steps/Craft #1 target for <quality>" --
when the Target Quality section actually applies to a different priority (#2).

Root cause was pure CSS in xy-recipe-priority-list.js. Adjacent quick rows get a
dashed divider via `.xy-priority-entry-quick + .xy-priority-entry-quick`, and the
group carries only a `border-bottom`. A combined selector then suppressed the
border on BOTH group/entry adjacencies:

    .xy-priority-group + .xy-priority-entry-quick,
    .xy-priority-entry-quick + .xy-priority-group { border-top: none; }

The `entry + group` half killed the only possible divider at the metric->group
boundary (the entry has no bottom border, and the group's border is on its
bottom), leaving no line between the metric priorities and the Target Quality
section. The fix splits the selector and gives `entry + group` a dashed top
border instead.

This is a source-structure guard (matching the sibling UI-bug guard tests) --
the CSS lives in an injected <style> string and can't be exercised without a
live browser, so we lock the rule against re-introduction of the gap.
"""

from __future__ import annotations

import os
import re

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_JS = os.path.join(
    _REPO_ROOT, 'ui', 'static', 'js', 'components', 'xy-recipe-priority-list.js'
)


def _read(path: str) -> str:
    with open(path, 'r', encoding='utf-8') as f:
        return f.read()


def _rule_body(src: str, selector: str) -> str:
    """Return the declaration block for a specific full selector line."""
    # Match `<selector> {  ... }` where selector is the sole selector on its
    # line (anchored) so `entry + group` doesn't also match a combined
    # `group + entry, entry + group` selector.
    pattern = re.escape(selector) + r'\s*\{([^}]*)\}'
    m = re.search(r'(?m)^' + pattern, src)
    assert m, f'Expected a standalone CSS rule for `{selector}` in {os.path.basename(_JS)}'
    return m.group(1)


def test_entry_then_group_has_dashed_divider():
    """entry -> group boundary must draw a dashed top border (the fix)."""
    src = _read(_JS)
    body = _rule_body(src, '.xy-priority-entry-quick + .xy-priority-group')
    assert 'border-top' in body and 'dashed' in body, (
        "The `.xy-priority-entry-quick + .xy-priority-group` rule must draw a "
        "dashed top border so the metric priorities are visually separated "
        "from the Target Quality section (bug 638179c7)."
    )
    assert 'border-top: none' not in body.replace(' ', ' '), (
        "Must NOT suppress the top border on entry->group -- that is the exact "
        "regression that made the two sections read as one combined setting."
    )


def test_entry_then_group_not_folded_into_none_selector():
    """The old combined `group+entry, entry+group { border-top: none }` selector
    must not resurface -- it was what removed the metric->Target-Quality divider."""
    src = _read(_JS)
    # No selector list should apply `border-top: none` to `entry + group`.
    combined = re.search(
        r'\.xy-priority-entry-quick\s*\+\s*\.xy-priority-group\s*,'  # entry+group first
        r'[^{]*\{[^}]*border-top:\s*none',
        src,
    )
    also = re.search(
        r'\.xy-priority-group\s*\+\s*\.xy-priority-entry-quick\s*,\s*'
        r'\.xy-priority-entry-quick\s*\+\s*\.xy-priority-group\s*\{[^}]*border-top:\s*none',
        src,
    )
    assert combined is None and also is None, (
        "The `entry + group` adjacency must not be folded into a "
        "`border-top: none` rule (regression of bug 638179c7)."
    )


def test_group_then_entry_still_suppresses_double_border():
    """group -> entry keeps border-top:none (group's own bottom border draws
    the line; suppressing the entry avoids a doubled divider)."""
    src = _read(_JS)
    body = _rule_body(src, '.xy-priority-group + .xy-priority-entry-quick')
    assert 'border-top: none' in body, (
        "`.xy-priority-group + .xy-priority-entry-quick` should keep "
        "`border-top: none` -- the group's border-bottom already divides them."
    )
