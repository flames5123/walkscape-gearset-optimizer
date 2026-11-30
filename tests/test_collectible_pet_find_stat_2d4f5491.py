"""Regression tests for bug 2d4f5491.

User report: "Fastest collectibles report does not use pets with collectible
find (pixie, mummy, probably tiger)".

Root cause: the skill-XP-preference filter (bug e5145503,
``filter_pets_to_skill_xp_relevant``) narrows the pet candidate pool to the
pet that gains XP for the activity's primary skill (e.g. Gecko for Mining,
Tiger for Hunting) and DROPS every other pet — including the Level 4 Mummy /
Pixie whose global ``find_collectibles`` stat directly speeds up collectible
drops. So on a Mining/Hunting collectibles run the find-collectibles pet was
never even scored, and the optimizer could not pick it.

Fix: ``filter_pets_to_skill_xp_relevant`` gained a
``keep_if_global_find_stats`` param. When the current optimization target is a
"find" category (a collectibles report resolves to ``{'find_collectibles'}``),
any pet carrying that global find stat is UNIONED back into the candidate pool
(never removed), so the optimizer scores both the skill-XP pet and the find
pet and picks whichever is genuinely faster for the target.

These tests cover:
    util.optimization_utils._pet_has_global_find_stat
    util.optimization_utils.filter_pets_to_skill_xp_relevant (new kwarg)
    optimize_activity_gearsets._target_relevant_find_stats
"""

import pytest

from util.optimization_utils import (
    filter_pets_to_skill_xp_relevant,
    _pet_has_global_find_stat,
)


class MockPetInfo:
    """Mirrors the PetInfo attributes the filter reads, including _stats."""

    def __init__(self, name, level, requirement_to_gain_xp=None, stats=None):
        self.name = name
        self.level = level
        self.requirement_to_gain_xp = requirement_to_gain_xp
        self._stats = stats or {}


class MockPetLevels:
    def __init__(self, levels):
        self._levels = levels


def _pets_by_name():
    return {
        'Tiger': MockPetLevels({i: MockPetInfo('Tiger', i, 'While doing Hunting.') for i in (1, 2, 3, 4)}),
        'Gecko': MockPetLevels({i: MockPetInfo('Gecko', i, 'While doing Mining.') for i in (1, 2, 3, 4)}),
        'Mummy': MockPetLevels({i: MockPetInfo('Mummy', i, 'While doing Tailoring.') for i in (1, 2, 3, 4)}),
        'Pixie': MockPetLevels({i: MockPetInfo('Pixie', i, 'While in the fairy garden.') for i in (1, 2, 3, 4)}),
        'Camel': MockPetLevels({i: MockPetInfo('Camel', i, 'While in the Wrentmark area.') for i in (1, 2, 3)}),
    }


# Mummy L4 stats: Tailoring-scoped work stats + a global-scoped find_collectibles.
_MUMMY_L4_STATS = {
    'tailoring': {'global': {'work_efficiency': 5.0, 'chest_finding': 7.0}},
    'global': {'global': {'find_collectibles': 5.0}},
}
# Tiger L2 stats: Hunting-scoped, NO global find_collectibles.
_TIGER_L2_STATS = {'hunting': {'global': {'work_efficiency': 3.0, 'fine_material_finding': 6.0}}}


@pytest.fixture
def pets_by_name():
    return _pets_by_name()


# ---------------------------------------------------------------------------
# _pet_has_global_find_stat
# ---------------------------------------------------------------------------

def test_detects_global_find_collectibles():
    mummy = MockPetInfo('Mummy', 4, 'While doing Tailoring.', _MUMMY_L4_STATS)
    assert _pet_has_global_find_stat(mummy, {'find_collectibles'}) is True


def test_ignores_skill_scoped_find_stat():
    """Tiger's fine_material_finding is Hunting-scoped, not global — a
    global-find check for find_collectibles must not match it."""
    tiger = MockPetInfo('Tiger', 2, 'While doing Hunting.', _TIGER_L2_STATS)
    assert _pet_has_global_find_stat(tiger, {'find_collectibles'}) is False
    # And it has no GLOBAL find stat at all.
    assert _pet_has_global_find_stat(tiger, {'fine_material_finding'}) is False


def test_empty_find_set_returns_false():
    mummy = MockPetInfo('Mummy', 4, 'While doing Tailoring.', _MUMMY_L4_STATS)
    assert _pet_has_global_find_stat(mummy, set()) is False
    assert _pet_has_global_find_stat(mummy, None) is False


# ---------------------------------------------------------------------------
# filter_pets_to_skill_xp_relevant — the bug + fix
# ---------------------------------------------------------------------------

def test_old_behavior_excludes_find_pet_without_kwarg(pets_by_name):
    """Documents the pre-fix behavior: on a Hunting run the Tiger (skill-XP)
    narrows the pool and the Mummy (find_collectibles) is dropped."""
    tiger = MockPetInfo('Tiger', 2, 'While doing Hunting.', _TIGER_L2_STATS)
    mummy = MockPetInfo('Mummy', 4, 'While doing Tailoring.', _MUMMY_L4_STATS)
    result = filter_pets_to_skill_xp_relevant([tiger, mummy], 'hunting', pets_by_name=pets_by_name)
    assert [p.name for p in result] == ['Tiger']


def test_find_pet_retained_for_collectible_target(pets_by_name):
    """THE FIX: with keep_if_global_find_stats={'find_collectibles'} the Mummy
    is unioned back in alongside the skill-XP Tiger."""
    tiger = MockPetInfo('Tiger', 2, 'While doing Hunting.', _TIGER_L2_STATS)
    mummy = MockPetInfo('Mummy', 4, 'While doing Tailoring.', _MUMMY_L4_STATS)
    result = filter_pets_to_skill_xp_relevant(
        [tiger, mummy], 'hunting', pets_by_name=pets_by_name,
        keep_if_global_find_stats={'find_collectibles'})
    names = {p.name for p in result}
    assert names == {'Tiger', 'Mummy'}


def test_mining_collectible_retains_mummy_over_gecko_only(pets_by_name):
    """On Mining, Gecko is the skill-XP pet; the fix keeps the Mummy too."""
    gecko = MockPetInfo('Gecko', 2, 'While doing Mining.', {'mining': {'global': {'work_efficiency': 3.0}}})
    mummy = MockPetInfo('Mummy', 4, 'While doing Tailoring.', _MUMMY_L4_STATS)
    camel = MockPetInfo('Camel', 1, 'While in the Wrentmark area.', {'global': {'global': {'inventory_space': 1.0}}})
    pool = [gecko, mummy, camel]
    without = filter_pets_to_skill_xp_relevant(pool, 'mining', pets_by_name=pets_by_name)
    assert [p.name for p in without] == ['Gecko']
    with_find = filter_pets_to_skill_xp_relevant(
        pool, 'mining', pets_by_name=pets_by_name,
        keep_if_global_find_stats={'find_collectibles'})
    assert {p.name for p in with_find} == {'Gecko', 'Mummy'}
    # Camel (only global inventory_space) is NOT re-admitted — it has no find stat.
    assert 'Camel' not in {p.name for p in with_find}


def test_kwarg_does_not_remove_when_no_skill_xp_pet(pets_by_name):
    """When no skill-XP pet exists (woodcutting here), the base is the full
    pool; the find-stat union must not drop the non-find pets."""
    mummy = MockPetInfo('Mummy', 4, 'While doing Tailoring.', _MUMMY_L4_STATS)
    camel = MockPetInfo('Camel', 1, 'While in the Wrentmark area.', {'global': {'global': {'inventory_space': 1.0}}})
    result = filter_pets_to_skill_xp_relevant(
        [mummy, camel], 'woodcutting', pets_by_name=pets_by_name,
        keep_if_global_find_stats={'find_collectibles'})
    assert {p.name for p in result} == {'Mummy', 'Camel'}


def test_unrelated_target_does_not_readmit_find_pet(pets_by_name):
    """A non-find target (empty keep set) must NOT re-admit the find pet —
    the skill-XP preference still wins for e.g. an XP run."""
    tiger = MockPetInfo('Tiger', 2, 'While doing Hunting.', _TIGER_L2_STATS)
    mummy = MockPetInfo('Mummy', 4, 'While doing Tailoring.', _MUMMY_L4_STATS)
    result = filter_pets_to_skill_xp_relevant(
        [tiger, mummy], 'hunting', pets_by_name=pets_by_name,
        keep_if_global_find_stats=set())
    assert [p.name for p in result] == ['Tiger']


# ---------------------------------------------------------------------------
# _target_relevant_find_stats
# ---------------------------------------------------------------------------

def test_target_relevant_find_stats_for_collectible_category():
    import optimize_activity_gearsets as O
    _saved = (O.TARGET_ITEM, list(O.SORTING_PRIORITY))
    try:
        O.TARGET_ITEM = 'cat:collectibles'
        O.SORTING_PRIORITY = []

        class _A:
            drop_table = []
            secondary_drop_table = []
        assert O._target_relevant_find_stats(_A()) == {'find_collectibles'}
    finally:
        O.TARGET_ITEM, O.SORTING_PRIORITY = _saved


def test_target_relevant_find_stats_empty_when_no_target():
    import optimize_activity_gearsets as O
    _saved = (O.TARGET_ITEM, list(O.SORTING_PRIORITY))
    try:
        O.TARGET_ITEM = None
        O.SORTING_PRIORITY = []

        class _A:
            drop_table = []
            secondary_drop_table = []
        assert O._target_relevant_find_stats(_A()) == set()
    finally:
        O.TARGET_ITEM, O.SORTING_PRIORITY = _saved
