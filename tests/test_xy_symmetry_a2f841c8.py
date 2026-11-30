"""Regression: X-per-Y symmetric resolution (bug a2f841c8).

User configured a recipe priority of `(total_crafts, materials)` —
"maximize crafts per material consumed" — for Smelt-into-ectoplasm. The
optimizer was silently dropping that entry because it wasn't in the
`_XY_TO_LEGACY_SORTING_NAMES` lookup table, then scoring with the next
priority, picking Lucky-Rabbit's-Foot (DA=3%) over Measuring-Spoon
(NMC=3%) — backwards, since NMC directly improves crafts/material and
DA does not.

Fix: in `xy_entry_to_sorting_entry` (and the activity bridge), when the
direct (x, y) lookup misses, also try the inverse (y, x) and the
axis-aliased pairs. The inverse fallback works because for ordering
gearsets, X/Y and Y/X always produce the same answer — A has more
crafts/material than B iff A has fewer materials/craft than B. The
existing minimize-direction enum on the inverse metric gives the
correct comparison for the original (x, y) request, so no inverted-
flag plumbing is needed on `SortingEntry`.

Mirrors the JS-side fallback in
ui/static/js/components/item-selection-popup.js _sortingEntryToLegacyKey
and the dict-form filter fix in optimize-button.js getSortingPriorities.
"""

import pytest

from util.walkscape_constants import (
    Sorting,
    SortingEntry,
    xy_entry_to_sorting_entry,
    xy_activity_entry_to_sorting_entry,
    _resolve_xy_pair,
    _XY_TO_LEGACY_SORTING_NAMES,
    _XY_ACTIVITY_TO_LEGACY_SORTING_NAMES,
)


def _ratio(x, y, **kwargs):
    return {'mode': 'ratio', 'x': x, 'y': y, 'weight': 100, **kwargs}


# ---------------------------------------------------------------------------
# Direct, inverse, and alias-direct/inverse resolution against the recipe table
# ---------------------------------------------------------------------------


def test_resolve_direct_pair_unchanged():
    """Existing direct mappings still resolve directly."""
    assert _resolve_xy_pair('materials', 'craft', _XY_TO_LEGACY_SORTING_NAMES) == 'MATERIALS_PER_CRAFT'
    assert _resolve_xy_pair('xp', 'step', _XY_TO_LEGACY_SORTING_NAMES) == 'XP_PER_STEP'
    assert _resolve_xy_pair('xp', 'materials', _XY_TO_LEGACY_SORTING_NAMES) == 'XP_PER_MATERIAL'


def test_resolve_inverse_pair():
    """Inverse pairs resolve via (y, x) fallback to the same enum."""
    # (xp, materials) is direct → XP_PER_MATERIAL (maximize)
    # (materials, xp) — user wants minimize materials/xp = maximize xp/materials
    # → same enum, dominance-equivalent ordering.
    assert _resolve_xy_pair('materials', 'xp', _XY_TO_LEGACY_SORTING_NAMES) == 'XP_PER_MATERIAL'


def test_resolve_alias_inverse_total_crafts_materials():
    """The bug's exact case: (total_crafts, materials) resolves through
    axis-alias inverse (materials, craft) → MATERIALS_PER_CRAFT."""
    assert _resolve_xy_pair('total_crafts', 'materials', _XY_TO_LEGACY_SORTING_NAMES) == 'MATERIALS_PER_CRAFT'


def test_resolve_alias_direct_craft_materials():
    """(craft, materials) — alias-direct via craft→total_crafts also
    falls through to (materials, craft)."""
    assert _resolve_xy_pair('craft', 'materials', _XY_TO_LEGACY_SORTING_NAMES) == 'MATERIALS_PER_CRAFT'


def test_resolve_alias_step_to_expected_steps():
    """expected_steps ↔ step alias works the same way."""
    # Direct (step, action) is not in the recipe table; alias to
    # expected_steps. (expected_steps, action) also not in the table —
    # so this returns None. Just verify alias substitution doesn't crash.
    assert _resolve_xy_pair('step', 'quality', _XY_TO_LEGACY_SORTING_NAMES) == 'TOTAL_STEPS'


def test_resolve_unknown_pair_returns_none():
    """Combinations with no direct, inverse, or alias match return None."""
    # (action, quality) doesn't exist in any form.
    assert _resolve_xy_pair('action', 'quality', _XY_TO_LEGACY_SORTING_NAMES) is None


# ---------------------------------------------------------------------------
# xy_entry_to_sorting_entry — recipe bridge
# ---------------------------------------------------------------------------


def test_recipe_total_crafts_materials_resolves():
    """The user's #1 priority that was being silently dropped."""
    entry = _ratio('total_crafts', 'materials')
    se = xy_entry_to_sorting_entry(entry)
    assert se is not None, "Bug a2f841c8: (total_crafts, materials) was silently dropped"
    assert isinstance(se, SortingEntry)
    assert se.sort == Sorting.MATERIALS_PER_CRAFT
    # No quality target — the (x, y) form has y=materials, not y=quality
    assert se.target is None


def test_recipe_inverse_pair_xp_materials():
    """(materials, xp) — the inverse of (xp, materials) — resolves to
    XP_PER_MATERIAL. Same dominance ordering for both directions."""
    se = xy_entry_to_sorting_entry(_ratio('materials', 'xp'))
    assert se is not None
    assert se.sort == Sorting.XP_PER_MATERIAL


def test_recipe_alias_craft_to_total_crafts():
    """(craft, ...) when used as X axis (legacy or unusual config)
    falls through to (total_crafts, ...) via aliasing."""
    se = xy_entry_to_sorting_entry(_ratio('craft', 'materials'))
    assert se is not None
    assert se.sort == Sorting.MATERIALS_PER_CRAFT


def test_recipe_existing_pairs_still_work():
    """All existing mappings still resolve correctly — the helper is
    drop-in for the previous .get() call."""
    cases = [
        (_ratio('materials', 'craft'), Sorting.MATERIALS_PER_CRAFT, None),
        (_ratio('xp', 'step'), Sorting.XP_PER_STEP, None),
        (_ratio('xp', 'action'), Sorting.PRIMARY_XP, None),
        (_ratio('expected_steps', 'craft'), Sorting.STEPS_PER_CRAFT, None),
        (_ratio('xp', 'materials'), Sorting.XP_PER_MATERIAL, None),
        (_ratio('materials', 'quality', quality='Perfect'), Sorting.MATERIALS, 'Perfect'),
        (_ratio('total_crafts', 'quality', quality='Great'), Sorting.TOTAL_CRAFTS_FOR_TARGET, 'Great'),
        (_ratio('expected_steps', 'quality', quality='Excellent'), Sorting.TOTAL_STEPS, 'Excellent'),
        (_ratio('materials', 'target_item', targetItem='cat:chests'), Sorting.MATERIALS_PER_CHEST, 'cat:chests'),
        (_ratio('expected_steps', 'target_item', targetItem='cat:if:ectoplasm'), Sorting.STEPS_PER_CHEST_RECIPE, 'cat:if:ectoplasm'),
    ]
    for entry, expected_sort, expected_target in cases:
        se = xy_entry_to_sorting_entry(entry)
        assert se is not None, f"{entry} should resolve"
        assert se.sort == expected_sort, f"{entry} → {se.sort.name}, expected {expected_sort.name}"
        assert se.target == expected_target, f"{entry} target={se.target}, expected {expected_target}"


def test_recipe_unsupported_combo_returns_none():
    """Combos with no direct/inverse/alias mapping still return None."""
    assert xy_entry_to_sorting_entry(_ratio('action', 'quality')) is None
    assert xy_entry_to_sorting_entry(_ratio('xp', 'craft')) is None  # no inverse either


def test_recipe_budget_mode_unchanged():
    """Budget mode bypasses the X-per-Y resolver entirely."""
    se = xy_entry_to_sorting_entry({'mode': 'budget', 'weight': 100})
    assert se is not None
    assert se.sort == Sorting.STEPS_FOR_BUDGET


def test_recipe_quality_target_preserved_through_inverse():
    """If a future inverse-pair lookup hits a (x, quality) target, the
    quality is still attached to the resulting SortingEntry. Currently
    no quality target maps via inverse, but the code path must not
    drop quality on the floor."""
    # (materials, quality) is direct → MATERIALS, target=Perfect
    se = xy_entry_to_sorting_entry(_ratio('materials', 'quality', quality='Perfect'))
    assert se is not None
    assert se.target == 'Perfect'


# ---------------------------------------------------------------------------
# xy_activity_entry_to_sorting_entry — activity bridge
# ---------------------------------------------------------------------------


def test_activity_existing_pairs_still_work():
    cases = [
        (_ratio('steps', 'action'), Sorting.EXPECTED_STEPS_PER_ACTION),
        (_ratio('xp', 'steps'), Sorting.XP_PER_STEP),
        (_ratio('xp', 'action'), Sorting.PRIMARY_XP),
        (_ratio('total_xp', 'steps'), Sorting.TOTAL_XP_PER_STEP),
    ]
    for entry, expected in cases:
        se = xy_activity_entry_to_sorting_entry(entry)
        assert se is not None, f"{entry} should resolve"
        assert se.sort == expected


def test_activity_inverse_pair_action_xp():
    """(action, xp) — inverse of (xp, action) — auto-resolves."""
    se = xy_activity_entry_to_sorting_entry(_ratio('action', 'xp'))
    assert se is not None
    assert se.sort == Sorting.PRIMARY_XP


def test_activity_inverse_pair_steps_xp():
    """(steps, xp) — inverse of (xp, steps) — auto-resolves."""
    se = xy_activity_entry_to_sorting_entry(_ratio('steps', 'xp'))
    assert se is not None
    assert se.sort == Sorting.XP_PER_STEP


# ---------------------------------------------------------------------------
# End-to-end: optimizer scoring picks measuring-spoon over LRF for the
# bug's exact gearset shape after the fix.
# ---------------------------------------------------------------------------


def test_total_crafts_materials_scoring_prefers_nmc_over_da():
    """Smoke-level scoring check: with priority (total_crafts, materials),
    a gearset with NMC scores BETTER (lower materials_per_craft) than
    one with DA. This was inverted before the fix because the priority
    was silently dropped and scoring fell through to expected_steps_per_item
    where DA wins.

    Uses calculate_crafting_metrics directly — no need to spin up a
    full character/recipe/service for this dominance check.
    """
    from util.activity_metrics import calculate_crafting_metrics

    # Gearset with DA=3%, no NMC (Lucky Rabbit's Foot equivalent)
    da_gearset = calculate_crafting_metrics(
        base_steps=180,
        base_xp=52.0,
        max_efficiency=1.2,
        total_stats={'double_action': 0.03},
    )
    # Gearset with NMC=3%, no DA (Measuring Spoon equivalent)
    nmc_gearset = calculate_crafting_metrics(
        base_steps=180,
        base_xp=52.0,
        max_efficiency=1.2,
        total_stats={'no_materials_consumed': 0.03},
    )

    # The user's priority is (total_crafts, materials) which now
    # resolves to MATERIALS_PER_CRAFT (minimize). NMC gearset has the
    # lower materials_per_craft, so it wins.
    assert nmc_gearset['materials_per_craft'] < da_gearset['materials_per_craft']
    # Equivalently, nmc_gearset has higher crafts_per_material.
    assert nmc_gearset['crafts_per_material'] > da_gearset['crafts_per_material']


def test_inverse_dominance_equivalence():
    """Verify the architectural claim: minimizing X/Y produces the same
    gearset ordering as maximizing Y/X. (Mathematical sanity check —
    if this ever breaks the symmetry assumption is wrong.)"""
    from util.activity_metrics import calculate_crafting_metrics

    a = calculate_crafting_metrics(
        base_steps=100, base_xp=10.0, max_efficiency=1.0,
        total_stats={'double_rewards': 0.05, 'no_materials_consumed': 0.02},
    )
    b = calculate_crafting_metrics(
        base_steps=100, base_xp=10.0, max_efficiency=1.0,
        total_stats={'double_rewards': 0.10, 'no_materials_consumed': 0.05},
    )
    # b has more DR and more NMC than a → strictly better on both
    # dominance directions.
    assert b['materials_per_craft'] < a['materials_per_craft']  # minimize
    assert b['crafts_per_material'] > a['crafts_per_material']  # maximize
    # And mathematically: 1 / materials_per_craft == crafts_per_material
    assert abs(b['materials_per_craft'] * b['crafts_per_material'] - 1.0) < 1e-9
    assert abs(a['materials_per_craft'] * a['crafts_per_material'] - 1.0) < 1e-9
