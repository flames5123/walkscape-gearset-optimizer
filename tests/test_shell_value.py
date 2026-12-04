"""Regression tests for util/shell_value.py — the 'cat:sea_shells' synthetic
aggregator that mirrors util/coin_value.py's coin aggregator.

Covers:
  - CHEST_SHELL_VALUES is computed at module load with linear-expectation
    math (matches the user-confirmed 10.65 shells/Coral chest).
  - get_drop_shell_value resolves direct shells (1.0), fine shells (10.0,
    via Material.SEA_SHELL_FINE.special_sell), and shell-bearing chests
    (CHEST_SHELL_VALUES[ref]).
  - compute_shell_targets_for_activity rolls up direct + chest + fine
    contributions into a single steps_per_shell value.
  - The aggregator handles the flatpack-shark fallback case (no native
    shell drops, all shells via IF expansion).
  - compute_shells_per_craft_for_recipe handles chest-producing recipes.
"""
from __future__ import annotations


# ---------------------------------------------------------------------------
# Test fixtures: minimal stub for DropEntry + Activity.
# ---------------------------------------------------------------------------

class _Quantity:
    def __init__(self, avg=1.0, min_qty=1, max_qty=1):
        self.average = avg
        self.min_qty = min_qty
        self.max_qty = max_qty


class _DropStub:
    """Mirrors the DropEntry shape util/shell_value uses."""
    def __init__(self, item_name, item_ref=None, chance_percent=0.0,
                 quantity=None):
        self.item_name = item_name
        self.item_ref = item_ref
        self.chance_percent = chance_percent
        self.quantity = quantity or _Quantity()


class _Activity:
    def __init__(self, drop_table=None, secondary_drop_table=None):
        self.drop_table = drop_table or []
        self.secondary_drop_table = secondary_drop_table or []


# ---------------------------------------------------------------------------
# CHEST_SHELL_VALUES — module-load computation.
# ---------------------------------------------------------------------------

def test_chest_shell_values_includes_three_known_chests():
    """The three Container.* with Sea shell drops in the catalog must be
    discovered automatically at module load."""
    from util.shell_value import CHEST_SHELL_VALUES
    assert 'Container.CORAL_CHEST' in CHEST_SHELL_VALUES
    assert 'Container.SUNKEN_CHEST' in CHEST_SHELL_VALUES
    assert 'Container.CHEST_OF_SYRENTHIA' in CHEST_SHELL_VALUES


def test_coral_chest_uses_linear_expectation_math():
    """Coral chest sea shell drop is 26.5714% per roll, qty 6-12 (avg 9),
    4 rolls per chest, fine fold factor 1.09 → ~10.43 shells/chest.

    Formula matches util/coin_value's chest computation (linear
    expectation across rolls), NOT the compound 'at least one drop'
    probability. Confirmed in design discussion.
    """
    from util.shell_value import CHEST_SHELL_VALUES
    expected = 4 * 0.265714 * 9 * (0.99 + 0.01 * 10)  # = 10.4266
    actual = CHEST_SHELL_VALUES['Container.CORAL_CHEST']
    assert abs(actual - expected) < 0.001


def test_sunken_chest_value_smaller_than_coral():
    """Sunken chest: 10.172% × avg 4 × 4 rolls × 1.09 ≈ 1.77.
    Sanity check it's under Coral's value."""
    from util.shell_value import CHEST_SHELL_VALUES
    sunken = CHEST_SHELL_VALUES['Container.SUNKEN_CHEST']
    coral = CHEST_SHELL_VALUES['Container.CORAL_CHEST']
    assert abs(sunken - 1.774) < 0.01
    assert sunken < coral


def test_non_shell_chests_excluded():
    """Chests without sea shells in their drop tables should NOT appear in
    CHEST_SHELL_VALUES (e.g., Coin pouch, Mining chest)."""
    from util.shell_value import CHEST_SHELL_VALUES
    assert 'Container.COIN_POUCH' not in CHEST_SHELL_VALUES
    assert 'Container.MINING_CHEST' not in CHEST_SHELL_VALUES


# ---------------------------------------------------------------------------
# get_drop_shell_value — per-drop resolver.
# ---------------------------------------------------------------------------

def test_drop_shell_value_for_base_sea_shell():
    from util.shell_value import get_drop_shell_value
    assert get_drop_shell_value(_DropStub('Sea shell', 'Material.SEA_SHELL')) == 1.0


def test_drop_shell_value_for_fine_sea_shell():
    """SEA_SHELL_FINE.special_sell = (10, Material.SEA_SHELL) → 10."""
    from util.shell_value import get_drop_shell_value
    assert get_drop_shell_value(_DropStub('Sea shell (Fine)', 'Material.SEA_SHELL_FINE')) == 10.0


def test_drop_shell_value_for_coral_chest():
    from util.shell_value import get_drop_shell_value, CHEST_SHELL_VALUES
    val = get_drop_shell_value(_DropStub('Coral chest', 'Container.CORAL_CHEST'))
    assert val == CHEST_SHELL_VALUES['Container.CORAL_CHEST']


def test_drop_shell_value_zero_for_unrelated_drop():
    from util.shell_value import get_drop_shell_value
    assert get_drop_shell_value(_DropStub('Pirate hat', 'Item.PIRATE_HAT')) == 0.0
    assert get_drop_shell_value(_DropStub('Coins')) == 0.0


def test_drop_fine_shell_value_only_on_base_sea_shell():
    """get_drop_fine_shell_value returns 10 only for Material.SEA_SHELL
    base drops (since their fine variant special_sells for 10). Other
    drops return 0 — chests don't have a 'fine variant' (their internal
    fine bonus is already folded into CHEST_SHELL_VALUES at module load)."""
    from util.shell_value import get_drop_fine_shell_value
    assert get_drop_fine_shell_value(_DropStub('Sea shell', 'Material.SEA_SHELL')) == 10.0
    assert get_drop_fine_shell_value(_DropStub('Coral chest', 'Container.CORAL_CHEST')) == 0.0
    assert get_drop_fine_shell_value(_DropStub('Pirate hat', 'Item.PIRATE_HAT')) == 0.0


# ---------------------------------------------------------------------------
# compute_shell_targets_for_activity — full aggregator.
# ---------------------------------------------------------------------------

def test_aggregator_combines_direct_and_fine():
    """Direct sea shells at 50 steps/shell + fine sea shells at 2500
    steps/shell folded as 10× normals:
        shells_per_step = 1/50 + 10/2500 = 0.024
        steps_per_shell = 1/0.024 ≈ 41.67
    """
    from util.shell_value import compute_shell_targets_for_activity, SHELL_TARGET
    activity = _Activity(drop_table=[_DropStub('Sea shell', 'Material.SEA_SHELL')])
    drop_rates = {'Sea shell': 50.0, 'Sea shell (Fine)': 2500.0}
    out = compute_shell_targets_for_activity(activity, drop_rates, stats={})
    assert abs(out[SHELL_TARGET] - 41.6667) < 0.01


def test_aggregator_combines_direct_only():
    """No fine variant in drop_rates → just the base rate is used."""
    from util.shell_value import compute_shell_targets_for_activity, SHELL_TARGET
    activity = _Activity(drop_table=[_DropStub('Sea shell', 'Material.SEA_SHELL')])
    drop_rates = {'Sea shell': 100.0}
    out = compute_shell_targets_for_activity(activity, drop_rates, stats={})
    assert out[SHELL_TARGET] == 100.0


def test_aggregator_includes_chest_contribution():
    """A chest at 1000 steps/chest with shells_per_chest=10.65 contributes
    10.65/1000 = 0.01065 shells/step, so steps_per_shell ≈ 93.9."""
    from util.shell_value import (
        compute_shell_targets_for_activity, SHELL_TARGET, CHEST_SHELL_VALUES,
    )
    activity = _Activity(drop_table=[_DropStub('Coral chest', 'Container.CORAL_CHEST')])
    drop_rates = {'Coral chest': 1000.0}
    out = compute_shell_targets_for_activity(activity, drop_rates, stats={})
    expected = 1.0 / (CHEST_SHELL_VALUES['Container.CORAL_CHEST'] / 1000.0)
    assert abs(out[SHELL_TARGET] - expected) < 0.5


def test_aggregator_combines_all_three_sources():
    """Direct + fine + chest together: per-step yields sum harmonically."""
    from util.shell_value import (
        compute_shell_targets_for_activity, SHELL_TARGET, CHEST_SHELL_VALUES,
    )
    activity = _Activity(
        drop_table=[
            _DropStub('Sea shell', 'Material.SEA_SHELL'),
            _DropStub('Coral chest', 'Container.CORAL_CHEST'),
        ],
    )
    drop_rates = {
        'Sea shell': 50.0,
        'Sea shell (Fine)': 2500.0,
        'Coral chest': 1000.0,
    }
    out = compute_shell_targets_for_activity(activity, drop_rates, stats={})
    coral_v = CHEST_SHELL_VALUES['Container.CORAL_CHEST']
    expected_per_step = (1 / 50.0) + (10 / 2500.0) + (coral_v / 1000.0)
    expected = 1.0 / expected_per_step
    assert abs(out[SHELL_TARGET] - expected) < 0.01


def test_aggregator_returns_inf_when_no_shell_sources():
    """Activity with no shell-yielding drops (and no IF expansion in
    stats) → infinity sentinel for the optimizer's 'no target' path."""
    from util.shell_value import compute_shell_targets_for_activity, SHELL_TARGET
    activity = _Activity(drop_table=[_DropStub('Pirate hat', 'Item.PIRATE_HAT')])
    drop_rates = {'Pirate hat': 100.0}
    out = compute_shell_targets_for_activity(activity, drop_rates, stats={})
    assert out[SHELL_TARGET] == float('inf')


def test_aggregator_returns_inf_for_empty_drop_rates():
    from util.shell_value import compute_shell_targets_for_activity, SHELL_TARGET
    activity = _Activity()
    out = compute_shell_targets_for_activity(activity, {}, stats={})
    assert out[SHELL_TARGET] == float('inf')


def test_aggregator_handles_flatpack_shark_via_if_expansion():
    """Flatpack shark adds ItemFindingCategory.SEA_SHELLS to the gear
    stats. The aggregator's _collect_activity_drops_with_equipment
    re-expands IF stats so shells appear in the combined drops list,
    and drop_rates['Sea shell'] is populated by the activity scorer
    (via Activity.get_expected_drop_rate's IF-expansion path).
    """
    from util.shell_value import compute_shell_targets_for_activity, SHELL_TARGET
    # Activity has no native sea shell drop, but flatpack shark gives
    # ItemFindingCategory.SEA_SHELLS=2.0% per roll. The activity scorer
    # would inject 'Sea shell' into drop_rates with a steps_per_shell
    # value derived from the IF stat. Simulate that here.
    activity = _Activity(drop_table=[_DropStub('Pirate hat', 'Item.PIRATE_HAT')])
    drop_rates = {
        'Pirate hat': 100.0,
        'Sea shell': 200.0,  # populated via IF expansion
    }
    stats = {'ItemFindingCategory.SEA_SHELLS': 2.0}
    out = compute_shell_targets_for_activity(activity, drop_rates, stats=stats)
    assert out[SHELL_TARGET] == 200.0  # 1 / (1/200) = 200


# ---------------------------------------------------------------------------
# compute_shells_per_craft_for_recipe — recipe path.
# ---------------------------------------------------------------------------

def test_recipe_shell_compute_handles_chest_drops():
    """A recipe whose drop_table emits a Coral chest at 50% chance with
    chest_finding=0 should yield 0.5 × CHEST_SHELL_VALUES[Coral] shells
    per craft."""
    from util.shell_value import (
        compute_shells_per_craft_for_recipe, CHEST_SHELL_VALUES,
    )

    class _Recipe:
        quantity = 1
        drop_table = [{
            'item_ref': 'Container.CORAL_CHEST',
            'item_name': 'Coral chest',
            'chance_percent': 50.0,
            'multi_roll_count': 1,
            'quantity_min': 1,
            'quantity_max': 1,
        }]
        def get_output_item_object(self):
            return None

    out = compute_shells_per_craft_for_recipe(_Recipe(), total_stats={})
    expected = 0.5 * CHEST_SHELL_VALUES['Container.CORAL_CHEST']
    assert abs(out - expected) < 0.001


def test_recipe_shell_compute_applies_chest_finding_bonus():
    """chest_finding=0.5 (50% bonus) should multiply the chest drop rate."""
    from util.shell_value import (
        compute_shells_per_craft_for_recipe, CHEST_SHELL_VALUES,
    )

    class _Recipe:
        quantity = 1
        drop_table = [{
            'item_ref': 'Container.CORAL_CHEST',
            'item_name': 'Coral chest',
            'chance_percent': 50.0,
            'multi_roll_count': 1,
            'quantity_min': 1,
            'quantity_max': 1,
        }]
        def get_output_item_object(self):
            return None

    out = compute_shells_per_craft_for_recipe(_Recipe(), total_stats={'chest_finding': 0.5})
    expected = 0.5 * 1.5 * CHEST_SHELL_VALUES['Container.CORAL_CHEST']
    assert abs(out - expected) < 0.001


def test_recipe_shell_compute_zero_for_recipe_without_shells():
    from util.shell_value import compute_shells_per_craft_for_recipe

    class _Recipe:
        quantity = 1
        drop_table = []
        def get_output_item_object(self):
            return None

    out = compute_shells_per_craft_for_recipe(_Recipe(), total_stats={})
    assert out == 0.0
