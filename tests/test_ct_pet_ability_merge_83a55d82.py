"""Regression test (bug 83a55d82 follow-up): the crafting-tree node optimizer
must merge a pet's activatable ability stats (when "Use pet ability" is on) so a
pet whose crafting benefit lives ENTIRELY in its ability is scored with that
benefit.

The Golden Frog's passive kit is wealth-gated (so its per-level `_stats` is
empty) and its material/quality benefit is the Lucky Day ability (artisan
`quality_outcome` +20). The column-2/3 optimizer merged ability stats via
`_augment_pet_items_for_all_items`, but the tree-node (ct-worker) recipe/activity
paths built PET_ITEMS WITHOUT the merge, so the frog reached the optimizer with
no crafting-relevant stat and was never preferred. The fix merges ability stats
before the skill filter in those paths, mirroring column-2.

This test exercises the composition the ct-worker recipe branch performs:
build owned pets -> merge abilities (use_pet_ability) -> skill-filter.
"""

import json
import os

from ui.optimize_worker import (
    _build_pet_items_from_character_config,
    _merge_pet_ability_stats,
    _filter_pet_consumable_candidates_by_skill,
)


def _frog_character_config():
    """A character owning the Golden Frog (lvl 4) + a couple of other pets."""
    return {
        'pets': [
            {'species': 'golden_frog', 'level': 4},
            {'species': 'pet_rock', 'level': 4},
            {'species': 'camel', 'level': 3},
        ]
    }


def _ct_recipe_pet_pool(character_config, target_skill, *, use_pet_ability):
    """Mirror the ct-worker recipe pet-pool composition (post-fix)."""
    pets = _build_pet_items_from_character_config(character_config, {})
    if use_pet_ability:
        pets = [
            _merge_pet_ability_stats(p) if getattr(p, 'abilities', None) else p
            for p in pets
        ]
    return _filter_pet_consumable_candidates_by_skill(
        pets, target_skill, item_kind='pet', is_recipe=True
    )


def test_frog_ability_merged_into_crafting_pet_pool():
    pool = _ct_recipe_pet_pool(_frog_character_config(), 'Crafting', use_pet_ability=True)
    names = [p.name for p in pool]
    assert 'Golden Frog' in names, f"frog missing from crafting pet pool: {names}"
    frog = next(p for p in pool if p.name == 'Golden Frog')
    # Lucky Day's artisan quality_outcome must be merged into the frog's stats
    # so the craft optimizer can score it.
    qo = frog._stats.get('artisan', {}).get('global', {}).get('quality_outcome')
    assert qo == 20.0, f"frog quality_outcome not merged: {frog._stats}"


def test_pet_rock_trinketry_excluded_from_crafting_pool():
    # Pet Rock is trinketry-specialized; its stats must NOT match a crafting
    # recipe (trinketry != crafting), even though both are 'artisan' skills.
    pool = _ct_recipe_pet_pool(_frog_character_config(), 'Crafting', use_pet_ability=True)
    assert 'Pet Rock' not in [p.name for p in pool]


def test_no_ability_merge_when_flag_off():
    # With use_pet_ability off, the frog carries no merged quality_outcome (its
    # passive kit is wealth-gated, so _stats stays empty).
    pool = _ct_recipe_pet_pool(_frog_character_config(), 'Crafting', use_pet_ability=False)
    frog = next((p for p in pool if p.name == 'Golden Frog'), None)
    if frog is not None:
        assert not frog._stats.get('artisan', {}).get('global', {}).get('quality_outcome')
