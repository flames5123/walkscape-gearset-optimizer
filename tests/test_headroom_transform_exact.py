"""Exhaustive admissibility test for the saturation-headroom transform
(fc-preopt Step 2). Validates util.saturation_headroom INDEPENDENT of the B&B,
per .kiro/specs/fc-preopt/exact-speedup-design.md §7 test 4.

For many small random scenarios (fixed F, cap C, optional 0-floor, and a set of
remaining slots each with a few candidate contributions INCLUDING empty=0), and
a random fixed group value T:
  * enumerate EVERY completion R (cartesian product of slot choices),
  * verify sat(F + T + R) == sat(F + T_hat + R) for the capped T_hat,
  * include negative fixed, negative remaining candidates, and T/aggregates that
    cross BOTH the 0 floor and the upper cap.
Two bounds being ordered is not enough; this checks the transform itself.
"""
from __future__ import annotations

import itertools
import os
import random
import sys
import unittest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from util.saturation_headroom import (  # noqa: E402
    clamp, remaining_lower_bound, safe_headroom, cap_value)


class TestHeadroomTransformExact(unittest.TestCase):
    def test_exhaustive_equivalence(self):
        rng = random.Random(1234)
        scenarios = 4000
        for _ in range(scenarios):
            cap = rng.choice([1.0, 0.99, rng.randint(5, 60) * 1.0])
            floor = rng.choice([0.0, None])  # DR/NMC/QO floored; W upper-only
            fixed = rng.choice([0.0, rng.uniform(-10, 10)])
            n_slots = rng.randint(0, 4)
            slots = []
            for _s in range(n_slots):
                k = rng.randint(1, 3)
                # candidate contributions; allow negatives (cursed gear/stations)
                vals = [round(rng.uniform(-6, 12), 3) for _ in range(k)]
                slots.append(vals)
            T = round(rng.uniform(-6, cap + 10), 3)  # group value; can exceed cap or go negative

            L = remaining_lower_bound(slots)
            H = safe_headroom(cap, fixed, L)
            T_hat = cap_value(T, H)

            # every completion: one pick per slot INCLUDING empty (0.0)
            choice_sets = [vals + [0.0] for vals in slots] if slots else []
            completions = itertools.product(*choice_sets) if choice_sets else [()]
            for comp in completions:
                R = sum(comp)
                a = clamp(fixed + T + R, floor, cap)
                b = clamp(fixed + T_hat + R, floor, cap)
                self.assertAlmostEqual(
                    a, b, places=9,
                    msg=(f"mismatch cap={cap} floor={floor} fixed={fixed} "
                         f"T={T} T_hat={T_hat} H={H} L={L} R={R}: {a} != {b}"))

    def test_no_cap_when_headroom_not_binding(self):
        # T below headroom must be left exactly alone.
        self.assertEqual(cap_value(3.0, 10.0), 3.0)
        # T above headroom clamps to H.
        self.assertEqual(cap_value(12.0, 10.0), 10.0)

    def test_negative_remaining_relaxes_headroom(self):
        # cap 1.0, fixed 0, one slot that can contribute -0.4 (or empty 0).
        L = remaining_lower_bound([[-0.4]])
        self.assertEqual(L, -0.4)
        H = safe_headroom(1.0, 0.0, L)
        self.assertAlmostEqual(H, 1.4)  # relaxed above the cap, as required

    def test_monotonicity_more_negative_increases_headroom(self):
        H1 = safe_headroom(1.0, 0.0, remaining_lower_bound([[-0.2]]))
        H2 = safe_headroom(1.0, 0.0, remaining_lower_bound([[-0.5]]))
        self.assertGreaterEqual(H2, H1)  # a more pessimistic L only grows headroom


if __name__ == "__main__":
    unittest.main()
