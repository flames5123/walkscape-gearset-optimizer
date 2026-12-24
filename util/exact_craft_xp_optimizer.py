"""Exact XP-per-step oracles for XP per Recipe (.kiro/specs/xp-per-recipe/).

Each oracle answers one question for ONE tree node: "which gearset maximizes
x_item - R * s_item?" (see hull-design.md). Per completion:
    top = alpha*xp_per_action - beta*steps_per_completion
    mat = (1-NMC)*K  if K < 0  else  K        (K = alpha*Xm - beta*Sm)
    score = (top + mat) / D'
    D' = oq*(1+DR) if top + mat < 0 else oq
Free disposal: extra outputs (DR) and saved inputs (NMC) may be ignored, so
both are one-way "more is better" stats and plain dominance works.
An optional SCORE_FLOOR seeds the incumbent (warm start): the search then only
returns a gearset strictly better than the floor, else None.
"""
from __future__ import annotations

from util.exact_gearset_optimizer import _STEPS_BODY, ExactGearsetOptimizer, inline_objective
from util.exact_craft_steps_optimizer import RecipeAdapter
from util.gearset_utils import _calculate_set_piece_counts_from_items

_NODE_BUDGET = 400_000
# Search-model score of the last returned gearset (single-threaded use).
LAST_SCORE = [None]
# Recipe oracle uses the meet-in-the-middle combine. The score is monotone in
# every MAX/MIN axis (free disposal), so it is exact; VALIDATE also runs the
# branch-and-bound and keeps it on any mismatch.
MITM_ON = True
MITM_VALIDATE = False
# Gather oracle on MITM too (two-way finds, box bound in _ub_score).
GATHER_MITM = True
# Gather node budget multipliers, tried in order until a search finishes.
GATHER_BUDGET_STEPS = (1, 10, 100)


def _clamp(v, lo, hi):
    return lo if v < lo else (hi if v > hi else v)


def _xp_action(X0, s):
    """XP per action, matching ui.crafting_tree._xp_per_action:
    (base + add) * (1 + pct). X0 already holds any fine-input bonus."""
    return (X0 + s.get("A_xp", 0.0)) * (1.0 + s.get("P_xp", 0.0))


def _xp_action_ub(X0, s, R):
    return ((X0 + s.get("A_xp", 0.0) + R.get("A_xp", 0.0))
            * (1.0 + s.get("P_xp", 0.0) + R.get("P_xp", 0.0)))


def _disposal_ratio(p, d_full, d0):
    """Free disposal: use the full output when the value is negative (more
    outputs = fewer of these actions), else the base output."""
    if p < 0:
        return p / d_full if d_full > 0 else float("-inf")
    return p / d0 if d0 > 0 else float("inf")


class ExactCraftXpOptimizer(ExactGearsetOptimizer):
    """Recipe node oracle. D = output_qty * (1 + DR)."""

    def __init__(self, *, output_qty, alpha, beta, xm, sm, count_xp):
        super().__init__()
        self.NODE_BUDGET = _NODE_BUDGET
        self.SLOT_ORDER_STRATEGY = "tools_first"
        self._MITM_ENABLED = MITM_ON
        self._MITM_VALIDATE = MITM_VALIDATE
        self._below_floor = False
        self._oq = max(1e-9, float(output_qty))
        self._alpha = float(alpha)
        self._beta = float(beta)
        self._count_xp = bool(count_xp) and self._alpha > 0
        self._K = self._alpha * float(xm) - self._beta * float(sm)
        self._has_mat = self._K < -1e-15
        axes = ["W", "S_add", "S_pct", "B", "dr"]
        mx = ["W", "B", "dr"]
        amap = {"work_efficiency": "W", "steps_add": "S_add",
                "steps_percent": "S_pct", "double_action": "B",
                "double_rewards": "dr"}
        if self._count_xp:
            axes = ["A_xp", "P_xp"] + axes
            mx = ["A_xp", "P_xp"] + mx
            amap["bonus_xp_add"] = "A_xp"
            amap["bonus_xp_percent"] = "P_xp"
        if self._has_mat:
            axes += ["nmc"]
            mx += ["nmc"]
            amap["no_materials_consumed"] = "nmc"
        self.AXES = tuple(axes)
        self.MAX_AXES = tuple(mx)
        self.MIN_AXES = ("S_add", "S_pct")
        self.CAP_AXIS = "W"
        self.AXIS_MAP = amap
        self.last_best_s = None

    def _top(self, X0, st, s, nmc):
        p = -self._beta * st
        if self._count_xp:
            p += self._alpha * _xp_action(X0, s)
        if self._K >= 0:
            p += self._K
        else:
            p += (1.0 - _clamp(nmc, 0.0, 0.99)) * self._K
        return p

    def score(self, X0, S0, kappa, WE_level, s):
        st = self.steps(S0, kappa, WE_level, s)
        p = self._top(X0, st, s, s.get("nmc", 0.0))
        d = self._oq * (1.0 + _clamp(s.get("dr", 0.0), 0.0, 1.0))
        return _disposal_ratio(p, d, self._oq)

    def bound_value(self, X0, S0, kappa, WE_level, s, R):
        st_lb = self.steps_lower_bound(S0, kappa, WE_level, s, R)
        p = -self._beta * st_lb
        if self._count_xp:
            p += self._alpha * _xp_action_ub(X0, s, R)
        if self._K >= 0:
            p += self._K
        else:
            nmc_hi = _clamp(s.get("nmc", 0.0) + R.get("nmc", 0.0), 0.0, 0.99)
            p += (1.0 - nmc_hi) * self._K
        if p < 0:
            d_hi = self._oq * (1.0 + _clamp(s.get("dr", 0.0) + R.get("dr", 0.0), 0.0, 1.0))
            return p / d_hi
        return p / self._oq

    def _saturation_caps(self, kappa, base_axis):
        # score() clamps DR at 1.0 and NMC at 0.99, so more is inert past them.
        caps = {self.CAP_AXIS: float(kappa), "dr": 1.0}
        if self._has_mat:
            caps["nmc"] = 0.99
        return caps

    def _combine_objective(self, s0v, X0, S0, kappa, WE_level):
        body = _STEPS_BODY + "p = -beta * st\n"
        if self._count_xp:
            body += "p += alpha * ((X0 + A_xp) * (1.0 + P_xp))\n"
        if self._K >= 0:
            body += "p += K\n"
        else:
            nmc = "(0.0 if nmc < 0.0 else 0.99 if nmc > 0.99 else nmc)" if self._has_mat else "0.0"
            body += f"p += (1.0 - {nmc}) * K\n"
        body += ("if p < 0:\n"
                 "    r = p / (oq * (1.0 + (0.0 if dr < 0.0 else 1.0 if dr > 1.0 else dr)))\n"
                 "else:\n"
                 "    r = p / oq\n")
        make = inline_objective(self.AXES, body, (
            "alpha", "beta", "K", "oq", "X0", "S0", "kappa", "WE_level", "step_floor"))
        return make(alpha=self._alpha, beta=self._beta, K=self._K, oq=self._oq, X0=X0, S0=S0,
                    kappa=kappa, WE_level=WE_level, step_floor=self.STEP_FLOOR, s0v=s0v)

    def _optimize(self, *a, **k):
        r, load, s = super()._optimize(*a, **k)
        self.last_best_s = s
        LAST_SCORE[0] = r if load is not None else None
        return r, load, s

    def _combine_best(self, *a, **k):
        r, load, s = super()._combine_best(*a, **k)
        if load is not None:
            self.last_best_s = s
            LAST_SCORE[0] = r
            # The combine ignores SCORE_FLOOR; keep the warm-start contract
            # (None when nothing strictly beats the floor).
            fl = self.SCORE_FLOOR
            self._below_floor = fl is not None and not (r > float(fl))
        return r, load, s

    def _solve_state(self):
        return self.last_best_s, LAST_SCORE[0], self._below_floor

    def _restore_solve_state(self, state):
        self.last_best_s, LAST_SCORE[0], self._below_floor = state

    def optimize(self, *a, **k):
        self._below_floor = False
        g = super().optimize(*a, **k)
        if g is not None and self._below_floor:
            LAST_SCORE[0] = None
            return None
        return g


def exact_craft_xp_optimize(recipe, character, *, skill, location, output_qty,
                            alpha, beta, xm, sm, count_xp, pets=None,
                            consumables=None, service=None, base_stats_extra=None,
                            node_budget=None, score_floor=None, mitm_cache=None,
                            fine_inputs=False):
    """Return {slot: Item|None} maximizing the craft node's linearized XP value,
    or None. Service stats + pinned overlay fold into the base exactly like
    exact_craft_steps_optimize. fine_inputs adds the +75% base XP bonus."""
    opt = ExactCraftXpOptimizer(output_qty=output_qty, alpha=alpha, beta=beta,
                                xm=xm, sm=sm, count_xp=count_xp)
    if node_budget:
        opt.NODE_BUDGET = int(node_budget)
    # Validation compares MITM with the B&B, so both must see no floor.
    opt.SCORE_FLOOR = None if (opt._MITM_ENABLED and opt._MITM_VALIDATE) else score_floor
    adapter = RecipeAdapter(recipe, skill, location, service=service)
    if fine_inputs:
        from util.fine_inputs import FINE_CRAFT_XP_BONUS
        adapter.base_xp *= 1.0 + FINE_CRAFT_XP_BONUS
    base_stats = None
    if service is not None:
        try:
            base_stats = service.get_stats_for_skill(
                skill, location=location, character=character)
        except Exception:
            base_stats = None
    if base_stats_extra:
        merged = dict(base_stats or {})
        for k, v in base_stats_extra.items():
            try:
                merged[k] = merged.get(k, 0.0) + float(v)
            except (TypeError, ValueError):
                continue
        base_stats = merged
    return opt.optimize(adapter, character, skill=skill, location=location,
                        base_stats=base_stats, pets=pets, consumables=consumables,
                        mitm_cache=mitm_cache)


# ── gather leaf oracle ───────────────────────────────────────────────────────
_RATE_AXES = ("dr", "A_coins", "F")
_FIND_AXES = ("A_coins", "F")
# Raw stat keys that move the last gather search's target rate (dummy fill
# must leave them to the search).
LAST_FIND_KEYS = [set()]
# True when the last gather search ran out of node budget (not exact).
LAST_EXHAUSTED = [False]


def _gather_xp_class(rate_cls):
    """Subclass a target-rate optimizer so its items-per-action numerator
    becomes the divisor D of the linearized XP value (DR free disposal)."""

    class _GatherXp(rate_cls):
        def __init__(self, target_items, *, alpha, beta, find_mode="two"):
            super().__init__(target_items)
            self.NODE_BUDGET = _NODE_BUDGET
            self.SLOT_ORDER_STRATEGY = "tools_first"
            self._MITM_ENABLED = False
            self._alpha = float(alpha)
            self._beta = float(beta)
            # Finds: 'max' (more is better), 'min' (less is better) or 'two'.
            self._mode = find_mode
            self._find_min = ()
            # The combine bound needs the mirrored find axes (two-way only).
            self._MITM_ENABLED = GATHER_MITM and self._alpha > 0
            self._MITM_VALIDATE = MITM_VALIDATE
            self._below_floor = False
            self._rate_axes = ()
            self._find_mirror = ()
            self.last_best_s = None

        def prepare(self, activity, character, skill, location, X0, S0, kappa, WE_level):
            super().prepare(activity, character, skill, location, X0, S0, kappa, WE_level)
            self._X0 = X0
            rate = tuple(a for a in _RATE_AXES if a in self.AXES)
            self._rate_axes = rate
            # Finds are not disposable. When the gather beats R on its own
            # (top >= 0), more finds lower the per-item score, so they are
            # two-way: a mirrored axis makes dominance need equal finds.
            finds = tuple(a for a in _FIND_AXES if a in rate) if self._alpha > 0 else ()
            self._find_mirror = finds if self._mode == "two" else ()
            # 'min': finds as less-is-better (exact for a top >= 0 answer).
            self._find_min = finds if self._mode == "min" else ()
            mirror = tuple(a + "_n" for a in self._find_mirror)
            self.AXES = ("A_xp", "P_xp", "W", "S_add", "S_pct", "B") + rate + mirror
            self.MAX_AXES = tuple(a for a in ("A_xp", "P_xp", "W", "B") + rate + mirror
                                  if a not in self._find_min)
            LAST_FIND_KEYS[0] = (set(getattr(self, "_k", {}) or {})
                                 | ({"fine_material_finding"} if "F" in rate else set()))
            self.MIN_AXES = ("S_add", "S_pct") + self._find_min
            # The rate numerator is items per base STEP; times the base steps
            # per action it is items per action, so scores are per item.
            try:
                self._steps0 = float(self.steps(S0, kappa, WE_level, {a: 0.0 for a in self.AXES}))
            except Exception:
                self._steps0 = 1.0
            if not self._steps0 or self._steps0 <= 0:
                self._steps0 = 1.0

        def _factor_groups(self):
            """The score rises with XP and falls with steps. It rises with items per
            action below 0 ('max' mode), and falls with finds above 0 ('min')."""
            groups = [[("X0 + A_xp", ("A_xp",)), ("1.0 + P_xp", ("P_xp",))]]
            consts = {"X0": self._X0}
            if self._mode != "two":
                items, more = rate_cls._product_factors(self)
                items = [(e, axes) for e, axes in items or () if axes != ("B",)]
                if self._mode == "min":
                    # Double rewards don't count above 0, but break ties: gear for
                    # one rate is also tried at others.
                    items = [("1.0 + 1e-9 * dr", axes) if axes == ("dr",)
                             else (f"1.0 / max({e}, 1e-30)", axes) for e, axes in items]
                if items:
                    groups.append(items)
                    consts.update(more)
            return groups, consts

        def _objective_key(self):
            return None  # the score also depends on alpha, beta and the find mode

        def _vec(self, stats):
            v = super()._vec(stats)
            v["A_xp"] = float(stats.get("bonus_xp_add", 0.0) or 0.0)
            v["P_xp"] = float(stats.get("bonus_xp_percent", 0.0) or 0.0)
            for a in self._find_mirror:
                v[a + "_n"] = -v.get(a, 0.0)
            return v

        def _num(self, X0, s):
            return rate_cls.numerator(self, X0, s) * self._steps0

        def _num0(self, X0, s):
            return (rate_cls.numerator(self, X0, dict(s, dr=0.0)) * self._steps0
                    if "dr" in s else self._num(X0, s))

        def score(self, X0, S0, kappa, WE_level, s):
            st = self.steps(S0, kappa, WE_level, s)
            p = self._alpha * _xp_action(X0, s) - self._beta * st
            return _disposal_ratio(p, self._num(X0, s), self._num0(X0, s))

        def bound_value(self, X0, S0, kappa, WE_level, s, R):
            p = (self._alpha * _xp_action_ub(X0, s, R)
                 - self._beta * self.steps_lower_bound(S0, kappa, WE_level, s, R))
            if p < 0:
                if self._find_min:
                    return p  # 'min' mode only answers top >= 0 (any bound < 0 is fine)
                d_hi = rate_cls.numerator_bound(self, X0, s, R) * self._steps0
                return p / d_hi if d_hi > 0 else p
            lo = s
            if self._find_min:
                lo = dict(s)
                for a in self._find_min:
                    lo[a] = s.get(a, 0.0) + min(0.0, R.get(a, 0.0))
            d0 = self._num0(X0, lo)
            return p / d0 if d0 > 0 else float("inf")

        def _optimize(self, slots, metas, X0, S0, kappa, WE_level, reqs, excl, base_stats, *a, **k):
            self._score_args = X0, S0, kappa, WE_level, base_stats, reqs
            r, load, s = super()._optimize(slots, metas, X0, S0, kappa, WE_level, reqs, excl, base_stats, *a, **k)
            self.last_best_s = s
            LAST_SCORE[0] = r if load is not None else None
            return r, load, s

        def _ub_score(self, X0, S0, kappa, WE_level, s):
            """score() on an exact vector; an upper bound on a box (MAX axes at
            their max, MIN at their min). Needs the mirrored find axes: the box
            then also holds the fewest finds, which a top >= 0 score wants."""
            st = self.steps(S0, kappa, WE_level, s)
            p = self._alpha * _xp_action(X0, s) - self._beta * st
            if p < 0:
                if self._find_min:
                    return p  # 'min' mode only answers top >= 0
                d = self._num(X0, s)
                return p / d if d > 0 else float("-inf")
            if self._mode != "two":
                # 'max': any top >= 0 answer only needs to stay >= 0.
                # 'min': the box already holds the fewest finds.
                d0 = self._num0(X0, s)
                return p / d0 if d0 > 0 else float("inf")
            lo = dict(s)
            for a in self._find_mirror:
                lo[a] = -s.get(a + "_n", 0.0)
            d0 = self._num0(X0, lo)
            return p / d0 if d0 > 0 else float("inf")

        def _combine_objective(self, s0v, X0, S0, kappa, WE_level):
            """_ub_score, written out inline."""
            def items(a, f):
                return f"(C0 + {a})" + (f" * (1.0 + kf * {f})" if "F" in self._rate_axes else "")
            loss = "p"
            if not self._find_min:
                loss = (f"p / d if (d := (1.0 + (dr if dr < 1.0 else 1.0)) * {items('A_coins', 'F')}"
                        " * steps0) > 0 else -inf")
            fewest = items("-A_coins_n", "-F_n") if self._find_mirror else items("A_coins", "F")
            body = _STEPS_BODY + (
                "p = alpha * ((X0 + A_xp) * (1.0 + P_xp)) - beta * st\n"
                "if p < 0:\n"
                f"    r = {loss}\n"
                "else:\n"
                f"    r = p / d if (d := {fewest} * steps0) > 0 else inf\n")
            make = inline_objective(self.AXES, body, (
                "alpha", "beta", "C0", "kf", "steps0", "X0", "S0", "kappa", "WE_level", "step_floor", "inf"))
            return make(alpha=self._alpha, beta=self._beta, C0=self._C0, kf=getattr(self, "_k_fmf", 0.0),
                        steps0=self._steps0, X0=X0, S0=S0, kappa=kappa, WE_level=WE_level,
                        step_floor=self.STEP_FLOOR, inf=float("inf"), s0v=s0v)

        def _combine_best(self, F1, F2, reqs, X0, S0, kappa, WE_level, base_stats):
            self._score_args = X0, S0, kappa, WE_level, base_stats, reqs
            r, load, s = super()._combine_best(F1, F2, reqs, X0, S0, kappa, WE_level, base_stats)
            if load is not None:
                self.last_best_s = s
                LAST_SCORE[0] = r
                fl = self.SCORE_FLOOR
                self._below_floor = fl is not None and not (r > float(fl))
            return r, load, s

        def _solve_state(self):
            return self.last_best_s, LAST_SCORE[0], self._below_floor

        def _restore_solve_state(self, state):
            self.last_best_s, LAST_SCORE[0], self._below_floor = state

        def _drop_set_fillers(self, gear, activity, character, skill, location):
            """A solve asks for at least n tools of a set and scores the bonuses
            of n. More of them can unlock a find bonus, which costs score when
            fewer finds are better, so drop those that add nothing themselves."""
            X0, S0, kappa, WE_level, base, reqs = self._score_args
            sets = self._pool_cache.tool_sets()
            needed = set(reqs) - set(sets)
            skill = skill or getattr(activity, "primary_skill", None)
            if location is None:
                location = next(iter(getattr(activity, "locations", None) or ()), None)

            def score(g):
                items = [it for it in g.values() if it is not None]
                counts = _calculate_set_piece_counts_from_items(items)
                vec = dict(base)
                for it in items:
                    for a, v in self._vec(it.get_stats_for_skill(
                            skill=skill, location=location, activity=activity,
                            character=character, set_piece_counts=counts)).items():
                        vec[a] = vec.get(a, 0.0) + v
                return self.score(X0, S0, kappa, WE_level, vec)

            def is_filler(it):
                words = set(self._pool_cache.item_kws_tokens(it)[0])
                return (it.slot == "tools" and not words.isdisjoint(sets) and words.isdisjoint(needed)
                        and not any(self._vec(it.get_stats_for_skill(
                            skill=skill, location=location, activity=activity,
                            character=character)).values()))

            fillers = [sl for sl, it in gear.items()
                       if it is not None and sl.startswith("tool") and is_filler(it)]
            if not fillers:
                return gear
            best = score(gear)
            trial = dict(gear)
            for sl in fillers:
                trial[sl] = None
                r = score(trial)
                if r > best:
                    best, gear = r, dict(trial)
            LAST_SCORE[0] = best
            return gear

        def optimize(self, activity, character, skill=None, location=None, **k):
            self._below_floor = False
            self._score_args = None
            g = super().optimize(activity, character, skill=skill, location=location, **k)
            if g is not None and self._below_floor:
                LAST_SCORE[0] = None
                return None
            if g is not None and self._mode != "max" and self._score_args:
                g = self._drop_set_fillers(g, activity, character, skill, location)
            return g

    return _GatherXp


def exact_gather_xp_optimize(activity, character, target_items, *, fine=False,
                             alpha, beta, skill=None, location=None,
                             base_stats=None, pets=None, consumables=None,
                             input_item=None, node_budget=None, score_floor=None,
                             mitm_cache=None, _force_two_way=False):
    """Return {slot: Item|None} maximizing a gather leaf's linearized XP value
    (alpha*xp - beta*steps per item), or None.

    `mitm_cache` keeps the frontiers, which don't depend on alpha and beta, so
    share it only between calls that differ in nothing else."""
    from util.exact_target_rate_optimizer import (ExactTargetRateOptimizer,
                                                  ExactFineRateOptimizer)
    cls = _gather_xp_class(ExactFineRateOptimizer if fine else ExactTargetRateOptimizer)

    nonlocal_budget = [node_budget]

    def _run(mode):
        opt = cls(target_items, alpha=alpha, beta=beta, find_mode=mode)
        if nonlocal_budget[0]:
            opt.NODE_BUDGET = int(nonlocal_budget[0])
        opt.SCORE_FLOOR = (None if (opt._MITM_ENABLED and opt._MITM_VALIDATE)
                           else score_floor)
        LAST_SCORE[0] = None
        g = opt.optimize(activity, character, skill=skill, location=location,
                         base_stats=base_stats, pets=pets, consumables=consumables,
                         input_item=input_item, mitm_cache=mitm_cache)
        LAST_EXHAUSTED[0] = bool(getattr(opt, "last_run_budget_exhausted", False))
        return g

    # Finds never change top. A 'max' run (more finds better) that ends below
    # 0 is exact: no gear has top >= 0. If it ends >= 0, the best gear has
    # top >= 0, where fewer finds are better, so a 'min' run is exact.
    base_run = _run

    def _run(mode):
        # Out of node budget = not proven best: retry with a bigger budget.
        nb0 = node_budget or _NODE_BUDGET
        for mult in GATHER_BUDGET_STEPS:
            nonlocal_budget[0] = int(nb0 * mult)
            g = base_run(mode)
            if not LAST_EXHAUSTED[0]:
                return g
        return g

    if _force_two_way:
        return _run("two")
    if alpha <= 0:
        return _run("max")
    if score_floor is not None and score_floor >= 0:
        return _run("min")
    g = _run("max")
    if LAST_SCORE[0] is None or LAST_SCORE[0] < 0:
        return g
    return _run("min") or g
