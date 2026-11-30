"""Regression: Double Action (DA) and Double Rewards (DR) each cap at 100% (1.0).

Any excess is wasted, mirroring the Work Efficiency max cap. Negatives pass
through unchanged. Bug report 03393497-14bf-4894-8309-47d4b7192809.
"""
import math
from util.activity_metrics import calculate_activity_metrics, calculate_crafting_metrics


def _act(da, dr):
    return calculate_activity_metrics(
        100, 10, 0.6, total_stats={'double_action': da, 'double_rewards': dr})


def _craft(da, dr):
    return calculate_crafting_metrics(
        100, 10, 0.6, total_stats={'double_action': da, 'double_rewards': dr,
                                   'no_materials_consumed': 0.0})


def test_activity_over_cap_equals_at_cap():
    over = _act(1.5, 1.2)
    at = _act(1.0, 1.0)
    assert math.isclose(over['steps_per_reward_roll'], at['steps_per_reward_roll'])
    assert math.isclose(over['expected_steps_per_action'], at['expected_steps_per_action'])


def test_activity_under_cap_is_distinct():
    under = _act(0.3, 0.2)
    at = _act(1.0, 1.0)
    # Under the cap, fewer DA/DR means MORE steps per reward roll.
    assert under['steps_per_reward_roll'] > at['steps_per_reward_roll']


def test_activity_negative_passes_through():
    # min(x, 1.0) must NOT clamp negatives (e.g. Wraithwater services).
    neg = _act(-0.1, -0.1)
    zero = _act(0.0, 0.0)
    assert neg['steps_per_reward_roll'] > zero['steps_per_reward_roll']


def test_crafting_over_cap_equals_at_cap():
    over = _craft(1.5, 1.4)
    at = _craft(1.0, 1.0)
    assert math.isclose(over['crafts_per_material'], at['crafts_per_material'])
    assert math.isclose(over['expected_steps_per_item'], at['expected_steps_per_item'])


def test_exact_coins_numerator_caps_dr():
    from util.exact_coins_optimizer import ExactCoinsOptimizer
    opt = ExactCoinsOptimizer()
    opt._C0 = 10.0
    over = opt.numerator(0.0, {'dr': 1.5, 'A_coins': 0.0})
    at = opt.numerator(0.0, {'dr': 1.0, 'A_coins': 0.0})
    assert math.isclose(over, at)


def test_exact_gearset_steps_caps_da():
    from util.exact_activity_xp_optimizer import ExactXpOptimizer
    opt = ExactXpOptimizer()
    base = {'A_xp': 0.0, 'P_xp': 0.0, 'W': 0.0, 'S_add': 0.0, 'S_pct': 0.0}
    over = opt.steps(100, 0.0, 0.0, {**base, 'B': 1.5})
    at = opt.steps(100, 0.0, 0.0, {**base, 'B': 1.0})
    assert math.isclose(over, at)
