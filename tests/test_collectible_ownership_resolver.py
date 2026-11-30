"""
Collectible-ownership awareness for the alt-item-upgrades / headline target
resolver in ui/optimize_worker.

Suggestion (Slack, 2026-10-29): the "steps per collectible" comparison in the
alt item upgrades section (column 2 + gear slot popups) was scored against the
FIRST collectible in the drop table regardless of ownership, so it often showed
steps for a collectible the player already owns — a useless comparison.

Fix: resolve 'cat:collectibles' to the first UNOWNED collectible ("steps to any
NEW collectible", mirroring the goals report). When every droppable collectible
is already owned, return the _SKIP_METRIC_TARGET sentinel so callers drop the
metric entirely instead of scoring an owned collectible.

These tests lock in that behavior.
"""
import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from util.walkscape_constants import SortingEntry, Sorting  # noqa: E402
from ui.optimize_worker import (  # noqa: E402
    _SKIP_METRIC_TARGET,
    _resolve_category_target_for_activity,
    _resolve_entry_target_for_activity,
    _category_component_names,
)


class _Drop:
    def __init__(self, item_name, item_ref):
        self.item_name = item_name
        self.item_ref = item_ref
        self.item_object = None


def _act(drops):
    class _Act:
        drop_table = list(drops)
        secondary_drop_table = []
    return _Act()


# -- resolver: unowned-preference -------------------------------------------

def test_unowned_collectible_preferred_over_owned():
    """Owned collectible A is skipped; the first UNOWNED (B) is returned."""
    act = _act([
        _Drop('Ancient coin', 'Collectible.ANCIENT_COIN'),
        _Drop('Shiny pebble', 'Collectible.SHINY_PEBBLE'),
    ])
    owned = {'ancient coin'}
    assert _resolve_category_target_for_activity('cat:collectibles', act, owned) \
        == 'Shiny pebble'


def test_ownership_unknown_keeps_first_collectible():
    """owned=None (ownership unknown) → pre-existing behavior: first drop."""
    act = _act([_Drop('Ancient coin', 'Collectible.ANCIENT_COIN')])
    assert _resolve_category_target_for_activity('cat:collectibles', act, None) \
        == 'Ancient coin'


def test_all_owned_returns_skip_sentinel():
    """Every droppable collectible owned → skip the metric entirely."""
    act = _act([
        _Drop('Ancient coin', 'Collectible.ANCIENT_COIN'),
        _Drop('Shiny pebble', 'Collectible.SHINY_PEBBLE'),
    ])
    owned = {'ancient coin', 'shiny pebble'}
    assert _resolve_category_target_for_activity('cat:collectibles', act, owned) \
        == _SKIP_METRIC_TARGET


def test_no_collectibles_returns_synthetic():
    """No collectible drops at all → unchanged 'collectible' synthetic."""
    act = _act([_Drop('Oak log', 'Material.OAK_LOG')])
    assert _resolve_category_target_for_activity('cat:collectibles', act, {'anything'}) \
        == 'collectible'


# -- entry resolver: drop the metric when all owned -------------------------

def test_entry_resolver_drops_entry_when_all_owned():
    act = _act([_Drop('Ancient coin', 'Collectible.ANCIENT_COIN')])
    entry = SortingEntry(sort=Sorting.STEPS_PER_REWARD_ROLL,
                         target='cat:collectibles', weight=100)
    assert _resolve_entry_target_for_activity(entry, act, {'ancient coin'}) is None


def test_entry_resolver_retargets_to_unowned():
    act = _act([
        _Drop('Ancient coin', 'Collectible.ANCIENT_COIN'),
        _Drop('Shiny pebble', 'Collectible.SHINY_PEBBLE'),
    ])
    entry = SortingEntry(sort=Sorting.STEPS_PER_REWARD_ROLL,
                         target='cat:collectibles', weight=100)
    out = _resolve_entry_target_for_activity(entry, act, {'ancient coin'})
    assert out is not None
    assert out.target == 'Shiny pebble'


# -- component enumerator (List per item) excludes owned --------------------

def test_component_names_excludes_owned_collectibles():
    act = _act([
        _Drop('Ancient coin', 'Collectible.ANCIENT_COIN'),
        _Drop('Shiny pebble', 'Collectible.SHINY_PEBBLE'),
    ])
    names = _category_component_names(act, 'cat:collectibles', {'ancient coin'})
    assert names == ['Shiny pebble']


def test_component_names_empty_when_all_owned():
    act = _act([_Drop('Ancient coin', 'Collectible.ANCIENT_COIN')])
    assert _category_component_names(act, 'cat:collectibles', {'ancient coin'}) == []
