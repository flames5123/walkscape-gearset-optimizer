"""Bug b788d037 final follow-up — three issues:

User-reported (this turn):

    1. When I click equip, it looks like the fine one item equipped,
       but the combined stats section says it's the normal one.
       Side fix: The combined stats section doesn't put the fine
       item box-shadow on the fine consumables, and it should.
    2. When I equip a fine consumable, the filter: box-shadow uses
       the normal color (correct), but when I equip the fine one,
       it has no box-shadow.
    3. When I change any gear in the gear preview and then click
       "equip" it doesn't respect any of the overrides that I have
       selected. It should equip the current state of the preview,
       not the stored optimized gearset.

Root causes
===========

1. **combined-stats Fine detection only fired on catalog miss.** After
   the persistence fix in 331d38da + the meta fix here, tree-node
   Equip writes the BASE itemId (e.g. "sweet_carrot_pie") with
   ``is_fine=true`` for Fine consumables. The catalog lookup in
   combined-stats SUCCEEDS (returns the base entry), so the
   ``!fullItem`` Fine fallback (which sets ``isFineConsumable=true``)
   never fires. The combined-stats section then displays the regular
   stats (6% DA) instead of the Fine stats (9% DA).

   Fix: also flip ``isFineConsumable=true`` when ``slotItem.is_fine``
   is set AND ``fullItem.stats_fine`` exists, even if the catalog
   lookup found the base entry directly.

2. **No CSS rule for ``.contributor-icon.rarity-fine``.** combined-stats
   renders contributor icons with ``rarity-${rarity}`` class. The
   stylesheet had drop-shadow rules for common/uncommon/rare/epic/
   legendary/ethereal but NOT fine. Fine consumables in the combined
   stats panel had no cyan outline. Added the rule using the same
   ``--fine-color`` filter that ``.gear-slot.rarity-fine .slot-icon``
   uses.

3. **loadGearSetFromExport extraSlots merge was fill-empty.** The
   tree-node Equip flow passes pet/consumable + locked_slots overrides
   via extraSlots. The OLD merge code did:

       if (slotData && !slots[slotName]) { slots[slotName] = slotData; }

   So extraSlots only filled EMPTY slots. Gear/tools/rings overrides
   from locked_slots were silently ignored — the export's optimizer
   pick won. Switched to OVERRIDE semantics: extraSlots always wins.
   Saved-gearset round-trip is unaffected because slots_json was
   built from the same source as export_string.

4. **_equipNodeGearset didn't include locked_slots in extraSlots.**
   Even with the override semantic, locked_slots wasn't being passed.
   Now layered on top of optimizer picks: gear/tools/rings/pet/
   consumable locks all override.
"""

from __future__ import annotations

import os
import sys

import pytest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)


# ---------------------------------------------------------------------------
# 1. combined-stats Fine detection broadens to slotItem.is_fine
# ---------------------------------------------------------------------------

class TestCombinedStatsFineDetection:

    @staticmethod
    def _read_combined_stats():
        path = os.path.join(_ROOT, 'ui', 'static', 'js', 'components', 'combined-stats-section.js')
        with open(path, encoding='utf-8') as fh:
            return fh.read()

    def test_isFineConsumable_flips_when_slotItem_is_fine(self):
        src = self._read_combined_stats()
        # The fix: separate branch that flips isFineConsumable=true
        # when slotItem.is_fine + fullItem.stats_fine, regardless of
        # whether the catalog lookup hit the fallback.
        assert 'slotItem.is_fine' in src and 'fullItem.stats_fine' in src and '!isFineConsumable' in src, (
            "combined-stats no longer flips isFineConsumable based on "
            "slotItem.is_fine when fullItem was found directly. Bug "
            "b788d037 final follow-up: tree-node Equip path writes "
            "BASE itemId for Fine consumables, so the !fullItem fallback "
            "never fires."
        )


# ---------------------------------------------------------------------------
# 2. CSS .contributor-icon.rarity-fine drop-shadow exists
# ---------------------------------------------------------------------------

class TestCombinedStatsContributorFineCss:

    @staticmethod
    def _read_css():
        path = os.path.join(_ROOT, 'ui', 'static', 'css', 'styles.css')
        with open(path, encoding='utf-8') as fh:
            return fh.read()

    def test_rule_exists_with_fine_color(self):
        css = self._read_css()
        assert '.combined-stats-container .contributor-icon.rarity-fine' in css, (
            "styles.css missing .combined-stats-container .contributor-icon.rarity-fine — "
            "Fine consumables in combined stats panel won't get the cyan outline."
        )
        # Confirm the rule body uses --fine-color (drop-shadow color) and
        # not a different rarity color.
        idx = css.find('.combined-stats-container .contributor-icon.rarity-fine')
        rule_body = css[idx:idx + 280]
        assert '--fine-color' in rule_body
        assert 'drop-shadow' in rule_body


# ---------------------------------------------------------------------------
# 3. loadGearSetFromExport extraSlots is override-semantic
# ---------------------------------------------------------------------------

class TestLoadGearSetExtraSlotsOverride:

    @staticmethod
    def _read_state():
        path = os.path.join(_ROOT, 'ui', 'static', 'js', 'state.js')
        with open(path, encoding='utf-8') as fh:
            return fh.read()

    def test_extraSlots_old_fill_empty_pattern_removed(self):
        src = self._read_state()
        # The OLD `if (slotData && !slots[slotName])` pattern was the
        # bug. Confirm it's gone.
        assert 'if (slotData && !slots[slotName])' not in src, (
            "loadGearSetFromExport still has the old fill-empty merge "
            "pattern — manual overrides on gear/tools/rings will be "
            "ignored. Bug b788d037 final follow-up."
        )

    def test_extraSlots_supports_null_unequip_sentinel(self):
        src = self._read_state()
        # The new merge handles null as an explicit unequip.
        assert 'slotData === null' in src and 'force-empty' in src
        assert 'Unequipped slot' in src or 'unequip' in src.lower()

    def test_extraSlots_logs_override_when_replacing_export(self):
        src = self._read_state()
        # The new merge logs 'Overrode' when an extraSlots entry
        # replaces a slot already populated by the export string.
        assert 'Overrode extra slot' in src


# ---------------------------------------------------------------------------
# 4. _equipNodeGearset layers locked_slots into extraSlots
# ---------------------------------------------------------------------------

class TestEquipNodeIncludesLockedSlots:

    @staticmethod
    def _read_view():
        path = os.path.join(_ROOT, 'ui', 'static', 'js', 'components', 'crafting-tree-view.js')
        with open(path, encoding='utf-8') as fh:
            return fh.read()

    def test_equipNode_reads_locked_slots(self):
        src = self._read_view()
        assert 'node.locked_slots' in src, (
            "_equipNodeGearset no longer reads node.locked_slots — "
            "manual overrides won't ride through to the equipped gearset."
        )

    def test_equipNode_layers_locked_into_extraSlots(self):
        src = self._read_view()
        # Look for the loop that adds lockedSlots entries to extraSlots.
        assert 'extraSlots[slotName] = { ...lockedItem }' in src, (
            "_equipNodeGearset no longer copies locked items into extraSlots."
        )

    def test_equipNode_handles_null_lock_as_unequip(self):
        src = self._read_view()
        # The null sentinel should propagate to extraSlots.
        assert 'lockedItem === null' in src and 'extraSlots[slotName] = null' in src
