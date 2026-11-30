"""Region-aware scope matching in the stale-detection precompute (2026-08-11,
[fix:stale-detection]).

The optimizer (stats_mixin._location_matches) treats a stat keyed at a region
(e.g. 'jarvonia') as applying to any activity whose location is in that region.
The precompute did exact string matching only, so region-scoped stats — and
fully-region-scoped items like the Quickdraw map — never mapped to activity
sub-location scopes. These tests lock in the region-aware behavior.
"""

import types

import util.walkscape_constants  # noqa: F401
from util.stats_report.precompute.build_dominators import (
    _scope_regions, _effective_stats_in_scope, gated_stats_in_scope,
)
from util.stats_report.precompute.build_applicability import _item_applicable_in_scope


def _item(stats=None, gated=None):
    o = types.SimpleNamespace()
    o._stats = stats or {}
    o.gated_stats = gated or {}
    o.name = "X"
    return o


def test_scope_regions_resolves_from_location_catalog():
    assert "jarvonia" in _scope_regions("azurazera")
    assert "jarvonia" not in _scope_regions("cactus canyon")
    assert "wrentmark" in _scope_regions("cactus canyon")
    assert _scope_regions("global") == frozenset()


def test_base_region_stat_matches_sublocation():
    it = _item(stats={"mining": {"jarvonia": {"work_efficiency": 5.0}}})
    assert _effective_stats_in_scope(it, "mining", "azurazera", "activity") == {"work_efficiency": 5.0}
    assert _effective_stats_in_scope(it, "mining", "cactus canyon", "activity") == {}


def test_negated_region_excludes_member_locations():
    it = _item(stats={"mining": {"!jarvonia": {"double_action": 3.0}}})
    assert _effective_stats_in_scope(it, "mining", "azurazera", "activity") == {}
    assert _effective_stats_in_scope(it, "mining", "cactus canyon", "activity") == {"double_action": 3.0}


def test_quickdraw_style_gated_region_stat_matches_sublocation():
    qd = _item(gated={"explore_realm": {"jarvonia": {"global": {"jarvonia": {"work_efficiency": 16.0}}}}})
    assert gated_stats_in_scope(qd, "mining", "azurazera", "activity", active=None)
    assert not gated_stats_in_scope(qd, "mining", "cactus canyon", "activity", active=None)
    assert _item_applicable_in_scope(qd, "mining", "azurazera")
    assert not _item_applicable_in_scope(qd, "mining", "cactus canyon")
