"""MITM must return the IDENTICAL optimum as the exact B&B across no-meta,
armor-set-meta, and keyword-requirement cases.

Runs standalone: `PYTHONPATH=. python3 tests/test_mitm_prototype.py`.
"""
from util.exact_gearset_optimizer import _It, _Meta
from util.exact_activity_xp_optimizer import ExactXpOptimizer


def _mk(iid, stats, kws=(), qty=1):
    return _It(iid, dict(stats), list(kws), frozenset(), 0.0, qty)


def _slots():
    ring = [_mk("rA", {"A_xp": 10.0}), _mk("rB", {"P_xp": 0.10}),
            _mk("rC", {"A_xp": 4.0, "P_xp": 0.05}, kws=["diving gear"])]
    s = {sl: [] for sl in ExactXpOptimizer.SINGLE}
    s["head"] = [_mk("h1", {"W": 0.20}, kws=["diving gear"]), _mk("h2", {"A_xp": 6.0})]
    s["chest"] = [_mk("c1", {"W": 0.15, "P_xp": 0.02}, kws=["diving gear"]), _mk("c2", {"A_xp": 3.0})]
    s["legs"] = [_mk("l1", {"A_xp": 4.0}), _mk("l2", {"P_xp": 0.05, "W": 0.1})]
    s["feet"] = [_mk("f1", {"B": 0.04}), _mk("f2", {"S_pct": -0.03})]
    s["ring1"] = list(ring)
    s["ring2"] = list(ring)
    s["tools"] = [_mk("toolpool#0", {"W": 0.30}, kws=["fishing rod"]),
                  _mk("toolpool#1", {"A_xp": 5.0, "W": 0.05}),
                  _mk("toolpool#2", {"P_xp": 0.08}, kws=["fishing rod"])]
    s["pet"] = [_mk("p1", {"P_xp": 0.03})]
    s["consumable"] = []
    return s


def _slots_dup():
    """Requirement can ONLY be satisfied by equipping TWO copies of one
    owned-in-multiples ring: `rLS` (light source, qty=2) is the sole provider,
    and reqs need light source:2. Regression guard for the qty-aware uniqueness
    fix — the old id-set uniqueness in _group_collapse forbade a second copy, so
    MITM could not reach the (only feasible, hence optimal) 2x-rLS gearset the
    B&B finds. Mirrors the live Halfmaw tracking / Bog fishing (Spear) bug."""
    ring = [_mk("rA", {"A_xp": 10.0}), _mk("rB", {"P_xp": 0.10}),
            _mk("rLS", {"A_xp": 1.0}, kws=["light source"], qty=2)]
    s = {sl: [] for sl in ExactXpOptimizer.SINGLE}
    s["head"] = [_mk("h1", {"A_xp": 6.0}), _mk("h2", {"P_xp": 0.04})]
    s["chest"] = [_mk("c1", {"A_xp": 3.0}), _mk("c2", {"W": 0.1})]
    s["ring1"] = list(ring)
    s["ring2"] = list(ring)
    s["tools"] = [_mk("toolpool#0", {"A_xp": 5.0}), _mk("toolpool#1", {"P_xp": 0.08})]
    s["pet"] = []
    s["consumable"] = []
    return s


def main():
    opt = ExactXpOptimizer()
    cases = [(100.0, 1000.0, 0.6, 0.10), (50.0, 800.0, 1.5, 0.0), (200.0, 1200.0, 0.3, 0.25)]
    armor_meta = [_Meta("set|proper|head/chest", ["head", "chest"],
                        {"A_xp": 8.0, "P_xp": 0.06}, [], ["setH", "setC"], 0.0)]
    # (label, metas, reqs, slots_fn)
    scenarios = [
        ("no-meta/no-req", [], {}, _slots),
        ("armor-set-meta/no-req", armor_meta, {}, _slots),
        ("req diving gear:2 (armor+ring)", [], {"diving gear": 2}, _slots),
        ("req fishing rod:1 (tool)", [], {"fishing rod": 1}, _slots),
        ("armor-meta + req diving gear:1", armor_meta, {"diving gear": 1}, _slots),
        ("req light source:2 (needs 2x same ring)", [], {"light source": 2}, _slots_dup),
    ]
    for label, metas, reqs, slots_fn in scenarios:
        for X0, S0, kappa, WE in cases:
            rb, lb, _ = opt._optimize(slots_fn(), metas, X0, S0, kappa, WE, dict(reqs),
                                      {"primary", "secondary"}, {})
            rm, lm, _ = opt._optimize_mitm(slots_fn(), metas, dict(reqs), X0, S0, kappa, WE, {})
            match = abs(rb - rm) < 1e-9 if (rb > float("-inf") and rm > float("-inf")) else (rb == rm)
            print(f"[{label}] X0={X0} kappa={kappa} WE={WE}: bnb={rb:.6f} mitm={rm:.6f} match={match}")
            assert match, f"MITM != B&B ({label}): {rb} vs {rm} (X0={X0},kappa={kappa},WE={WE})"
    print("PASS: MITM optimum matches the B&B on all scenarios "
          "(no-meta, set-meta, requirements, duplicate-item requirement)")


if __name__ == "__main__":
    main()
