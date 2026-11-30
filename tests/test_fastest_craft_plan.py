"""Unit tests for the cross-run reuse plan core (ui.fastest_craft).

The plan core is pure (no DB, no solve): given the ordered expanded output
refs, the set that already has stored rows, and the stale subset, it partitions
into FRESH (reuse) vs TODO (solve = stale OR missing) and computes a stable,
non-growing progress denominator. These tests pin the product rules:

  * FC cells: reuse when fresh, re-solve when STALE or MISSING.
  * target items: counted as presence-based missing only (never stale-redone) —
    so the caller hands in an already-subtracted integer.
"""
from ui.fastest_craft import plan_fastest_craft, _visible_cell_count

# Real _visible_cell_count rule: Item.* is quality-bearing (6 normal + 5 fine =
# 11 cells); everything else (materials like planks) is 2 (one Normal per variant).
TOOLBOX_A = 'Item.bamboo_toolbox'   # 11 cells
TOOLBOX_B = 'Item.pine_toolbox'     # 11 cells
PLANK_A = 'Material.bamboo_plank'   # 2 cells
PLANK_B = 'Material.pine_plank'     # 2 cells
EXPANDED = [PLANK_A, PLANK_B, TOOLBOX_A, TOOLBOX_B]  # deps-first order


def test_visible_cell_rule_assumptions():
    # Guard the constants the rest of the suite leans on.
    assert _visible_cell_count(TOOLBOX_A) == 11
    assert _visible_cell_count(PLANK_A) == 2


def test_only_pine_missing_solves_just_pine():
    # User's case: bamboo toolbox + both planks already stored & fresh; the pine
    # toolbox is newly added (no stored row). Only pine should be TODO.
    plan = plan_fastest_craft(
        EXPANDED,
        stored_refs={PLANK_A, PLANK_B, TOOLBOX_A},   # pine toolbox absent
        stale_refs=set(),
    )
    assert plan['todo_refs'] == [TOOLBOX_B]
    assert plan['fresh_refs'] == [PLANK_A, PLANK_B, TOOLBOX_A]
    assert plan['fc_todo_cells'] == 11
    assert plan['denominator'] == 11


def test_stale_row_is_redone():
    # Everything stored, but the bamboo toolbox went stale (gear/service/level
    # change) -> it must be re-solved; the rest reused.
    plan = plan_fastest_craft(
        EXPANDED,
        stored_refs=set(EXPANDED),
        stale_refs={TOOLBOX_A},
    )
    assert plan['todo_refs'] == [TOOLBOX_A]
    assert plan['fresh_refs'] == [PLANK_A, PLANK_B, TOOLBOX_B]
    assert plan['fc_todo_cells'] == 11
    assert plan['denominator'] == 11


def test_stale_and_missing_both_todo_in_order():
    # Pine toolbox missing AND bamboo plank stale -> both TODO, original
    # (deps-first) order preserved.
    plan = plan_fastest_craft(
        EXPANDED,
        stored_refs={PLANK_A, PLANK_B, TOOLBOX_A},   # pine toolbox missing
        stale_refs={PLANK_A},                        # bamboo plank stale
    )
    assert plan['todo_refs'] == [PLANK_A, TOOLBOX_B]
    assert plan['fresh_refs'] == [PLANK_B, TOOLBOX_A]
    assert plan['fc_todo_cells'] == 2 + 11
    assert plan['denominator'] == 13


def test_all_fresh_zero_fc_work():
    plan = plan_fastest_craft(
        EXPANDED, stored_refs=set(EXPANDED), stale_refs=set())
    assert plan['todo_refs'] == []
    assert plan['fresh_refs'] == EXPANDED
    assert plan['fc_todo_cells'] == 0
    assert plan['denominator'] == 0


def test_first_run_nothing_stored_counts_all():
    plan = plan_fastest_craft(EXPANDED, stored_refs=set(), stale_refs=set())
    assert plan['todo_refs'] == EXPANDED
    assert plan['fc_todo_cells'] == 11 + 11 + 2 + 2   # == 26
    assert plan['denominator'] == 26


def test_target_items_missing_adds_to_denominator():
    # All FC cells fresh, but 22 target-item rows still missing -> the bar shows
    # the real remaining work (0 FC + 22 TI), not a false 0.
    plan = plan_fastest_craft(
        EXPANDED, stored_refs=set(EXPANDED), stale_refs=set(),
        target_items_missing=22)
    assert plan['fc_todo_cells'] == 0
    assert plan['target_items_missing'] == 22
    assert plan['denominator'] == 22


def test_target_items_missing_combines_with_fc_todo():
    plan = plan_fastest_craft(
        EXPANDED,
        stored_refs={PLANK_A, PLANK_B, TOOLBOX_A},   # pine toolbox missing
        stale_refs=set(),
        target_items_missing=4)
    assert plan['fc_todo_cells'] == 11
    assert plan['denominator'] == 15


def test_negative_or_none_target_missing_clamped():
    assert plan_fastest_craft(EXPANDED, stored_refs=set(EXPANDED),
                              stale_refs=set(),
                              target_items_missing=None)['denominator'] == 0
    assert plan_fastest_craft(EXPANDED, stored_refs=set(EXPANDED),
                              stale_refs=set(),
                              target_items_missing=-5)['denominator'] == 0


def test_stale_ref_not_in_stored_still_todo_once():
    # Defensive: a ref flagged stale but somehow absent from stored is TODO and
    # must not be double-counted.
    plan = plan_fastest_craft(
        [TOOLBOX_A], stored_refs=set(), stale_refs={TOOLBOX_A})
    assert plan['todo_refs'] == [TOOLBOX_A]
    assert plan['fc_todo_cells'] == 11
