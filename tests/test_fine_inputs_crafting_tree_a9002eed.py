"""Regression test for bug a9002eed — crafting tree "Use fine inputs" toggle.

Feeding fine inputs to a Hunting activity grants a flat in-game bonus
(+40% work efficiency, +10% double rewards, +100% bonus XP, +200% fine
material finding). The fine MATERIAL input variants carry no stats of their
own, so this flat bonus is the model for their effect. Before the fix the
bonus lived only in the standalone activity view (ui/app.py); the crafting
tree never applied it, and the per-node optimizer read a settings key
(`use_fine_materials`) the frontend never wrote (`use_fine_inputs`).

Covers:
- the shared helper (util/fine_inputs.apply_fine_input_bonus)
- calculate_tree applies the bonus to a hunting activity node ONLY when
  global_settings.use_fine_inputs is on (WE rises, steps/item drops)
- non-hunting nodes are never affected
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ui.crafting_tree import (  # noqa: E402
    build_crafting_tree,
    calculate_tree,
    _load_game_data,
)
from util.fine_inputs import (  # noqa: E402
    apply_fine_input_bonus,
    activity_benefits_from_fine_inputs,
    FINE_INPUT_BONUS,
)


@pytest.fixture(scope="module")
def game_data():
    return _load_game_data()


def _session():
    lvl = {
        'carpentry': 50, 'smithing': 50, 'cooking': 50, 'trinketry': 50,
        'fishing': 50, 'mining': 50, 'agility': 50, 'woodcutting': 50,
        'foraging': 50, 'hunting': 50, 'tailoring': 50, 'crafting': 50,
    }
    return {'skills': lvl, 'reputation': {}, 'collectibles': []}


def _gs(use_fine_inputs=False):
    return {
        'target_quantity': 10,
        'daily_steps': 10000,
        'target_quality': 'Normal',
        'buffer_percentage': 0.0,
        'use_fine_inputs': use_fine_inputs,
    }


# --- shared helper --------------------------------------------------------

def test_helper_applies_bonus_for_hunting_keyword_input(game_data):
    bear = game_data['activities'].get('Bear hunting')
    assert bear is not None
    assert activity_benefits_from_fine_inputs(bear) is True
    stats = {'work_efficiency': 0.1}
    apply_fine_input_bonus(stats, bear, True)
    assert abs(stats['work_efficiency'] - (0.1 + FINE_INPUT_BONUS['work_efficiency'])) < 1e-9
    assert abs(stats['double_rewards'] - FINE_INPUT_BONUS['double_rewards']) < 1e-9
    assert abs(stats['bonus_xp_percent'] - FINE_INPUT_BONUS['bonus_xp_percent']) < 1e-9
    assert abs(stats['fine_material_finding'] - FINE_INPUT_BONUS['fine_material_finding']) < 1e-9


def test_helper_noop_when_disabled(game_data):
    bear = game_data['activities'].get('Bear hunting')
    stats = {'work_efficiency': 0.1}
    apply_fine_input_bonus(stats, bear, False)
    assert stats == {'work_efficiency': 0.1}


def test_helper_noop_for_non_hunting(game_data):
    # A non-hunting activity (any skill != hunting) must never get the bonus,
    # even if it declares input_items.
    non_hunting = next(
        (a for a in game_data['activities'].values()
         if (getattr(a, 'primary_skill', '') or '').lower() != 'hunting'),
        None,
    )
    assert non_hunting is not None
    assert activity_benefits_from_fine_inputs(non_hunting) is False
    stats = {'work_efficiency': 0.2}
    apply_fine_input_bonus(stats, non_hunting, True)
    assert stats == {'work_efficiency': 0.2}


# --- integration: calculate_tree on a hunting-sourced material ------------

def _hunting_node(nodes):
    """Return the node whose resolved source is a hunting activity with the
    largest self_steps (the actual hunting leaf), or None."""
    best = None
    best_steps = 0.0
    for n in nodes:
        su = (n.get('metrics') or {}).get('stats_used') or {}
        skill = (n.get('metrics') or {}).get('skill_name') or ''
        loc_skill = su.get('skill_level') is not None
        ss = (n.get('metrics') or {}).get('self_steps') or 0.0
        try:
            ss = float(ss)
        except (TypeError, ValueError):
            ss = 0.0
        # source_id names the activity; hunting drops route through a hunting
        # activity node (Bear/Deer/Wolf hunting), which may be wrapped in a
        # "best" node whose activity is on underlying_source_id.
        src = (n.get('source_id') or '')
        under = (n.get('underlying_source_id') or '')
        is_hunt = 'hunting' in src.lower() or 'hunting' in under.lower()
        if is_hunt and ss > best_steps and ss != float('inf'):
            best = n
            best_steps = ss
    return best


def test_tree_applies_fine_input_bonus_only_when_enabled(game_data):
    sd = _session()
    target = 'Material.ANIMAL_FUR'  # dropped by Bear/Deer/Wolf hunting (arrows input)

    nodes_off = build_crafting_tree(target, game_data, sd)
    calculate_tree(nodes_off, _gs(use_fine_inputs=False), game_data, sd)
    node_off = _hunting_node(nodes_off)
    if node_off is None:
        pytest.skip("no hunting activity node found in Animal fur tree")

    nodes_on = build_crafting_tree(target, game_data, sd)
    calculate_tree(nodes_on, _gs(use_fine_inputs=True), game_data, sd)
    node_on = _hunting_node(nodes_on)
    assert node_on is not None

    we_off = (node_off.get('metrics') or {}).get('stats_used', {}).get('WE', 0.0)
    we_on = (node_on.get('metrics') or {}).get('stats_used', {}).get('WE', 0.0)
    # Fine inputs add +0.40 work efficiency on the hunting node.
    assert we_on > we_off + 0.35, f"WE should rise by ~0.40 (off={we_off}, on={we_on})"

    steps_off = (node_off.get('metrics') or {}).get('self_steps') or 0.0
    steps_on = (node_on.get('metrics') or {}).get('self_steps') or 0.0
    # Higher work efficiency => fewer steps per item.
    assert steps_on < steps_off, f"steps should drop with fine inputs (off={steps_off}, on={steps_on})"


# --- bug a9002eed follow-up #2: manual fine pin applies bonus immediately -----

def test_node_input_is_fine_helper():
    from ui.crafting_tree import _node_input_is_fine
    assert _node_input_is_fine({}) is False
    assert _node_input_is_fine({'gear_config': {}}) is False
    # user pin flagged is_fine
    assert _node_input_is_fine(
        {'gear_config': {'user_input_items': {'0': {'is_fine': True}}}}) is True
    # name suffix
    assert _node_input_is_fine(
        {'gear_config': {'selected_input_items': {'0': {'name': 'Iron arrows (Fine)'}}}}) is True
    # ref suffix
    assert _node_input_is_fine(
        {'gear_config': {'user_input_items': {'0': {'export_name': 'iron_arrows_fine'}}}}) is True
    # normal input -> not fine
    assert _node_input_is_fine(
        {'gear_config': {'user_input_items': {'0': {'name': 'Iron arrows', 'is_fine': False}}}}) is False


def test_manual_fine_pin_applies_bonus_without_global_toggle(game_data):
    """Equipping a Fine input (user pin) must reflect the bonus immediately,
    even when the global 'Use fine inputs' toggle is OFF (bug #2)."""
    sd = _session()
    target = 'Material.ANIMAL_FUR'

    # Baseline: toggle off, no pin.
    nodes_base = build_crafting_tree(target, game_data, sd)
    calculate_tree(nodes_base, _gs(use_fine_inputs=False), game_data, sd)
    node_base = _hunting_node(nodes_base)
    if node_base is None:
        pytest.skip("no hunting activity node found in Animal fur tree")
    we_base = (node_base.get('metrics') or {}).get('stats_used', {}).get('WE', 0.0)

    # Toggle still OFF, but pin a Fine input on the hunting node.
    nodes_pin = build_crafting_tree(target, game_data, sd)
    hn = _hunting_node_raw(nodes_pin)
    assert hn is not None
    hn.setdefault('gear_config', {})['user_input_items'] = {
        '0': {'name': 'Iron arrows (Fine)', 'is_fine': True, 'rarity': 'fine',
              'itemId': 'iron_arrows_fine', 'input_type': 'keyword',
              'input_reference': 'arrows'}
    }
    calculate_tree(nodes_pin, _gs(use_fine_inputs=False), game_data, sd)
    node_pin = _hunting_node(nodes_pin)
    we_pin = (node_pin.get('metrics') or {}).get('stats_used', {}).get('WE', 0.0)
    assert we_pin > we_base + 0.35, (
        f"manual Fine pin should apply +0.40 WE with global toggle OFF "
        f"(base={we_base}, pinned={we_pin})")


def _hunting_node_raw(nodes):
    """Find the hunting activity node BEFORE metrics are computed (source_id or
    underlying_source_id contains 'hunting')."""
    for n in nodes:
        src = (n.get('source_id') or '')
        under = (n.get('underlying_source_id') or '')
        if 'hunting' in src.lower() or 'hunting' in under.lower():
            return n
    return None
