"""Ring-pair permutation symmetry breaking (DEDUP_RING_ORDER).

Verifies the canonical-order constraint on the ring1/ring2 pair:
  (1) preserves the exact optimum (swapping two rings changes nothing), and
  (2) strictly reduces the branch-and-bound node count (kills [B,A]/[empty,A]
      permutation twins).

Runs standalone: `python3 tests/test_ring_symmetry_dedup.py`.
"""
from util.exact_gearset_optimizer import ExactGearsetOptimizer, _It
from util.exact_activity_xp_optimizer import ExactXpOptimizer


def _mk(iid, stats):
    return _It(iid, dict(stats), [], frozenset(), 0.0, 1)


def _run(dedup):
    opt = ExactXpOptimizer()
    opt.DEDUP_RING_ORDER = dedup
    items = [_mk("A", {"A_xp": 10.0}),
             _mk("B", {"P_xp": 0.10}),
             _mk("C", {"A_xp": 4.0, "P_xp": 0.05}),
             _mk("D", {"A_xp": 2.0})]
    slots = {"ring1": list(items), "ring2": list(items)}
    r, load, s = opt._optimize(slots, [], 100.0, 1000.0, 1.0, 0.0, {}, set(), {})
    return r, load, opt._last_opt_nodes


def main():
    r_off, load_off, n_off = _run(False)
    r_on, load_on, n_on = _run(True)

    print(f"DEDUP off: r={r_off:.6f} nodes={n_off} load={load_off}")
    print(f"DEDUP on : r={r_on:.6f} nodes={n_on} load={load_on}")

    # (1) optimum preserved
    assert abs(r_on - r_off) < 1e-12, f"optimum changed: {r_off} -> {r_on}"
    # expected optimum: rings A (+10 A_xp) & B (+0.10 P_xp) -> (110)(1.10)/1000
    expected = (100.0 + 10.0) * (1.0 + 0.10) / 1000.0
    assert abs(r_on - expected) < 1e-9, f"wrong optimum {r_on} != {expected}"
    # (2) node count strictly reduced
    assert n_on < n_off, f"no node reduction: {n_off} -> {n_on}"

    print(f"PASS: optimum preserved ({r_on:.6f}), nodes {n_off} -> {n_on} "
          f"({100.0 * (n_off - n_on) / n_off:.1f}% fewer)")


if __name__ == "__main__":
    main()
