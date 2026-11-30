"""Regression tests for gearset-name and optimizer saved-order semantics.

Two related fixes are pinned here:

(1) Bug 15cc9a42 / 6d784357: optimization priority follows the user's
    SAVED ORDER. `hiddenInQuick` is a UI-only filter that controls
    whether an entry shows in the Quick view; it does NOT demote the
    entry in the optimizer's priority list. Verified end-to-end through
    `save_result_to_db`, which builds the gearset name from the same
    saved-order list the optimizer uses for scoring.

    Previously bug a03f6e57 (2026-05-10) installed a `sort_visible_first`
    reorder that promoted visible entries above hidden ones. That
    contradicted the saved order shown in Settings (where
    `priorityNumberFor` numbers entries 1..N from their FULL-list
    position) and was reverted in this fix.

(2) Naming uses the same saved order, so a user with xp/step at saved
    position 0 (even when hidden in Quick) sees the gearset name lead
    with "Primary XP/Step", matching the metric the optimizer actually
    scored against.
"""

import os
import sys

# Workspace root on sys.path so `ui.*` and `util.*` import.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

from ui.optimize_worker import save_result_to_db


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _ratio(x, y, *, hidden=False, quality='Perfect'):
    return {
        'mode': 'ratio', 'x': x, 'y': y, 'weight': 100,
        'quality': quality, 'targetItem': None,
        'hiddenInQuick': hidden, 'editing': False,
    }


class _FakeDB:
    """Minimal stand-in that captures the gearset name passed to
    `save_gear_set` so we can assert on it without touching SQLite."""
    def __init__(self):
        self.saved = []

    def get_gear_sets(self, _session_uuid):
        return [{'name': s['name']} for s in self.saved]

    def save_gear_set(self, **kwargs):
        self.saved.append(kwargs)
        return 'fake-gearset-id'

    def finish_optimization(self, _session_uuid, **_kwargs):
        pass


@pytest.fixture
def patch_database(monkeypatch):
    """Patch `ui.database.DatabaseManager` with our fake before
    save_result_to_db imports it."""
    fake = _FakeDB()
    import ui.database as db_mod
    monkeypatch.setattr(db_mod, 'DatabaseManager', lambda _path: fake)
    return fake


def _bug_15cc9a42_priority():
    """Exact saved priority list from bug report 15cc9a42 (and the
    earlier 6d784357 from the same session). xp/step is at position 0
    but flagged hiddenInQuick=True; visible quality entries follow."""
    return [
        _ratio('xp', 'step', hidden=True),                # 0 — saved #1
        _ratio('materials', 'craft', hidden=True),         # 1 — saved #2
        _ratio('materials', 'quality'),                    # 2
        _ratio('total_crafts', 'quality'),                 # 3
        _ratio('expected_steps', 'craft', hidden=True),    # 4
        _ratio('expected_steps', 'quality'),               # 5
        _ratio('xp', 'action', hidden=True),               # 6
        {'mode': 'budget', 'weight': 100, 'budgetMats': '',
         'budgetTarget': '', 'hiddenInQuick': False},     # 7
        _ratio('xp', 'materials', hidden=True),            # 8
    ]


# ---------------------------------------------------------------------------
# Saved-order naming end-to-end
# ---------------------------------------------------------------------------

def test_save_result_name_uses_saved_order_with_hidden_first(patch_database):
    """When position 0 is hidden, the gearset name must STILL lead with
    that metric — saved order is the priority order. `hiddenInQuick` is
    a UI-only filter, not a priority demotion."""
    response_data = {
        'success': True,
        'recipe_name': 'Craft a hydrilium sickle',
        'gearset_export': 'H4sIAAAA',
    }
    save_result_to_db(
        response_data,
        session_uuid='test-session',
        db_path='/tmp/ignored.db',
        sorting_priority=_bug_15cc9a42_priority(),
        opt_type='craft',
    )
    assert len(patch_database.saved) == 1
    name = patch_database.saved[0]['name']
    # Must lead with the saved-order primary (xp/step), not the visible
    # quality entry the previous visible-first reorder promoted.
    assert 'Primary XP/Step' in name, (
        f"Saved-order primary should be Primary XP/Step. Got: {name!r}"
    )
    assert 'Materials/Craft' in name, (
        f"Saved-order secondary should be Materials/Craft. Got: {name!r}"
    )
    # Order: primary then secondary, separated by ' > '.
    assert name.index('Primary XP/Step') < name.index('Materials/Craft')
    # Sanity: the visible-first reordered name must NOT appear.
    assert 'Materials for X Quality' not in name


def test_save_result_name_unchanged_for_activity_tuples(patch_database):
    """Activity sorting uses legacy tuples without hiddenInQuick. The
    name is built from the first two saved-order entries unchanged."""
    response_data = {
        'success': True,
        'activity_name': 'Cut bamboo',
        'gearset_export': 'H4sIAAAA',
    }
    sorting_priority = [
        ('steps_per_reward_roll', 100, None),
        ('primary_xp_per_step', 100, None),
    ]
    save_result_to_db(
        response_data,
        session_uuid='test-session',
        db_path='/tmp/ignored.db',
        sorting_priority=sorting_priority,
        opt_type='activity',
    )
    name = patch_database.saved[0]['name']
    # `steps_per_reward_roll` renders as "Steps/Target".
    assert 'Steps/Target' in name and 'Primary XP/Step' in name
    assert name.index('Steps/Target') < name.index('Primary XP/Step')


def test_save_result_name_all_visible_uses_saved_order(patch_database):
    """All-visible list — name uses first two saved entries verbatim."""
    response_data = {
        'success': True,
        'recipe_name': 'Make linen cloth',
        'gearset_export': 'H4sIAAAA',
    }
    priority = [
        _ratio('materials', 'craft'),     # visible
        _ratio('xp', 'step'),             # visible
    ]
    save_result_to_db(
        response_data,
        session_uuid='test-session',
        db_path='/tmp/ignored.db',
        sorting_priority=priority,
        opt_type='craft',
    )
    name = patch_database.saved[0]['name']
    assert 'Materials/Craft' in name and 'Primary XP/Step' in name
    assert name.index('Materials/Craft') < name.index('Primary XP/Step')


def test_save_result_name_all_hidden_uses_saved_order(patch_database):
    """All-hidden list — name uses first two saved entries verbatim
    (hide flag has no effect on saved order)."""
    response_data = {
        'success': True,
        'recipe_name': 'Make linen cloth',
        'gearset_export': 'H4sIAAAA',
    }
    priority = [
        _ratio('xp', 'step', hidden=True),
        _ratio('materials', 'craft', hidden=True),
    ]
    save_result_to_db(
        response_data,
        session_uuid='test-session',
        db_path='/tmp/ignored.db',
        sorting_priority=priority,
        opt_type='craft',
    )
    name = patch_database.saved[0]['name']
    assert 'Primary XP/Step' in name and 'Materials/Craft' in name
    assert name.index('Primary XP/Step') < name.index('Materials/Craft')


def test_save_result_name_visible_after_hidden_does_not_leapfrog(patch_database):
    """Three-entry list: hidden, hidden, visible. Saved order wins —
    the visible entry must NOT be promoted to position 0."""
    response_data = {
        'success': True,
        'recipe_name': 'Craft test',
        'gearset_export': 'H4sIAAAA',
    }
    priority = [
        _ratio('xp', 'step', hidden=True),         # 0 — saved #1
        _ratio('materials', 'craft', hidden=True), # 1 — saved #2
        _ratio('materials', 'quality'),            # 2 — visible, must NOT leapfrog
    ]
    save_result_to_db(
        response_data,
        session_uuid='test-session',
        db_path='/tmp/ignored.db',
        sorting_priority=priority,
        opt_type='craft',
    )
    name = patch_database.saved[0]['name']
    # Pre-revert behaviour would have shown "Materials for X Quality" first.
    assert 'Primary XP/Step' in name
    assert 'Materials/Craft' in name
    assert name.index('Primary XP/Step') < name.index('Materials/Craft')


# ---------------------------------------------------------------------------
# Optimizer saved-order behaviour smoke test
# ---------------------------------------------------------------------------

def test_main_no_visible_first_reorder_is_present():
    """Document that the visible-first reorder helper has been removed
    from the worker. If a future change reintroduces a similar function
    or call this guard fails so the regression is caught."""
    import ui.optimize_worker as worker_mod
    src = open(worker_mod.__file__).read()
    # The helper itself must be gone.
    assert 'sort_visible_first' not in src, (
        "sort_visible_first helper has reappeared in ui/optimize_worker.py — "
        "saved-order priority semantics from bug 15cc9a42 may regress."
    )
    assert '_sort_visible_first' not in src, (
        "_sort_visible_first helper has reappeared in ui/optimize_worker.py — "
        "saved-order priority semantics from bug 15cc9a42 may regress."
    )
