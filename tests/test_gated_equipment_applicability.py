"""Regression tests for gated-equipment applicability + runtime gate resolution
(2026-08-11, [fix:stale-detection]).

Gated equipment (explore_realm / item_ownership / total_collectibles) has empty
base _stats, so it was excluded from item_applicability_lookup and never tracked
by stale detection. These tests cover:
  1. gated_stats_in_scope flattens gate blocks in-scope (applicability path,
     active=None) and honors an `active` predicate (runtime path).
  2. build_applicability._item_applicable_in_scope now includes gated items.
  3. _snapshot_gate_active mirrors the optimizer gate conditions.
  4. _runtime_eval_stats includes a gated item only when its gate is satisfied.
"""

import types

import util.walkscape_constants  # noqa: F401
from util.stats_report.precompute.build_dominators import gated_stats_in_scope, GATED_SCOPE_TYPES
from util.stats_report.precompute.build_applicability import _item_applicable_in_scope
from util.stats_report.effective_bitmap import _snapshot_gate_active, _runtime_eval_stats


def _item(gated):
    o = types.SimpleNamespace()
    o._stats = {}          # gated equipment has NO base stats
    o.gated_stats = gated
    o.name = "X"
    return o


def _state(custom=None, owned=frozenset(), collectibles=frozenset()):
    return types.SimpleNamespace(
        custom_stats=dict(custom or {}),
        owned_items=frozenset(owned),
        owned_collectibles=frozenset(collectibles),
        achievement_points=0,
    )


# globetrotter-style: global/global explore_realm bonus
GLOBE = _item({"explore_realm": {"jarvonia": {"global": {"global": {"inventory_space": 1.0, "bonus_xp_percent": 2.0}}}}})
# quickdraw-style: explore_realm scoped to the realm LOCATION
QUICK = _item({"explore_realm": {"jarvonia": {"global": {"jarvonia": {"work_efficiency": 16.0}}}}})
# map: item_ownership gate at traveling@realm
MAP = _item({"item_ownership": {"map of jarvonia": {"traveling": {"jarvonia": {"double_action": 15.0}}}}})
# collection ring: cumulative total_collectibles thresholds
RING = _item({"total_collectibles": {10: {"global": {"global": {"chest_finding": 1.0}}},
                                      30: {"global": {"global": {"inventory_space": 1.0}}}}})


# 1. gated_stats_in_scope

def test_gated_scope_types_are_the_three_snapshot_derivable_gates():
    assert set(GATED_SCOPE_TYPES) == {"explore_realm", "item_ownership", "total_collectibles"}


def test_gated_stats_flatten_and_scope_match():
    # global/global -> touches any scope (applicability, active=None)
    assert gated_stats_in_scope(GLOBE, "mining", "cave", "activity", active=None)
    # quickdraw only touches its realm location
    assert gated_stats_in_scope(QUICK, "mining", "jarvonia", "activity", active=None)
    assert not gated_stats_in_scope(QUICK, "mining", "cave", "activity", active=None)


def test_gated_stats_honor_active_predicate():
    assert not gated_stats_in_scope(GLOBE, "mining", "cave", "activity", active=lambda t, k: False)
    assert gated_stats_in_scope(GLOBE, "mining", "cave", "activity", active=lambda t, k: True)


# 2. applicability inclusion

def test_applicability_includes_gated_items():
    assert _item_applicable_in_scope(GLOBE, "mining", "cave")          # global/global gate
    assert _item_applicable_in_scope(QUICK, "mining", "jarvonia")      # realm-scoped gate
    assert not _item_applicable_in_scope(QUICK, "mining", "cave")      # out of the gate's scope
    assert _item_applicable_in_scope(MAP, "traveling", "jarvonia")


# 3. snapshot gate predicate

def test_snapshot_gate_active():
    assert _snapshot_gate_active(_state(custom={"explored_realm_jarvonia": True}), "explore_realm", "jarvonia")
    assert not _snapshot_gate_active(_state(), "explore_realm", "jarvonia")
    assert _snapshot_gate_active(_state(owned={("map_of_jarvonia", "normal")}), "item_ownership", "map of jarvonia")
    assert not _snapshot_gate_active(_state(), "item_ownership", "map of jarvonia")
    assert _snapshot_gate_active(_state(collectibles={str(i) for i in range(12)}), "total_collectibles", 10)
    assert not _snapshot_gate_active(_state(collectibles={str(i) for i in range(12)}), "total_collectibles", 30)
    assert not _snapshot_gate_active(_state(), "total_wealth", "100000")  # unsupported -> not active


# 4. runtime eval includes gated item only when gate satisfied

def test_runtime_eval_explore_realm():
    assert _runtime_eval_stats(GLOBE, _state(custom={"explored_realm_jarvonia": True}), "mining", "cave", "activity")
    assert not _runtime_eval_stats(GLOBE, _state(), "mining", "cave", "activity")


def test_runtime_eval_item_ownership():
    owned = _state(owned={("map_of_jarvonia", "normal")})
    assert _runtime_eval_stats(MAP, owned, "traveling", "jarvonia", "activity")
    assert not _runtime_eval_stats(MAP, _state(), "traveling", "jarvonia", "activity")


def test_runtime_eval_total_collectibles_cumulative():
    st = _state(collectibles={str(i) for i in range(12)})  # 12 >= 10, < 30
    r = _runtime_eval_stats(RING, st, "mining", "cave", "activity")
    assert "chest_finding" in r and "inventory_space" not in r
    r2 = _runtime_eval_stats(RING, _state(collectibles={str(i) for i in range(35)}), "mining", "cave", "activity")
    assert "chest_finding" in r2 and "inventory_space" in r2
