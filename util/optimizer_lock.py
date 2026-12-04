#!/usr/bin/env python3
"""Shared lock and module-global scoping helper for in-process optimizer calls.

Kept in its own lightweight stdlib-only module so callers like
``ui.optimize_worker.compute_slot_alternatives`` can serialize optimizer module
global mutations without importing ``ui.stats_report_worker`` (which is slow to
import in Pyodide and introduces an unnecessary dependency).
"""

from contextlib import contextmanager
import threading

OPTIMIZER_LOCK = threading.RLock()

ACTIVITY_OPT_ATTRS = (
    'ACTIVITY', 'TARGET_ITEM', 'TARGET_DROP_RATE', 'VERBOSE', 'IGNORED_ITEMS',
    'INCLUDE_CONSUMABLES', 'CONSUMABLE_ITEMS', 'INCLUDE_PETS', 'PET_ITEMS',
    'LOCKED_SLOTS', 'SELECTED_LOCATION', 'INPUT_ITEM', 'USE_FINE_INPUTS',
    'INSTANT_ACTIONS', 'FORCED_PET', 'ENABLE_2_SWAP', 'ENABLE_4_SWAP',
    'MAX_ITERATIONS', 'DEBUG_TOOL_KEYWORDS', 'DEBUG_2_SWAP',
    'SORTING_PRIORITY', 'SORTING_WEIGHTS', 'EMIT_COMPONENT_STEPS',
)

CRAFT_OPT_ATTRS = (
    'RECIPE', 'SERVICE', 'SELECTED_LOCATION', 'TARGET_QUALITY',
    'TARGET_QUALITY_QUANTITY', 'VERBOSE', 'IGNORED_ITEMS',
    'INCLUDE_CONSUMABLES', 'CONSUMABLE_ITEMS', 'INCLUDE_PETS', 'PET_ITEMS',
    'LOCKED_SLOTS', 'BUDGET_MATERIALS', 'BUDGET_TARGET', 'MAX_ITERATIONS',
    'CHILD_INPUT_SPECS', 'INSTANT_ACTIONS', 'FORCED_PET',
    'SORTING_PRIORITY', 'SORTING_WEIGHTS',
)


@contextmanager
def locked_optimizer_globals(mod, attr_names):
    """Acquire OPTIMIZER_LOCK and snapshot/restore module-level optimizer globals."""
    with OPTIMIZER_LOCK:
        saved = {name: getattr(mod, name) for name in attr_names if hasattr(mod, name)}
        try:
            yield
        finally:
            for name, val in saved.items():
                setattr(mod, name, val)
