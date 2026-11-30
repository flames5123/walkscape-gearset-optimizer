"""Regression test for bug d33e7210.

User report (prod, 2026-07-22, Android/Chrome):

    "Trying to scroll up on the multi step goal optimizer tab forces
     refresh of page on android running chrome."

Root cause
==========
Native (browser) pull-to-refresh should be FULLY disabled on every
full-screen overlay page (goals report / multi-step goal optimizer,
sell-for-chips, walkdle, crafting tree).

Each of those overlays is a ``position: fixed`` scroll container with its
own ``overflow-y: auto``. They were set to ``overscroll-behavior: contain``.
``contain`` only blocks scroll-CHAINING to ancestors — it does NOT suppress
the LOCAL native pull-to-refresh affordance. So when the overlay is the
active scroller and the user pulls down at the top, Chrome/Android still
fires its native refresh, and the document-wide ``html, body`` ``none``
rule is never consulted (the overlay's ``contain`` stopped the chain).

Fix: those overlays now use ``overscroll-behavior: none`` (contain +
suppress the local overscroll affordance), matching the document-wide
``html, body { overscroll-behavior-y: none }`` rule.

This test guards against a regression back to ``contain`` (which has
happened repeatedly per the bug-history comment in styles.css).
"""

import os
import re
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

_CSS_PATH = os.path.join(_ROOT, 'ui', 'static', 'css', 'styles.css')

# Full-screen overlay scroll containers that must fully disable native
# pull-to-refresh. Each is a fixed, independently-scrolling overlay.
FULLSCREEN_OVERLAY_SELECTORS = [
    '.stats-report-page',    # goals report / multi-step goal optimizer
    '.sell-for-chips-page',  # sell for chips
    '.walkdle-page',         # walkdle daily puzzle
    '.crafting-tree-overlay',  # crafting tree
]


def _read_css_without_comments():
    with open(_CSS_PATH, encoding='utf-8') as fh:
        css = fh.read()
    # Strip /* ... */ comments so comment text mentioning `contain`/`none`
    # can't produce false matches.
    return re.sub(r'/\*.*?\*/', '', css, flags=re.DOTALL)


def _first_rule_block(css_no_comments, selector):
    """Return the declaration block for the first standalone rule whose
    selector list starts with ``selector`` followed by ``{``."""
    # Match `<selector> {` at a rule boundary (start-of-line-ish), capturing
    # up to the closing brace. Overlay base rules are simple (no nested {}).
    pattern = re.compile(
        r'(^|[};])\s*' + re.escape(selector) + r'\s*\{([^{}]*)\}',
        re.MULTILINE,
    )
    m = pattern.search(css_no_comments)
    return m.group(2) if m else None


def test_each_fullscreen_overlay_uses_overscroll_none():
    css = _read_css_without_comments()
    for selector in FULLSCREEN_OVERLAY_SELECTORS:
        block = _first_rule_block(css, selector)
        assert block is not None, (
            f"Could not find the base rule for `{selector}` in styles.css. "
            "Bug d33e7210 guard cannot verify overscroll-behavior."
        )
        assert 'overscroll-behavior: none' in block, (
            f"`{selector}` must set `overscroll-behavior: none` to fully "
            "disable native pull-to-refresh (bug d33e7210). Found block:\n"
            f"{block.strip()}"
        )
        assert 'overscroll-behavior: contain' not in block, (
            f"`{selector}` reverted to `overscroll-behavior: contain`. "
            "`contain` does NOT suppress the local native pull-to-refresh "
            "affordance — use `none` (bug d33e7210)."
        )


def test_document_root_still_disables_pull_to_refresh():
    """The document-wide html, body backstop must remain in place."""
    css = _read_css_without_comments()
    # html,\n body { ... overscroll-behavior-y: none ... }
    pattern = re.compile(
        r'html\s*,\s*body\s*\{([^{}]*)\}', re.MULTILINE
    )
    m = pattern.search(css)
    assert m is not None, "Missing the document-wide `html, body` rule."
    assert 'overscroll-behavior' in m.group(1) and 'none' in m.group(1), (
        "The document-wide `html, body { overscroll-behavior-y: none }` "
        "backstop was removed (bug d33e7210 / prior regressions)."
    )
