"""Regression — consumable folded into the optimizer's search slots.

Context
=======
"Optimize for consumables" used to make a recipe optimize ~3x slower
(~5s -> ~15s). The consumable was NOT a real search slot: it was greedily
seeded then FROZEN (the 2-swap local search iterated ``all_slots`` which
excluded ``'consumable'``), and the worker compensated with an expensive
OUTER loop that re-ran the ENTIRE optimization once per consumable
(baseline + top-3 + None ~= 5 full sweeps).

Fix
===
* ``optimize_craft_gearsets.optimize_for_service`` now appends
  ``'consumable'`` to ``all_slots`` (gated on INCLUDE_CONSUMABLES +
  CONSUMABLE_ITEMS, mirroring ``'pet'``) and builds
  ``items_by_slot['consumable']`` — so the local search co-optimizes
  gear + consumable jointly in a SINGLE sweep.
* ``ui/optimize_worker.py`` no longer runs the per-consumable outer loop.
  It sets ``CONSUMABLE_ITEMS`` and calls ``optimize_for_service`` ONCE.
* The local-search QO (``perfect_percentage``) tiebreak is NOT applied to
  the consumable slot, so a consumable that only improves QO on a recipe
  where QO is meaningless is not recommended (stays None on a real-metric
  tie).

These are source-anchor guards so a future refactor that reintroduces the
outer loop or drops the consumable slot fails a unit test instead of
silently regressing the 15s behavior.
"""

import os

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(rel):
    with open(os.path.join(_ROOT, rel), encoding='utf-8') as fh:
        return fh.read()


class TestConsumableIsASearchSlot:
    def test_consumable_appended_to_all_slots(self):
        src = _read('optimize_craft_gearsets.py')
        assert "all_slots = all_slots + ['consumable']" in src, (
            "Consumable is no longer folded into all_slots — the local "
            "search will freeze it again and the worker outer loop "
            "(the ~15s regression) will be needed to explore consumables."
        )

    def test_consumable_candidate_pool_built(self):
        src = _read('optimize_craft_gearsets.py')
        assert "items_by_slot['consumable'] = list(CONSUMABLE_ITEMS) + [None]" in src, (
            "Consumable candidate pool (items_by_slot['consumable']) is no "
            "longer built — the local search has nothing to swap in."
        )

    def test_qo_tiebreak_excludes_consumable_slot(self):
        src = _read('optimize_craft_gearsets.py')
        assert "not improves_current and slot != 'consumable'" in src, (
            "The perfect_percentage (QO) tiebreak no longer excludes the "
            "consumable slot — a QO-only consumable will be wrongly "
            "recommended on recipes where QO is meaningless."
        )


class TestWorkerNoOuterConsumableLoop:
    def test_worker_sets_CONSUMABLE_ITEMS_for_slot_search(self):
        src = _read('ui/optimize_worker.py')
        assert "optimize_craft_gearsets.CONSUMABLE_ITEMS = all_consumables" in src, (
            "Worker no longer hands the consumable candidate pool to the "
            "optimizer's slot search."
        )

    def test_worker_dropped_smart_testing_outer_loop(self):
        src = _read('ui/optimize_worker.py')
        # The old outer-loop markers must be gone from the recipe path.
        assert "Phase 1: Optimizing without consumables" not in src, (
            "The per-consumable outer re-optimization loop (Phase 1/2/3 "
            "'smart consumable testing') is back — this is the ~15s "
            "regression. Consumable must be a search slot, not an outer loop."
        )
        assert "for consumable in consumables_to_test:" not in src, (
            "The per-consumable outer loop is back — optimize_for_service "
            "must be called ONCE, not once per consumable."
        )
