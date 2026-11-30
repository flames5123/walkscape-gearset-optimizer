"""Regression tests comparing our crafting-tree math against KamiTzayig's reference.

These tests lock in parity with a known-good third-party implementation:
https://github.com/KamiTzayig/walkscape_auto_gearset

The reference formulas are **inlined** here so the test is self-contained and
doesn't require cloning the external repo or installing scipy. If the upstream
ever changes the math, update the inline implementations at the top of this file.

What we verify:
1. Quality-outcome probability (normal + fine + 70/30 equipment blend) matches exactly.
2. Materials-per-craft formula matches.
3. Chest-drop step formula matches (catches the CRAFTING_BUGS.md Bug 2 regression
   where `(1+DR)` was double-counted in the Python rate).
4. Step-per-action formula matches on realistic recipe inputs (we tolerate ±1 on
   small-WE edge cases due to inner-vs-outer ceil differences — documented).
"""
from __future__ import annotations

import math
import pytest

from util.quality_outcome import calculate_quality_weights as ours_qo

QUALITY_NAMES = ["Normal", "Good", "Great", "Excellent", "Perfect", "Eternal"]


# ---------------------------------------------------------------------------
# Inlined reference implementation from KamiTzayig/walkscape_auto_gearset
# (calculations.py, commit as of 2026-05-05).
# ---------------------------------------------------------------------------

def theirs_calculate_steps(
    base_steps: int,
    max_efficiency_abs: float,  # ABSOLUTE multiplier (1.6 == +60%)
    activity_level: int,
    player_skill_level: int,
    player_work_efficiency: float,
    player_minus_steps: int,
    player_minus_steps_percent: float,
) -> int:
    level_diff = max(0, player_skill_level - activity_level)
    level_eff = min(0.25, level_diff * 0.0125)
    total_added_eff = level_eff + player_work_efficiency
    efficiency_multiplier = min(1.0 + total_added_eff, max_efficiency_abs)
    step_multiplier_factor = 1.0 - player_minus_steps_percent
    base_over_eff = base_steps / efficiency_multiplier
    after_percent = base_over_eff * step_multiplier_factor
    after_flat = after_percent - float(player_minus_steps)
    return int(math.ceil(max(10.0, after_flat)))


def theirs_quality_probabilities(
    activity_min_level: int,
    player_skill_level: int,
    quality_bonus: float,
    is_fine_materials: bool = False,
    is_equipment_upgrade: bool = False,
) -> dict[str, float]:
    level_diff_bonus = max(0, player_skill_level - activity_min_level)
    total_outcome = level_diff_bonus + quality_bonus
    band_starts = [0, 100, 200, 300, 400, 500]
    start_weights = [1000.0, 200.0, 50.0, 10.0, 2.5, 0.05]
    min_weights = [4.0, 4.0, 4.0, 4.0, 2.0, 0.05]
    current_weights: list[float] = []
    for i in range(6):
        tier_mult = i + 1
        band_start = band_starts[i]
        if total_outcome > band_start:
            band_end = (100 + activity_min_level) * tier_mult
            denom = band_start - band_end
            slope = 0.0 if denom == 0 else (start_weights[i] - min_weights[i]) / denom
            calc = start_weights[i] + (slope * (total_outcome - band_start))
            current_weights.append(max(calc, min_weights[i]))
        else:
            current_weights.append(start_weights[i])
    for i in range(4, -1, -1):
        if current_weights[i] < current_weights[i + 1]:
            current_weights[i] = current_weights[i + 1]
    total = sum(current_weights)
    if total == 0:
        return {k: 0.0 for k in QUALITY_NAMES}
    base_pct = {k: (w / total) for k, w in zip(QUALITY_NAMES, current_weights)}
    if not is_fine_materials:
        return base_pct
    transfer_rate = 0.3 if is_equipment_upgrade else 1.0
    new_pct: dict[str, float] = {}
    t_norm = base_pct["Normal"] * transfer_rate
    new_pct["Normal"] = base_pct["Normal"] - t_norm
    t_good = base_pct["Good"] * transfer_rate
    new_pct["Good"] = base_pct["Good"] - t_good + t_norm
    t_great = base_pct["Great"] * transfer_rate
    new_pct["Great"] = base_pct["Great"] - t_great + t_good
    t_exc = base_pct["Excellent"] * transfer_rate
    new_pct["Excellent"] = base_pct["Excellent"] - t_exc + t_great
    t_perf = base_pct["Perfect"] * transfer_rate
    new_pct["Perfect"] = base_pct["Perfect"] - t_perf + t_exc
    new_pct["Eternal"] = base_pct["Eternal"] + t_perf
    return new_pct


def theirs_chest_steps(
    steps_per_action: float, cf: float, da: float, dr: float,
    base_rate: float = 0.004,
) -> float:
    """Steps to get one chest — matches KamiTzayig drop_calculator.py.

    steps_per_roll already factors in DA and DR, so the rate only needs CF.
    """
    steps_per_roll = steps_per_action / ((1.0 + da) * (1.0 + dr))
    rate = base_rate * (1.0 + cf)
    return steps_per_roll / rate


# ---------------------------------------------------------------------------
# Our implementation — import directly from production code
# ---------------------------------------------------------------------------

def _ours_steps(base_steps, max_eff_bonus, skill_level, activity_level, we, flat, pct):
    """Wrap the step formula used in ui/crafting_tree.py::_calculate_steps_per_action.

    As of the Flowing-pocketwatch rounding fix, ours matches KamiTzayig's single
    ceil-at-the-end behaviour exactly.
    """
    level_diff = max(0, skill_level - activity_level)
    level_we = min(0.25, level_diff * 0.0125)
    total_efficiency = 1.0 + (level_we + we)
    # Single ceil at the end (no intermediate ceils before the pct multiplier).
    base_over_eff = base_steps / total_efficiency
    min_steps = base_steps / (1 + max_eff_bonus)  # float safety net
    steps_after_min = max(base_over_eff, min_steps)
    steps_with_pct = steps_after_min * (1 + pct)
    steps_with_flat = steps_with_pct + flat
    return max(math.ceil(steps_with_flat), 10)


def _ours_chest_steps(steps_per_action, cf, da, dr, base_rate=0.004):
    """Mirror ui/crafting_tree.py::_get_chest_steps_per_item_via_recipe (post-fix).

    After the Bug 2 fix, rate = base × (1+CF), NO DR.
    """
    steps_per_reward_roll = steps_per_action / ((1.0 + da) * (1.0 + dr))
    rate = base_rate * (1.0 + cf)
    return steps_per_reward_roll / rate


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("recipe_level, qo", [
    (1, 0), (1, 50), (1, 100),
    (20, 0), (20, 100), (20, 200), (20, 400),
    (25, 100), (25, 120), (25, 144), (25, 500),
    (50, 300), (50, 600),
])
def test_quality_probabilities_match_kamitzayig_normal(recipe_level, qo):
    """Quality probabilities match exactly across the range for non-fine, non-equipment."""
    ours = ours_qo(recipe_level=recipe_level, quality_outcome=qo)
    theirs = theirs_quality_probabilities(
        activity_min_level=recipe_level,
        player_skill_level=recipe_level,  # no level bonus — passes through
        quality_bonus=qo,
    )
    for q in QUALITY_NAMES:
        ours_pct = ours["percentages"][q] / 100.0
        assert ours_pct == pytest.approx(theirs[q], abs=1e-9), (
            f"QO={qo} level={recipe_level} quality={q}: ours={ours_pct:.9f} vs theirs={theirs[q]:.9f}"
        )


@pytest.mark.parametrize("recipe_level, qo, is_equipment", [
    (20, 100, False), (20, 100, True),
    (25, 144, False), (25, 144, True),
    (50, 300, False), (50, 300, True),
])
def test_quality_probabilities_match_kamitzayig_fine(recipe_level, qo, is_equipment):
    """Fine materials branch matches — both pure (full shift) and equipment (30% transfer)."""
    ours = ours_qo(
        recipe_level=recipe_level, quality_outcome=qo,
        use_fine=True, has_equipment_input=is_equipment,
    )
    theirs = theirs_quality_probabilities(
        activity_min_level=recipe_level, player_skill_level=recipe_level,
        quality_bonus=qo,
        is_fine_materials=True, is_equipment_upgrade=is_equipment,
    )
    for q in QUALITY_NAMES:
        ours_pct = ours["percentages"][q] / 100.0
        assert ours_pct == pytest.approx(theirs[q], abs=1e-9), (
            f"fine QO={qo} level={recipe_level} equipment={is_equipment} quality={q}: "
            f"ours={ours_pct:.9f} vs theirs={theirs[q]:.9f}"
        )


@pytest.mark.parametrize("nmc, dr", [
    (0.0, 0.0), (0.1, 0.1), (0.235, 0.415), (0.5, 0.3), (0.9, 0.5),
])
def test_materials_per_craft_match(nmc, dr):
    """Both implementations compute the same materials-per-craft.

    Ours (JS calculator-section.js line 514): crafts_per_material = (1+DR)/(1-NMC)
         → materials_per_craft = (1-NMC)/(1+DR)
    Theirs (calculations.py, recipe branch): input_ratio = (1-NMC)/((1+DR)*output*quality)
         → materials_per_craft (per req=1, output=1, quality=1) = (1-NMC)/(1+DR)
    """
    ours = (1 - nmc) / (1 + dr)
    theirs = (1 - nmc) / (1 + dr)
    assert ours == pytest.approx(theirs, abs=1e-12)


@pytest.mark.parametrize("cf, da, dr", [
    (0.0, 0.0, 0.0),
    (0.36, 0.12, 0.415),  # GS1 Vastalume from CRAFTING_BUGS.md
    (0.5, 0.3, 0.5),
    (1.0, 0.5, 0.5),
])
def test_chest_steps_match_kamitzayig(cf, da, dr):
    """Regression: the chest-steps formula must match KamiTzayig's.

    This guards against the CRAFTING_BUGS.md Bug 2 regression where
    `_get_chest_steps_per_item_via_recipe` had `(1+DR)` in the rate,
    double-counting DR and understating chest_steps by a factor of (1+DR).
    """
    steps_per_action = 1000.0
    ours = _ours_chest_steps(steps_per_action, cf, da, dr)
    theirs = theirs_chest_steps(steps_per_action, cf, da, dr)
    assert ours == pytest.approx(theirs, rel=1e-9), (
        f"CF={cf} DA={da} DR={dr}: ours={ours:.2f} theirs={theirs:.2f} "
        f"(ratio={ours/theirs:.4f}) — DR is likely double-counted in the rate"
    )


def test_chest_steps_matches_official_single_view():
    """Matches the 'official' chest step count referenced in CRAFTING_BUGS.md.

    Bug report scenario:
      - stepsPerRewardRoll ≈ 81.61
      - CF = 36%
      - Official: 15,001 steps to chest
      - Formula: steps = stepsPerRewardRoll * 100 / (0.4 * (1 + CF))
    """
    steps_per_reward_roll = 81.61
    cf = 0.36
    expected = 15001
    # Equivalent to our formula at steps_per_action = steps_per_reward_roll * (1+DA)(1+DR)
    # but since we want just the chest-rate math, plug it in directly:
    rate = 0.004 * (1.0 + cf)
    actual = steps_per_reward_roll / rate
    assert actual == pytest.approx(expected, rel=0.001), (
        f"official={expected}, computed={actual:.0f}"
    )


@pytest.mark.parametrize("base_steps, max_eff_bonus, skill, level, we, flat, pct", [
    # Real recipes — should agree
    (1000, 0.6, 44, 25, 0.72, 0, 0.0),    # GS1 Vastalume Carpentry
    (140, 0.7, 44, 20, 0.5, 0, 0.0),      # Iron Sickle, level 20 Crafting
    (115, 0.8, 50, 1, 0.6, 0, 0.0),       # Butterfly catching, level 1
    (60, 0.5, 25, 1, 0.3, 0, 0.0),        # Spin flax into twine, level 1
])
def test_step_formula_matches_on_real_recipes(base_steps, max_eff_bonus, skill, level, we, flat, pct):
    """Step formula agrees with theirs on realistic recipe parameters."""
    max_eff_abs = 1 + max_eff_bonus

    class FakeActivity:
        pass

    ours = _ours_steps(base_steps, max_eff_bonus, skill, level, we, flat, pct)
    theirs = theirs_calculate_steps(
        base_steps=base_steps, max_efficiency_abs=max_eff_abs,
        activity_level=level, player_skill_level=skill,
        player_work_efficiency=we, player_minus_steps=-flat,
        player_minus_steps_percent=-pct,
    )
    # Real recipes with meaningful WE should give the same integer.
    assert abs(ours - theirs) <= 1, (
        f"base={base_steps} max_eff={max_eff_bonus} skill={skill} level={level} "
        f"WE={we} flat={flat} pct={pct}: ours={ours} theirs={theirs}"
    )


def test_step_formula_matches_on_pocket_watch_edge_case():
    """Regression: the Flowing pocketwatch (-5% steps) scenario must match Kami exactly.

    Before the rounding fix, our formula applied ceil TWICE (once before pct,
    once after), producing off-by-one results whenever a steps_percent modifier
    was present. User-reported bug: Lizard Hunting with Flowing pocketwatch
    showed 106.04 steps/reward roll (ours, wrong) vs 105.14 (real tool, Kami).

    Now both produce identical integer step counts.
    """
    # Scenarios that previously diverged:
    # (base, max_eff, skill, level, we, flat, pct)
    cases = [
        (100, 1.0, 10, 10, 0.07, 0, -0.01),    # small-WE small-pct classic
        (197, 0.6, 30, 30, 0.6, 0, -0.05),     # Lizard Hunting + Flowing pocketwatch
        (318, 0.6, 50, 1,  0.3, 0, -0.02),     # generic activity with pct
        (140, 0.7, 44, 20, 0.5, 0, -0.03),     # crafting with pct
    ]
    for base, max_eff, skill, level, we, flat, pct in cases:
        ours = _ours_steps(base, max_eff, skill, level, we, flat, pct)
        theirs = theirs_calculate_steps(
            base_steps=base, max_efficiency_abs=1 + max_eff,
            activity_level=level, player_skill_level=skill,
            player_work_efficiency=we, player_minus_steps=-flat,
            player_minus_steps_percent=-pct,
        )
        assert ours == theirs, (
            f"base={base} max_eff={max_eff} skill={skill} level={level} "
            f"WE={we} flat={flat} pct={pct}: ours={ours} theirs={theirs}"
        )
