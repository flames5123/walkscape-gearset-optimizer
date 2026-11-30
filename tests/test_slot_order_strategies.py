"""Slot-order strategies are pure pruning heuristics — every strategy MUST
return the identical optimum (only node counts may differ).

Runs standalone: `PYTHONPATH=. python3 tests/test_slot_order_strategies.py`.
"""
from util.exact_gearset_optimizer import _It
from util.exact_activity_xp_optimizer import ExactXpOptimizer


def _mk(iid, stats):
    return _It(iid, dict(stats), [], frozenset(), 0.0, 1)


def main():
    def fresh_slots():
        rings = [_mk("rA", {"A_xp": 10.0}), _mk("rB", {"P_xp": 0.10}),
                 _mk("rC", {"A_xp": 4.0, "P_xp": 0.05})]
        return {
            "head": [_mk("h1", {"W": 0.20}), _mk("h2", {"A_xp": 6.0})],
            "chest": [_mk("c1", {"W": 0.15, "P_xp": 0.02}), _mk("c2", {"A_xp": 3.0})],
            "tools": [_mk("t1", {"W": 0.30}), _mk("t2", {"A_xp": 5.0, "W": 0.05})],
            "ring1": list(rings),
            "ring2": list(rings),
        }

    opt = ExactXpOptimizer()
    X0, S0, kappa, WE = 100.0, 1000.0, 0.6, 0.10
    results = {}
    for strat in opt._ORDER_STRATEGIES:
        opt.SLOT_ORDER_STRATEGY = strat
        r, load, s = opt._optimize(fresh_slots(), [], X0, S0, kappa, WE, {}, {"primary", "secondary"}, {})
        results[strat] = (r, opt._last_opt_nodes)
        print(f"{strat:14} r={r:.6f} nodes={opt._last_opt_nodes}")

    rs = [v[0] for v in results.values()]
    assert max(rs) - min(rs) < 1e-9, f"optimum differs across strategies: {results}"
    print(f"PASS: all {len(results)} strategies agree on optimum r={rs[0]:.6f}")


if __name__ == "__main__":
    main()
