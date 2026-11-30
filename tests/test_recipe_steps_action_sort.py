"""
Regression: the recipe X/Y sort pair (expected_steps, action) — "Expected
Steps/Action", the natural primary for smelting/bar recipes — was MISSING from
`_XY_TO_LEGACY_SORTING_NAMES`, and 'action' has no axis-alias, so
`_resolve_xy_pair` returned None. `parse_sorting_priority` then silently dropped
the user's #1 recipe sort, and the effective primary fell back to
`primary_xp_per_action`, which `calculate_craft_metrics` does NOT emit for
recipes. Scoring became degenerate and the Non-owned/Locked Upgrades popup
showed ZERO alternatives for every slot on non-quality recipes (e.g. Smelt a
farganite bar) — while quality recipes happened to still surface items via the
fallback.

Fix: map (expected_steps, action) -> EXPECTED_STEPS_PER_ACTION (the enum whose
metric_key `expected_steps_per_action` recipes DO emit). Verified live: farganite
bar went from 0 alternatives to 61 across 12 slots (tool0 surfaces Jarvonian
smith's hammer + higher-quality Tarsilium hammers).
"""

from util.walkscape_constants import (
    Sorting,
    xy_entry_to_sorting_entry,
    _resolve_xy_pair,
    _XY_TO_LEGACY_SORTING_NAMES,
)


def _ratio(x, y, **kwargs):
    return {'mode': 'ratio', 'x': x, 'y': y, 'weight': 100, **kwargs}


def test_expected_steps_action_resolves_recipe():
    """The previously-missing pair now resolves to the expected-steps enum."""
    assert _resolve_xy_pair('expected_steps', 'action', _XY_TO_LEGACY_SORTING_NAMES) == 'EXPECTED_STEPS_PER_ACTION'


def test_expected_steps_action_sorting_entry_metric_key():
    """The full bridge maps the user's saved dict entry to a scored recipe metric."""
    se = xy_entry_to_sorting_entry(_ratio('expected_steps', 'action', quality='Perfect', targetItem=None))
    assert se is not None, "entry must not be dropped (was the bug)"
    assert se.sort is Sorting.EXPECTED_STEPS_PER_ACTION
    assert se.sort.metric_key == 'expected_steps_per_action'


def test_expected_steps_action_not_dropped_in_priority():
    """A recipe sort list led by expected_steps/action keeps a valid primary
    (regression guard: it must not silently fall through to xp/materials)."""
    entries = []
    for e in [_ratio('expected_steps', 'action', quality='Perfect'),
              _ratio('xp', 'action', quality='Perfect'),
              _ratio('materials', 'quality', quality='Perfect')]:
        se = xy_entry_to_sorting_entry(e)
        if se is not None:
            entries.append(se)
    assert entries, "at least the primary must resolve"
    assert entries[0].sort.metric_key == 'expected_steps_per_action'
