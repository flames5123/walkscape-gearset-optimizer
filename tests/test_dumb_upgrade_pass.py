"""
Tests for util.dumb_upgrade_pass.apply_dumb_stat_upgrade.

Bug context: production report db0613d9 — user had both clay and golden skydisc
equipped-eligible for wolf hunting; optimizer picked clay because the
differentiating stat (chest_finding) wasn't in the user's objective. The
"dumb" pass should catch these as free upgrades based purely on stat dominance.
"""

import pytest

from util.dumb_upgrade_pass import apply_dumb_stat_upgrade


# ---------------------------------------------------------------------------
# Minimal mocks
# ---------------------------------------------------------------------------

class MockItem:
    """Simulates an inventory item for the purposes of the dumb upgrade pass."""
    _uuid_counter = 0

    def __init__(self, name, slot, stats=None, keywords=None, uuid=None, unlocked=True):
        self.name = name
        self.slot = slot
        self._stats = stats or {}
        self.keywords = keywords or []
        if uuid is None:
            MockItem._uuid_counter += 1
            uuid = f"uuid-{MockItem._uuid_counter}"
        self.uuid = uuid
        self._unlocked = unlocked

    def get_stats_for_skill(self, skill=None, location=None, character=None,
                            set_piece_counts=None, activity=None,
                            achievement_points=None):
        # Return a copy so callers can't mutate our internal dict
        return dict(self._stats)

    def is_unlocked(self, character=None, ignore_gear_requirements=False):
        return self._unlocked


class MockCharacter:
    """Simulates a character's inventory."""

    def __init__(self, items):
        # items: list of (MockItem, qty)
        self.items = {item: qty for item, qty in items}

    def get_skill_level(self, skill):
        return 50


def _make_char(*items):
    """Helper: MockCharacter with quantity 1 for each item."""
    return MockCharacter([(item, 1) for item in items])


# ---------------------------------------------------------------------------
# Core scenario: clay vs golden skydisc (the bug this pass fixes)
# ---------------------------------------------------------------------------

class TestClayVsGoldenSkydisc:
    """Production bug db0613d9: golden skydisc dominates clay skydisc."""

    def test_golden_dominates_clay_on_stat_dominance(self):
        clay = MockItem(
            'Clay skydisc',
            slot='back',
            stats={
                'work_efficiency': 0.04,
                'chest_finding': 0.02,
            },
            keywords=['skydisc', 'frisbee'],
        )
        golden = MockItem(
            'Golden skydisc',
            slot='back',
            stats={
                'work_efficiency': 0.10,
                'chest_finding': 0.05,
            },
            keywords=['skydisc', 'frisbee'],
        )
        char = _make_char(clay, golden)
        gearset = {'back': clay}

        result = apply_dumb_stat_upgrade(gearset, char, skill='hunting')

        assert result['back'] is golden, \
            "Expected golden skydisc to dominate clay on both WE and chest_finding"

    def test_candidate_missing_keyword_is_rejected(self):
        """Activity requires 'frisbee' keyword — candidate without it must not swap in."""
        clay = MockItem(
            'Clay skydisc',
            slot='back',
            stats={'work_efficiency': 0.04},
            keywords=['skydisc', 'frisbee'],
        )
        # Strictly better on WE, but has no frisbee keyword — rejected
        random_backpack = MockItem(
            'Generic backpack',
            slot='back',
            stats={'work_efficiency': 0.10, 'chest_finding': 0.05},
            keywords=['backpack'],
        )
        char = _make_char(clay, random_backpack)
        gearset = {'back': clay}

        result = apply_dumb_stat_upgrade(gearset, char, skill='hunting')

        assert result['back'] is clay, \
            "Candidate must not swap in if it drops required keywords"


# ---------------------------------------------------------------------------
# Strict dominance rules
# ---------------------------------------------------------------------------

class TestStrictDominance:

    def test_swaps_when_candidate_strictly_better_on_one_stat_equal_on_rest(self):
        # User example: C=ChestFinding=5%, K=ChestFinding=5% + WE=10%
        current = MockItem('A', slot='chest',
                           stats={'chest_finding': 0.05},
                           keywords=[])
        candidate = MockItem('B', slot='chest',
                             stats={'chest_finding': 0.05, 'work_efficiency': 0.10},
                             keywords=[])
        char = _make_char(current, candidate)
        result = apply_dumb_stat_upgrade({'chest': current}, char, skill='hunting')
        assert result['chest'] is candidate

    def test_does_not_swap_when_candidate_worse_on_any_stat(self):
        """K has better chest but worse XP — should NOT swap."""
        current = MockItem('A', slot='chest',
                           stats={'chest_finding': 0.05, 'bonus_xp_percent': 0.10},
                           keywords=[])
        candidate = MockItem('B', slot='chest',
                             stats={'chest_finding': 0.10, 'bonus_xp_percent': 0.05},
                             keywords=[])
        char = _make_char(current, candidate)
        result = apply_dumb_stat_upgrade({'chest': current}, char, skill='hunting')
        assert result['chest'] is current, "Mixed-trade-off must not trigger swap"

    def test_does_not_swap_when_candidate_missing_a_stat_current_has(self):
        """ChestFinding vs ChestFinding+WE example, reversed: candidate drops a stat."""
        current = MockItem('A', slot='chest',
                           stats={'chest_finding': 0.05, 'work_efficiency': 0.05},
                           keywords=[])
        candidate = MockItem('B', slot='chest',
                             stats={'work_efficiency': 0.10},  # dropped chest_finding
                             keywords=[])
        char = _make_char(current, candidate)
        result = apply_dumb_stat_upgrade({'chest': current}, char, skill='hunting')
        assert result['chest'] is current, \
            "Candidate missing a stat current has must not swap"

    def test_does_not_swap_when_equal_no_strict_greater(self):
        current = MockItem('A', slot='chest',
                           stats={'chest_finding': 0.05},
                           keywords=[])
        candidate = MockItem('B', slot='chest',
                             stats={'chest_finding': 0.05},
                             keywords=[])
        char = _make_char(current, candidate)
        result = apply_dumb_stat_upgrade({'chest': current}, char, skill='hunting')
        assert result['chest'] is current

    def test_does_not_swap_when_fmf_only_difference(self):
        """FMF is explicitly excluded per user spec ('no FMF')."""
        current = MockItem('A', slot='chest',
                           stats={'fine_material_finding': 0.05},
                           keywords=[])
        candidate = MockItem('B', slot='chest',
                             stats={'fine_material_finding': 0.20},
                             keywords=[])
        char = _make_char(current, candidate)
        result = apply_dumb_stat_upgrade({'chest': current}, char, skill='hunting')
        # FMF is excluded from the dominance check, so no "strictly greater"
        # stat exists → no swap
        assert result['chest'] is current


# ---------------------------------------------------------------------------
# Inventory space: tier 3, tiebreaker only
# ---------------------------------------------------------------------------

class TestInventorySpaceTiebreaker:

    def test_inventory_space_alone_does_not_trigger_swap(self):
        """Per user: inv_space is NOT part of strict-dominance (last-ditch only)."""
        current = MockItem('A', slot='chest',
                           stats={'inventory_space': 10},
                           keywords=[])
        candidate = MockItem('B', slot='chest',
                             stats={'inventory_space': 20},
                             keywords=[])
        char = _make_char(current, candidate)
        result = apply_dumb_stat_upgrade({'chest': current}, char, skill='hunting')
        assert result['chest'] is current, \
            "inventory_space on its own must not trigger a swap (tier 3 is tiebreaker-only)"

    def test_inventory_space_does_not_block_real_upgrade(self):
        """Candidate wins on WE with EQUAL inventory_space: swap.

        Note: a candidate that DROPS inventory_space does NOT swap under
        the 'EVERYTHING is better' rule — see test below. Inventory space
        is tier 3 (can't trigger a swap alone) but it can still block
        one if it would be lost.
        """
        current = MockItem('A', slot='chest',
                           stats={'work_efficiency': 0.05, 'inventory_space': 10},
                           keywords=[])
        candidate = MockItem('B', slot='chest',
                             stats={'work_efficiency': 0.10, 'inventory_space': 10},
                             keywords=[])
        char = _make_char(current, candidate)
        result = apply_dumb_stat_upgrade({'chest': current}, char, skill='hunting')
        assert result['chest'] is candidate, \
            "Equal inv_space must not block a tier-1/tier-2 upgrade"

    def test_inventory_space_drop_blocks_swap(self):
        """Candidate drops inventory_space — blocked even if WE is better.

        Per user spec 'EVERYTHING is better, not a single stat can be
        different': losing any stat the current item had (even tier 3
        inv_space) blocks the swap.
        """
        current = MockItem('A', slot='chest',
                           stats={'work_efficiency': 0.05, 'inventory_space': 10},
                           keywords=[])
        candidate = MockItem('B', slot='chest',
                             stats={'work_efficiency': 0.10, 'inventory_space': 0},
                             keywords=[])
        char = _make_char(current, candidate)
        result = apply_dumb_stat_upgrade({'chest': current}, char, skill='hunting')
        assert result['chest'] is current, \
            "Dropping inventory_space must block the swap"

    def test_inventory_space_fills_empty_slot(self):
        """Per user: (some +inv_space) vs (nothing) → take inv_space."""
        candidate = MockItem('Bag', slot='chest',
                             stats={'inventory_space': 10},
                             keywords=[])
        char = _make_char(candidate)
        result = apply_dumb_stat_upgrade({'chest': None}, char, skill='hunting')
        assert result['chest'] is candidate

    def test_inventory_space_breaks_tie_between_otherwise_equal_dominators(self):
        """Two candidates both dominate current identically on tier1/tier2 —
        candidate with more inventory_space wins (tier 3 tiebreaker).
        """
        current = MockItem('A', slot='chest',
                           stats={},
                           keywords=[])
        low_inv = MockItem('B-low-inv', slot='chest',
                           stats={'work_efficiency': 0.05, 'inventory_space': 0},
                           keywords=[])
        hi_inv = MockItem('B-hi-inv', slot='chest',
                          stats={'work_efficiency': 0.05, 'inventory_space': 20},
                          keywords=[])
        char = _make_char(current, low_inv, hi_inv)
        result = apply_dumb_stat_upgrade({'chest': current}, char, skill='hunting')
        assert result['chest'] is hi_inv


# ---------------------------------------------------------------------------
# Lexicographic tiebreaker order
# ---------------------------------------------------------------------------

class TestLexicographicTiebreaker:
    """User chose order B: WE → DA → DR → XP% → XPBonus → Steps+ → Steps% →
    Chest% → IF → (NMC) → inventory_space."""

    def test_tier1_we_wins_over_tier2(self):
        """Between two dominating candidates, higher WE beats higher chest_finding."""
        current = MockItem('A', slot='chest', stats={}, keywords=[])
        high_we = MockItem('B-high-we', slot='chest',
                           stats={'work_efficiency': 0.20, 'chest_finding': 0.01},
                           keywords=[])
        high_chest = MockItem('B-high-chest', slot='chest',
                              stats={'work_efficiency': 0.01, 'chest_finding': 0.20},
                              keywords=[])
        char = _make_char(current, high_we, high_chest)
        result = apply_dumb_stat_upgrade({'chest': current}, char, skill='hunting')
        assert result['chest'] is high_we

    def test_xp_pct_beats_chest_pct(self):
        """Within tier 2, XP% is listed before chest_finding → wins tiebreaker."""
        current = MockItem('A', slot='chest', stats={}, keywords=[])
        high_xp = MockItem('B-xp', slot='chest',
                           stats={'bonus_xp_percent': 0.20, 'chest_finding': 0.05},
                           keywords=[])
        high_chest = MockItem('B-chest', slot='chest',
                              stats={'bonus_xp_percent': 0.05, 'chest_finding': 0.20},
                              keywords=[])
        char = _make_char(current, high_xp, high_chest)
        result = apply_dumb_stat_upgrade({'chest': current}, char, skill='hunting')
        assert result['chest'] is high_xp


# ---------------------------------------------------------------------------
# NMC (no_materials_consumed) — craft only
# ---------------------------------------------------------------------------

class TestNmcForCrafting:

    def test_nmc_triggers_swap_only_when_include_nmc(self):
        current = MockItem('A', slot='chest', stats={}, keywords=[])
        cand = MockItem('B', slot='chest',
                        stats={'no_materials_consumed': 0.10},
                        keywords=[])
        char = _make_char(current, cand)

        # Without include_nmc (activity/travel), NMC is ignored
        result_no_nmc = apply_dumb_stat_upgrade(
            {'chest': current}, char, skill='crafting', include_nmc=False,
        )
        assert result_no_nmc['chest'] is current

        # With include_nmc=True (craft optimizer), NMC counts
        result_nmc = apply_dumb_stat_upgrade(
            {'chest': current}, char, skill='crafting', include_nmc=True,
        )
        assert result_nmc['chest'] is cand


# ---------------------------------------------------------------------------
# Set-piece / keyword safety
# ---------------------------------------------------------------------------

class TestSetPieceSafety:

    def test_candidate_must_contain_all_current_keywords(self):
        """If current has keyword 'adventuring tool set', candidate must too."""
        current = MockItem(
            'Adventuring piece',
            slot='chest',
            stats={'work_efficiency': 0.02},
            keywords=['adventuring tool set'],
        )
        # Strictly better on WE, but doesn't have the set keyword
        other = MockItem(
            'Random chest',
            slot='chest',
            stats={'work_efficiency': 0.10},
            keywords=[],
        )
        char = _make_char(current, other)
        result = apply_dumb_stat_upgrade(
            {'chest': current, 'head': MockItem('AdvHead', slot='head',
                                                 stats={},
                                                 keywords=['adventuring tool set'])},
            char, skill='hunting',
        )
        assert result['chest'] is current, \
            "Candidate without the set keyword must not replace a set piece"

    def test_candidate_with_superset_keywords_allowed(self):
        current = MockItem('A', slot='chest',
                           stats={'work_efficiency': 0.02},
                           keywords=['frisbee'])
        better = MockItem('B', slot='chest',
                          stats={'work_efficiency': 0.10},
                          keywords=['frisbee', 'skydisc'])  # superset is fine
        char = _make_char(current, better)
        result = apply_dumb_stat_upgrade({'chest': current}, char, skill='hunting')
        assert result['chest'] is better


# ---------------------------------------------------------------------------
# Locked slots & specific-item requirements
# ---------------------------------------------------------------------------

class TestLockedAndRequirements:

    def test_locked_slot_is_not_swapped(self):
        current = MockItem('A', slot='chest',
                           stats={'work_efficiency': 0.02},
                           keywords=[])
        better = MockItem('B', slot='chest',
                          stats={'work_efficiency': 0.20},
                          keywords=[])
        char = _make_char(current, better)
        result = apply_dumb_stat_upgrade(
            {'chest': current}, char, skill='hunting',
            locked_slots={'chest'},
        )
        assert result['chest'] is current

    def test_required_item_name_not_swapped_out(self):
        current = MockItem('Spectral saw', slot='primary',
                           stats={'work_efficiency': 0.02},
                           keywords=[])
        better = MockItem('Better saw', slot='primary',
                          stats={'work_efficiency': 0.20},
                          keywords=[])
        char = _make_char(current, better)
        result = apply_dumb_stat_upgrade(
            {'primary': current}, char, skill='woodcutting',
            required_item_names={'spectral saw'},
        )
        assert result['primary'] is current


# ---------------------------------------------------------------------------
# Multi-slot sanity
# ---------------------------------------------------------------------------

class TestMultipleSlots:

    def test_independent_per_slot_swaps(self):
        """Each slot is considered independently — swaps in one don't block others."""
        c_chest = MockItem('C-chest', slot='chest',
                           stats={'work_efficiency': 0.02},
                           keywords=[])
        c_feet = MockItem('C-feet', slot='feet',
                          stats={'work_efficiency': 0.02},
                          keywords=[])
        b_chest = MockItem('B-chest', slot='chest',
                           stats={'work_efficiency': 0.10},
                           keywords=[])
        b_feet = MockItem('B-feet', slot='feet',
                          stats={'work_efficiency': 0.10},
                          keywords=[])
        char = _make_char(c_chest, c_feet, b_chest, b_feet)
        result = apply_dumb_stat_upgrade(
            {'chest': c_chest, 'feet': c_feet}, char, skill='hunting',
        )
        assert result['chest'] is b_chest
        assert result['feet'] is b_feet

    def test_consumable_slot_ignored(self):
        """Consumables have bespoke selection — the dumb pass should not touch them."""
        c = MockItem('C-cons', slot='consumable',
                     stats={'work_efficiency': 0.02},
                     keywords=[])
        b = MockItem('B-cons', slot='consumable',
                     stats={'work_efficiency': 0.10},
                     keywords=[])
        char = _make_char(c, b)
        result = apply_dumb_stat_upgrade({'consumable': c}, char, skill='hunting')
        assert result['consumable'] is c, "Consumable slot must never be swapped"


# ---------------------------------------------------------------------------
# Determinism (same input → same output)
# ---------------------------------------------------------------------------

class TestDeterminism:

    def test_deterministic_across_runs(self):
        """Two identical candidates — pick the same one every call."""
        current = MockItem('A', slot='chest', stats={}, keywords=[])
        # Two items with identical winning stats, different names
        alt_a = MockItem('Apple', slot='chest',
                         stats={'work_efficiency': 0.10},
                         keywords=[], uuid='uuid-aa')
        alt_b = MockItem('Banana', slot='chest',
                         stats={'work_efficiency': 0.10},
                         keywords=[], uuid='uuid-bb')
        char = _make_char(current, alt_a, alt_b)

        r1 = apply_dumb_stat_upgrade({'chest': current}, char, skill='hunting')
        r2 = apply_dumb_stat_upgrade({'chest': current}, char, skill='hunting')
        assert r1['chest'] is r2['chest']


# ---------------------------------------------------------------------------
# Item-finding category stats
# ---------------------------------------------------------------------------

class TestItemFindingCategory:

    def test_if_category_stat_triggers_swap(self):
        """ItemFindingCategory.* is treated the same as item_finding (tier 2)."""
        current = MockItem('A', slot='neck', stats={}, keywords=[])
        cand = MockItem('B', slot='neck',
                        stats={'ItemFindingCategory.ADVENTURERS_GUILD_TOKENS': 0.20},
                        keywords=[])
        char = _make_char(current, cand)
        result = apply_dumb_stat_upgrade({'neck': current}, char, skill='agility')
        assert result['neck'] is cand

    def test_different_if_categories_do_not_dominate(self):
        """Candidate with different IF category is not strictly better or worse."""
        current = MockItem('A', slot='neck',
                           stats={'ItemFindingCategory.FORAGING_JUNK': 0.10},
                           keywords=[])
        candidate = MockItem('B', slot='neck',
                             stats={'ItemFindingCategory.MINING_ROCKS': 0.10},
                             keywords=[])
        char = _make_char(current, candidate)
        result = apply_dumb_stat_upgrade({'neck': current}, char, skill='foraging')
        # Current has a value in FORAGING_JUNK; candidate drops it → no swap
        assert result['neck'] is current



# ---------------------------------------------------------------------------
# Regression: Fine pearl ring / Petal finder (reported 2026-05-09)
# ---------------------------------------------------------------------------

class TestPetalFinderRegression:
    """User reported: optimizer swapped Fine pearl ring (fine_material_finding=6)
    for Petal finder (steps_add=+2, foraging_base_xp=+1). Two underlying bugs:

    1. steps_add is LOWER-is-better in WalkScape — +2 means +2 MORE steps per
       action, a drawback. The dumb pass was treating it as higher-is-better
       and saw +2 > 0 as 'strictly better'.
    2. Fine pearl ring's only stat is fine_material_finding (excluded from
       the trigger whitelist). The pass didn't require FMF to be preserved,
       so the swap silently dropped it.
    """

    def test_fine_pearl_ring_not_replaced_by_petal_finder(self):
        """Production data reproduction: neither swap direction is valid."""
        fine_pearl = MockItem(
            'Fine pearl ring',
            slot='ring',
            stats={'fine_material_finding': 0.06},
            keywords=['Achievement reward', 'Ring'],
        )
        petal_finder = MockItem(
            'Petal finder',
            slot='ring',
            stats={'foraging_base_xp': 1.0, 'steps_add': 2.0},
            keywords=['Achievement reward', 'Ring'],
        )
        char = _make_char(fine_pearl, petal_finder)

        # Fine pearl in slot, Petal finder in inventory: must NOT swap
        result = apply_dumb_stat_upgrade(
            {'ring1': fine_pearl}, char, skill='hunting',
        )
        assert result['ring1'] is fine_pearl, \
            "Petal finder drops FMF and adds +steps_add (both worse) — no swap"

        # Flip direction: Petal finder in slot, Fine pearl in inventory:
        # Fine pearl drops foraging_base_xp and steps_add reduction: no swap.
        # (foraging_base_xp not in whitelist so not a trigger either way.)
        result2 = apply_dumb_stat_upgrade(
            {'ring1': petal_finder}, char, skill='hunting',
        )
        # Fine pearl has fine_material_finding=0.06 that Petal finder lacks —
        # could count as "candidate adds a stat" but not a trigger (FMF not
        # in whitelist). AND Fine pearl drops foraging_base_xp (a non-
        # whitelisted stat Petal finder had) AND reduces steps_add from
        # +2 (bad) to 0 (good) — that IS a strictly-better tier-2 stat.
        # But we also drop foraging_base_xp (worse) so the swap is blocked.
        assert result2['ring1'] is petal_finder, \
            "Fine pearl drops foraging_base_xp that Petal finder had — blocked"


class TestSignAwareDominance:
    """steps_add and steps_percent are LOWER-is-better in WalkScape."""

    def test_positive_steps_add_is_worse_not_better(self):
        current = MockItem('A', slot='chest',
                           stats={'steps_add': 0},
                           keywords=[])
        candidate = MockItem('B', slot='chest',
                             stats={'steps_add': 2},  # +2 means 2 MORE steps = worse
                             keywords=[])
        char = _make_char(current, candidate)
        result = apply_dumb_stat_upgrade({'chest': current}, char, skill='hunting')
        assert result['chest'] is current, \
            "+steps_add is WORSE (more steps per action) — do not swap"

    def test_negative_steps_add_is_strictly_better(self):
        """Cape of the trailblazer has steps_add=-3 — a real upgrade over 0."""
        current = MockItem('A', slot='chest',
                           stats={'steps_add': 0},
                           keywords=[])
        candidate = MockItem('B', slot='chest',
                             stats={'steps_add': -3},  # -3 means 3 fewer steps = better
                             keywords=[])
        char = _make_char(current, candidate)
        result = apply_dumb_stat_upgrade({'chest': current}, char, skill='hunting')
        assert result['chest'] is candidate, \
            "-steps_add is BETTER (fewer steps per action) — swap"

    def test_more_negative_steps_add_beats_less_negative(self):
        current = MockItem('A', slot='chest',
                           stats={'steps_add': -1},
                           keywords=[])
        candidate = MockItem('B', slot='chest',
                             stats={'steps_add': -5},
                             keywords=[])
        char = _make_char(current, candidate)
        result = apply_dumb_stat_upgrade({'chest': current}, char, skill='hunting')
        assert result['chest'] is candidate, \
            "-5 steps_add is better than -1 (more reduction)"

    def test_less_negative_steps_add_is_worse(self):
        current = MockItem('A', slot='chest',
                           stats={'steps_add': -5},
                           keywords=[])
        candidate = MockItem('B', slot='chest',
                             stats={'steps_add': -1},
                             keywords=[])
        char = _make_char(current, candidate)
        result = apply_dumb_stat_upgrade({'chest': current}, char, skill='hunting')
        assert result['chest'] is current, \
            "-1 steps_add is worse than -5 (less reduction)"

    def test_positive_steps_percent_is_worse(self):
        current = MockItem('A', slot='chest',
                           stats={'steps_percent': 0},
                           keywords=[])
        candidate = MockItem('B', slot='chest',
                             stats={'steps_percent': 0.05},  # +5% more steps = worse
                             keywords=[])
        char = _make_char(current, candidate)
        result = apply_dumb_stat_upgrade({'chest': current}, char, skill='hunting')
        assert result['chest'] is current

    def test_tiebreaker_prefers_lower_steps_add(self):
        """Two candidates both dominate (same WE, different steps_add):
        the one with lower steps_add should win the tiebreaker."""
        current = MockItem('A', slot='chest', stats={}, keywords=[])
        high_we_good_steps = MockItem(
            'B-good-steps', slot='chest',
            stats={'work_efficiency': 0.05, 'steps_add': -3},
            keywords=[],
        )
        high_we_bad_steps = MockItem(
            'B-bad-steps', slot='chest',
            stats={'work_efficiency': 0.05, 'steps_add': 0},
            keywords=[],
        )
        char = _make_char(current, high_we_good_steps, high_we_bad_steps)
        result = apply_dumb_stat_upgrade({'chest': current}, char, skill='hunting')
        assert result['chest'] is high_we_good_steps, \
            "Tiebreaker must treat lower steps_add as better"


class TestFullStatsPreservation:
    """Candidate must not drop ANY stat the current item has — not just
    whitelist stats. FMF, QO, find_*, and custom stats all qualify.
    """

    def test_cannot_drop_fine_material_finding(self):
        current = MockItem('A', slot='chest',
                           stats={'fine_material_finding': 0.10},
                           keywords=[])
        candidate = MockItem('B', slot='chest',
                             stats={'work_efficiency': 0.20},  # strictly better WE, but no FMF
                             keywords=[])
        char = _make_char(current, candidate)
        result = apply_dumb_stat_upgrade({'chest': current}, char, skill='hunting')
        assert result['chest'] is current, \
            "Candidate dropping FMF must not swap even with big WE gain"

    def test_cannot_drop_quality_outcome(self):
        current = MockItem('A', slot='chest',
                           stats={'quality_outcome': 15},
                           keywords=[])
        candidate = MockItem('B', slot='chest',
                             stats={'work_efficiency': 0.20},
                             keywords=[])
        char = _make_char(current, candidate)
        result = apply_dumb_stat_upgrade({'chest': current}, char, skill='crafting')
        assert result['chest'] is current, \
            "Candidate dropping QO must not swap"

    def test_cannot_drop_find_collectibles(self):
        current = MockItem('A', slot='chest',
                           stats={'find_collectibles': 0.15},
                           keywords=[])
        candidate = MockItem('B', slot='chest',
                             stats={'chest_finding': 0.20},
                             keywords=[])
        char = _make_char(current, candidate)
        result = apply_dumb_stat_upgrade({'chest': current}, char, skill='hunting')
        assert result['chest'] is current

    def test_candidate_with_same_fmf_and_better_we_swaps(self):
        """Preserving non-whitelist stats AT THE SAME VALUE is fine."""
        current = MockItem('A', slot='chest',
                           stats={'fine_material_finding': 0.06},
                           keywords=[])
        candidate = MockItem('B', slot='chest',
                             stats={'fine_material_finding': 0.06, 'work_efficiency': 0.10},
                             keywords=[])
        char = _make_char(current, candidate)
        result = apply_dumb_stat_upgrade({'chest': current}, char, skill='hunting')
        assert result['chest'] is candidate, \
            "Adding WE while preserving FMF must swap"

    def test_candidate_with_higher_fmf_swaps_when_whitelist_also_triggers(self):
        """FMF itself doesn't trigger a swap — but when the candidate
        improves FMF AND a whitelist stat, the whitelist stat triggers
        and FMF increase is also preserved."""
        current = MockItem('A', slot='chest',
                           stats={'fine_material_finding': 0.06},
                           keywords=[])
        candidate = MockItem('B', slot='chest',
                             stats={'fine_material_finding': 0.12, 'work_efficiency': 0.10},
                             keywords=[])
        char = _make_char(current, candidate)
        result = apply_dumb_stat_upgrade({'chest': current}, char, skill='hunting')
        assert result['chest'] is candidate

    def test_non_whitelist_stat_improvement_alone_does_not_trigger_swap(self):
        """FMF going up alone (no whitelist stat change) must NOT trigger
        a swap — per user spec 'no FMF'."""
        current = MockItem('A', slot='chest',
                           stats={'fine_material_finding': 0.06},
                           keywords=[])
        candidate = MockItem('B', slot='chest',
                             stats={'fine_material_finding': 0.12},
                             keywords=[])
        char = _make_char(current, candidate)
        result = apply_dumb_stat_upgrade({'chest': current}, char, skill='hunting')
        assert result['chest'] is current, \
            "FMF-only improvement must not trigger a swap"


# ---------------------------------------------------------------------------
# Tool-slot uniqueness — bug 51edce1a (dumb pass duplicated Hydrilium sickle)
# ---------------------------------------------------------------------------

class TestToolSlotUniqueness:
    """Bug 51edce1a: user running wreck diving saw the optimizer suggest
    TWO Hydrilium sickles (tool1 + tool3). Root cause: the dumb upgrade pass
    walks slots independently and didn't know tool1 already had a sickle
    when it considered upgrading tool3 from Alien squeaky toy.

    Tool slots enforce two independent constraints per the wiki
    (https://wiki.walkscape.app/wiki/Keywords):
      1. UUID uniqueness: each item occupies at most one tool slot.
      2. Banned-keyword uniqueness: non-categorization keywords like
         'Sickle', 'Pickaxe', 'Hatchet', or the fishing-tool group can
         only appear on ONE equipped tool.

    These tests pin the behaviour so future regressions surface quickly.
    """

    def test_sickle_in_one_slot_blocks_sickle_in_another(self):
        """Core bug scenario. Sickle already in tool1 — dumb pass must not
        put a second sickle in tool3 even if the stats dominate."""
        sickle = MockItem(
            'Hydrilium sickle',
            slot='tools',
            stats={
                'work_efficiency': 0.32,
                'chest_finding': 0.48,
                'double_action': 0.07,
                'double_rewards': 0.12,
            },
            keywords=['Foraging tool', 'Sickle'],
            uuid='item-hydrilium_sickle-26e53353',
        )
        weak_tool = MockItem(
            'Alien squeaky toy',
            slot='tools',
            stats={'chest_finding': 0.05},
            keywords=[],
        )
        other_tool = MockItem(
            'Adoring fan statue',
            slot='tools',
            stats={'double_action': 0.015},
            keywords=['Achievement reward'],
        )
        char = _make_char(sickle, weak_tool, other_tool)

        initial = {
            'tool0': other_tool,
            'tool1': sickle,       # sickle already equipped here
            'tool2': weak_tool,
            'tool3': weak_tool,
        }
        result = apply_dumb_stat_upgrade(
            initial, char, skill='foraging', verbose=False,
        )

        # Count how many tool slots ended up with the sickle UUID
        sickle_slots = [
            slot for slot, item in result.items()
            if slot.startswith('tool') and getattr(item, 'uuid', None) == sickle.uuid
        ]
        assert len(sickle_slots) == 1, (
            f"Sickle should be in exactly one tool slot, found in: {sickle_slots}"
        )

    def test_categorization_keywords_can_still_appear_on_multiple_tools(self):
        """Regression guard: 'Crafting tool' is a categorization keyword
        (not a banned keyword) — the dumb pass must allow multiple tools
        that share it (e.g. Wire saw + Screwdriver + Hydrilium wrench)."""
        screwdriver = MockItem(
            'Screwdriver',
            slot='tools',
            stats={'quality_outcome': 0.05},
            keywords=['Crafting tool', 'Screwdriver'],
            uuid='item-screwdriver-1',
        )
        wrench = MockItem(
            'Hydrilium wrench',
            slot='tools',
            stats={'work_efficiency': 0.12, 'double_rewards': 0.04},
            keywords=['Crafting tool', 'Wrench'],
            uuid='item-hydrilium_wrench-1',
        )
        weak_tool = MockItem(
            'Marking chalk',
            slot='tools',
            stats={},
            keywords=[],
            uuid='item-marking_chalk-1',
        )
        char = _make_char(screwdriver, wrench, weak_tool)

        # Start with only screwdriver equipped; wrench should still be a
        # legal upgrade for tool1 even though both have 'Crafting tool'.
        initial = {
            'tool0': screwdriver,
            'tool1': weak_tool,
        }
        result = apply_dumb_stat_upgrade(
            initial, char, skill='crafting', verbose=False,
            include_nmc=True,
        )
        # Wrench should have been equipped in tool1 (stats dominate weak_tool)
        assert result['tool1'] is wrench, (
            f"Expected Wrench upgrade in tool1 "
            f"(shared categorization keyword should not block), got: {result['tool1'].name}"
        )
        # Screwdriver still in tool0
        assert result['tool0'] is screwdriver

    def test_pickaxe_in_one_slot_blocks_pickaxe_in_another(self):
        """Parallel check for the Pickaxe banned keyword."""
        pickaxe = MockItem(
            'Hydrilium pickaxe',
            slot='tools',
            stats={'work_efficiency': 0.30, 'chest_finding': 0.45, 'double_action': 0.05},
            keywords=['Mining tool', 'Pickaxe'],
            uuid='item-hydrilium_pickaxe-1',
        )
        weak = MockItem('Dust bunny', slot='tools', stats={}, keywords=[])
        char = _make_char(pickaxe, weak)

        initial = {
            'tool0': pickaxe,
            'tool1': weak,
            'tool2': weak,
        }
        result = apply_dumb_stat_upgrade(
            initial, char, skill='mining', verbose=False,
        )
        pickaxe_slots = [
            slot for slot, item in result.items()
            if slot.startswith('tool') and getattr(item, 'uuid', None) == pickaxe.uuid
        ]
        assert len(pickaxe_slots) == 1, (
            f"Pickaxe should appear in exactly one slot, found in: {pickaxe_slots}"
        )

    def test_same_uuid_blocked_across_tool_slots(self):
        """UUID uniqueness independent of keywords: even if keywords were
        empty, two tool slots can't hold the same item instance."""
        shared = MockItem(
            'Mystery tool',
            slot='tools',
            stats={'work_efficiency': 0.10},
            keywords=[],  # no banned keywords at all
            uuid='item-mystery-shared',
        )
        weak = MockItem('Junk', slot='tools', stats={}, keywords=[])
        char = _make_char(shared, weak)

        initial = {
            'tool0': shared,
            'tool1': weak,
        }
        result = apply_dumb_stat_upgrade(
            initial, char, skill='agility', verbose=False,
        )
        shared_slots = [
            slot for slot, item in result.items()
            if slot.startswith('tool') and getattr(item, 'uuid', None) == shared.uuid
        ]
        assert len(shared_slots) == 1, (
            f"Same UUID should appear in exactly one tool slot, found: {shared_slots}"
        )


# ---------------------------------------------------------------------------
# Ring-slot ownership — bug 3437535e (dumb pass duplicated Simple ring)
# ---------------------------------------------------------------------------

class TestRingSlotOwnership:
    """Bug 3437535e: user GabrielleTaylor only owned ONE Simple ring but
    the optimizer suggested equipping it in BOTH ring1 and ring2.

    Unlike tools (which are strictly unique), the game allows duplicate
    rings IF the player owns 2+ of them. The dumb pass must honour
    owned-quantity limits when considering ring candidates.
    """

    def test_duplicate_ring_blocked_when_player_owns_one(self):
        """Core bug scenario. User owns 1 Simple ring; dumb pass must not
        equip it in both ring1 and ring2."""
        simple_ring = MockItem(
            'Simple ring',
            slot='ring',
            stats={'bonus_xp_percent': 0.01},
            keywords=['Ring'],
            uuid='item-simple_ring-1ff7e5ed',
        )
        weak_ring = MockItem(
            'Old copper ring',
            slot='ring',
            stats={},
            keywords=['Ring'],
            uuid='item-old_copper_ring-xyz',
        )
        # Player owns 1 simple_ring and 1 weak_ring
        char = MockCharacter([(simple_ring, 1), (weak_ring, 1)])

        initial = {
            'ring1': simple_ring,   # Already has simple_ring
            'ring2': weak_ring,     # Dumb pass might try to upgrade this
        }
        result = apply_dumb_stat_upgrade(
            initial, char, skill='agility', verbose=False,
        )

        simple_ring_slots = [
            slot for slot, item in result.items()
            if slot in ('ring1', 'ring2')
            and getattr(item, 'uuid', None) == simple_ring.uuid
        ]
        assert len(simple_ring_slots) == 1, (
            f"Simple ring should appear in at most 1 ring slot when player "
            f"owns 1, found in: {simple_ring_slots}"
        )

    def test_qualities_of_one_ring_are_counted_separately(self):
        """Qualities of a crafted ring share a uuid, but owning one of each
        doesn't allow wearing the better one twice."""
        good, excellent, plain = (
            MockItem(name, slot='ring', stats={'chest_finding': value}, keywords=['Ring'], uuid=uuid)
            for name, value, uuid in (('Gold ring (Good)', 0.02, 'item-gold_ring'),
                                      ('Gold ring (Excellent)', 0.03, 'item-gold_ring'),
                                      ('Copper ring', 0.01, 'item-copper_ring')))
        char = MockCharacter([(good, 1), (excellent, 1), (plain, 1)])

        result = apply_dumb_stat_upgrade(
            {'ring1': excellent, 'ring2': plain}, char, skill='agility', verbose=False)

        assert (result['ring1'], result['ring2']) == (excellent, good)

    def test_duplicate_ring_allowed_when_player_owns_two(self):
        """Counterpart: if the player owns 2 of a ring, the dumb pass is
        free to equip it in both slots. This preserves existing behaviour
        for the common 'two old gold rings' pattern."""
        gold_ring = MockItem(
            'Old gold ring',
            slot='ring',
            stats={'chest_finding': 0.02, 'bonus_xp_percent': 0.02},
            keywords=['Ring'],
            uuid='item-old_gold_ring-a',
        )
        copper = MockItem(
            'Old copper ring',
            slot='ring',
            stats={},
            keywords=['Ring'],
            uuid='item-old_copper_ring-xyz',
        )
        # Player owns 2 gold rings
        char = MockCharacter([(gold_ring, 2), (copper, 1)])

        initial = {
            'ring1': gold_ring,   # Already has one gold
            'ring2': copper,      # Weak; dumb pass should upgrade to second gold
        }
        result = apply_dumb_stat_upgrade(
            initial, char, skill='agility', verbose=False,
        )

        gold_slots = [
            slot for slot, item in result.items()
            if slot in ('ring1', 'ring2')
            and getattr(item, 'uuid', None) == gold_ring.uuid
        ]
        assert len(gold_slots) == 2, (
            f"Gold ring should be equipped in BOTH ring slots when player "
            f"owns 2, found in: {gold_slots}"
        )

    def test_ring_candidate_with_zero_ownership_blocked(self):
        """Edge case: if somehow a candidate ring appears that the player
        doesn't own at all, the ownership check must still reject it."""
        unowned = MockItem(
            'Phantom ring',
            slot='ring',
            stats={'work_efficiency': 0.20},
            keywords=['Ring'],
            uuid='item-phantom-ring',
        )
        worn = MockItem(
            'Real ring',
            slot='ring',
            stats={'work_efficiency': 0.05},
            keywords=['Ring'],
            uuid='item-real-ring',
        )
        # Only worn is in inventory; phantom is not
        char = MockCharacter([(worn, 1)])

        initial = {
            'ring1': unowned,  # In gearset but not owned
            'ring2': worn,
        }
        # Even if phantom would "dominate" a candidate, nothing in inventory
        # matches its UUID, so candidate pool for ring2 shouldn't offer it
        # anyway — but the ownership helper is the final safety net.
        result = apply_dumb_stat_upgrade(
            initial, char, skill='agility', verbose=False,
        )
        phantom_slots = [
            slot for slot, item in result.items()
            if slot in ('ring1', 'ring2')
            and getattr(item, 'uuid', None) == unowned.uuid
        ]
        # ring1 keeps whatever it had; ring2 should NOT become phantom
        assert 'ring2' not in phantom_slots, (
            "Ring candidate not in inventory must never be equipped via dumb pass"
        )


# ---------------------------------------------------------------------------
# Travel-irrelevant stats (FMF) shouldn't block chest_finding upgrades
# ---------------------------------------------------------------------------

class TestIrrelevantStatsParameter:
    """Bug 0c92a9e8: travel optimizer picked 2x Silver sun stone ring (FMF=2,
    no chest_finding) over 2x Gold sun stone ring (chest_finding=5, no FMF)
    because every gold candidate dropped the silver's FMF, blocking the
    swap via the "every stat must be preserved" rule. FMF doesn't affect
    travel — passing it as `irrelevant_stats` should let chest_finding
    drive the upgrade."""

    def _silver(self, name='Silver sun stone ring'):
        return MockItem(
            name,
            slot='ring',
            # Silver sun stone ring (Good) data from autogenerated/equipment.py
            stats={
                'fine_material_finding': 2.0,
                'ItemFindingCategory.GOLD_PIECES': 5.0,
            },
            keywords=['Light source', 'Ring'],
        )

    def _gold_perfect(self):
        return MockItem(
            'Gold sun stone ring (Perfect)',
            slot='ring',
            # Gold sun stone ring (Perfect) data from autogenerated/equipment.py
            stats={
                'chest_finding': 5.0,
                'ItemFindingCategory.GOLD_PIECES': 25.0,
            },
            keywords=['Light source', 'Ring'],
        )

    def _gold_excellent(self):
        return MockItem(
            'Gold sun stone ring (Excellent)',
            slot='ring',
            stats={
                'chest_finding': 4.0,
                'ItemFindingCategory.GOLD_PIECES': 20.0,
            },
            keywords=['Light source', 'Ring'],
        )

    def test_old_behavior_fmf_blocks_gold_swap(self):
        """Without irrelevant_stats, the bug reproduces: silver stays."""
        silver = self._silver()
        gold = self._gold_perfect()
        char = MockCharacter([(silver, 1), (gold, 1)])
        result = apply_dumb_stat_upgrade(
            {'ring1': silver},
            char,
            skill='travel',
            verbose=False,
        )
        # Silver kept because gold drops FMF
        assert result['ring1'] is silver

    def test_irrelevant_stats_lets_gold_replace_silver(self):
        """With FMF in irrelevant_stats, gold dominates silver via chest_finding."""
        silver = self._silver()
        gold = self._gold_perfect()
        char = MockCharacter([(silver, 1), (gold, 1)])
        result = apply_dumb_stat_upgrade(
            {'ring1': silver},
            char,
            skill='travel',
            irrelevant_stats={
                'fine_material_finding',
                'find_collectibles',
                'no_materials_consumed',
            },
            verbose=False,
        )
        assert result['ring1'] is gold, (
            f"Expected gold to dominate silver when FMF is irrelevant, "
            f"got {result['ring1'].name}"
        )

    def test_two_silvers_swapped_to_two_golds(self):
        """End-to-end of bug 0c92a9e8: starting state ring1=ring2=Silver Good,
        owns 2x Silver Good + 1x Gold Perfect + 1x Gold Excellent. Dumb pass
        with FMF irrelevant should land ring1=Gold Perfect, ring2=Gold Excellent
        (or reverse — either gold combo is acceptable)."""
        silver_a = self._silver('Silver sun stone ring (Good)#a')
        # Same UUID so they count as 2 owned of the same item
        silver_b = MockItem(
            'Silver sun stone ring (Good)#b',
            slot='ring',
            stats={
                'fine_material_finding': 2.0,
                'ItemFindingCategory.GOLD_PIECES': 5.0,
            },
            keywords=['Light source', 'Ring'],
            uuid=silver_a.uuid,  # share UUID so ownership = 2
        )
        gold_perfect = self._gold_perfect()
        gold_excellent = self._gold_excellent()

        char = MockCharacter([
            # Two silvers under shared UUID
            (silver_a, 2),
            (gold_perfect, 1),
            (gold_excellent, 1),
        ])

        result = apply_dumb_stat_upgrade(
            {'ring1': silver_a, 'ring2': silver_b},
            char,
            skill='travel',
            irrelevant_stats={
                'fine_material_finding',
                'find_collectibles',
                'no_materials_consumed',
            },
            verbose=False,
        )
        ring_names = {result['ring1'].name, result['ring2'].name}
        # Both rings should be gold now — neither silver should remain
        assert all('Gold' in n for n in ring_names), (
            f"Expected both rings to be gold, got: {ring_names}"
        )
        # And the two rings should be different gold items (Perfect + Excellent),
        # since you can't equip two of the same gold (only 1 owned of each).
        assert len(ring_names) == 2, (
            f"Expected two distinct gold rings, got: {ring_names}"
        )

    def test_irrelevant_stats_doesnt_make_silver_dominate_gold(self):
        """Sanity: marking FMF irrelevant doesn't reverse the comparison —
        silver still can't dominate gold (silver has no chest_finding)."""
        silver = self._silver()
        gold = self._gold_perfect()
        char = MockCharacter([(silver, 1), (gold, 1)])
        # Start with gold equipped; dumb pass should NOT swap to silver
        result = apply_dumb_stat_upgrade(
            {'ring1': gold},
            char,
            skill='travel',
            irrelevant_stats={
                'fine_material_finding',
                'find_collectibles',
                'no_materials_consumed',
            },
            verbose=False,
        )
        assert result['ring1'] is gold, (
            "Silver should never replace gold when chest_finding is on gold"
        )

    def test_irrelevant_stats_default_none_preserves_legacy_behavior(self):
        """Callers that don't pass irrelevant_stats see the original
        FMF-blocks-swap behavior (no regression for crafting/gathering)."""
        silver = self._silver()
        gold = self._gold_perfect()
        char = MockCharacter([(silver, 1), (gold, 1)])
        # No irrelevant_stats — equivalent to the pre-fix dumb pass call
        result = apply_dumb_stat_upgrade(
            {'ring1': silver},
            char,
            skill='gathering',
            verbose=False,
        )
        assert result['ring1'] is silver

    def test_irrelevant_stats_with_other_blocking_stat(self):
        """If candidate also drops a non-irrelevant stat, swap is still
        blocked — irrelevant_stats only ignores the listed stats."""
        cur = MockItem(
            'Has WE and FMF',
            slot='ring',
            stats={'work_efficiency': 5.0, 'fine_material_finding': 2.0},
            keywords=['Ring'],
        )
        cand = MockItem(
            'Has chest_finding only',
            slot='ring',
            stats={'chest_finding': 5.0},  # drops both WE and FMF
            keywords=['Ring'],
        )
        char = MockCharacter([(cur, 1), (cand, 1)])
        result = apply_dumb_stat_upgrade(
            {'ring1': cur},
            char,
            skill='travel',
            irrelevant_stats={'fine_material_finding'},
            verbose=False,
        )
        # WE drop still blocks — only FMF was marked irrelevant
        assert result['ring1'] is cur


# ---------------------------------------------------------------------------
# Ring domination (bug ff0483f0): Gold ruby ring (Great) dominates Fingerpick
# ---------------------------------------------------------------------------

class TestRingDominationFingerpick:
    """Bug ff0483f0: Fingerpick (double_rewards only) should be upgraded to
    Gold ruby ring (Great) which has the SAME double_rewards PLUS chest_finding,
    when the player owns 2 of the gold ruby ring (one for each ring slot)."""

    def _fingerpick(self):
        return MockItem(
            'Fingerpick', slot='ring',
            stats={'double_rewards': 0.015},
            keywords=['Ring'], uuid='uuid-fingerpick',
        )

    def _gold_ruby_great(self):
        return MockItem(
            'Gold ruby ring (Great)', slot='ring',
            stats={'double_rewards': 0.015, 'chest_finding': 0.03},
            keywords=['Ring'], uuid='uuid-gold-ruby',
        )

    def test_both_ring_slots_upgraded_when_two_owned(self):
        fp = self._fingerpick()
        grr = self._gold_ruby_great()
        # Own 2 fingerpick and 2 gold ruby ring (Great).
        char = MockCharacter([(fp, 2), (grr, 2)])
        result = apply_dumb_stat_upgrade(
            {'ring1': fp, 'ring2': fp}, char, skill='mining', verbose=False,
        )
        assert result['ring1'] is grr
        assert result['ring2'] is grr

    def test_second_slot_kept_when_only_one_gold_ruby_owned(self):
        # "1 of each" case the user flagged as not cleanly dominatable: with a
        # single Gold ruby ring, only ONE ring slot can be upgraded; the other
        # must stay Fingerpick (can't equip two copies you don't own).
        fp = self._fingerpick()
        grr = self._gold_ruby_great()
        char = MockCharacter([(fp, 2), (grr, 1)])
        result = apply_dumb_stat_upgrade(
            {'ring1': fp, 'ring2': fp}, char, skill='mining', verbose=False,
        )
        picks = sorted([result['ring1'].name, result['ring2'].name])
        assert picks == ['Fingerpick', 'Gold ruby ring (Great)']


class TestCosmeticKeywordRelaxation:
    """A ring with a purely-cosmetic 'Achievement reward' tag must still be
    upgradeable to a strictly-better plain ring that lacks that tag. Before the
    fix the keyword-containment rule blocked every such swap."""

    def test_achievement_ring_upgraded_to_dominating_plain_ring(self):
        shiny = MockItem(
            'Shiny ring', slot='ring',
            stats={'double_rewards': 0.015},
            keywords=['Achievement reward', 'Ring'], uuid='uuid-shiny',
        )
        gold_ruby = MockItem(
            'Gold ruby ring (Great)', slot='ring',
            stats={'double_rewards': 0.015, 'chest_finding': 0.03},
            keywords=['Ring'], uuid='uuid-gold-ruby',
        )
        char = MockCharacter([(shiny, 1), (gold_ruby, 2)])
        result = apply_dumb_stat_upgrade(
            {'ring1': shiny, 'ring2': gold_ruby}, char, skill='mining', verbose=False,
        )
        assert result['ring1'] is gold_ruby

    def test_functional_keyword_still_blocks_swap(self):
        # 'Light source' is a functional keyword (not cosmetic). Dropping it
        # must still block a swap even if the candidate has more raw stats —
        # only cosmetic/skill tags are exempt from containment.
        sun_stone = MockItem(
            'Gold sun stone ring (Great)', slot='ring',
            stats={'double_rewards': 0.015},
            keywords=['Light source', 'Ring'], uuid='uuid-sun-stone',
        )
        gold_ruby = MockItem(
            'Gold ruby ring (Great)', slot='ring',
            stats={'double_rewards': 0.015, 'chest_finding': 0.03},
            keywords=['Ring'], uuid='uuid-gold-ruby',
        )
        char = MockCharacter([(sun_stone, 1), (gold_ruby, 2)])
        result = apply_dumb_stat_upgrade(
            {'ring1': sun_stone, 'ring2': gold_ruby}, char, skill='mining',
            verbose=False,
        )
        # Light source is functional — must be preserved (no swap).
        assert result['ring1'] is sun_stone

    def test_mining_skill_tag_does_not_block_ring_upgrade(self):
        # Bug ff0483f0 core case: Fingerpick carries a cosmetic 'Mining' skill
        # tag that a plain Gold ruby ring lacks. It must NOT block the upgrade.
        fingerpick = MockItem(
            'Fingerpick', slot='ring',
            stats={'double_rewards': 0.015},
            keywords=['Ring', 'Mining'], uuid='uuid-fingerpick',
        )
        gold_ruby = MockItem(
            'Gold ruby ring (Great)', slot='ring',
            stats={'double_rewards': 0.015, 'chest_finding': 0.03},
            keywords=['Ring'], uuid='uuid-gold-ruby',
        )
        char = MockCharacter([(fingerpick, 2), (gold_ruby, 2)])
        result = apply_dumb_stat_upgrade(
            {'ring1': fingerpick, 'ring2': fingerpick}, char, skill='mining',
            verbose=False,
        )
        assert result['ring1'] is gold_ruby
        assert result['ring2'] is gold_ruby




class TestEmptyPetSlotFill:
    """Bug (Thread 2026-07-29): the empty-slot fill never filled the pet slot.

    The exact optimizer scores pets on the metric only, so a pet whose only
    contribution is metric-neutral (e.g. Reindeer's global +inventory_space on
    a crafting recipe) ties with EMPTY and empty wins. The dumb pass used to
    skip the pet slot entirely. It now fills an EMPTY pet slot with a
    never-worse pet from the explicit pet_candidates pool, while never
    replacing an occupied pet slot and never accepting a pet that lowers a
    stat for the skill.
    """

    def test_reindeer_fills_empty_pet_slot_for_neutral_skill(self):
        # Reindeer for a crafting-like skill provides only +inventory_space.
        reindeer = MockItem("Reindeer", "pet", stats={"inventory_space": 3.0})
        char = _make_char()  # pets are NOT in character.items
        gs = {"head": None, "pet": None}
        out = apply_dumb_stat_upgrade(
            gs, char, skill="smithing", include_nmc=True,
            pet_candidates=[reindeer], verbose=False)
        assert out["pet"] is reindeer

    def test_pet_that_lowers_skill_stat_is_rejected(self):
        # A pet with a work_efficiency penalty for the skill must NOT fill
        # (never-worse), even though it also carries +inventory_space.
        bad_pet = MockItem("Tortoise", "pet",
                           stats={"inventory_space": 4.0, "work_efficiency": -0.05})
        char = _make_char()
        gs = {"pet": None}
        out = apply_dumb_stat_upgrade(
            gs, char, skill="agility", include_nmc=False,
            pet_candidates=[bad_pet], verbose=False)
        assert out["pet"] is None

    def test_occupied_pet_upgraded_to_never_worse_better(self):
        # Bug (2026-07-30): the exact optimizer placed a metric-neutral pet
        # (Camel +1 inventory) into the slot over a strictly-better one
        # (Reindeer +3). An occupied pet slot must be UPGRADED to a never-worse
        # pet that is strictly better on a trigger stat (inventory_space).
        occupant = MockItem("Camel", "pet", stats={"inventory_space": 1.0})
        better = MockItem("Reindeer", "pet", stats={"inventory_space": 3.0})
        char = _make_char()
        gs = {"pet": occupant}
        out = apply_dumb_stat_upgrade(
            gs, char, skill="smithing", include_nmc=True,
            pet_candidates=[occupant, better], verbose=False)
        assert out["pet"] is better

    def test_occupied_pet_not_downgraded(self):
        # The reverse must NOT happen: a better-inventory occupant is never
        # downgraded to a worse pet.
        occupant = MockItem("Reindeer", "pet", stats={"inventory_space": 3.0})
        worse = MockItem("Camel", "pet", stats={"inventory_space": 1.0})
        char = _make_char()
        gs = {"pet": occupant}
        out = apply_dumb_stat_upgrade(
            gs, char, skill="smithing", include_nmc=True,
            pet_candidates=[occupant, worse], verbose=False)
        assert out["pet"] is occupant

    def test_occupied_pet_with_we_not_replaced_by_inventory_pet(self):
        # Never-worse protection: a pet that provides work_efficiency for the
        # skill must NOT be replaced by an inventory-only pet, even one with
        # more inventory_space (dropping the WE would be worse).
        we_pet = MockItem("WEPet", "pet",
                          stats={"work_efficiency": 0.05, "inventory_space": 1.0})
        inv_pet = MockItem("Reindeer", "pet", stats={"inventory_space": 3.0})
        char = _make_char()
        gs = {"pet": we_pet}
        out = apply_dumb_stat_upgrade(
            gs, char, skill="smithing", include_nmc=True,
            pet_candidates=[we_pet, inv_pet], verbose=False)
        assert out["pet"] is we_pet

    def test_no_pet_pool_leaves_slot_empty(self):
        char = _make_char()
        gs = {"pet": None}
        out = apply_dumb_stat_upgrade(
            gs, char, skill="smithing", include_nmc=True, verbose=False)
        assert out["pet"] is None

    def test_best_inventory_pet_wins_tiebreak(self):
        small = MockItem("Chicken", "pet", stats={"inventory_space": 1.0})
        big = MockItem("Reindeer", "pet", stats={"inventory_space": 3.0})
        char = _make_char()
        gs = {"pet": None}
        out = apply_dumb_stat_upgrade(
            gs, char, skill="smithing", include_nmc=True,
            pet_candidates=[small, big], verbose=False)
        assert out["pet"] is big

    def test_skip_empty_slot_fill_also_skips_pets(self):
        reindeer = MockItem("Reindeer", "pet", stats={"inventory_space": 3.0})
        char = _make_char()
        gs = {"pet": None}
        out = apply_dumb_stat_upgrade(
            gs, char, skill="smithing", include_nmc=True,
            pet_candidates=[reindeer], skip_empty_slot_fill=True, verbose=False)
        assert out["pet"] is None
