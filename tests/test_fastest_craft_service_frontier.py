"""Phase 0 service-frontier dominance tests.

Covers the pure core (normalize_relevant / prune_frontier) and the per-skill
wrapper with injected stat/ceiling hooks (no real game data needed):

  * Barbantok sawmill dominates Kallaheim in the same region -> Kallaheim pruned.
  * The cursed/spectral station survives cross-region because its region-gear
    ceiling carries a bonus the better station's region lacks.
  * Genuine trade-offs (better on one axis, worse on another) are both kept.
  * A serviceless skill yields an empty frontier.
"""
from ui.fastest_craft_service_frontier import (
    normalize_relevant, prune_frontier, service_frontier_for_skill,
    FrontierCandidate,
)


# ── fakes ────────────────────────────────────────────────────────────────────
class _Skill:
    def __init__(self, v): self.value = v


class _Loc:
    def __init__(self, name, region): self.name = name; self.region = _Skill(region)


class _Svc:
    def __init__(self, name, skill, tier, loc_name, region):
        self.name = name
        self.category = _Skill(skill)
        self.tier = tier
        self.location = _Loc(loc_name, region)


def _cand(key, svc, ceil):
    return FrontierCandidate(key=key, region=key, svc=svc, ceil=ceil, payload={"key": key})


# ── normalize_relevant ───────────────────────────────────────────────────────
def test_normalize_sign_and_filter():
    n = normalize_relevant(
        {"work_efficiency": 0.1, "steps_add": 5, "steps_percent": 0.2,
         "double_rewards": 0.3, "bonus_xp_percent": 9.0, "quality_outcome": 7},
        include_quality=True)
    assert n["work_efficiency"] == 0.1
    assert n["double_rewards"] == 0.3
    assert n["steps_add"] == -5          # lower-is-better flipped
    assert n["steps_percent"] == -0.2
    assert n["quality_outcome"] == 7
    assert "bonus_xp_percent" not in n   # irrelevant axis dropped


def test_normalize_excludes_quality_when_not_targeted():
    n = normalize_relevant({"quality_outcome": 7, "work_efficiency": 0.1},
                           include_quality=False)
    assert "quality_outcome" not in n
    assert n["work_efficiency"] == 0.1


# ── prune_frontier ───────────────────────────────────────────────────────────
def test_within_region_service_dominance_prunes_kallaheim():
    barbantok = _cand("barbantok", {"work_efficiency": 0.20}, {})
    kallaheim = _cand("kallaheim", {"work_efficiency": 0.15}, {})  # same region ceil {}
    survivors = {c.key for c in prune_frontier([barbantok, kallaheim])}
    assert survivors == {"barbantok"}


def test_cursed_station_survives_via_region_gear_ceiling():
    # Normal loom: strong service, no unique region gear.
    good = _cand("marked_textiles", {"work_efficiency": 0.10}, {})
    # Cursed loom: service strictly worse (-WE, +steps_add, -QO after
    # normalization), BUT its ghostly region unlocks cursed gear (+WE ceiling).
    cursed = _cand("cursed_loom",
                   {"work_efficiency": -0.10, "steps_add": -5, "quality_outcome": -7},
                   {"work_efficiency": 0.15})
    survivors = {c.key for c in prune_frontier([good, cursed])}
    assert survivors == {"marked_textiles", "cursed_loom"}


def test_pure_tradeoff_keeps_both():
    a = _cand("a", {"work_efficiency": 0.20}, {})
    b = _cand("b", {"work_efficiency": 0.10, "double_rewards": 0.30}, {})
    survivors = {c.key for c in prune_frontier([a, b])}
    assert survivors == {"a", "b"}


def test_identical_candidates_deduped_to_first():
    a = _cand("a", {"work_efficiency": 0.10}, {})
    b = _cand("b", {"work_efficiency": 0.10}, {})
    survivors = [c.key for c in prune_frontier([a, b])]
    assert survivors == ["a"]   # earliest index kept


# ── service_frontier_for_skill (wrapper, injected hooks) ─────────────────────
def _game_data(*svcs):
    return {"services": {s.name: s for s in svcs}}


def test_frontier_per_skill_prunes_and_keeps():
    barb = _Svc("Sawmill of Barbantok", "carpentry", "Basic Sawmill", "Barbantok", "jarvonia")
    kall = _Svc("Sawmill of Kallaheim", "carpentry", "Basic Sawmill", "Kallaheim", "jarvonia")
    cursed = _Svc("Cursed Sawmill", "carpentry", "Spectral Sawmill", "Wraithwater", "wallisia")
    other_skill = _Svc("Basic Forge", "smithing", "Basic Forge", "Barbantok", "jarvonia")

    svc_stats = {
        "Sawmill of Barbantok": {"work_efficiency": 0.20},
        "Sawmill of Kallaheim": {"work_efficiency": 0.15},
        "Cursed Sawmill": {"work_efficiency": 0.05},
        "Basic Forge": {"work_efficiency": 0.99},
    }
    ceil = {
        "Sawmill of Barbantok": {},
        "Sawmill of Kallaheim": {},
        "Cursed Sawmill": {"work_efficiency": 0.10},   # cursed gear bonus (normalized)
        "Basic Forge": {},
    }

    survivors = service_frontier_for_skill(
        "carpentry", _game_data(barb, kall, cursed, other_skill), session_data={},
        is_available=lambda s: True,
        service_stats_fn=lambda s: svc_stats[s.name],
        region_ceiling_fn=lambda s: ceil[s.name],
        owned_items=[],
    )
    names = {p["service_name"] for p in survivors}
    assert names == {"Sawmill of Barbantok", "Cursed Sawmill"}  # Kallaheim pruned, forge excluded (other skill)


def test_serviceless_skill_is_empty():
    assert service_frontier_for_skill("cooking", {"services": {}}, {}) == []


def test_run_memo_caches_per_skill():
    barb = _Svc("Sawmill of Barbantok", "carpentry", "Basic Sawmill", "Barbantok", "jarvonia")
    gd = _game_data(barb)
    memo = {}
    calls = {"n": 0}

    def _stats(s):
        calls["n"] += 1
        return {"work_efficiency": 0.2}

    service_frontier_for_skill("carpentry", gd, {}, run_memo=memo,
                               is_available=lambda s: True,
                               service_stats_fn=_stats,
                               region_ceiling_fn=lambda s: {}, owned_items=[])
    first = calls["n"]
    service_frontier_for_skill("carpentry", gd, {}, run_memo=memo,
                               is_available=lambda s: True,
                               service_stats_fn=_stats,
                               region_ceiling_fn=lambda s: {}, owned_items=[])
    assert calls["n"] == first   # second call served from memo, no re-eval
