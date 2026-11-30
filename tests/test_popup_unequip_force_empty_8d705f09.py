"""Bug 8d705f09 — popup ignores Unequip force-empty sentinel.

User-reported (Mobile Chrome / Android, 2026-06-01):

    "If you unequip an item from the crafting tree gear section, the
     UI still thinks the item is equipped when you re-open that slot.
     The item is still at the top of the gear selection UI with the
     unequip button"

Reproduction
============

1. Open crafting tree, click a slot tile (e.g. boots).
2. Popup opens showing optimizer's auto-pick (e.g. "Boots of Speed").
3. Click Unequip in the popup.
4. Popup closes; tile rebuilds to empty (correct, fix already in
   tree-node-card / crafting-tree-view).
5. Click the same slot tile again.
6. EXPECTED: popup shows "No item equipped" empty state.
   ACTUAL: popup shows "Boots of Speed" with Unequip button.

Root cause
==========

`item-selection-popup.js renderCurrentItem()` resolves the
"currently equipped" item via:

    const lockedTs = this._treeNodeContext.lockedSlots?.[this.slot];
    const equippedTs = this._treeNodeContext.equippedSlots[this.slot];
    const ts = (lockedTs && lockedTs.itemId !== undefined)
        ? lockedTs
        : (lockedTs || equippedTs);

When the user clicks Unequip, the handler at
`item-selection-popup.js` ~line 4121 sets
`lockedSlots[slot] = null` as the explicit force-empty sentinel
(same semantics tree-node-card.js _renderGearPreview honors via
`if (info === null) { delete slots[slotName]; }`).

But the popup's resolver evaluates:

    lockedTs = null
    (null && null.itemId !== undefined) → false → fall through
    (null || equippedTs) → equippedTs (the optimizer's STALE pick)

So the popup repaints the unequipped item as if it's still
equipped. The optimizer's `equippedSlots[slot]` is decoded from
`optimized_export` which still carries the old item — the unequip
sentinel only lives in `lockedSlots`.

Fix
===

Detect the force-empty sentinel explicitly: when the slot key is
PRESENT in lockedSlots AND its value is null, force `ts = null`
(skip the equippedTs fallback). When the key is ABSENT, fall
through to the existing (lockedTs || equippedTs) behavior so the
no-lock case still shows the optimizer pick.

    const hasLockEntry = Object.prototype.hasOwnProperty.call(
        lockedSlotsMap, this.slot,
    );
    const isForceEmpty = hasLockEntry && lockedTs === null;
    const ts = isForceEmpty
        ? null
        : ((lockedTs && lockedTs.itemId !== undefined)
            ? lockedTs
            : (lockedTs || equippedTs));
"""

from __future__ import annotations

import os
import re
import sys

import pytest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)


def _read_popup() -> str:
    path = os.path.join(
        _ROOT, 'ui', 'static', 'js', 'components', 'item-selection-popup.js',
    )
    with open(path, encoding='utf-8') as fh:
        return fh.read()


def _read_tree_node_card() -> str:
    path = os.path.join(
        _ROOT, 'ui', 'static', 'js', 'components', 'tree-node-card.js',
    )
    with open(path, encoding='utf-8') as fh:
        return fh.read()


class TestPopupHonorsForceEmptySentinel:
    """The popup's renderCurrentItem must respect lockedSlots[slot]=null
    as a force-empty sentinel and skip the equippedSlots fallback.
    """

    def test_renderCurrentItem_uses_hasOwnProperty_to_detect_lock_entry(self):
        """Must distinguish key-present-with-null (force-empty) from
        key-absent (no lock at all). `?.[slot]` returns undefined for
        BOTH, so a hasOwnProperty / `in` check is required.
        """
        src = _read_popup()
        # Pin the key-presence check pattern. Either hasOwnProperty
        # or `'slot' in obj` works; we pin the more conservative
        # hasOwnProperty form used by the fix.
        assert 'Object.prototype.hasOwnProperty.call' in src, (
            "Popup renderCurrentItem must use hasOwnProperty to detect "
            "the explicit force-empty sentinel (lockedSlots[slot] === null) "
            "vs an absent key. Without this, optional-chain `?.[slot]` "
            "treats both cases identically and the equippedSlots fallback "
            "fires for unequipped slots. Bug 8d705f09."
        )

    def test_renderCurrentItem_treats_null_lock_as_force_empty(self):
        """The fix's `isForceEmpty` flag must be true when
        lockedSlots has the slot key with a null value, and ts must
        resolve to null in that case (so the empty state renders).
        """
        src = _read_popup()
        assert 'isForceEmpty' in src, (
            "renderCurrentItem missing the isForceEmpty branch. "
            "Without it, the popup falls back to equippedSlots and "
            "shows the optimizer's stale pick after Unequip. Bug 8d705f09."
        )
        # The flag must depend on the lock-entry presence AND a null value.
        assert re.search(
            r'isForceEmpty\s*=\s*hasLockEntry\s*&&\s*lockedTs\s*===\s*null',
            src,
        ), (
            "isForceEmpty must check both hasLockEntry AND lockedTs===null. "
            "Bug 8d705f09."
        )

    def test_force_empty_short_circuits_before_equipped_fallback(self):
        """When isForceEmpty is true, ts must be null (no fallback to
        equippedTs). Otherwise the unequip sentinel is silently lost.
        """
        src = _read_popup()
        # Look for the conditional that sets ts based on isForceEmpty.
        # Pattern: const ts = isForceEmpty ? null : (...)
        match = re.search(
            r'const\s+ts\s*=\s*isForceEmpty\s*\?\s*null\s*:',
            src,
        )
        assert match, (
            "ts must be null when isForceEmpty is true. The fix uses "
            "`const ts = isForceEmpty ? null : (...)`. Bug 8d705f09."
        )

    def test_lockedTs_still_wins_over_equippedTs_for_objects(self):
        """The b788d037 follow-up priority — locked picks beat
        optimizer auto-picks — must still hold. Don't regress that fix.
        """
        src = _read_popup()
        # The (lockedTs && lockedTs.itemId !== undefined) gate must
        # still be present so locked picks (objects with itemId)
        # take precedence over equippedTs.
        assert 'lockedTs.itemId !== undefined' in src
        # The existing test in
        # test_popup_rarity_lockedslots_b788d037_followup.py also
        # pins `const lockedTs` and `const equippedTs`. Re-pin here
        # so a future "simplify the resolver" refactor can't remove
        # one without re-thinking both bugs together.
        assert 'const lockedTs = lockedSlotsMap' in src or \
            'const lockedTs = this._treeNodeContext.lockedSlots' in src

    def test_no_lock_still_falls_through_to_equipped(self):
        """When the slot key is absent from lockedSlots (no user
        action), the popup must show the optimizer's auto-pick.
        """
        src = _read_popup()
        # The non-force-empty branch falls through to
        # `(lockedTs || equippedTs)`. Make sure that pattern survived.
        assert re.search(
            r'lockedTs\s*\|\|\s*equippedTs',
            src,
        ), (
            "no-lock fallback to equippedTs is missing. "
            "Without it the popup shows 'No item equipped' for "
            "untouched slots that the optimizer DID pick. Bug 8d705f09."
        )


class TestUnequipHandlerStillUsesNullSentinel:
    """Sanity check: the handler that produces the null sentinel
    (item-selection-popup.js unequip click) must keep doing so. If
    a future refactor changes the sentinel from null to e.g. a
    `{empty: true}` object, the popup-side detection in this test
    file would silently stop working.
    """

    def test_unequip_handler_writes_null_to_lockedSlots(self):
        src = _read_popup()
        assert 'newLocks[slot] = null' in src, (
            "Unequip handler no longer writes null to lockedSlots[slot]. "
            "If the sentinel changes, both this popup test AND "
            "tree-node-card._renderGearPreview's `if (info === null) "
            "delete slots[slotName];` must be updated together. "
            "Bug 8d705f09."
        )

    def test_tree_node_card_overlay_still_treats_null_as_force_empty(self):
        src = _read_tree_node_card()
        # The overlay path that deletes the slot from rendered tiles
        # when lockedSlots[slot] === null. Pin a stable substring.
        assert 'Null sentinel = user clicked' in src, (
            "tree-node-card.js _renderGearPreview no longer documents "
            "the null sentinel. Both the gear preview tile AND the "
            "popup's renderCurrentItem must agree on the force-empty "
            "semantics — keep them in sync. Bug 8d705f09."
        )
        assert re.search(
            r'if\s*\(\s*info\s*===\s*null\s*\)',
            src,
        ), (
            "tree-node-card.js overlay no longer detects null sentinel. "
            "Bug 8d705f09."
        )


if __name__ == '__main__':
    pytest.main([__file__, '-v'])
