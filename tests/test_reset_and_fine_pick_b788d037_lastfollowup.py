"""Bug b788d037 final final follow-up — Reset + Fine outline on manual pick.

User-reported (this turn):

    - Clicking "reset" will reset all the gear, but not the pets and
      consumables. They should also be completely empty when clicking
      reset.
    - Still no fine outline in the little gear set when manually
      selecting the item.
    - The equip button will only respect the selected equipment IF it
      was locked, but it shouldn't matter if it's locked to respect it
      because it still shows the item in the preview, so users expect
      that to equip.

Root causes
===========

1. **_onTreeNodeReset didn't null optimized_pet / optimized_consumable.**
   The Reset button cleared optimized_export, locked_slots, etc. but
   left the pet+consumable picks intact. The preview kept showing
   them after Reset.

   Fix: ui/static/js/components/crafting-tree-view.js — clear
   node.gear_config.optimized_pet and .optimized_consumable when
   Reset is clicked.

2. **Popup pick handler wrote `itemId: null` for Fine consumables.**
   The popup splits Fine consumables into separate entries with
   `id: '<base>_fine'` and is_fine=true, BUT no `itemId` field. The
   pick handler was using `slotItem.itemId || null` which ended up
   null. The tree-tile overlay code had:

       const itemId = (isObj && info.itemId) || ...;
       if (!itemId || itemId.startsWith('generic::')) continue;

   …so null itemId dropped the slot entirely from rendering. The
   user saw the regular consumable (or no consumable) in the tile
   despite picking Fine.

   Fix: ui/static/js/components/item-selection-popup.js — fall
   back to slotItem.id when slotItem.itemId is missing. Now the
   Fine entry's id ('dried_fruit_fine') reaches lockedSlots and the
   overlay renders the tile with rarity='fine' (catalog miss is
   handled via the isObj fallback path which uses info.rarity).

3. **(Already fixed in commit 5635345c.)** Equip respects whatever
   is shown in the preview — gear from optimized_export, lock
   overrides from node.locked_slots, pet+consumable from
   optimized_pet/_consumable. Once the popup pick handler stops
   writing null itemId for Fine variants (fix #2 above), the manual
   Fine pick now flows correctly to both the preview AND Equip.
"""

from __future__ import annotations

import os
import sys

import pytest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)


# ---------------------------------------------------------------------------
# 1. Reset clears optimized_pet / optimized_consumable
# ---------------------------------------------------------------------------

class TestResetClearsPetAndConsumable:

    @staticmethod
    def _read_view():
        path = os.path.join(_ROOT, 'ui', 'static', 'js', 'components', 'crafting-tree-view.js')
        with open(path, encoding='utf-8') as fh:
            return fh.read()

    def test_reset_clears_optimized_pet(self):
        src = self._read_view()
        assert 'node.gear_config.optimized_pet = null' in src, (
            "_onTreeNodeReset no longer nulls optimized_pet — Reset button "
            "will leave the pet visible in the preview, contradicting the "
            "user's intent. Bug b788d037 last follow-up."
        )

    def test_reset_clears_optimized_consumable(self):
        src = self._read_view()
        assert 'node.gear_config.optimized_consumable = null' in src, (
            "_onTreeNodeReset no longer nulls optimized_consumable — Reset "
            "button will leave the consumable visible in the preview."
        )

    def test_reset_section_still_clears_other_fields(self):
        """Sanity check — make sure we didn't accidentally remove the
        original Reset behaviors (export, locks, etc.).
        """
        src = self._read_view()
        # Find the _onTreeNodeReset function block.
        idx = src.find('_onTreeNodeReset(nodeId)')
        assert idx >= 0
        # Take a generous chunk of the function body.
        body = src[idx:idx + 2200]
        assert 'node.gear_config.optimized_export = null' in body
        assert 'node.locked_slots = {}' in body
        assert 'node.gear_config.slot_alternatives = null' in body


# ---------------------------------------------------------------------------
# 2. Popup pick handler sets itemId from slotItem.id when missing
# ---------------------------------------------------------------------------

class TestPopupPickItemIdFallback:

    @staticmethod
    def _read_popup():
        path = os.path.join(_ROOT, 'ui', 'static', 'js', 'components', 'item-selection-popup.js')
        with open(path, encoding='utf-8') as fh:
            return fh.read()

    def test_pick_handler_uses_id_fallback(self):
        src = self._read_popup()
        # The fix: itemId: slotItem.itemId || slotItem.id || null
        assert 'slotItem.itemId || slotItem.id' in src, (
            "Popup pick handler no longer falls back to slotItem.id when "
            "slotItem.itemId is missing — Fine consumable picks (which use "
            "id='<base>_fine' but no itemId) will write null to "
            "lockedSlots.consumable.itemId, dropping the slot from the "
            "tree-tile overlay. Bug b788d037 last follow-up."
        )

    def test_pick_handler_still_emits_pick_event(self):
        """Sanity — the pick event flow itself is intact."""
        src = self._read_popup()
        assert "type: 'pick'" in src
        assert 'ctx.lockedSlots[this.slot]' in src

    def test_lockedSlots_payload_includes_is_fine_and_rarity(self):
        """The downstream tree-tile rendering relies on these fields to
        apply the rarity-fine class. Pin the popup payload shape.
        """
        src = self._read_popup()
        # Both fields exist on the lockedSlots payload.
        assert 'is_fine: !!slotItem.is_fine' in src
        assert 'rarity: slotItem.rarity || null' in src


# ---------------------------------------------------------------------------
# 3. Equip respects preview state (pin from prior fix in 5635345c)
# ---------------------------------------------------------------------------

class TestEquipMatchesPreviewState:
    """The prior fix already covers this. We add a pin so the
    behavior doesn't regress.
    """

    @staticmethod
    def _read_view():
        path = os.path.join(_ROOT, 'ui', 'static', 'js', 'components', 'crafting-tree-view.js')
        with open(path, encoding='utf-8') as fh:
            return fh.read()

    def test_equipNode_includes_optimized_pet_and_consumable(self):
        src = self._read_view()
        # extraSlots.pet from optimized_pet, .consumable from optimized_consumable
        assert 'extraSlots.pet = { ...optPet, type: ' in src
        assert 'extraSlots.consumable = { ...optCons, type: ' in src

    def test_equipNode_layers_locked_slots_on_top(self):
        src = self._read_view()
        # The for loop that copies node.locked_slots into extraSlots
        assert 'node.locked_slots' in src
        assert 'extraSlots[slotName] = { ...lockedItem }' in src

    def test_equipNode_passes_extraSlots_to_loadGearSetFromExport(self):
        src = self._read_view()
        # Confirm the call site still passes the extraSlots argument
        assert 'loadGearSetFromExport' in src
        assert 'Object.keys(extraSlots).length > 0 ? extraSlots : null' in src
