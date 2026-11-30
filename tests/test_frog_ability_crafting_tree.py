"""Regression: the crafting-tree worker must apply the equipped pet's
per-pet "Use ability" pin to quality-bearing nodes.

Bug (frog-ability): a column-3 craft of a recipe with crafted inputs runs
through the crafting-tree worker (ui/crafting_tree_optimize.py). That worker
built the per-node optimizer request WITHOUT `equipped_pet`, so the recipe
branch's `_resolve_equipped_pet_ability_lock` always returned None and never
pinned the ability pet. The Golden Frog's Lucky Day (+20 artisan
quality_outcome) was therefore dropped for quality crafts even with
"Use ability" checked (report 4f39a182 — Make journeyman breeches @ Eternal).

Two guards:
  1. BEHAVIORAL — the resolver pins the Golden Frog (ability merged, +20
     quality_outcome) for an artisan recipe skill, and no-ops without the
     equipped_pet (the old tree-worker state).
  2. STRUCTURAL — the tree worker's per-node request_data carries
     `equipped_pet` sourced from ui_config.currentGear.pet, so the pin
     actually reaches the optimizer.
"""
import ast
import os

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class _StubChar:
    collectibles = {}

    def get_skill_level(self, _skill):
        return 1  # isolate the pet contribution (no level-based QO)


def _frog_equipped(use_ability=True):
    return {"itemId": "golden_frog", "name": "Golden Frog", "level": 4,
            "useAbility": use_ability}


def _char_cfg():
    return {"pets": [{"species": "golden_frog", "level": 4}]}


@pytest.mark.parametrize("skill", ["tailoring", "crafting", "carpentry", "smithing"])
def test_use_ability_pins_frog_with_quality_outcome_for_artisan_nodes(skill):
    from ui.optimize_worker import _resolve_equipped_pet_ability_lock
    from util.gearset_utils import aggregate_gearset_stats

    pinned = _resolve_equipped_pet_ability_lock(
        _frog_equipped(use_ability=True), _char_cfg(), skill=skill)
    assert pinned is not None, f"frog must pin for artisan skill {skill!r}"

    stats = aggregate_gearset_stats(
        [pinned], skill=skill, location=None, character=_StubChar(),
        include_level_bonus=False, include_collectibles=False)
    assert stats.get("quality_outcome", 0.0) == 20.0, (
        f"Lucky Day +20 quality_outcome must apply on {skill!r} node")


def test_resolver_noops_without_equipped_pet_old_tree_worker_state():
    # The old crafting-tree worker omitted equipped_pet entirely -> None here.
    from ui.optimize_worker import _resolve_equipped_pet_ability_lock
    assert _resolve_equipped_pet_ability_lock(None, _char_cfg(), skill="tailoring") is None


def test_resolver_noops_when_use_ability_unchecked():
    from ui.optimize_worker import _resolve_equipped_pet_ability_lock
    assert _resolve_equipped_pet_ability_lock(
        _frog_equipped(use_ability=False), _char_cfg(), skill="tailoring") is None


def test_tree_worker_request_passes_equipped_pet_from_current_gear():
    """Structural guard: the per-node request_data must include an
    `equipped_pet` key sourced from ui_config currentGear's pet. Guards against
    silently dropping the pin wiring again."""
    src = open(os.path.join(ROOT, "ui", "crafting_tree_optimize.py")).read()
    tree = ast.parse(src)

    # Find a dict literal that has both the "type": "crafting_tree_node" marker
    # and an "equipped_pet" key — i.e. the per-node optimizer request.
    found = False
    for node in ast.walk(tree):
        if not isinstance(node, ast.Dict):
            continue
        keys = {k.value for k in node.keys
                if isinstance(k, ast.Constant) and isinstance(k.value, str)}
        if "equipped_pet" in keys and "include_pets" in keys and "sorting_priority" in keys:
            found = True
            break
    assert found, (
        "crafting_tree_optimize per-node request_data must carry 'equipped_pet' "
        "so the Use-ability pin reaches the optimizer")

    # And it must be sourced from currentGear's pet.
    assert 'currentGear' in src and 'equipped_pet' in src
