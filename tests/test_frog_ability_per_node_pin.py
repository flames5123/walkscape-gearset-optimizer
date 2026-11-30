"""Regression: a pet PINNED on a crafting-tree node with "Use ability" checked
must apply its OWN active ability on that node — independent of the equipped
column-2 pet — on BOTH tree optimize paths.

Context (deferred per-node frog-ability feature): the inline tree-node toggle
previously only mirrored the equipped column-2 pet and was HIDDEN when the node
pinned a different pet (a frog-pinned node once showed "Use Pixie's ability").
This feature lets the toggle control the node's OWN pinned pet: it writes
locked_slots.pet.useAbility, and the backend honors it.

Backend hooks under test:
  1. NON-EXACT (ui/optimize_worker.py): the shared locked_slots -> locked_items
     pet resolution merges the pinned pet's ability stats when
     slot_info.useAbility is set and the global use_pet_ability is on. Both tree
     consumers (activity `locked_pet`, recipe `_ct_locked_pet`) read
     locked_items['pet'], so one hook covers both.
  2. NON-EXACT CACHE (ui/crafting_tree_optimize.py): the per-node cache
     lock-key includes the pet pin's useAbility so toggling recomputes.
  3. EXACT (ui/crafting_tree_exact_driver.py): _pinned_overlay_and_meta merges
     the pinned pet's ability into the stat overlay when its useAbility is set
     and use_pet_ability is on; both call sites pass use_pet_ability.
"""
import ast
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class _StubChar:
    collectibles = {}

    def get_skill_level(self, _skill):
        return 1  # isolate the pet ability contribution (no level-based QO)


def _node_pinning_frog(use_ability=True):
    return {
        "node_id": "n1",
        "locked_slots": {
            "pet": {"itemId": "golden_frog", "name": "Golden Frog",
                    "level": 4, "useAbility": use_ability, "type": "pet"},
        },
    }


def _char_cfg():
    return {"pets": [{"species": "golden_frog", "level": 4}]}


# ── BEHAVIORAL — exact path overlay ───────────────────────────────────────
def test_exact_overlay_applies_pinned_frog_ability_when_checked():
    from ui.crafting_tree_exact_driver import _pinned_overlay_and_meta
    overlay, _c, _cm, pet_obj, pet_meta = _pinned_overlay_and_meta(
        _node_pinning_frog(use_ability=True), "crafting", None,
        _StubChar(), _char_cfg(), lambda *_a, **_k: None, "uuid",
        use_pet_ability=True)
    assert pet_obj is not None, "pinned frog must resolve"
    assert round(overlay.get("quality_outcome", 0.0)) == 20, (
        f"pinned frog Lucky Day +20 QO must fold into the exact overlay; "
        f"got {overlay.get('quality_outcome')!r}")
    assert pet_meta and pet_meta.get("useAbility") is True


def test_exact_overlay_skips_ability_when_node_toggle_off():
    from ui.crafting_tree_exact_driver import _pinned_overlay_and_meta
    overlay, _c, _cm, pet_obj, _pm = _pinned_overlay_and_meta(
        _node_pinning_frog(use_ability=False), "crafting", None,
        _StubChar(), _char_cfg(), lambda *_a, **_k: None, "uuid",
        use_pet_ability=True)
    assert pet_obj is not None, "pinned frog still resolves (pin stands)"
    assert overlay.get("quality_outcome", 0.0) == 0.0, (
        "ability must NOT apply when the node pin's useAbility is off")


def test_exact_overlay_skips_ability_when_global_setting_off():
    from ui.crafting_tree_exact_driver import _pinned_overlay_and_meta
    overlay, _c, _cm, _po, _pm = _pinned_overlay_and_meta(
        _node_pinning_frog(use_ability=True), "crafting", None,
        _StubChar(), _char_cfg(), lambda *_a, **_k: None, "uuid",
        use_pet_ability=False)
    assert overlay.get("quality_outcome", 0.0) == 0.0, (
        "ability must NOT apply when the global 'Use pet abilities' is off")


# ── STRUCTURAL — non-exact worker merge ────────────────────────────────────
def test_nonexact_worker_merges_pinned_pet_ability():
    src = open(os.path.join(ROOT, "ui", "optimize_worker.py")).read()
    assert "Node-pinned pet use-ability" in src, (
        "optimize_worker must merge a pinned pet's ability in locked_slots "
        "resolution")
    # The merge must be gated on slot_info.useAbility AND use_pet_ability.
    assert "slot_info.get('useAbility')" in src
    assert "_merge_pet_ability_stats(found_item)" in src


# ── STRUCTURAL — non-exact cache key includes the pin's useAbility ─────────
def test_nonexact_cache_lock_key_includes_use_ability():
    src = open(os.path.join(ROOT, "ui", "crafting_tree_optimize.py")).read()
    tree = ast.parse(src)
    found = False
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "_hashable_lock_value":
            body = ast.get_source_segment(src, node)
            if body and 'v.get("useAbility")' in body:
                found = True
            break
    assert found, (
        "_hashable_lock_value must include useAbility so toggling a pinned "
        "pet's ability busts the node cache")


# ── STRUCTURAL — exact driver threads use_pet_ability through both calls ───
def test_exact_driver_passes_use_pet_ability_to_overlay():
    src = open(os.path.join(ROOT, "ui", "crafting_tree_exact_driver.py")).read()
    # Signature carries the flag (default True).
    assert "def _pinned_overlay_and_meta(" in src
    assert "use_pet_ability=True" in src
    # Both call sites pass the global setting through.
    assert src.count("use_pet_ability=global_settings.get('use_pet_ability', True)") >= 2, (
        "both _pinned_overlay_and_meta call sites must thread use_pet_ability")
    assert "_pet_lock.get('useAbility')" in src
