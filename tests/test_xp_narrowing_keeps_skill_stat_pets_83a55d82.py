"""Regression test (bug 83a55d82 final): filter_pets_to_skill_xp_relevant must
NOT drop a pet that carries a non-global stat scoped to the target skill (or its
category) -- including stats merged from an activatable ability -- even when a
different owned pet is the skill-XP-relevant one.

The Golden Frog (max level, gains XP by wealth not skill) has Lucky Day's artisan
`quality_outcome` merged into its stats. On a TRINKETRY recipe, Pet Rock is the
only skill-XP pet, so the narrowing collapsed the pool to just Pet Rock and the
frog was never scored -- despite its quality_outcome directly cutting materials.
Global-only stats (Camel/Tortoise +inventory_space) must STILL be excluded so the
e5145503 / 9ce474f8 behavior is preserved.
"""

from util.optimization_utils import (
    filter_pets_to_skill_xp_relevant,
    _pet_has_skill_scoped_stat,
    _stat_key_applies_to_skill,
)


class _Pet:
    def __init__(self, name, level, requirement, stats):
        self.name = name
        self.level = level
        self.requirement_to_gain_xp = requirement
        self._stats = stats


class _Levels:
    def __init__(self, maxlvl):
        self._levels = {i: None for i in range(1, maxlvl + 1)}


_PBN = {
    'Pet Rock': _Levels(4),
    'Golden Frog': _Levels(4),
    'Camel': _Levels(3),
}


def test_frog_survives_xp_narrowing_on_trinketry_via_ability_stat():
    pool = [
        # Pet Rock: trinketry-XP, not maxed -> the sole "relevant" pet pre-fix.
        _Pet('Pet Rock', 1, 'While doing Trinketry.', {'trinketry': {'global': {'work_efficiency': 1.0}}}),
        # Golden Frog: max level, wealth-XP, Lucky Day artisan quality_outcome MERGED.
        _Pet('Golden Frog', 4, 'While your total wealth is at least 100,000 coins.',
             {'artisan': {'global': {'quality_outcome': 20.0}}}),
    ]
    res = filter_pets_to_skill_xp_relevant(pool, 'trinketry', pets_by_name=_PBN)
    names = {p.name for p in res}
    assert 'Golden Frog' in names, f"frog dropped by XP narrowing: {names}"
    assert 'Pet Rock' in names


def test_global_only_pet_still_excluded():
    # Camel's only stat is global inventory_space -> must NOT be re-admitted for
    # a trinketry recipe (preserves e5145503 / 9ce474f8).
    pool = [
        _Pet('Pet Rock', 1, 'While doing Trinketry.', {'trinketry': {'global': {'work_efficiency': 1.0}}}),
        _Pet('Camel', 3, 'While in the Wrentmark area.', {'global': {'global': {'inventory_space': 1.0}}}),
    ]
    res = filter_pets_to_skill_xp_relevant(pool, 'trinketry', pets_by_name=_PBN)
    assert [p.name for p in res] == ['Pet Rock']


def test_helpers():
    assert _stat_key_applies_to_skill('artisan', 'trinketry') is True
    assert _stat_key_applies_to_skill('artisan', 'hunting') is False
    assert _stat_key_applies_to_skill('trinketry', 'trinketry') is True
    frog = _Pet('Golden Frog', 4, '', {'artisan': {'global': {'quality_outcome': 20.0}}})
    assert _pet_has_skill_scoped_stat(frog, 'trinketry') is True
    assert _pet_has_skill_scoped_stat(frog, 'hunting') is False
    glob_only = _Pet('Camel', 3, '', {'global': {'global': {'inventory_space': 1.0}}})
    assert _pet_has_skill_scoped_stat(glob_only, 'trinketry') is False
