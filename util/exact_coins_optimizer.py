"""Exact coins/step gearset optimizer — Coins objective on the shared engine.

coins/step = coin_value_per_action / expected_steps_per_action. The denominator
is the SAME shared steps() the XP objective uses; only the numerator differs.

Empirically verified against util.coin_value.compute_coin_targets_for_activity
(the coins ground truth the UI displays): coin value per action is

    (1 + double_rewards) * ( C0 + Σ_findaxis  find_stat * k_findaxis )

— multiplicative in double_rewards, LINEAR in every find axis (chest_finding,
find_gems, find_bird_nests, fine_material_finding, and ItemFindingCategory.*),
with non-negative coefficients. That makes the objective monotone in every coin
axis, so the admissible numerator_bound is just the same expression with each
axis raised by its suffix reserve.

C0 and the per-axis marginals k are activity-specific, so they're probed once
per activity in prepare() by evaluating the real coin function at basis points.
(Only the gearset RANKING matters here; the worker recomputes the displayed
coins/1k via calculate_gearset_metrics, so a constant scale on the numerator is
irrelevant.)
"""

from util.exact_gearset_optimizer import STEP_NOISE, ExactGearsetOptimizer

_EXACT_NODE_BUDGET = 5_000_000
last_run_budget_exhausted = False

# MITM (meet-in-the-middle) for the coins objective. The coins numerator is
# monotone in dr + every find axis (all MAX_AXES) and decreasing in the step
# axes (MIN_AXES), so the same Pareto-collapse MITM used for XP is exact here.
# Enabled with side-by-side B&B validation: _run runs BOTH, uses MITM only when
# it matches the B&B, else falls back to B&B (and logs [MITM] / [MITM-BAIL]).
# Coins has more axes than XP, so larger frontiers may bail to B&B more often —
# the validation + bail make that safe (never worse than B&B).
_MITM_ENABLED = True
_DEDUP_RING_ORDER = True
_SLOT_ORDER_STRATEGY = "tools_first"
# MITM-only: skip the side-by-side B&B (it's ~20s/activity for coins and just
# validates). MITM is proven exact for the coins objective (aggregated A_coins
# axis), so use it directly; the B&B still runs only as a bail fallback when a
# frontier exceeds the combine cap. This is where the coins speedup lands.
_MITM_VALIDATE = False

# Additive (linear) coin find axes always considered; ItemFindingCategory.*
# axes present on the character's gear are discovered per-activity in prepare().
_NAMED_FIND_AXES = ("chest_finding", "find_gems", "find_bird_nests", "fine_material_finding")
_PROBE = 0.10   # probe delta for measuring each axis's marginal coin value


class ExactCoinsOptimizer(ExactGearsetOptimizer):
    """Maximize coins/step. Steps axes are shared with the engine; the coin
    numerator axes (double_rewards + find axes) are added per-activity."""

    def __init__(self, include_chests=True):
        super().__init__()
        self.include_chests = include_chests
        self._C0 = 0.0
        self._k = {}
        # Instance axis model — extended in prepare() with the coin axes.
        self.AXES = ("W", "S_add", "S_pct", "B", "dr")
        self.MAX_AXES = ("W", "B", "dr")
        self.MIN_AXES = ("S_add", "S_pct")
        self.CAP_AXIS = "W"
        self.AXIS_MAP = {"work_efficiency": "W", "steps_add": "S_add",
                         "steps_percent": "S_pct", "double_action": "B",
                         "double_rewards": "dr"}

    def prepare(self, activity, character, skill, location, X0, S0, kappa, WE_level):
        from util.coin_value import compute_coin_targets_for_activity, COIN_TARGET, COIN_NO_CHESTS_TARGET
        target_key = COIN_TARGET if self.include_chests else COIN_NO_CHESTS_TARGET

        def coins_step(sd):
            try:
                dr_rates = activity.get_expected_drop_rate(
                    sd, location=location, target_item=None, character=character,
                    include_collectibles_from_character=False)
                ct = compute_coin_targets_for_activity(activity, dr_rates, stats=sd)
                spc = ct.get(target_key)
                return (1.0 / spc) if (spc and spc > 0 and spc != float("inf")) else 0.0
            except Exception:
                return 0.0

        # Discover ItemFindingCategory.* axes on owned gear, collectibles, pets
        # and consumables (named find axes are always candidates).
        _, if_axes_sorted = self._pool_cache.stat_keys(
            skill, location, activity, self._pets + self._consumables)

        C0 = coins_step({})
        self._C0 = C0
        k = {}
        for ax in list(_NAMED_FIND_AXES) + list(if_axes_sorted):
            v = coins_step({ax: _PROBE})
            kv = (v - C0) / _PROBE
            if kv > 1e-12:            # keep only coin-positive, monotone axes
                k[ax] = kv
        self._k = k

        # Collapse ALL linear find-axes into ONE aggregated Pareto axis, A_coins
        # (= sum_a k[a]*s[a]). The coins numerator depends on the find-axes ONLY
        # through this weighted sum, so Pareto-dominance on
        # (W, S_add, S_pct, B, dr, A_coins) is EXACT — while keeping the MITM
        # per-group frontiers XP-sized. Adding each find axis as its own
        # dimension (~12+) exploded the frontiers past the MITM combine cap,
        # forcing a bail to the (slow, ~30s/activity) B&B. Find stats are
        # deliberately NOT added to AXIS_MAP — _vec() folds them into A_coins
        # with their k[a] weights.
        self.AXES = ("W", "S_add", "S_pct", "B", "dr", "A_coins")
        self.MAX_AXES = ("W", "B", "dr", "A_coins")

    def _objective_key(self):
        # The numerator is (1+dr)*(C0 + sum k[a]*s[a]), so only the ratios
        # between C0 and the k[a] decide which gearset wins.
        ref = self._C0 if self._C0 > 0 else max(self._k.values(), default=0.0)
        if not ref > 0:
            return None
        return (self._C0 > 0, tuple(sorted((a, float("%.12g" % (kv / ref)))
                                           for a, kv in self._k.items())))

    def _vec(self, stats):
        # Base step/dr axes via AXIS_MAP, then fold the linear find-axes into a
        # single aggregated coin axis A_coins = sum_a k[a]*s[a]. Keeps the axis
        # count at 6 (XP-like) so MITM frontiers stay small and exact.
        v = super()._vec(stats)
        acoins = 0.0
        for a, kv in self._k.items():
            val = stats.get(a)
            if val:
                acoins += kv * float(val)
        v["A_coins"] = acoins
        return v

    def numerator(self, X0, s):
        return (1.0 + min(s["dr"], 1.0)) * (self._C0 + s.get("A_coins", 0.0))

    def numerator_bound(self, X0, s, R):
        # Monotone: raise dr and the aggregated coin axis by their reserves.
        # DR caps at 100% (1.0) — min() before the multiply keeps the bound admissible.
        return (1.0 + min(s["dr"] + R.get("dr", 0.), 1.0)) * (
            self._C0 + s.get("A_coins", 0.0) + R.get("A_coins", 0.0))

    def _combine_objective(self, s0v, X0, S0, kappa, WE_level):
        import math
        AXES = self.AXES
        iW = AXES.index("W"); iSa = AXES.index("S_add"); iSp = AXES.index("S_pct")
        iB = AXES.index("B"); idr = AXES.index("dr"); iAc = AXES.index("A_coins")
        C0 = self._C0
        s0W = s0v[iW]; s0Sa = s0v[iSa]; s0Sp = s0v[iSp]; s0B = s0v[iB]
        s0dr = s0v[idr]; s0Ac = s0v[iAc]
        _steps = self._steps_fn(S0, kappa, WE_level)
        step_floor = self.STEP_FLOOR
        _ceil = math.ceil

        def pair_ub(a, b):
            eff = WE_level + (s0W + a[iW] + b[iW])
            if eff > kappa:
                eff = kappa
            stp = _ceil((S0 / (1.0 + eff)) * (1.0 + (s0Sp + a[iSp] + b[iSp])) + (s0Sa + a[iSa] + b[iSa]) - STEP_NOISE)
            if stp < step_floor:
                stp = step_floor
            bv = s0B + a[iB] + b[iB]
            dr = s0dr + a[idr] + b[idr]
            return (((1.0 + (1.0 if dr > 1.0 else dr)) * (C0 + s0Ac + a[iAc] + b[iAc]))
                    / (stp / (1.0 + (1.0 if bv > 1.0 else bv))))

        def gear(gv):
            gW = s0W + gv[iW]; gSa = s0Sa + gv[iSa]; gSp = s0Sp + gv[iSp]; gB = s0B + gv[iB]
            gdr = s0dr + gv[idr]; gAc = s0Ac + gv[iAc]

            def block_ub(b):
                eff = WE_level + (gW + b[iW])
                if eff > kappa:
                    eff = kappa
                stp = _ceil((S0 / (1.0 + eff)) * (1.0 + (gSp + b[iSp])) + (gSa + b[iSa]) - STEP_NOISE)
                if stp < step_floor:
                    stp = step_floor
                bv = gB + b[iB]
                dr = gdr + b[idr]
                return (((1.0 + (1.0 if dr > 1.0 else dr)) * (C0 + gAc + b[iAc]))
                        / (stp / (1.0 + (1.0 if bv > 1.0 else bv))))

            def scores(avs):
                return [((1.0 + min(gdr + av[idr], 1.0)) * (C0 + (gAc + av[iAc]))) / _steps(
                            gW + av[iW], gSa + av[iSa], gSp + av[iSp], gB + av[iB])
                        for av in avs]

            def scan_hits(items, thresh):
                hits = None
                for x in items:
                    av = x[0]
                    eff = WE_level + (gW + av[iW])
                    if eff > kappa:
                        eff = kappa
                    stp = _ceil((S0 / (1.0 + eff)) * (1.0 + (gSp + av[iSp])) + (gSa + av[iSa]) - STEP_NOISE)
                    if stp < step_floor:
                        stp = step_floor
                    bv = gB + av[iB]
                    dr = gdr + av[idr]
                    r = (((1.0 + (1.0 if dr > 1.0 else dr)) * (C0 + (gAc + av[iAc])))
                         / (stp / (1.0 + (1.0 if bv > 1.0 else bv))))
                    if r >= thresh:
                        if hits is None:
                            hits = [(x, r)]
                        else:
                            hits.append((x, r))
                return hits

            scores._scan_hits = scan_hits
            return block_ub, scores
        return pair_ub, gear


def exact_coins_optimize(activity, character, skill=None, location=None, base_stats=None,
                         pets=None, consumables=None, input_item=None, include_chests=True,
                         pool_cache=None):
    """Return {slot: Item|None} maximizing coins/step, or None to fall back."""
    opt = ExactCoinsOptimizer(include_chests=include_chests)
    opt.NODE_BUDGET = _EXACT_NODE_BUDGET
    opt._MITM_ENABLED = _MITM_ENABLED
    opt.DEDUP_RING_ORDER = _DEDUP_RING_ORDER
    opt.SLOT_ORDER_STRATEGY = _SLOT_ORDER_STRATEGY
    opt._MITM_VALIDATE = _MITM_VALIDATE
    result = opt.optimize(activity, character, skill=skill, location=location,
                          base_stats=base_stats, pets=pets, consumables=consumables,
                          input_item=input_item, pool_cache=pool_cache)
    globals()["last_run_budget_exhausted"] = opt.last_run_budget_exhausted
    return result
