"""Regression test for bug 015ac89c.

Bug: "Mine silver ore is not a source option for silver on the crafting tree".

Root cause: when the user picked a specific material group from the source
dropdown (e.g. 'Smelt a silver bar - Silver ore', material_group_index=1),
`on_source_change` correctly wrote `inline_mgi` to
`target_node['selected_material_group_index']` near the top of the function,
but the recipe-rebuild block further down (when `len(alt_groups) > 1`)
unconditionally reset it back to -1 ('Best auto'). The subsequent
`sel_idx < 0` clamp fell through to group 0, so the children were always
rebuilt from the FIRST material group (Silver nugget), and the user never
saw the Silver ore branch -- meaning the Mine silver ore activity never
appeared as a source anywhere in the tree.

This affects every multi-mat-group recipe (Silver bar, boxtraps, anything
with 2+ material groups), not just silver. Fix: in `on_source_change`,
only default `selected_material_group_index` to -1 in the alt-groups branch
when the picked source did NOT carry an explicit `material_group_index`.

If this test fails, the fix in ui/crafting_tree.py:on_source_change has been
reverted or the inline_mgi handling has regressed.
"""
from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from ui.crafting_tree import (  # noqa: E402
    _load_game_data,
    build_crafting_tree,
    on_source_change,
)


def _user_session():
    """Replica of the bug-reporter's session (oranges, snapshot d940c4d6)."""
    return {
        'region_unlocks': [
            'jarvonia', 'trellin', 'erdwise', 'gdte', 'halfling_rebels',
            'syrenthia', 'wallisia', 'wrentmark', 'ghostly', 'spectral',
        ],
        'locked_locations': [],
        'skill_levels': {
            'mining': 63, 'smithing': 62, 'trinketry': 67, 'carpentry': 61,
        },
    }


def test_silver_ore_group_pick_builds_silver_ore_child():
    """Picking 'Smelt a silver bar - Silver ore' must build a Silver ore
    child, not fall back to the Silver nugget default group."""
    game_data = _load_game_data()
    session = _user_session()

    nodes = build_crafting_tree(
        target_item_id='Item.WANDERLUST_WALKING_STICK',
        game_data=game_data,
        session_data=session,
        spoiler_protection=False,
    )

    silver_bar = next(
        n for n in nodes if n.get('item_id') == 'Material.SILVER_BAR'
    )

    # Locate the source dropdown entry for the silver_ore material group.
    silver_ore_src = next(
        s for s in silver_bar['available_sources']
        if s.get('type') == 'recipe'
        and s.get('source_id') == 'Smelt a silver bar'
        and s.get('material_group_index') == 1
    )
    assert 'Silver ore' in silver_ore_src['label']

    new_nodes = on_source_change(
        nodes,
        silver_bar['node_id'],
        silver_ore_src,
        game_data=game_data,
        session_data=session,
        spoiler_protection=False,
    )

    # Find the silver bar in the updated tree (its node_id is preserved).
    sb_after = next(n for n in new_nodes if n['node_id'] == silver_bar['node_id'])
    assert sb_after['source_type'] == 'recipe'
    assert sb_after['source_id'] == 'Smelt a silver bar'
    # The CRITICAL assertion: the picked group must be preserved through
    # the recipe-rebuild block, not reset to -1 (Best auto).
    assert sb_after['selected_material_group_index'] == 1, (
        f"selected_material_group_index was reset to "
        f"{sb_after.get('selected_material_group_index')!r} after picking "
        f"the Silver ore group (expected 1). Bug 015ac89c regression."
    )

    # The child of Silver bar must be Silver ore, not Silver nugget.
    children = [
        n for n in new_nodes if n.get('parent_id') == silver_bar['node_id']
    ]
    child_refs = [c.get('item_id') for c in children]
    assert 'Material.SILVER_ORE' in child_refs, (
        f"Expected a Silver ore child after switching to silver_ore mat "
        f"group, got children: {child_refs}. Bug 015ac89c regression: "
        f"the recipe-rebuild block fell back to group 0 (Silver nugget)."
    )
    assert 'Material.SILVER_NUGGET' not in child_refs, (
        f"Silver nugget should NOT be a child after switching to "
        f"silver_ore group. Children: {child_refs}"
    )


def test_mine_silver_ore_appears_as_activity_source_after_group_pick():
    """End-to-end check: after switching Silver bar to the Silver ore
    group, the new Silver ore child node must list 'Mine silver ore'
    in its available_sources. This is exactly the user-visible symptom
    in the bug report."""
    game_data = _load_game_data()
    session = _user_session()

    nodes = build_crafting_tree(
        target_item_id='Item.WANDERLUST_WALKING_STICK',
        game_data=game_data,
        session_data=session,
        spoiler_protection=False,
    )
    silver_bar = next(
        n for n in nodes if n.get('item_id') == 'Material.SILVER_BAR'
    )
    silver_ore_src = next(
        s for s in silver_bar['available_sources']
        if s.get('type') == 'recipe'
        and s.get('source_id') == 'Smelt a silver bar'
        and s.get('material_group_index') == 1
    )
    new_nodes = on_source_change(
        nodes, silver_bar['node_id'], silver_ore_src,
        game_data=game_data, session_data=session, spoiler_protection=False,
    )

    silver_ore_child = next(
        (n for n in new_nodes
         if n.get('item_id') == 'Material.SILVER_ORE'
         and n.get('parent_id') == silver_bar['node_id']),
        None,
    )
    assert silver_ore_child is not None, (
        "No Silver ore child node found. Bug 015ac89c not fixed."
    )

    activity_labels = [
        s.get('label', '')
        for s in silver_ore_child.get('available_sources') or []
        if s.get('type') == 'activity'
    ]
    has_mine_silver_ore = any(
        'Mine silver ore' in label for label in activity_labels
    )
    assert has_mine_silver_ore, (
        f"'Mine silver ore' is not in Silver ore's activity sources. "
        f"Got: {activity_labels}. Bug 015ac89c not fixed."
    )


def test_best_auto_preserved_when_no_inline_mgi():
    """Sanity check: when the user picks the bare 'Best (auto)' recipe
    entry (no material_group_index), the node should default to -1
    (Best auto). This is the path the inline_mgi=None branch protects."""
    game_data = _load_game_data()
    session = _user_session()

    nodes = build_crafting_tree(
        target_item_id='Item.WANDERLUST_WALKING_STICK',
        game_data=game_data,
        session_data=session,
        spoiler_protection=False,
    )
    silver_bar = next(
        n for n in nodes if n.get('item_id') == 'Material.SILVER_BAR'
    )
    # The "Best (auto)" recipe entry has material_group_index=-1.
    best_auto_src = next(
        s for s in silver_bar['available_sources']
        if s.get('type') == 'recipe'
        and s.get('source_id') == 'Smelt a silver bar'
        and s.get('material_group_index') == -1
    )
    new_nodes = on_source_change(
        nodes, silver_bar['node_id'], best_auto_src,
        game_data=game_data, session_data=session, spoiler_protection=False,
    )
    sb_after = next(n for n in new_nodes if n['node_id'] == silver_bar['node_id'])
    # mgi=-1 from the source IS an explicit value (inline_mgi is not None),
    # so it should be preserved verbatim. This is also "Best auto" semantics.
    assert sb_after['selected_material_group_index'] == -1
