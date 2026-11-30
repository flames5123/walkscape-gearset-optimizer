"""Regression test for bug a99fd961 — goals-report "New items · Pet eggs"
keeps a red (!) that never clears and Optimize reports "0/0 optimizations",
for a user who owns a TWO-WORD pet species (e.g. Pet Rock).

Root cause
----------
`state_snapshot.from_char_config` validated a roster pet's species against
`PETS_BY_NAME` using ``str(s).lower()``. `PETS_BY_NAME` is keyed by the
DISPLAY name ('Pet Rock', 'Golden Frog'), so ``.lower()`` produced
'pet rock' (with a space) which never matched the snake_case species slug
'pet_rock' the roster stores. Every two-word species was therefore dropped
from ``owned_pets``.

Downstream, ``applicable_sources._kinds_with_unowned_drops`` (used by the
stale detector) then saw the species as UNowned and surfaced the activity's
``new_items/eggs`` scope as REASON_NEWLY_UNLOCKED forever — while the
worker's ``get_ownership_lookup`` (which normalizes) treated the same egg as
owned and built ZERO jobs. So the (!) never cleared and a run scheduled no
work: "0/0 optimizations, still needs optimizing".

The fix normalizes both the known-species set and the roster/override
species with ``normalize_item_id`` so slug and display name compare cleanly.
Single-word species (Chicken, Tiger, ...) were unaffected and must stay so.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from util.stats_report.state_snapshot import from_char_config
from util.stats_report import applicable_sources as aps


class _Drop:
    def __init__(self, item_name, item_ref):
        self.item_name = item_name
        self.item_ref = item_ref


def _cfg_with_pets(pets):
    return {'pets': pets, 'owned_items': [], 'owned_quantities': {}}


# ---------------------------------------------------------------------------
# from_char_config: two-word species must land in owned_pets
# ---------------------------------------------------------------------------

def test_pet_rock_egg_stage_in_owned_pets():
    """A Pet rock egg-stage roster entry (species='pet_rock', level 0) must be
    recognized as an owned pet species."""
    cfg = _cfg_with_pets([
        {'name': 'Pet rock egg', 'species': 'pet_rock', 'level': 0, 'stage': 'egg'},
    ])
    snap = from_char_config(cfg, {})
    species = {sp for (sp, _lvl) in snap.owned_pets}
    assert 'pet_rock' in species, f"pet_rock missing from owned_pets: {snap.owned_pets}"


def test_golden_frog_two_word_species_in_owned_pets():
    """The other current two-word species must also be recognized."""
    cfg = _cfg_with_pets([
        {'name': 'Hoppy', 'species': 'golden_frog', 'level': 2, 'stage': 'juvenile'},
    ])
    snap = from_char_config(cfg, {})
    species = {sp for (sp, _lvl) in snap.owned_pets}
    assert 'golden_frog' in species, f"golden_frog missing from owned_pets: {snap.owned_pets}"


def test_single_word_species_still_recognized():
    """Regression guard: single-word species (the only ones that ever worked)
    must keep working after the normalization change."""
    cfg = _cfg_with_pets([
        {'name': 'Simba', 'species': 'tiger', 'level': 2, 'stage': 'juvenile'},
    ])
    snap = from_char_config(cfg, {})
    species = {sp for (sp, _lvl) in snap.owned_pets}
    assert 'tiger' in species


# ---------------------------------------------------------------------------
# _kinds_with_unowned_drops: owning the pet must suppress its egg
# ---------------------------------------------------------------------------

def test_pet_rock_egg_not_flagged_when_owned():
    """End-to-end: with a Pet rock egg-stage pet owned, an activity dropping
    'Pet rock egg' must NOT surface an 'eggs' new-items kind — matching the
    worker, which builds no egg job for an owned species."""
    cfg = _cfg_with_pets([
        {'name': 'Pet rock egg', 'species': 'pet_rock', 'level': 0, 'stage': 'egg'},
    ])
    snap = from_char_config(cfg, {})
    drops = [_Drop('Pet rock egg', 'Egg.PET_ROCK_EGG')]
    kinds = aps._kinds_with_unowned_drops(drops, snap)
    assert 'eggs' not in kinds, (
        f"Pet rock egg should be treated as owned (no new-items eggs scope), got {kinds}"
    )


def test_pet_rock_egg_flagged_when_not_owned():
    """Control: a user who does NOT own the pet_rock species should still see
    the egg surfaced as a new item."""
    cfg = _cfg_with_pets([
        {'name': 'Simba', 'species': 'tiger', 'level': 2, 'stage': 'juvenile'},
    ])
    snap = from_char_config(cfg, {})
    drops = [_Drop('Pet rock egg', 'Egg.PET_ROCK_EGG')]
    kinds = aps._kinds_with_unowned_drops(drops, snap)
    assert 'eggs' in kinds, f"Unowned pet_rock egg should surface, got {kinds}"
