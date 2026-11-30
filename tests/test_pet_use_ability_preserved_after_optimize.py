"""Regression: per-pet "Use ability" checkbox must survive optimization.

Reported bug (2026-07-29): a pet with a togglable ability (e.g. Pixie / Tiger)
is equipped in column 2 and its "Use ability" box is checked, but running the
optimization *unchecks* it when done. It should stay checked AND the ability's
stats must be passed to the backend so the optimizer scores with them.

Root cause: the optimizer already merged the equipped pet's ability stats into
the (locked) pet when scoring on the default ``include_pets=False`` path, but the
result pet slot hard-coded ``'useAbility': ability_stats_pet_active`` — the
column-3 auto-force flag — which is ``False`` for the manual column-2 checkbox.
So the saved/applied gearset came back with the box unchecked.

Fix (ui/optimize_worker.py): capture the manual ``equipped_pet.useAbility`` into
``equipped_pet_use_ability`` in both the activity and recipe pet-handling
branches and preserve it into ``result['pet']['useAbility']``.

Two layers are locked here:
  1. BEHAVIORAL — ``save_result_to_db`` propagates ``result['pet']['useAbility']``
     verbatim into the persisted gearset's ``slots_json['pet']`` (the value the
     frontend restore path reads to re-check the box).
  2. SOURCE CONTRACT — the upstream activity/recipe result-building branches wire
     the flag through. Exercising those branches end-to-end needs the full
     optimizer + a real character/session, so — matching this repo's convention
     for optimize_worker result-branch tests — they are locked via source
     inspection so a revert of the fix fails loudly.
"""

import os
import re
import sys

# Workspace root on sys.path so `ui.*` / `util.*` import.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

from ui.optimize_worker import save_result_to_db

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_WORKER_SRC = os.path.join(_ROOT, 'ui', 'optimize_worker.py')


# ---------------------------------------------------------------------------
# Behavioral: result pet useAbility -> persisted slots_json['pet']['useAbility']
# ---------------------------------------------------------------------------

class _FakeDB:
    """Captures kwargs passed to save_gear_set (same pattern as
    test_gearset_name_visible_first.py). Returns rich rows on read-back so
    save_result_to_db's verification step doesn't KeyError."""

    def __init__(self):
        self.saved = []

    def get_gear_sets(self, _session_uuid):
        return [
            {
                'name': s['name'],
                'id': 'fake-id',
                'created_at': '',
                'is_optimized': True,
                'slots_json': s.get('slots_json'),
            }
            for s in self.saved
        ]

    def save_gear_set(self, **kwargs):
        self.saved.append(kwargs)
        return 'fake-gearset-id'

    def finish_optimization(self, _session_uuid, **_kwargs):
        pass


@pytest.fixture
def patch_database(monkeypatch):
    fake = _FakeDB()
    import ui.database as db_mod
    monkeypatch.setattr(db_mod, 'DatabaseManager', lambda _path: fake)
    return fake


def _save_pet_result(fake, use_ability_value):
    """Run save_result_to_db for a Tiger result pet carrying the given
    useAbility, return the persisted slots_json['pet']."""
    pet = {'name': 'Tiger', 'level': 4, 'variant': 'normal'}
    if use_ability_value is not None:
        pet['useAbility'] = use_ability_value
    response_data = {
        'success': True,
        'activity_name': 'Hunting',
        'gearset_export': 'H4sIAAAA',
        'pet': pet,
    }
    save_result_to_db(
        response_data,
        session_uuid='test-session-pet-ability',
        db_path='/tmp/ignored-pet-ability.db',
        sorting_priority=[],
        opt_type='activity',
    )
    assert fake.saved, "save_gear_set was never called"
    slots_json = fake.saved[0]['slots_json']
    assert 'pet' in slots_json, (
        "Tiger was not resolved from the catalog into slots_json['pet']; "
        "catalog pet lookup may have changed."
    )
    return slots_json['pet']


def test_result_pet_use_ability_true_is_persisted(patch_database):
    """A result pet with useAbility=True must persist as True — this is what
    keeps the column-2 checkbox checked after the optimized gearset loads."""
    pet = _save_pet_result(patch_database, True)
    assert pet['useAbility'] is True


def test_result_pet_use_ability_false_is_persisted(patch_database):
    pet = _save_pet_result(patch_database, False)
    assert pet['useAbility'] is False


def test_result_pet_use_ability_defaults_false_when_absent(patch_database):
    pet = _save_pet_result(patch_database, None)
    assert pet['useAbility'] is False


# ---------------------------------------------------------------------------
# Source contract: the upstream fix wires the manual flag through both paths
# ---------------------------------------------------------------------------

def _worker_source():
    with open(_WORKER_SRC, 'r', encoding='utf-8') as fh:
        return fh.read()


def test_flag_initialized_before_pet_branches_in_both_paths():
    """`equipped_pet_use_ability` must be initialized to False before the
    pet-handling branch in BOTH the activity and recipe paths, so the result
    construction never hits a NameError on the include_pets=True branch."""
    src = _worker_source()
    inits = re.findall(r'^\s*equipped_pet_use_ability\s*=\s*False\s*$', src, re.M)
    assert len(inits) >= 2, (
        "Expected `equipped_pet_use_ability = False` initialized in both the "
        f"activity and recipe pet sections; found {len(inits)}."
    )


def test_merge_branches_capture_manual_use_ability():
    """Both merge branches (activity reads equipped_pet_slot, recipe reads
    equipped_pet_direct) must capture the manual flag into
    equipped_pet_use_ability so it can be preserved into the result."""
    src = _worker_source()
    captures = re.findall(
        r'equipped_pet_use_ability\s*=\s*use_ability', src)
    assert len(captures) >= 2, (
        "Expected the manual useAbility captured into equipped_pet_use_ability "
        f"in both the activity and recipe merge branches; found {len(captures)}."
    )


def test_activity_result_pet_ors_manual_use_ability():
    """The activity result pet must OR the manual flag with the column-3
    auto-force flag: `ability_stats_pet_active or equipped_pet_use_ability`."""
    src = _worker_source()
    assert re.search(
        r"'useAbility':\s*ability_stats_pet_active\s+or\s+equipped_pet_use_ability",
        src,
    ), (
        "Activity result pet must set "
        "'useAbility': ability_stats_pet_active or equipped_pet_use_ability. "
        "A bare 'useAbility': ability_stats_pet_active drops the manual "
        "column-2 checkbox and re-introduces the bug."
    )
    # Guard against the pre-fix line coming back.
    assert not re.search(
        r"'useAbility':\s*ability_stats_pet_active\s*,", src), (
        "Found the pre-fix `'useAbility': ability_stats_pet_active,` line — "
        "the manual column-2 flag is being dropped again."
    )


def test_recipe_result_pet_sets_manual_use_ability():
    """The recipe result pet must carry the manual flag directly (there is no
    column-3 auto-force for recipes)."""
    src = _worker_source()
    assert re.search(
        r"'useAbility':\s*equipped_pet_use_ability", src), (
        "Recipe result pet must set 'useAbility': equipped_pet_use_ability so "
        "the checkbox survives recipe optimization."
    )


# ---------------------------------------------------------------------------
# "Include pets" search path extension: a checked "Use ability" box pins the
# equipped pet WITH its ability merged, regardless of the include-pets setting.
# ---------------------------------------------------------------------------

def test_ability_lock_resolves_equipped_pet_with_merged_stats():
    """When Use ability is checked, the equipped pet resolves to a level_info
    with its ability stats deep-merged (Tiger L4 hunting WE 6 base + 6 ability
    = 12), ready to be pinned into the pet slot."""
    from ui.optimize_worker import _resolve_equipped_pet_ability_lock
    merged = _resolve_equipped_pet_ability_lock(
        {'itemId': 'tiger', 'level': 4, 'useAbility': True}, {})
    assert merged is not None
    assert merged._stats['hunting']['global']['work_efficiency'] == 12.0


def test_ability_lock_level_falls_back_to_character_config():
    """If the equipped pet dict omits the level, it is resolved from the
    character export pets."""
    from ui.optimize_worker import _resolve_equipped_pet_ability_lock
    merged = _resolve_equipped_pet_ability_lock(
        {'itemId': 'tiger', 'useAbility': True},
        {'pets': [{'species': 'tiger', 'level': 4}]})
    assert merged is not None
    assert merged._stats['hunting']['global']['work_efficiency'] == 12.0


def test_ability_lock_returns_none_when_unchecked_or_absent():
    from ui.optimize_worker import _resolve_equipped_pet_ability_lock
    assert _resolve_equipped_pet_ability_lock(
        {'itemId': 'tiger', 'level': 4, 'useAbility': False}, {}) is None
    assert _resolve_equipped_pet_ability_lock(None, {}) is None
    assert _resolve_equipped_pet_ability_lock({}, {}) is None


def test_ability_lock_does_not_mutate_canonical_pet():
    from ui.optimize_worker import _resolve_equipped_pet_ability_lock
    from util.autogenerated.pets import Pet
    _resolve_equipped_pet_ability_lock(
        {'itemId': 'tiger', 'level': 4, 'useAbility': True}, {})
    assert Pet.TIGER.get_level(4)._stats['hunting']['global']['work_efficiency'] == 6.0


def test_both_pet_sections_pin_ability_pet_before_branch():
    """Both the activity and recipe pet sections must resolve + pin the
    ability pet (and set equipped_pet_use_ability=True) BEFORE the
    locked/include-pets/else branch — otherwise the include-pets search path
    silently drops the ability the user asked for."""
    src = _worker_source()
    calls = re.findall(
        r"_ability_pet\s*=\s*_resolve_equipped_pet_ability_lock\(", src)
    assert len(calls) >= 2, (
        "Expected _resolve_equipped_pet_ability_lock to be called before the "
        f"pet branch in BOTH activity and recipe paths; found {len(calls)}."
    )
    pins = re.findall(r"locked_items\['pet'\]\s*=\s*_ability_pet", src)
    assert len(pins) >= 2, (
        "Expected the resolved ability pet to be pinned into locked_items['pet'] "
        f"in both paths; found {len(pins)}."
    )



# ---------------------------------------------------------------------------
# Bug 9f201acf: the "Use ability" pin must respect the pet ability's skill.
# The Golden Frog's "Lucky Day" is an artisan-only quality_outcome buff, so it
# does nothing while Foraging — pinning it there wrongly skipped the pet search
# and kept the frog selected over a genuinely better pet (the Chicken). The pin
# must only apply when the ability actually applies to the current skill.
# ---------------------------------------------------------------------------

def test_ability_lock_skips_frog_on_foraging():
    """Golden Frog (artisan-only ability) must NOT be pinned for a Foraging
    activity — its ability contributes nothing, so the optimizer should be free
    to pick a better pet (bug 9f201acf)."""
    from ui.optimize_worker import _resolve_equipped_pet_ability_lock
    frog = {'itemId': 'golden_frog', 'level': 4, 'useAbility': True}
    cc = {'pets': [{'species': 'golden_frog', 'level': 4}]}
    assert _resolve_equipped_pet_ability_lock(frog, cc, skill='Foraging') is None
    assert _resolve_equipped_pet_ability_lock(frog, cc, skill='Mining') is None


def test_ability_lock_pins_frog_on_artisan_skills():
    """The frog's artisan ability DOES apply to artisan skills, so it must still
    be pinned (with ability merged) for Cooking / Crafting."""
    from ui.optimize_worker import _resolve_equipped_pet_ability_lock
    frog = {'itemId': 'golden_frog', 'level': 4, 'useAbility': True}
    cc = {'pets': [{'species': 'golden_frog', 'level': 4}]}
    for artisan_skill in ('Cooking', 'Crafting', 'Carpentry', 'Tailoring'):
        merged = _resolve_equipped_pet_ability_lock(frog, cc, skill=artisan_skill)
        assert merged is not None, f"frog should pin for {artisan_skill}"
        assert merged._stats['artisan']['global']['quality_outcome'] == 20.0


def test_ability_lock_global_ability_pins_on_any_skill():
    """A pet whose ability is `global` (e.g. Pixie's find_collectibles) applies
    to every skill, so it must still pin even for Foraging."""
    from ui.optimize_worker import _resolve_equipped_pet_ability_lock
    pix = {'itemId': 'pixie', 'level': 3, 'useAbility': True}
    cc = {'pets': [{'species': 'pixie', 'level': 3}]}
    assert _resolve_equipped_pet_ability_lock(pix, cc, skill='Foraging') is not None


def test_ability_lock_no_skill_preserves_always_pin():
    """Omitting skill (legacy 2-arg callers) preserves the original always-pin
    behavior — the frog still resolves when no skill context is supplied."""
    from ui.optimize_worker import _resolve_equipped_pet_ability_lock
    frog = {'itemId': 'golden_frog', 'level': 4, 'useAbility': True}
    cc = {'pets': [{'species': 'golden_frog', 'level': 4}]}
    assert _resolve_equipped_pet_ability_lock(frog, cc) is not None


def test_ability_lock_unknown_skill_preserves_always_pin():
    """An unresolvable skill string must not silently drop the pin."""
    from ui.optimize_worker import _resolve_equipped_pet_ability_lock
    frog = {'itemId': 'golden_frog', 'level': 4, 'useAbility': True}
    cc = {'pets': [{'species': 'golden_frog', 'level': 4}]}
    assert _resolve_equipped_pet_ability_lock(frog, cc, skill='NotARealSkill') is not None


def test_both_pet_sections_pass_skill_to_ability_lock():
    """Both the activity and recipe pet sections must thread the current skill
    into _resolve_equipped_pet_ability_lock so the artisan-only pin is gated."""
    src = _worker_source()
    assert "skill=getattr(activity, 'primary_skill', None)" in src, (
        "activity path must pass the activity's primary_skill to the ability lock")
    assert "skill=getattr(recipe, 'skill', None)" in src, (
        "recipe path must pass the recipe's skill to the ability lock")
