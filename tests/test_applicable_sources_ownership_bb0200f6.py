"""Regression tests for the "(!) badge never disappears" bug (bb0200f6).

Bug (2026-06-19, prod report bb0200f6, user "Astryd"): the stale (!) badge
never cleared for certain goals (eggs, smithing chest, several collectibles)
no matter how many times the user optimized.

Root cause: enumerate_applicable_sources used a WEAKER ownership / unlock model
than stats_report_worker's job builders, so it kept enumerating scopes the
worker never builds a result row for. detect_stale_scopes then flagged those
"applicable but never-written" scopes as REASON_NEWLY_UNLOCKED on every check
-> a permanent (!).

Three confirmed divergences, all fixed by mirroring the worker:

  1. eggs        — an egg is "owned" when the character has a PET of that
                   species (build_new_items_jobs skips it). The egg item is
                   never in owned_items, so _kinds_with_unowned_drops needs an
                   explicit owned-pet-species check.
  2. collectibles— collectibles aren't in owned_items (not gear / not in the
                   dominance bitmap); ownership lives in a dedicated set. The
                   snapshot now carries owned_collectibles and
                   _kinds_with_unowned_drops checks it.
  3. services    — services store `requirements` as a DICT; the old
                   _service_unlocked only understood the list-of-dicts form and
                   returned True for every dict-form service, so a Smithing-55
                   forge looked unlocked for a sub-55 character and its recipe's
                   chests_recipes scope ghosted forever.
"""
import types

import util.walkscape_constants  # noqa: F401
from util.stats_report import applicable_sources as A
from util.stats_report.state_snapshot import CharacterStateSnapshot


def _drop(name, ref):
    return types.SimpleNamespace(item_name=name, item_ref=ref)


# -- 1. eggs: owned pet species suppresses the egg kind ------------------------

def test_egg_owned_via_pet_species_not_surfaced():
    """User owns a dolphin pet -> Dolphin egg must NOT surface as a new 'eggs'
    kind (the worker builds no egg job for an owned species)."""
    state = types.SimpleNamespace(
        owned_items=frozenset(),
        hidden_items=frozenset(),
        owned_pets=frozenset({("dolphin", 3)}),
        owned_collectibles=frozenset(),
    )
    drops = [_drop("Dolphin egg", "Egg.DOLPHIN_EGG")]
    assert A._kinds_with_unowned_drops(drops, state) == set()


def test_egg_unowned_species_still_surfaces():
    """A species the user has no pet of must still surface as a new 'eggs' kind."""
    state = types.SimpleNamespace(
        owned_items=frozenset(),
        hidden_items=frozenset(),
        owned_pets=frozenset({("dolphin", 3)}),
        owned_collectibles=frozenset(),
    )
    drops = [_drop("Tiger egg", "Egg.TIGER_EGG")]
    assert A._kinds_with_unowned_drops(drops, state) == {"eggs"}


# -- 2. collectibles: owned_collectibles suppresses the collectibles kind ------

def test_owned_collectible_not_surfaced():
    state = types.SimpleNamespace(
        owned_items=frozenset(),
        hidden_items=frozenset(),
        owned_pets=frozenset(),
        owned_collectibles=frozenset({"tiny_swan_ice_sculpture"}),
    )
    drops = [_drop("Tiny swan ice sculpture", "Collectible.TINY_SWAN_ICE_SCULPTURE")]
    assert A._kinds_with_unowned_drops(drops, state) == set()


def test_unowned_collectible_still_surfaces():
    state = types.SimpleNamespace(
        owned_items=frozenset(),
        hidden_items=frozenset(),
        owned_pets=frozenset(),
        owned_collectibles=frozenset({"some_other_thing"}),
    )
    drops = [_drop("Silver pocket watch", "Collectible.SILVER_POCKET_WATCH")]
    assert A._kinds_with_unowned_drops(drops, state) == {"collectibles"}


def test_from_char_config_populates_owned_collectibles():
    """from_char_config must mirror the worker's collectibles ownership set."""
    snap = CharacterStateSnapshot.from_char_config(
        {"collectibles": ["Tiny swan ice sculpture", "Silver pocket watch"]},
        {},
    )
    assert "tiny_swan_ice_sculpture" in snap.owned_collectibles
    assert "silver_pocket_watch" in snap.owned_collectibles


def test_owned_collectibles_round_trips_through_json():
    snap = CharacterStateSnapshot.from_char_config(
        {"collectibles": ["Silver pocket watch"]}, {}
    )
    restored = CharacterStateSnapshot.from_json(snap.to_json())
    assert "silver_pocket_watch" in restored.owned_collectibles
    # And it participates in equality so obtaining a collectible flips the snapshot.
    empty = CharacterStateSnapshot.from_char_config({"collectibles": []}, {})
    assert snap != empty


# -- 3. services: dict-form requirements are enforced --------------------------

def _state_with_smithing(level):
    # _service_unlocked reads state.skill_levels (a dict), state.reputation,
    # state.coins.
    return types.SimpleNamespace(
        skill_levels={"smithing": level},
        reputation={},
        coins=0,
    )


def _svc(requirements):
    return types.SimpleNamespace(requirements=requirements)


def test_dict_form_skill_requirement_locks_service():
    """Cursed Forge needs Smithing 55; a level-52 character must read it LOCKED.

    The old code iterated the dict's keys, matched none, and returned True."""
    svc = _svc({"keyword_counts": {}, "skill": {"Smithing": 55},
                "reputation": {}, "access": []})
    assert A._service_unlocked(svc, _state_with_smithing(52)) is False


def test_dict_form_skill_requirement_unlocks_when_met():
    svc = _svc({"keyword_counts": {}, "skill": {"Smithing": 55},
                "reputation": {}, "access": []})
    assert A._service_unlocked(svc, _state_with_smithing(60)) is True


def test_dict_form_coins_access_gate():
    svc = _svc({"skill": {}, "reputation": {},
                "access": [{"type": "coins", "coins": 1000}]})
    poor = types.SimpleNamespace(skill_levels={}, reputation={}, coins=500)
    rich = types.SimpleNamespace(skill_levels={}, reputation={}, coins=5000)
    assert A._service_unlocked(svc, poor) is False
    assert A._service_unlocked(svc, rich) is True


def test_keyword_counts_not_gated():
    """keyword_counts need an equipped gearset; enumerate intentionally ignores
    them (the optimizer equips the required gear)."""
    svc = _svc({"keyword_counts": {"mining": 2}, "skill": {}, "reputation": {},
                "access": []})
    assert A._service_unlocked(svc, _state_with_smithing(1)) is True


# -- 4. egg-stage pets (level 0) count as owned (bug ba8696eb) ------------------
#
# Prod report ba8696eb (2026-06-20): "it still shows the tiger egg as a new item
# to get, despite me already having it". The character owned an unhatched
# Tiger egg: char_config.pets had {species: tiger, level: 0, stage: egg}. The
# old from_char_config gated pet ownership on `level > 0`, so the egg-stage
# pet's species never entered owned_pets -> applicable_sources surfaced its egg
# as a "new" eggs kind forever. The worker (build_new_items_jobs) has no level
# gate, so the two paths diverged. Fix: a pet present in char_config.pets is
# owned at whatever level it carries (0 for an egg).

def test_from_char_config_includes_egg_stage_pet():
    """An unhatched egg-stage pet (level 0) must appear in owned_pets."""
    snap = CharacterStateSnapshot.from_char_config(
        {"pets": [{"name": "Tiger egg", "species": "tiger",
                   "level": 0, "stage": "egg"}]},
        {},
    )
    owned_species = {sp for sp, _lvl in snap.owned_pets}
    assert "tiger" in owned_species
    assert ("tiger", 0) in snap.owned_pets


def test_egg_of_owned_egg_stage_species_not_surfaced():
    """Tiger egg must NOT surface as a new 'eggs' kind when the user already
    owns an unhatched Tiger egg (level-0 pet)."""
    snap = CharacterStateSnapshot.from_char_config(
        {"pets": [{"name": "Tiger egg", "species": "tiger",
                   "level": 0, "stage": "egg"}]},
        {},
    )
    drops = [_drop("Tiger egg", "Egg.TIGER_EGG")]
    assert A._kinds_with_unowned_drops(drops, snap) == set()


def test_hatched_pet_levels_still_tracked():
    """Hatched pets keep their real level so leveling still flips the snapshot."""
    snap = CharacterStateSnapshot.from_char_config(
        {"pets": [{"name": "Bi De", "species": "chicken",
                   "level": 7, "stage": "juvenile"}]},
        {},
    )
    assert ("chicken", 7) in snap.owned_pets
