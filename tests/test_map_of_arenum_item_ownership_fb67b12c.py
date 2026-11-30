"""
Regression tests for bug fb67b12c: "Map of Arenum is listed as having No Stats".

Map of Arenum is the epic *world* map (Arenum = the game world). It grants
+15% double_action while travelling in each of the 5 sub-regions
(jarvonia, syrenthia, trellin, erdwise, halfling_rebels), and each region's
bonus is gated on OWNING that region's individual map (an `itemAnywhere`
requirement in the game API). Commit 4b988401 (the API migration) faithfully
moved these from always-on `stats` into `gated_stats['item_ownership']` and set
`stats={}` — but nothing consumed/displayed the item_ownership gate, so the map
read as "No Stats" and its travel bonus silently dropped out.

These tests lock in:
  1. The catalog data still carries the 5 item_ownership region bonuses
     (guards against a future re-ingest dropping them again).
  2. The item_ownership gate resolves correctly per region: +15% DA only when
     that region's map is owned, 0 otherwise.
  3. The per-item stats cache does NOT leak one character's ownership result to
     another (the cache key omits `character`, so item_ownership items must be
     evaluated fresh — otherwise Map of Arenum's DA would show/vanish based on
     which character was scored first).
  4. The travel aggregation path (aggregate_gearset_stats, as used by
     /api/travel/stats) credits the DA when the sub-region map is owned.
"""

import json

import pytest

from util.character_export_util import Character
from util.walkscape_constants import Item
from util.gearset_utils import aggregate_gearset_stats
import util.stats_mixin as stats_mixin


REGION_MAPS = {
    'jarvonia': 'map_of_jarvonia',
    'syrenthia': 'map_of_syrenthia',
    'trellin': 'map_of_trellin',
    'erdwise': 'map_of_erdwise',
    'halfling_rebels': 'map_of_halfling_rebels',
}


def _make_character(owned_slugs):
    """Build a Character owning the given item slugs (in inventory)."""
    export = {
        'name': 'T', 'game_version': '1.0', 'steps': 0,
        'achievement_points': 0, 'coins': 0, 'skills': {}, 'reputation': {},
        'inventory': {slug: 1 for slug in owned_slugs},
        'bank': {}, 'gear': {}, 'collectibles': [],
    }
    return Character(json.dumps(export))


@pytest.fixture(autouse=True)
def _clear_stats_cache():
    """The stats cache is a module-level singleton; clear it around each test so
    ordering can't hide a regression."""
    stats_mixin._STATS_CACHE.clear()
    yield
    stats_mixin._STATS_CACHE.clear()


def test_arenum_has_item_ownership_region_bonuses():
    """Data guard: the 5 region bonuses must survive in gated_stats."""
    arenum = Item.MAP_OF_ARENUM
    gated = arenum.gated_stats.get('item_ownership')
    assert gated, "Map of Arenum lost its item_ownership gated_stats"

    for region, slug in REGION_MAPS.items():
        # gate keys are display names, e.g. "map of jarvonia"
        key = slug.replace('_', ' ')
        assert key in gated, f"missing item_ownership gate for {key}"
        da = gated[key]['traveling'][region]['double_action']
        assert da == 15.0, f"{region} double_action should be 15.0, got {da}"


@pytest.mark.parametrize('region,slug', list(REGION_MAPS.items()))
def test_arenum_da_only_when_region_map_owned(region, slug):
    """+15% DA in a region iff that region's map is owned."""
    arenum = Item.MAP_OF_ARENUM

    owns = _make_character([slug])
    assert arenum.get_stats_for_skill('travel', region, character=owns).get('double_action', 0) == pytest.approx(0.15)

    none = _make_character([])
    assert arenum.get_stats_for_skill('travel', region, character=none).get('double_action', 0) == 0

    # Owning a DIFFERENT region's map must not grant this region's bonus.
    other_slug = next(s for r, s in REGION_MAPS.items() if r != region)
    other = _make_character([other_slug])
    assert arenum.get_stats_for_skill('travel', region, character=other).get('double_action', 0) == 0


def test_item_ownership_cache_does_not_leak_across_characters():
    """Interleaved differing-ownership calls (no manual cache clear) must each
    return their own correct result. Guards the cache-skip for item_ownership
    items — without it the shared catalog singleton caches the first result
    keyed only by (id, skill, location) and leaks it to every character."""
    stats_mixin._STATS_CACHE.clear()  # start from a known state
    arenum = Item.MAP_OF_ARENUM
    none = _make_character([])
    allmaps = _make_character(list(REGION_MAPS.values()))

    def da(char, region):
        return arenum.get_stats_for_skill('travel', region, character=char).get('double_action', 0)

    # Prime with the non-owning character first, then the owning one, then back.
    assert da(none, 'jarvonia') == 0
    assert da(allmaps, 'jarvonia') == pytest.approx(0.15)
    assert da(none, 'jarvonia') == 0          # must NOT be a stale 0.15
    assert da(allmaps, 'halfling_rebels') == pytest.approx(0.15)


def test_travel_aggregation_credits_arenum_da():
    """The travel path (aggregate_gearset_stats, used by /api/travel/stats)
    credits the region DA when the sub-region map is owned — this is what the
    endpoint's owned_items->inventory population enables."""
    arenum = Item.MAP_OF_ARENUM

    owns = _make_character(list(REGION_MAPS.values()))
    st = aggregate_gearset_stats(
        [arenum], 'travel', 'jarvonia', owns,
        include_level_bonus=False, include_collectibles=False,
    )
    assert st.get('double_action', 0) == pytest.approx(0.15)

    none = _make_character([])
    st_none = aggregate_gearset_stats(
        [arenum], 'travel', 'jarvonia', none,
        include_level_bonus=False, include_collectibles=False,
    )
    assert st_none.get('double_action', 0) == 0
