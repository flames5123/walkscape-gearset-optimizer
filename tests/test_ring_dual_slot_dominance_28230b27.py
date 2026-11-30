"""Regression: bug 28230b27 -- ring dominance pruning is unsafe for the
dual ring slot.

Background
----------
Farming collectibles (Butterfly catching / Warrenfield, target
cat:collectibles). The user owns Collection ring (find_collectibles +
inventory_space + a little fine_material_finding via gated bonuses) and
Gold jade ring (find_collectibles + chest_finding). Gold jade is a strictly
better SECOND ring for collectibles than Fine pearl ring (which only carries
fine_material_finding -- useless for a collectible target).

But util.optimization_utils.prune_dominated_items pruned Gold jade because a
SINGLE item -- Collection ring -- dominated it on the relevant-stat set
(Collection ring matched its find_collectibles + chest_finding and added
inventory_space + fine_material_finding). Collection ring then occupied
ring1, Gold jade was gone from the candidate pool, and Fine pearl ring
(which survived pruning on its fine_material_finding) became the best
remaining ring2 candidate -- so the optimizer equipped a
useless-for-collectibles ring.

Fix
---
The ring slot is filled TWICE. An item dominated by only ONE other item is
still the best available pick for the SECOND ring slot once the dominator
takes the first. prune_dominated_items now requires >= 2 distinct dominators
before pruning a RING (non-ring slots still prune at >= 1).
"""
import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import util.walkscape_constants  # noqa: F401  (bootstrap circular imports)
from util.optimization_utils import prune_dominated_items


class _FakeRing:
    """Minimal ring stand-in for prune_dominated_items."""

    def __init__(self, name, uuid, stats):
        self.name = name
        self.uuid = uuid
        self.slot = 'ring'
        self._stats = stats

    def get_stats_for_skill(self, skill, location=None, character=None):
        return dict(self._stats)


RELEVANT = {'find_collectibles', 'chest_finding', 'fine_material_finding',
            'inventory_space', 'work_efficiency', 'double_action', 'double_rewards'}


def test_ring_dominated_by_single_item_is_kept():
    """A ring dominated by exactly ONE other ring must survive pruning,
    because it can still fill the second ring slot (bug 28230b27)."""
    collection = _FakeRing('Collection ring', 'u-collection',
                           {'find_collectibles': 0.06, 'chest_finding': 0.03,
                            'fine_material_finding': 0.02, 'inventory_space': 1.0})
    # Gold jade: same FC + CF as Collection, but no inv_space / FMF ->
    # Collection ring strictly dominates it (>= on all, > on inv_space+FMF).
    gold_jade = _FakeRing('Gold jade ring (Great)', 'u-goldjade',
                          {'find_collectibles': 0.06, 'chest_finding': 0.03})
    fine_pearl = _FakeRing('Fine pearl ring', 'u-finepearl',
                           {'fine_material_finding': 0.06})

    kept = prune_dominated_items([collection, gold_jade, fine_pearl],
                                 'foraging', None, None, RELEVANT)
    kept_names = {i.name for i in kept}

    assert 'Gold jade ring (Great)' in kept_names, (
        'Gold jade ring was pruned by a SINGLE dominator (Collection ring) -- '
        'it must survive because it can fill the second ring slot'
    )
    assert 'Collection ring' in kept_names
    assert 'Fine pearl ring' in kept_names


def test_ring_dominated_by_two_items_is_pruned():
    """A ring dominated by TWO or more distinct items is genuinely
    redundant (both ring slots can be filled by strictly-better rings) and
    should still be pruned."""
    strong_a = _FakeRing('Strong ring A', 'u-a',
                         {'find_collectibles': 0.08, 'chest_finding': 0.04})
    strong_b = _FakeRing('Strong ring B', 'u-b',
                         {'find_collectibles': 0.08, 'chest_finding': 0.04})
    weak = _FakeRing('Weak ring', 'u-weak',
                     {'find_collectibles': 0.04, 'chest_finding': 0.02})

    kept = prune_dominated_items([strong_a, strong_b, weak],
                                 'foraging', None, None, RELEVANT)
    kept_names = {i.name for i in kept}

    assert 'Weak ring' not in kept_names, (
        'Weak ring is dominated by TWO stronger rings and should be pruned'
    )
    assert 'Strong ring A' in kept_names
    assert 'Strong ring B' in kept_names


def test_non_ring_slot_still_prunes_on_single_dominator():
    """Single-slot gear must keep the original >= 1 dominator pruning."""

    class _FakeHat:
        def __init__(self, name, uuid, stats):
            self.name = name
            self.uuid = uuid
            self.slot = 'head'
            self._stats = stats

        def get_stats_for_skill(self, skill, location=None, character=None):
            return dict(self._stats)

    good = _FakeHat('Good hat', 'h-good', {'work_efficiency': 0.10, 'double_rewards': 0.05})
    worse = _FakeHat('Worse hat', 'h-worse', {'work_efficiency': 0.05})

    kept = prune_dominated_items([good, worse], 'foraging', None, None, RELEVANT)
    kept_names = {i.name for i in kept}

    assert 'Worse hat' not in kept_names, 'single-slot gear should prune on one dominator'
    assert 'Good hat' in kept_names
