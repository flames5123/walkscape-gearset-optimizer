#!/usr/bin/env python3
"""
Shared activity and crafting metrics calculations.

Provides pure mathematical formulas for calculating activity efficiency metrics
that are used across multiple tools (optimizers, analyzers, etc.).

Functions:
- calculate_activity_metrics() - Calculate steps/action, steps/reward, XP/step
- calculate_crafting_metrics() - Calculate crafting efficiency metrics  
- aggregate_gearset_stats() - Sum stats from items, level bonus, collectibles
"""

# Standard library imports
import math
from typing import Dict, Optional

from util.item_utils import STEP_NOISE

# Game rule (Work Efficiency mechanics): the TOTAL efficiency multiplier
# (base 100% + added WE, after the max cap) is floored at 1%. Per the wiki:
# "These bonuses are then added to the base 100% efficiency... If your
# calculated efficiency is negative or zero it is set to a minimum of 1%."
# Without this floor, negative-WE gear drives total_efficiency to 0 (crash)
# or negative (the min_steps safety net then inverts to the FEWEST steps).
MIN_TOTAL_EFFICIENCY = 0.01

# ============================================================================
# ACTIVITY METRICS
# ============================================================================

def calculate_activity_metrics(
    base_steps: int,
    base_xp: int,
    max_efficiency: float,
    total_stats: Optional[Dict[str, float]] = None,
    # Legacy individual parameters (deprecated, use total_stats instead)
    work_efficiency: Optional[float] = None,
    double_action: Optional[float] = None,
    double_rewards: Optional[float] = None,
    steps_add: Optional[int] = None,
    steps_percent: Optional[float] = None,
    bonus_xp_percent: float = 0.0,
    bonus_xp_add: float = 0.0,
    instant_actions: bool = False,
) -> Dict[str, float]:
    """
    Calculate all activity efficiency metrics from base stats and gear bonuses.
    
    Pure mathematical calculation with no side effects.
    All percentage values should be in decimal format (0.15 = 15%).
    
    Can be called two ways:
    1. New way: calculate_activity_metrics(base_steps, base_xp, max_eff, total_stats=stats_dict)
    2. Legacy way: calculate_activity_metrics(base_steps, base_xp, max_eff, work_efficiency=0.5, ...)
    
    Args:
        base_steps: Base steps from activity
        base_xp: Base XP from activity
        max_efficiency: Maximum work efficiency cap (e.g., 0.60 = 60%)
        total_stats: Dictionary of all stats (new way, preferred)
        work_efficiency: Total WE as decimal (legacy, deprecated)
        double_action: Total DA as decimal (legacy, deprecated)
        double_rewards: Total DR as decimal (legacy, deprecated)
        steps_add: Flat steps modifier (legacy, deprecated)
        steps_percent: Percentage steps modifier (legacy, deprecated)
        bonus_xp_percent: Bonus XP percentage as decimal (0.10 = 10%)
        bonus_xp_add: Flat bonus XP (e.g., 5)
        
    Returns:
        Dictionary with calculated metrics:
        - expected_steps_per_action: Expected steps per action (with DA)
        - steps_per_reward_roll: Steps per reward roll
        - primary_xp_per_step: XP gained per step
        - reward_rolls_per_step: Reward rolls per step (inverse of steps_per_reward_roll)
    """
    # If total_stats provided, extract values from it
    if total_stats is not None:
        work_efficiency = total_stats.get('work_efficiency', 0.0)
        double_action = total_stats.get('double_action', 0.0)
        double_rewards = total_stats.get('double_rewards', 0.0)
        steps_add = int(total_stats.get('steps_add', 0))
        steps_percent = total_stats.get('steps_percent', 0.0)
        bonus_xp_percent = total_stats.get('bonus_xp_percent', 0.0)
        bonus_xp_add = total_stats.get('bonus_xp_add', 0.0)
    else:
        # Use legacy parameters (with defaults for backward compatibility)
        if work_efficiency is None:
            work_efficiency = 0.0
        if double_action is None:
            double_action = 0.0
        if double_rewards is None:
            double_rewards = 0.0
        if steps_add is None:
            steps_add = 0
        if steps_percent is None:
            steps_percent = 0.0
    
    # Instant-actions mode: zero out all step-influencing stats.
    # When actions complete instantly, WE/flat/pct are irrelevant — they neither
    # help nor hurt. DA and DR are NOT zeroed; they remain beneficial.
    if instant_actions:
        work_efficiency = 0.0
        steps_add = 0
        steps_percent = 0.0
    capped_we = min(work_efficiency, max_efficiency)
    # Game rule: Double Action and Double Rewards each cap at 100% (1.0). Any
    # excess is wasted, mirroring the Work Efficiency max cap above. Negatives
    # pass through unchanged.
    double_action = min(double_action, 1.0)
    double_rewards = min(double_rewards, 1.0)
    # Floor the TOTAL efficiency multiplier at 1% (game rule — see
    # MIN_TOTAL_EFFICIENCY). This stops negative-WE gear from crashing
    # (total_efficiency == 0) or inverting the min_steps safety net below into
    # the FEWEST possible steps.
    total_efficiency = max(1.0 + capped_we, MIN_TOTAL_EFFICIENCY)
    # Match the game's formula (per KamiTzayig reference): single ceil at the END
    # of the chain. Applying ceil before the pct multiplier introduces off-by-one
    # errors (e.g. Flowing pocketwatch -5% on Lizard Hunting reads 105.86 with an
    # early ceil versus the real 105.14).
    base_over_eff = base_steps / total_efficiency

    # Enforce minimum steps (at max efficiency) as a safety net in case the WE
    # cap was bypassed upstream. Uses the same float-before-ceil approach.
    min_steps = base_steps / (1 + max_efficiency)
    steps_after_min = max(base_over_eff, min_steps)

    # Apply percentage and flat modifiers (no intermediate ceil).
    steps_with_pct = steps_after_min * (1 + steps_percent)
    steps_with_flat = steps_with_pct + steps_add
    # Single ceil at the end. Apply the minimum-10 floor before the ceil so the
    # result is always an integer >= 10.
    steps_per_single_action = max(math.ceil(steps_with_flat - STEP_NOISE), 10)
    
    # Calculate expected steps with double action
    expected_paid_actions = 1.0 / (1 + double_action)
    expected_steps_per_action = math.ceil(expected_paid_actions * steps_per_single_action)
    
    # Calculate reward efficiency
    rewards_per_completion = (1 + double_rewards) * (1 + double_action)
    steps_per_reward_roll = steps_per_single_action / rewards_per_completion
    
    # Calculate XP efficiency
    # Calculate XP efficiency. Match the UI display formula in
    # ui/static/js/components/activity-info-section.js:
    #   primaryXP = (base * (1 + fineBonus) + add) * (1 + percent)
    # bonus_xp_add is part of the base that percent multiplies — not a flat
    # post-multiplier. Bug: bog_fishing_net showed 3.20 in stats report but
    # 3.254 when equipped — gap was bonus_xp_add * bonus_xp_percent
    # (2 * 15% = 0.3 XP/action). Activities don't consume Fine materials,
    # so fineBonus is 0 here.
    total_xp = (base_xp + bonus_xp_add) * (1 + bonus_xp_percent)
    primary_xp_per_step = total_xp / expected_steps_per_action if expected_steps_per_action > 0 else 0
    
    return {
        'displayed_steps_per_action': steps_per_single_action,
        'expected_steps_per_action': expected_steps_per_action,
        'steps_per_reward_roll': steps_per_reward_roll,
        'primary_xp_per_action': total_xp,
        'primary_xp_per_step': primary_xp_per_step,
        'reward_rolls_per_step': 1.0 / steps_per_reward_roll if steps_per_reward_roll > 0 else 0,
    }

# ============================================================================
# CRAFTING METRICS
# ============================================================================

def calculate_crafting_metrics(
    base_steps: int,
    base_xp: float,
    max_efficiency: float,
    total_stats: Optional[Dict[str, float]] = None,
    # Legacy individual parameters (deprecated, use total_stats instead)
    work_efficiency: Optional[float] = None,
    double_action: Optional[float] = None,
    double_rewards: Optional[float] = None,
    no_materials_consumed: Optional[float] = None,
    quality_outcome: Optional[float] = None,
    steps_add: Optional[int] = None,
    steps_percent: Optional[float] = None,
    bonus_xp_percent: float = 0.0,
    bonus_xp_add: float = 0.0,
    instant_actions: bool = False,
) -> Dict[str, float]:
    """
    Calculate all crafting efficiency metrics from base stats and gear bonuses.
    
    Can be called two ways:
    1. New way: calculate_crafting_metrics(base_steps, base_xp, max_eff, total_stats=stats_dict)
    2. Legacy way: calculate_crafting_metrics(base_steps, base_xp, max_eff, work_efficiency=0.5, ...)
    
    Pure mathematical calculation with no side effects.
    All percentage values should be in decimal format (0.15 = 15%).
    
    Args:
        base_steps: Base steps from recipe
        base_xp: Base XP from recipe
        max_efficiency: Maximum work efficiency cap (e.g., 0.60 = 60%)
        work_efficiency: Total WE as decimal (0.15 = 15%)
        double_action: Total DA as decimal (0.10 = 10%)
        double_rewards: Total DR as decimal (0.05 = 5%)
        no_materials_consumed: Total NMC as decimal (0.03 = 3%)
        quality_outcome: Total QO as integer (e.g., 5)
        steps_add: Flat steps modifier (e.g., -2)
        steps_percent: Percentage steps modifier as decimal (e.g., -0.01 = -1%)
        bonus_xp_percent: Bonus XP percentage as decimal (0.10 = 10%)
        bonus_xp_add: Flat bonus XP (e.g., 5)
        
    Returns:
        Dictionary with calculated metrics:
        - current_steps: Steps per craft action
        - expected_steps_per_action: Expected steps per action (with DA)
        - materials_per_craft: Materials consumed per craft (accounting for DR and NMC)
        - crafts_per_material: Crafts per material unit
        - primary_xp_per_step: XP gained per step
        - quality_outcome: Total quality outcome bonus
    """
    # If total_stats provided, extract values from it
    if total_stats is not None:
        work_efficiency = total_stats.get('work_efficiency', 0.0)
        double_action = total_stats.get('double_action', 0.0)
        double_rewards = total_stats.get('double_rewards', 0.0)
        no_materials_consumed = total_stats.get('no_materials_consumed', 0.0)
        quality_outcome = total_stats.get('quality_outcome', 0.0)
        steps_add = int(total_stats.get('steps_add', 0))
        steps_percent = total_stats.get('steps_percent', 0.0)
        bonus_xp_percent = total_stats.get('bonus_xp_percent', 0.0)
        bonus_xp_add = total_stats.get('bonus_xp_add', 0.0)
    
    # Instant-actions mode: zero out all step-influencing stats.
    # WE, flat steps, and pct steps are irrelevant when actions complete instantly.
    # DA, DR, NMC, QO and all other non-step stats are NOT zeroed.
    if instant_actions:
        work_efficiency = 0.0
        steps_add = 0
        steps_percent = 0.0
    
    # Apply work efficiency (capped at max)
    capped_we = min(work_efficiency, max_efficiency)
    # Game rule: Double Action and Double Rewards each cap at 100% (1.0). Any
    # excess is wasted, mirroring the Work Efficiency max cap above. Negatives
    # pass through unchanged.
    double_action = min(double_action, 1.0)
    double_rewards = min(double_rewards, 1.0)
    # Floor the TOTAL efficiency multiplier at 1% (game rule — see
    # MIN_TOTAL_EFFICIENCY). Prevents negative-WE gear from crashing
    # (total_efficiency == 0) or producing nonsensical step counts.
    total_efficiency = max(1.0 + capped_we, MIN_TOTAL_EFFICIENCY)
    # Match the game's formula (per KamiTzayig reference): single ceil at the END
    # of the chain. Applying ceil before the pct multiplier introduces off-by-one
    # errors whenever a steps_percent modifier is present.
    base_over_eff = base_steps / total_efficiency

    # Apply percentage and flat modifiers (no intermediate ceil).
    steps_with_pct = base_over_eff * (1 + steps_percent)
    steps_with_flat = steps_with_pct + steps_add
    # Single ceil at the end, then apply the game's 10-step-per-action floor.
    # Crafting obeys the SAME minimum-10-steps rule as activities: no action can
    # cost fewer than 10 steps, no matter how much work-efficiency / step-add gear
    # is stacked. The frontend already floors crafts at 10 in every display
    # component (calculator-section, recipe-info-section, item-selection-popup,
    # gearset-comparison-section, drops-section) and the crafting tree floors at
    # 10 too; this backend function was the lone outlier flooring at 1, which made
    # the goals report (Recipes for Chests) under-count steps ~5x for high
    # step-reduction gearsets vs the activity view (bug c61d7623: mud pie showed
    # 2 steps/craft -> ~110 steps/chest instead of the real 10 steps/craft -> 550).
    current_steps = max(math.ceil(steps_with_flat - STEP_NOISE), 10)
    
    # Calculate expected steps with double action (no ceil - keep as float for accurate XP/step)
    expected_paid_actions = 1.0 / (1 + double_action)
    expected_steps_per_action = expected_paid_actions * current_steps
    
    # Calculate material efficiency
    # DR gives extra crafts, NMC reduces material consumption
    crafts_per_material = (1 + double_rewards) / (1 - no_materials_consumed)
    materials_per_craft = 1.0 / crafts_per_material if crafts_per_material > 0 else 1.0
    
    # Calculate expected steps per item (only DR affects items, not DA)
    # DA gives bonus actions, but each action crafts same number of items
    # DR gives bonus items per action
    expected_steps_per_item = expected_steps_per_action / (1 + double_rewards) if double_rewards > 0 else expected_steps_per_action
    
    # Calculate XP efficiency. Match the UI display formula in
    # ui/static/js/components/activity-info-section.js:
    #   primaryXP = (base * (1 + fineBonus) + add) * (1 + percent)
    # See activity-path comment above for context. This is the craft path,
    # which CAN consume Fine materials — but fineBonus is applied
    # elsewhere when this function is called for a Fine recipe (caller
    # multiplies base_xp by 1.75 before passing in). Either way, the order
    # `(base + add) * (1 + percent)` matches the UI exactly.
    total_xp = (base_xp + bonus_xp_add) * (1 + bonus_xp_percent)
    primary_xp_per_step = total_xp / expected_steps_per_action if expected_steps_per_action > 0 else 0
    
    # Calculate XP per material consumed (ignores DR — only NMC and bonus XP matter)
    # Each craft action consumes (1 - NMC) materials on average and gives total_xp XP.
    # DR gives extra items but doesn't change XP or material consumption per action.
    materials_consumed_per_action = (1 - no_materials_consumed) if no_materials_consumed < 1.0 else 0.001
    xp_per_material = total_xp / materials_consumed_per_action if materials_consumed_per_action > 0 else 0
    
    # Calculate chest finding efficiency
    # Chest finding works like other finding bonuses - increases drop rate
    chest_finding = total_stats.get('chest_finding', 0.0) if total_stats else 0.0
    # Base chest drop rate is 0.4% (1/250) per reward roll, modified by chest_finding
    base_chest_rate = 0.004
    chest_rate_with_bonus = base_chest_rate * (1 + chest_finding)
    # Steps per chest = steps per action / (chest rate * (1 + DR))
    # DR affects all drops including chests
    steps_per_chest = expected_steps_per_action / (chest_rate_with_bonus * (1 + double_rewards)) if chest_rate_with_bonus > 0 else 999999
    # Materials per chest = materials consumed per craft * crafts per chest
    # crafts_per_chest = 1 / chest_rate  (per-action: chests = chest_rate × (1+DR),
    #   primary items = (1+DR), so items_per_chest = 1/chest_rate)
    # materials_per_craft already has /(1+DR) baked in (it's materials per
    # primary item), so materials_per_chest = materials_per_craft / chest_rate
    # — NOT materials_per_craft / (chest_rate × (1+DR)). The earlier
    # formula double-counted DR (wiki mechanics: chests, primary items,
    # and all finding-stat drops share the same (1+DR) reward-roll factor,
    # which cancels with the (1+DR) in materials_per_craft).
    materials_per_chest = materials_per_craft / chest_rate_with_bonus if chest_rate_with_bonus > 0 else 999999
    
    return {
        'current_steps': current_steps,
        'expected_steps_per_action': expected_steps_per_action,
        'expected_steps_per_item': expected_steps_per_item,
        'materials_per_craft': materials_per_craft,
        'crafts_per_material': crafts_per_material,
        'primary_xp_per_step': primary_xp_per_step,
        'xp_per_material': xp_per_material,
        'quality_outcome': quality_outcome,
        'steps_for_chest': steps_per_chest,
        'materials_per_chest': materials_per_chest,
    }

# ============================================================================
# STAT AGGREGATION
# ============================================================================

# ============================================================================
# GEARSET STAT AGGREGATION (MOVED TO gearset_utils.py)
# ============================================================================

# For backward compatibility, import from gearset_utils
from util.gearset_utils import aggregate_gearset_stats

# Note: aggregate_gearset_stats has been moved to util/gearset_utils.py
# This import is kept for backward compatibility with existing code
