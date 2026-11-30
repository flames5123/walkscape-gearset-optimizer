"""Bug b788d037 LIVE-RENDER follow-up — fine outline on pick + tile-stale
after unlock.

User-reported:

    - Still no fine box-shadow when selecting a fine consumable.
      However, it's updated when I close and re-open the crafting tree
      so it's almost there.
    - Still doesn't equip what's displayed if it's not locked
      (clicking the lock icon and closing the popup will still show
      the item we should have equipped (the one I manually selected)
      but then clicking the slot again to see the popup will show
      the optimized item. This is wrong.)

Root causes
===========

1. **In-place tile rebuild on pick missed the 'fine' class on the
   icon img.** `_onTreeNodeSlotChange` (the view-layer handler that
   runs when the popup picks an item) rebuilt the tile's outer
   classes correctly (added rarity-fine) but the inserted img got
   only `class="travel-gear-mini-icon"`. The CSS rule
   `.travel-gear-mini-icon.fine` (cyan drop-shadow) never matched.
   Closing + re-opening the crafting tree triggered a full re-render
   from `tree-node-card.js` renderSlot which DOES add the `fine`
   class — so the user saw the outline only after the round-trip.

   Fix: in the in-place rebuild, detect Fine via item.is_fine OR
   name contains '(Fine)' OR rarity==='fine', then add `fine` to the
   icon class. Also force rarity-fine on the tile defensively when
   rarityClass didn't resolve.

2. **Tile didn't re-render on unlock.** Lock-toggle handler had two
   paths: type='pick' (rebuild icon) and type='unequip' (clear
   icon). For type='lock' with locked: false (UNLOCK), only the
   orange lock badge was removed — the icon stayed showing the
   previously-picked item. Re-opening the popup correctly read
   cleared lockedSlots and showed the optimizer's auto-pick. So
   tile and popup mismatched.

   Fix: when type='lock' and locked is false, resolve the slot's
   correct item:
     - pet slot → node.gear_config.optimized_pet
     - consumable slot → node.gear_config.optimized_consumable
     - gear/tools/rings → decode optimized_export, find the slot

   Then rebuild the tile in place (icon + rarity classes + lock
   badge already removed). If no item resolved, restore empty-slot
   state.
"""

from __future__ import annotations

import os
import sys

import pytest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)


# ---------------------------------------------------------------------------
# 1. Pick rebuild adds 'fine' class to icon
# ---------------------------------------------------------------------------

class TestPickRebuildAddsFineClass:

    @staticmethod
    def _read_view():
        path = os.path.join(_ROOT, 'ui', 'static', 'js', 'components', 'crafting-tree-view.js')
        with open(path, encoding='utf-8') as fh:
            return fh.read()

    def test_pick_rebuild_detects_isFine(self):
        src = self._read_view()
        # Pin the multi-condition isFine detection: item.is_fine, name has (Fine), or rarity==='fine'.
        # Look for the canonical pattern the fix uses inside the pick branch.
        pick_branch_idx = src.find("if (payload.type === 'pick' && payload.slotItem)")
        assert pick_branch_idx >= 0
        # Take a chunk of the pick branch and verify isFine resolution.
        pick_body = src[pick_branch_idx:pick_branch_idx + 4000]
        assert 'item.is_fine' in pick_body
        assert "item.name.includes('(Fine)')" in pick_body
        assert "rarityKey === 'fine'" in pick_body

    def test_pick_rebuild_appends_fine_class_to_icon(self):
        src = self._read_view()
        # Just check the whole file — the canonical iconClass template
        # string is unique enough.
        assert "travel-gear-mini-icon${isFine ? ' fine' : ''}" in src, (
            "Pick rebuild no longer appends 'fine' class to the icon img — "
            "manual Fine consumable picks won't show the cyan drop-shadow "
            "until the tree is closed and re-opened. Bug b788d037 final."
        )

    def test_pick_rebuild_forces_rarity_fine_on_tile(self):
        src = self._read_view()
        pick_branch_idx = src.find("if (payload.type === 'pick' && payload.slotItem)")
        pick_body = src[pick_branch_idx:pick_branch_idx + 4000]
        assert "isFine && rarityClass !== 'rarity-fine'" in pick_body, (
            "Pick rebuild no longer forces rarity-fine class on the tile "
            "when item.is_fine is set."
        )


# ---------------------------------------------------------------------------
# 2. Unlock rebuilds tile to optimized state
# ---------------------------------------------------------------------------

class TestUnlockRebuildsTile:

    @staticmethod
    def _read_view():
        path = os.path.join(_ROOT, 'ui', 'static', 'js', 'components', 'crafting-tree-view.js')
        with open(path, encoding='utf-8') as fh:
            return fh.read()

    def test_unlock_branch_exists(self):
        src = self._read_view()
        assert "payload.type === 'lock' && payload.locked === false" in src, (
            "_onTreeNodeSlotChange no longer handles type='lock' with "
            "locked: false. Without this, the tile stays stale showing "
            "the previously-picked item after the user unlocks. "
            "Bug b788d037 final follow-up."
        )

    def test_unlock_resolves_optimized_pet_for_pet_slot(self):
        src = self._read_view()
        # The unlock branch reads node.gear_config.optimized_pet for pet.
        idx = src.find("payload.type === 'lock' && payload.locked === false")
        body = src[idx:idx + 6000]
        assert "slot === 'pet'" in body
        assert 'node?.gear_config?.optimized_pet' in body

    def test_unlock_resolves_optimized_consumable_for_consumable_slot(self):
        src = self._read_view()
        idx = src.find("payload.type === 'lock' && payload.locked === false")
        body = src[idx:idx + 6000]
        assert "slot === 'consumable'" in body
        assert 'node?.gear_config?.optimized_consumable' in body

    def test_unlock_decodes_export_for_gear_slots(self):
        """Gear/tools/rings need the gearset export decoded to find
        the slot's optimizer pick.
        """
        src = self._read_view()
        idx = src.find("payload.type === 'lock' && payload.locked === false")
        body = src[idx:idx + 6000]
        assert '_decodeGearsetSlots' in body
        assert 'optimized_export' in body

    def test_unlock_falls_back_to_empty_state(self):
        """If no resolved item (slot empty in optimizer pick too),
        the unlock rebuild should restore the empty-slot marker.
        """
        src = self._read_view()
        idx = src.find("payload.type === 'lock' && payload.locked === false")
        body = src[idx:idx + 6000]
        # Empty-slot path: adds tree-gear-mini-slot--empty class.
        assert 'tree-gear-mini-slot--empty' in body
        assert 'tree-gear-mini-empty-icon' in body

    def test_unlock_rebuild_handles_fine_outline(self):
        """If the optimizer's pick was Fine, the rebuild should
        carry through the cyan outline. Same isFine detection as
        the pick branch.
        """
        src = self._read_view()
        idx = src.find("payload.type === 'lock' && payload.locked === false")
        body = src[idx:idx + 6000]
        assert 'isFine' in body
        # Same icon class pattern.
        assert "travel-gear-mini-icon${isFine ? ' fine' : ''}" in body
