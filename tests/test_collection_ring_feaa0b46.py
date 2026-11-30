"""Regression test for bug feaa0b46.

The "Fastest new collectible" (goals-report) optimizer kept an owned Gold jade
ring in a ring slot instead of the item Collection ring, even though the
Collection ring is a strict Pareto improvement for a collectible target:
identical find_collectibles + chest_finding, PLUS fine_material_finding and
+1 inventory_space.

Root cause: the dumb-upgrade pass only let a tier-3 stat (inventory_space)
TRIGGER a swap when FILLING AN EMPTY slot. On an occupied ring slot, a
candidate whose only edges are non-trigger stats (fine_material_finding,
inventory_space) was judged "does not strictly dominate current" and skipped —
so the strictly-dominant Collection ring never displaced the Gold jade ring.

Fix: goals-report callers pass allow_occupied_tier3_swap=True, which lets an
inventory_space improvement trigger a swap on an occupied slot too — but only
after the never-worse check passes on EVERY other stat, so the swap is always
a strict Pareto improvement. Travel does NOT opt in (inventory stays
last-ditch on routes).
"""

from util.dumb_upgrade_pass import apply_dumb_stat_upgrade


class _Ring:
    _n = 0

    def __init__(self, name, stats):
        self.name = name
        self.slot = 'ring'
        self._stats = dict(stats)
        self.keywords = ['Ring']
        _Ring._n += 1
        self.uuid = f"ring-uuid-{_Ring._n}"  # distinct uuids => independent copies

    def get_stats_for_skill(self, skill=None, location=None, character=None,
                            set_piece_counts=None, activity=None,
                            achievement_points=None):
        return dict(self._stats)

    def is_unlocked(self, character=None, ignore_gear_requirements=False):
        return True


class _Char:
    def __init__(self, items):
        self.items = {it: 1 for it in items}

    def get_skill_level(self, skill):
        return 50


# Gold jade (Great): equal find_collectibles + chest_finding to the Collection
# ring, nothing else.
def _gold_jade_great():
    return _Ring('Gold jade ring (Great)',
                 {'find_collectibles': 6.0, 'chest_finding': 3.0})


# Gold jade (Perfect): higher find_collectibles — genuinely better on the
# objective, so it must NOT be displaced by the Collection ring.
def _gold_jade_perfect():
    return _Ring('Gold jade ring (Perfect)',
                 {'find_collectibles': 8.0, 'chest_finding': 5.0})


# Collection ring at 34 collectibles: same FC + chest as Gold jade Great, PLUS
# fine_material_finding and inventory_space.
def _collection_ring():
    return _Ring('Collection ring',
                 {'find_collectibles': 6.0, 'chest_finding': 3.0,
                  'fine_material_finding': 2.0, 'inventory_space': 1.0})


def test_collection_ring_replaces_occupied_gold_jade_when_opted_in():
    """With allow_occupied_tier3_swap=True, the strictly-dominant Collection
    ring displaces the occupied (equal-FC) Gold jade ring."""
    gold = _gold_jade_great()
    coll = _collection_ring()
    char = _Char([gold, coll])
    result = apply_dumb_stat_upgrade(
        {'ring1': gold}, char, skill='foraging',
        allow_occupied_tier3_swap=True, verbose=False)
    assert result['ring1'] is coll, "Collection ring should replace the equal-FC Gold jade ring"


def test_default_does_not_swap_occupied_ring_on_inventory_only_edge():
    """Without opting in (travel / legacy behavior), an inventory/FMF-only
    edge does NOT trigger an occupied-slot swap — inventory stays last-ditch."""
    gold = _gold_jade_great()
    coll = _collection_ring()
    char = _Char([gold, coll])
    result = apply_dumb_stat_upgrade(
        {'ring1': gold}, char, skill='foraging', verbose=False)
    assert result['ring1'] is gold, "occupied ring must not be swapped on inventory-only edge by default"


def test_collection_ring_does_not_displace_higher_fc_ring():
    """The Collection ring must NOT replace a higher-find_collectibles ring
    (Gold jade Perfect, FC=8): the never-worse check fails on find_collectibles,
    so it is not a Pareto improvement even with the flag on."""
    perfect = _gold_jade_perfect()
    coll = _collection_ring()
    char = _Char([perfect, coll])
    result = apply_dumb_stat_upgrade(
        {'ring1': perfect}, char, skill='foraging',
        allow_occupied_tier3_swap=True, verbose=False)
    assert result['ring1'] is perfect, "must not drop find_collectibles 8 -> 6 for inventory/FMF"
