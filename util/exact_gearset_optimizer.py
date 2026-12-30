"""Exact gearset optimizer ENGINE — category-agnostic branch-and-bound base.

Given an activity + character, picks the best OWNED gearset (gear/tool/ring/
neck/pet/consumable + input offset) for an objective, or returns None to signal
"fall back to greedy". NEVER raises (any error -> None).

This is the shared machinery extracted from the XP optimizer so other categories
(coins, chests, drops) can plug in a numerator without re-implementing the search.
Subclass ExactGearsetOptimizer and implement `numerator` + `numerator_bound`
(the per-objective value); everything else — the steps denominator, Pareto
pruning, tool-pool frontier, set meta-items, keyword/ring/token constraints,
best-first ordering (Point 4), WE-reserve bound (Point 1), capped-axis collapse
(Point 2) and the node-budget safety valve — is shared and objective-independent.

Axis model (class attributes, overridable):
  AXES      – all stat axes that affect the objective.
  AXIS_MAP  – game-stat-name -> axis.
  MAX_AXES  – axes where more is better (dominance >=).
  MIN_AXES  – axes where less is better (dominance <=).
  CAP_AXIS  – the axis clamped at `kappa` (work-efficiency); drives Point 2.

Exactness invariants (see .kiro/EXACT_OPTIMIZER_ENGINE_DESIGN.md): the steps
denominator uses a single ceil + fractional double-action (matches
activities.get_expected_drop_rate); numerator_bound MUST be an admissible upper
bound or the B&B will prune the optimum.
"""
import math
import operator
import itertools
import re
from collections import defaultdict
import util.walkscape_constants as wc
from util.item_utils import STEP_NOISE


class _It:
    __slots__ = ("id", "stats", "keywords", "tokens", "tb", "qty")
    def __init__(self, id, stats, keywords, tokens=frozenset(), tb=0.0, qty=1):
        self.id = id; self.stats = stats; self.keywords = keywords
        self.tokens = tokens; self.tb = tb; self.qty = qty


class _Headroom(dict):
    """{axis: saturation headroom} plus `box`, {axis: (lo, hi)} of what the base
    stats and the slots outside a group can add to it (None when the objective
    has no product factors)."""
    box = None


class _Meta:
    __slots__ = ("id", "slots", "stats", "keywords", "component_ids", "tb", "gain")
    def __init__(self, id, slots, stats, keywords, component_ids, tb=0.0, gain=None):
        self.id = id; self.slots = slots; self.stats = stats
        self.gain = stats if gain is None else gain  # stats beyond the pieces' own
        self.keywords = keywords; self.component_ids = component_ids; self.tb = tb


def _item_id(it):
    # Quality-aware id. Quality variants of the same base item SHARE a uuid
    # (e.g. "Gold ruby ring (Good)" and "(Excellent)" are both uuid 532971e1…)
    # but have distinct names (quality is a name suffix). Keying on uuid alone
    # collided them, so owned_qty and refs_single got overwritten: the Pareto
    # frontier used one quality's stat vector but resolved/equipped a different
    # quality instance (crafted items showed Normal though Good was owned), and
    # the dual-ring pair frontier couldn't tell Excellent from Good (blank ring
    # slot / worse ring picked). Combining uuid + name makes each quality a
    # distinct candidate: single slots let the better quality dominate (prune)
    # the worse, while rings keep both qualities available for pairing.
    base = getattr(it, "uuid", None) or getattr(it, "name", None) or str(id(it))
    name = getattr(it, "name", None)
    level = getattr(it, "level", None)
    if name and level is not None:
        return (base, name, level)  # one pet at two levels
    return (base, name) if name else base


_SCANS = {}
_NEG_INF = float("-inf")


def _dominance_src(ncoord, tails):
    """(quick, full): source for "k can dominate / dominates (s0, s1, ...)".

    The first `ncoord` entries of a dominance tuple compare one by one. The rest
    are the logs of the factors of each product the objective is made of, `tails`
    giving, per product, how many each factor has: its value at every corner of
    the range the unfilled slots can still add. A ratio of two such values is
    monotone in what gets added, so the smallest corner difference is the least a
    factor's log can favour k by in any completion, and k has the larger product
    in all of them when those sum to more than 0."""
    coords = [f"k[{j}] >= s{j}" for j in range(ncoord)]
    if not tails:
        full = " and ".join(coords) or "True"
        return full, full
    quick = list(coords); exact = list(coords); j = ncoord
    for g, group in enumerate(tails):
        mins = []; start = j
        for n in group:
            diffs = [f"k[{x}] - s{x}" for x in range(j, j + n)]
            if n == 2:
                mins.append(f"(p if (p := {diffs[0]}) < (q := {diffs[1]}) else q)")
            else:
                mins.append(f"min({', '.join(diffs)})")
            j += n
        total = f"(t{g} := {' + '.join(mins)})"
        # Without a clear lead, ask for every factor, so equal scores keep both.
        each = " and ".join(f"k[{x}] >= s{x}" for x in range(start, j))
        quick.append(f"{total} >= 0.0")
        exact.append(f"({total} > 1e-12 or (t{g} >= 0.0 and {each}))")
    return " and ".join(quick), " and ".join(exact)


def _tail_len(tails):
    return sum(map(sum, tails))


def _sum_key(ncoord, tails):
    """A sum over a dominance tuple that never ranks a state above one that
    dominates it (each factor enters with the same number of corners)."""
    counts = [n for group in tails for n in group]
    if all(n == 2 for n in counts):
        return math.fsum
    idx = list(range(ncoord)); j = ncoord
    for n in counts:
        idx += [j, j + n - 1]
        j += n
    pick = operator.itemgetter(*idx)
    return lambda dt: math.fsum(pick(dt))


def _unrolled_scan(ncoord, tails=()):
    """dominated(blocks, sdt): whether some dt in `blocks` (a list of
    [bmax, [dt, ...]]) dominates sdt. Generated once per shape so the
    comparisons are unrolled: several times faster in CPython than a loop or
    map() over the coordinates."""
    key = ("scan", ncoord, tails)
    fn = _SCANS.get(key)
    if fn is None:
        quick, full = _dominance_src(ncoord, tails)
        src = ("def dominated(blocks, sdt):\n"
               f"    ({''.join(f's{j}, ' for j in range(ncoord + _tail_len(tails)))}) = sdt\n"
               "    for k, bdts in blocks:\n"
               f"        if not ({quick}):\n"
               "            continue\n"
               "        for k in bdts:\n"
               f"            if {full}:\n"
               "                return True\n"
               "    return False\n")
        ns = {}
        exec(src, ns)
        fn = _SCANS[key] = ns["dominated"]
    return fn


def _unrolled_tree_scan(ncoord, tails=()):
    """tree_dominated(root, sdt): whether some dt in the KD bounding-box tree
    `root` dominates sdt. Each node is (box_max, left, right, leaf_dts)."""
    key = ("tree", ncoord, tails)
    fn = _SCANS.get(key)
    if fn is None:
        quick, full = _dominance_src(ncoord, tails)
        src = ("def tree_dominated(root, sdt):\n"
               f"    ({''.join(f's{j}, ' for j in range(ncoord + _tail_len(tails)))}) = sdt\n"
               "    k = root[0]\n"
               f"    if not ({quick}):\n"
               "        return False\n"
               "    stack = [root]\n"
               "    pop = stack.pop\n"
               "    append = stack.append\n"
               "    while stack:\n"
               "        _, left, right, leaf = pop()\n"
               "        if leaf is not None:\n"
               "            for k in leaf:\n"
               f"                if {full}:\n"
               "                    return True\n"
               "        else:\n"
               "            k = right[0]\n"
               f"            if {quick}:\n"
               "                append(right)\n"
               "            k = left[0]\n"
               f"            if {quick}:\n"
               "                append(left)\n"
               "    return False\n")
        ns = {}
        exec(src, ns)
        fn = _SCANS[key] = ns["tree_dominated"]
    return fn


def _build_dom_tree(dts, nd, leaf_size=32):
    """Build a KD bounding-box tree over dominance tuples for fast pruning."""
    rng = range(nd)

    def _build(sub):
        n = len(sub)
        if n <= leaf_size:
            bmax = tuple(max(d[j] for d in sub) for j in rng)
            return (bmax, None, None, sub)
        best_ax = -1
        best_spread = 0.0
        for ax in rng:
            vals = [d[ax] for d in sub]
            lo = min(vals)
            hi = max(vals)
            sp = hi - lo
            if sp > 1e-12:
                norm = sp / (abs(hi) + abs(lo) + 1e-9)
                if norm > best_spread:
                    best_spread = norm
                    best_ax = ax
        if best_ax < 0:
            bmax = tuple(max(d[j] for d in sub) for j in rng)
            return (bmax, None, None, sub)
        sub.sort(key=operator.itemgetter(best_ax))
        mid = n >> 1
        left = _build(sub[:mid])
        right = _build(sub[mid:])
        bmax = tuple(map(max, left[0], right[0]))
        return (bmax, left, right, None)

    return _build(list(dts))


def _unrolled_pair_dom(ncoord, tails=()):
    """dominates(k, sdt) for one pair, by the rule _unrolled_scan uses."""
    key = ("pair", ncoord, tails)
    fn = _SCANS.get(key)
    if fn is None:
        src = ("def dominates(k, sdt):\n"
               f"    ({''.join(f's{j}, ' for j in range(ncoord + _tail_len(tails)))}) = sdt\n"
               f"    return {_dominance_src(ncoord, tails)[1]}\n")
        ns = {}
        exec(src, ns)
        fn = _SCANS[key] = ns["dominates"]
    return fn


def _unrolled_pool_scan(ncoord, K, tails=()):
    """dominated(s, lst, lo): whether a tool-bundle state in `lst` dominates s
    (the rule _dom in pool_frontier states), scanning `lst` in order and stopping
    at the first state whose dt_sum is below `lo`. Unrolled like _unrolled_scan."""
    key = ("pool", ncoord, K, tails)
    fn = _SCANS.get(key)
    if fn is None:
        src = ("def dominated(s, lst, lo):\n"
               "    sdt = s[0]; sban = s[1]; ssz = s[2]; stb = s[6]\n"
               f"    ({''.join(f's{j}, ' for j in range(ncoord + _tail_len(tails)))}) = sdt\n"
               "    open_ = ssz < K\n"
               "    nsban = ~sban\n"
               "    for st in lst:\n"
               "        if st[7] < lo:\n"
               "            return False\n"
               "        if open_ and (st[2] > ssz or (st[1] & nsban)):\n"
               "            continue\n"
               "        k = st[0]\n"
               f"        if {_dominance_src(ncoord, tails)[1]}:\n"
               "            if st[6] < stb and k == sdt:\n"
               "                continue\n"
               "            return True\n"
               "    return False\n")
        ns = {"K": K}
        exec(src, ns)
        fn = _SCANS[key] = ns["dominated"]
    return fn


def _unrolled_pool_block_scan(ncoord, K, tails=()):
    """dominated(s, blocks, lo): blocked version of _unrolled_pool_scan where
    each block is (bmax_dt, first_sum, min_sz, and_ban, sub_list)."""
    key = ("pool_blk", ncoord, K, tails)
    fn = _SCANS.get(key)
    if fn is None:
        quick, full = _dominance_src(ncoord, tails)
        src = ("def dominated(s, blocks, lo):\n"
               "    sdt = s[0]; sban = s[1]; ssz = s[2]; stb = s[6]\n"
               f"    ({''.join(f's{j}, ' for j in range(ncoord + _tail_len(tails)))}) = sdt\n"
               "    open_ = ssz < K\n"
               "    nsban = ~sban\n"
               "    for k, fsum, min_sz, and_ban, sub in blocks:\n"
               "        if fsum < lo:\n"
               "            return False\n"
               "        if open_ and (min_sz > ssz or (and_ban & nsban)):\n"
               "            continue\n"
               f"        if not ({quick}):\n"
               "            continue\n"
               "        for st in sub:\n"
               "            if st[7] < lo:\n"
               "                return False\n"
               "            if open_ and (st[2] > ssz or (st[1] & nsban)):\n"
               "                continue\n"
               "            k = st[0]\n"
               f"            if {full}:\n"
               "                if st[6] < stb and k == sdt:\n"
               "                    continue\n"
               "                return True\n"
               "    return False\n")
        ns = {"K": K}
        exec(src, ns)
        fn = _SCANS[key] = ns["dominated"]
    return fn


def _unrolled_dt_maker(max_idxs, min_idxs, kw_idxs, has_caps, logs=(), consts=None):
    """Build an unrolled make_dt(vt, kwt, caps) function for this axis/kw layout.
    `logs` are expressions of vt and the names in `consts` whose logs end the tuple."""
    names = tuple(sorted(consts or ()))
    key = ("dt", max_idxs, min_idxs, kw_idxs, has_caps, logs, names)
    make = _SCANS.get(key)
    if make is None:
        parts = []
        if has_caps:
            for p, ax in enumerate(max_idxs):
                parts.append(f"(vt[{ax}] if caps[{p}] is None or vt[{ax}] <= caps[{p}] else caps[{p}])")
        else:
            for ax in max_idxs:
                parts.append(f"vt[{ax}]")
        for ax in min_idxs:
            parts.append(f"-vt[{ax}]")
        for j in kw_idxs:
            parts.append(f"kwt[{j}]")
        for e in logs:
            parts.append(f"(log(x) if (x := {e}) > 1e-30 else {math.log(1e-30)!r})")
        body = "(" + ", ".join(parts) + ("," if len(parts) == 1 else "") + ")"
        src = (f"def make({', '.join(names)}):\n"
               f"    def make_dt(vt, kwt, caps):\n        return {body}\n    return make_dt\n")
        ns = {"log": math.log}
        exec(src, ns)
        make = _SCANS[key] = ns["make"]
    return make(**(consts or {}))


def _unrolled_vec_add(nax):
    """Build an unrolled vec_add(a, b) for tuples of length `nax`."""
    key = ("vadd", nax)
    fn = _SCANS.get(key)
    if fn is None:
        parts = [f"a[{j}] + b[{j}]" for j in range(nax)]
        body = "(" + ", ".join(parts) + ("," if nax == 1 else "") + ")"
        src = f"def vec_add(a, b):\n    return {body}\n"
        ns = {}
        exec(src, ns)
        fn = _SCANS[key] = ns["vec_add"]
    return fn


_OBJECTIVES = {}
_STEPS_BODY = """
eff = WE_level + W
if eff > kappa:
    eff = kappa
stp = ceil((S0 / (1.0 + eff)) * (1.0 + S_pct) + S_add - STEP_NOISE)
if stp < step_floor:
    stp = step_floor
st = stp / (1.0 + (1.0 if B > 1.0 else B))
"""


def inline_objective(axes, body, consts):
    """Build a _combine_objective result from `body`, statements that set `r`
    from variables named after the axes plus `consts`, with every function call
    the generic version makes per score written out inline."""
    names = tuple(sorted(consts))
    key = (axes, body, names)
    make = _OBJECTIVES.get(key)
    if make is None:
        def block(pad, expr):
            lines = [f"{a} = {expr.format(j=j, a=a)}" for j, a in enumerate(axes)]
            return "".join(" " * pad + ln + "\n" for ln in lines + body.strip().split("\n"))
        src = (f"def make({', '.join(names + ('s0v',))}):\n"
               + "".join(f"    s_{a} = s0v[{j}]\n" for j, a in enumerate(axes))
               + "    def pair_ub(a, b):\n" + block(8, "s_{a} + a[{j}] + b[{j}]")
               + "        return r\n"
               + "    def gear(gv):\n"
               + "".join(f"        g_{a} = s_{a} + gv[{j}]\n" for j, a in enumerate(axes))
               + "        def block_ub(b):\n" + block(12, "g_{a} + b[{j}]")
               + "            return r\n"
               + "        def scores(avs):\n            out = []\n            for b in avs:\n"
               + block(16, "g_{a} + b[{j}]")
               + "                out.append(r)\n            return out\n"
               + "        def scan_hits(items, thresh):\n            hits = None\n"
               + "            for x in items:\n                b = x[0]\n"
               + block(16, "g_{a} + b[{j}]")
               + "                if r >= thresh:\n                    if hits is None:\n"
               + "                        hits = [(x, r)]\n                    else:\n"
               + "                        hits.append((x, r))\n            return hits\n"
               + "        scores._scan_hits = scan_hits\n"
               + "        return block_ub, scores\n    return pair_ub, gear\n")
        ns = {"ceil": math.ceil, "STEP_NOISE": STEP_NOISE}
        exec(src, ns)
        make = _OBJECTIVES[key] = ns["make"]
    return make


def _canon_activity(a):
    """An activity's name in the form gated_stats keys use."""
    return str(a if isinstance(a, str) else getattr(a, "name", a)).lower().replace(" ", "_").replace("'", "")


class ExactPoolCache:
    """Reusable per-character inventory, keyword/token, and (skill, location)
    item-stat cache shared across exact solves in one run (e.g. a goals report).
    Never holds set-piece-dependent stats (exact make()/prepare() evaluate items
    with no set_piece_counts)."""

    def __init__(self, character):
        self.character = character
        self._excluded_kw = frozenset(
            str(x).lower() for x in getattr(wc, "EXCLUDED_TOOL_KEYWORDS", set())
        )
        from util.optimization_utils import filter_items_by_quality
        self._tool_sets = None

        by_slot = defaultdict(list)
        owned_qty = {}
        for it, qty in character.items.items():
            if not qty or not hasattr(it, "get_stats_for_skill"):
                continue
            slot = getattr(it, "slot", None)
            if slot is None:
                continue
            if hasattr(it, "is_unlocked"):
                try:
                    if not it.is_unlocked(character, ignore_gear_requirements=True):
                        continue
                except Exception:
                    pass
            owned_qty[_item_id(it)] = qty
            by_slot[slot].append(it)

        # Keep only the highest quality per base item for single-occupancy slots
        # (gear / tools). Lower qualities are strictly dominated and only bloat
        # the pool — and after the quality-aware _item_id change they're distinct
        # candidates, so without this the tool pool could fill slots with several
        # qualities of the SAME base tool (Normal+Good+Great+Perfect Wanderlust
        # walking stick). filter_items_by_quality keeps the top 2 for rings (dual
        # ring slots), preserving the excellent+good ring-pairing fix.
        for sl in list(by_slot.keys()):
            by_slot[sl] = filter_items_by_quality(by_slot[sl], keep_highest_only=True)

        self.by_slot = dict(by_slot)
        self.owned_qty = owned_qty
        self._kw_tok_cache = {}
        self._item_stats_by_ctx = {}  # (skill, loc_key, act_key) -> (location, {id(it): stats})
        self._coll_stats_by_ctx = {}  # (skill, loc_key, None) -> (location, tuple(coll_stats))
        self._coll_total_by_ctx = {}  # (skill, loc_key, None) -> (location, {stat: total})
        self._axes_by_ctx = {}        # (skill, loc_key, act_key) -> (location, all_keys, if_axes)
        self._drop_probe_cache = {}   # (id(activity), loc_key, sd_key) -> (activity, location, rates)
        self.solutions = {}           # _solution_key -> (gearset, key objects)

        owned = itertools.chain(character.items, getattr(character, "collectibles", None) or ())
        self._activity_gated_names = frozenset(
            _canon_activity(k) for it in owned
            for k in (getattr(it, "gated_stats", None) or {}).get("activity") or ())

    def tool_sets(self):
        """{set name: (items whose bonus grows with it, how many different tools
        count towards it)}. A set's count is the number of different worn items
        with its name as a keyword, so for these sets the boosted items don't
        count themselves."""
        if self._tool_sets is None:
            out = {}
            for lst in self.by_slot.values():
                for it in lst:
                    for name in (getattr(it, "gated_stats", None) or {}).get("set_pieces") or ():
                        name = str(name).lower()
                        if name not in self.item_kws_tokens(it)[0]:
                            out.setdefault(name, []).append(it)
            self._tool_sets = {
                name: (pieces, len({t.uuid for t in self.by_slot.get("tools", ())
                                    if name in self.item_kws_tokens(t)[0]}))
                for name, pieces in out.items()}
        return self._tool_sets

    def item_kws_tokens(self, it):
        iid = id(it)
        hit = self._kw_tok_cache.get(iid)
        if hit is None:
            # Items that COUNT AS a keyword (e.g. Bubble berries counts as diving
            # gear underwater) satisfy keyword-count reqs too. (private fix)
            _kw_src = (list(getattr(it, "keywords", []) or ())
                       + list(getattr(it, "counts_as_keywords", []) or ()))
            kws = tuple(str(k).lower() for k in _kw_src)
            toks = frozenset(kw for kw in kws if kw not in self._excluded_kw)
            hit = (kws, toks)
            self._kw_tok_cache[iid] = hit
        return hit

    def _ctx_key(self, skill, location, activity=None):
        loc_key = location if (location is None or isinstance(location, str)) else id(location)
        act_key = None
        if activity and self._activity_gated_names:
            canon = _canon_activity(activity)
            if canon in self._activity_gated_names:
                act_key = canon
        return (str(skill).lower(), loc_key, act_key)

    def item_stats_map(self, skill, location, activity=None):
        """Return a mutable per-(skill, location, activity) {id(item): stats} dict,
        populated lazily on demand so solves only resolve items they inspect."""
        key = self._ctx_key(skill, location, activity)
        entry = self._item_stats_by_ctx.get(key)
        if entry is not None and (entry[0] is location or entry[0] == location):
            return entry[1]
        mp = {}
        self._item_stats_by_ctx[key] = (location, mp)
        return mp

    def collectible_stats(self, skill, location):
        key = self._ctx_key(skill, location)
        entry = self._coll_stats_by_ctx.get(key)
        if entry is not None and (entry[0] is location or entry[0] == location):
            return entry[1]
        coll_stats = []
        character = self.character
        for col in (getattr(character, "collectibles", None) or ()):
            if not hasattr(col, "get_stats_for_skill"):
                continue
            try:
                coll_stats.append(col.get_stats_for_skill(skill, location=location, character=character))
            except Exception:
                continue
        res = tuple(coll_stats)
        self._coll_stats_by_ctx[key] = (location, res)
        return res

    def collectible_total_stats(self, skill, location):
        key = self._ctx_key(skill, location)
        entry = self._coll_total_by_ctx.get(key)
        if entry is not None and (entry[0] is location or entry[0] == location):
            return entry[1]
        tot = {}
        for cst in self.collectible_stats(skill, location):
            for k, v in cst.items():
                try:
                    fv = float(v)
                except (TypeError, ValueError):
                    continue
                if fv:
                    tot[k] = tot.get(k, 0.0) + fv
        self._coll_total_by_ctx[key] = (location, tot)
        return tot

    def drop_rate_probe(self, activity, location, sd):
        def rates():
            return activity.get_expected_drop_rate(
                sd, location=location, target_item=None, character=self.character,
                include_collectibles_from_character=False)
        if len(sd) > 2:
            return rates()
        loc_key = location if (location is None or isinstance(location, str)) else id(location)
        key = (id(activity), loc_key, tuple(sorted(sd.items())))
        entry = self._drop_probe_cache.get(key)
        if entry is not None and entry[0] is activity and (entry[1] is location or entry[1] == location):
            return entry[2]
        res = rates()
        if len(self._drop_probe_cache) >= 256:
            self._drop_probe_cache.clear()
        self._drop_probe_cache[key] = (activity, location, res)
        return res

    def stat_keys(self, skill, location, activity=None, extra_items=()):
        """Return (all_keys, if_axes): every stat key, and the sorted
        ItemFindingCategory keys, of every item and collectible the character
        has, candidate or not, plus those of extra_items (pets/consumables)."""
        key = self._ctx_key(skill, location, activity)
        entry = self._axes_by_ctx.get(key)
        if entry is not None and (entry[0] is location or entry[0] == location):
            all_keys, if_axes = entry[1], entry[2]
        else:
            item_stats = self.item_stats_map(skill, location, activity)
            character = self.character
            keys = set()
            for it in character.items:
                if not hasattr(it, "get_stats_for_skill"):
                    continue
                st = item_stats.get(id(it))
                if st is None:
                    try:
                        st = it.get_stats_for_skill(skill=skill, location=location, activity=activity, character=character)
                    except Exception:
                        continue
                    item_stats[id(it)] = st
                keys.update(st)
            for col in (getattr(character, "collectibles", None) or ()):
                if not hasattr(col, "get_stats_for_skill"):
                    continue
                try:
                    keys.update(col.get_stats_for_skill(
                        skill=skill, location=location, activity=activity, character=character))
                except Exception:
                    continue
            all_keys = frozenset(keys)
            if_axes = tuple(sorted(k for k in keys if k.startswith("ItemFindingCategory.")))
            self._axes_by_ctx[key] = (location, all_keys, if_axes)

        extra = set()
        for it in extra_items:
            try:
                extra.update(it.get_stats_for_skill(
                    skill=skill, location=location, activity=activity, character=self.character))
            except Exception:
                continue
        if extra <= all_keys:
            return all_keys, if_axes
        all_keys = all_keys | extra
        return all_keys, tuple(sorted(k for k in all_keys if k.startswith("ItemFindingCategory.")))


class ExactGearsetOptimizer:
    # ── axis model (XP-standard defaults; a numerator subclass may extend) ──
    AXES = ("A_xp", "P_xp", "W", "S_add", "S_pct", "B")
    AXIS_MAP = {"bonus_xp_add": "A_xp", "bonus_xp_percent": "P_xp", "work_efficiency": "W",
                "steps_add": "S_add", "steps_percent": "S_pct", "double_action": "B"}
    MAX_AXES = ("A_xp", "P_xp", "W", "B")   # more is better
    MIN_AXES = ("S_add", "S_pct")           # less is better
    CAP_AXIS = "W"                          # clamped at kappa (work-efficiency)
    SINGLE = ["head", "cape", "back", "chest", "primary", "secondary",
              "hands", "legs", "neck", "feet"]

    # Step floor: activities and crafting BOTH floor at 10 (game rule: no action
    # costs fewer than 10 steps). Per-solve override via attribute on the
    # activity/adapter (step_floor). Default matches both.
    STEP_FLOOR = 10
    _pets = _consumables = ()
    _fixed_stats = ({}, None)
    _tool_set_counts = {}
    _share_caps = False

    # Safety valve: hard cap on B&B nodes per activity. Best-first ordering finds
    # a near-optimal incumbent fast, so past this budget we keep that incumbent
    # instead of wedging the worker until the 120s watchdog. Deterministic.
    NODE_BUDGET = 5_000_000

    # Fast (greedy-seed) mode. When True, the B&B stops the instant it reaches
    # its FIRST complete feasible leaf and returns that gearset. Because the
    # descent is best-first (each slot's items are sorted by marginal score and
    # the empty pick is explored last), that first leaf IS the greedy per-slot
    # pick — the same seed a warm-started exact run would start from. It skips
    # the millions of bound-prune nodes that make a large-inventory solve take
    # tens of seconds, trading proof-optimality for ~immediate return. Off by
    # default; only the "Fast (greedy)" toggle flips it, so the exact path is
    # byte-identical when off (equivalence-gated).
    GREEDY_SEED_ONLY = False

    # Dinkelbach fractional-programming mode (experimental). When USE_DINKELBACH
    # is True, the ratio score = num/steps is maximized via a sequence of
    # linearized subproblems max(num - lambda*steps); the outer loop raises
    # lambda to the achieved ratio until the subproblem max is <= 0 (optimality
    # certificate). Reuses the same B&B for each subproblem — only the leaf value
    # and bound switch from ratio to (num - lambda*steps).
    USE_DINKELBACH = False
    DINKELBACH_MAX_ITERS = 15
    DINKELBACH_EPS = 1e-9

    # Permutation-symmetry breaking for interchangeable identical-pool slots.
    # ring1/ring2 draw from the SAME ring frontier, so [A,B] and [B,A] reach an
    # identical state (same accumulated stats, keywords, tokens, used-set) yet
    # are explored as two distinct interior subtrees — a pure 2! blow-up. We
    # force a canonical order (filled ring in the earlier slot; later slot's
    # id-rank >= earlier slot's), which provably preserves the optimum (swapping
    # two rings changes nothing) while cutting the redundant branching. Toggle
    # off only to measure the node reduction.
    DEDUP_RING_ORDER = True
    PAIR_SLOTS = (("ring1", "ring2"),)

    # Slot visitation order is a PURE pruning heuristic — it never changes the
    # optimum (any order explores the same space), only how fast the bound
    # prunes. Strategies:
    #   "constrained" (default) – excl slots, then most-keyword-supplying, then
    #                             smallest domain (CSP most-constrained-first).
    #   "tools_first"           – tools+rings first (saturate WE early so the
    #                             rest runs on the collapsed cand_capped frontier).
    #   "tools_last"            – tools+rings last.
    #   "we_first"              – highest max work-efficiency slot first (direct
    #                             cap-saturation heuristic).
    #   "impact_first"          – highest best-single-item score slot first.
    SLOT_ORDER_STRATEGY = "constrained"
    _ORDER_STRATEGIES = ("constrained", "tools_first", "tools_last", "we_first", "impact_first")

    def __init__(self):
        self.last_run_budget_exhausted = False
        self.last_run_diag = None    # per-run diagnostics (Dinkelbach iters/nodes)
        self._last_opt_nodes = 0
        self.debug = False          # per-call [EXACT_DBG] logging
        self.debug_slot = "legs"
        # ── plateau-dump diagnostic (OFF by default) ──────────────────────
        # When _DUMP_PLATEAU is True and the activity name contains
        # _PLATEAU_TARGET, the ratio B&B records every near-optimal complete
        # gearset (score within _PLATEAU_REL_EPS of the running best) plus its
        # 6-axis vector, so we can inspect whether the near-optimal plateau is
        # Pareto-incomparable (dominance cuts moot -> ε-termination is the
        # lever) or has exploitable structure. Throwaway instrumentation; the
        # flag stays False in normal runs.
        self._DUMP_PLATEAU = False
        self._PLATEAU_TARGET = ""            # lower-case substring of activity name
        self._PLATEAU_OUT = "/tmp/plateau_dump.json"
        self._PLATEAU_REL_EPS = 0.01         # "near-optimal" = within 1% of best
        self._PLATEAU_CAP = 4000             # in-memory cap before compaction
        self._cur_activity_name = ""
        self._dump_active = False
        self._plateau_dump = []
        self._plateau_seen = 0
        self._plateau_hits = 0
        # Per-group Pareto-frontier size diagnostic (MITM viability probe). OFF
        # by default; the XP module turns it on. Only runs inside _run, which
        # only executes for exact-allowlisted sessions -> auto session-gated.
        self._GROUP_FRONTIER_DIAG = False
        # MITM prototype (no-req, no-meta only). Runs MITM + B&B side-by-side and
        # logs [MITM] r/time/match. OFF by default; XP module turns it on.
        self._MITM_ENABLED = False

    # ── objective hooks (OVERRIDE per category) ────────────────────────────
    def prepare(self, activity, character, skill, location, X0, S0, kappa, WE_level):
        """Optional per-activity precompute hook (e.g. coin-value coefficients).
        Called once in _run after the activity params are resolved, before the
        search. Default: no-op (XP needs nothing per-activity)."""
        pass

    def _objective_key(self):
        """Hashable form of the prepared objective, equal for objectives that
        rank every gearset the same way, or None when solves can't be shared."""
        return None

    def _solution_key(self, activity, skill, location, base_stats, pets, consumables, input_item):
        """(key, objects whose ids the key uses), or (None, None)."""
        obj = self._objective_key()
        if (obj is None or self._frontier_cache is not None or getattr(self, "PINNED", None)
                or getattr(self, "_ESTIMATE_ONLY", False)):
            return None, None
        pets = tuple(pets or ()); consumables = tuple(consumables or ())
        refs = (activity, location, input_item, pets, consumables)
        return (obj, id(activity), id(location), id(input_item), tuple(map(id, pets)),
                tuple(map(id, consumables)), str(skill).lower(),
                tuple(sorted((base_stats or {}).items())), bool(self.GREEDY_SEED_ONLY)), refs

    def _saturation_caps(self, kappa, base_axis):
        """{axis: objective upper-cap C_a} for the MAX axes that UPPER-SATURATE,
        used to compute the per-solve tool-frontier headroom (fc-preopt Step 2).
        Base objective: only the CAP_AXIS (work efficiency), saturating at kappa.
        Subclasses whose objective clamps other axes (e.g. craft steps: DR at
        1.0, NMC at 0.99, QO at its qp=1 threshold) OVERRIDE this to add them.
        `base_axis` is the resolved fixed base vector (service+level+collectibles
        +input) in case a subclass needs it to derive a cap (e.g. QO_sat)."""
        return {self.CAP_AXIS: float(kappa)}

    def numerator(self, X0, s):
        """Value per action for the accumulated stat vector s (X0 = base)."""
        raise NotImplementedError

    def numerator_bound(self, X0, s, R):
        """Admissible UPPER bound on the numerator over remaining slots.
        R is the per-axis suffix reserve dict at the current slot index."""
        raise NotImplementedError

    def _product_factors(self):
        """[(expression, axes)] when score = product of the expressions (each
        written with its axes' names, above 0 and nondecreasing in them) * g,
        with g nondecreasing in the other MAX axes and nonincreasing in the MIN
        axes; else None. Plus the constants the expressions use."""
        return None, {}

    def _factor_groups(self):
        """[[(expression, axes)], ...], like _product_factors, for a score that is
        nondecreasing in each of several products, plus the constants. A factor
        may also be nonincreasing in its axes, when those are MIN axes."""
        factors, consts = self._product_factors()
        return ([factors] if factors else []), consts

    def _dominance_axes(self, box):
        """(MAX axes, MIN axes compared one by one, corner counts, make_dt options)."""
        groups, consts = self._factor_groups() if box is not None else ((), {})
        if not groups:
            return self.MAX_AXES, self.MIN_AXES, (), {}
        gkey = ("dom", self.AXES, self.MAX_AXES, self.MIN_AXES,
                tuple(tuple(g) for g in groups))
        spec = _SCANS.get(gkey)
        if spec is None:
            logs = []
            used = set()
            for expr, axes in itertools.chain(*groups):
                used.update(axes)
                for corner in itertools.product(("lo", "hi"), repeat=len(axes)):
                    sub = {a: f"(vt[{self.AXES.index(a)}] + {end}_{a})"
                           for a, end in zip(axes, corner)}
                    logs.append(re.sub(r"[A-Za-z_]\w*", lambda m: sub.get(m[0], m[0]), expr))
            spec = (
                tuple(a for a in self.MAX_AXES if a not in used),
                tuple(a for a in self.MIN_AXES if a not in used),
                tuple(tuple(2 ** len(axes) for _, axes in g) for g in groups),
                tuple(used),
                tuple(logs),
            )
            _SCANS[gkey] = spec
        rem_max, rem_min, tails, used_axes, logs = spec
        c = dict(consts)
        for a in used_axes:
            c[f"lo_{a}"], c[f"hi_{a}"] = box[a]
        return rem_max, rem_min, tails, {"logs": logs, "consts": c}

    def _axis_box(self, slot_lists, metas, picks=()):
        """{axis: (lo, hi)} over one optional pick per slot list and any set
        metas; `picks` lists (items, how many can be picked)."""
        box = {}
        for a in self.AXES:
            lo = hi = 0.0
            for items in slot_lists:
                vals = [it.stats.get(a, 0.0) for it in items]
                lo += min(min(vals, default=0.0), 0.0)
                hi += max(max(vals, default=0.0), 0.0)
            for items, n in picks:
                vals = sorted(it.stats.get(a, 0.0) for it in items)
                lo += sum(v for v in vals[:n] if v < 0.0)
                hi += sum(v for v in vals[-n:] if v > 0.0) if n else 0.0
            for m in metas:
                v = m.stats.get(a, 0.0)
                if v < 0.0:
                    lo += v
                g = m.gain.get(a, 0.0)
                if g > 0.0:
                    hi += g
            box[a] = (lo, hi)
        return box

    # ── shared steps denominator (identical across categories) ─────────────
    def steps(self, S0, kappa, WE_level, s):
        eff = min(WE_level + s[self.CAP_AXIS], kappa)
        base = S0 / (1.0 + eff)
        st = max(math.ceil(base * (1.0 + s["S_pct"]) + s["S_add"] - STEP_NOISE), self.STEP_FLOOR)
        # Double action reduces EXPECTED steps fractionally (no ceil) — matches
        # activities.get_expected_drop_rate. A second ceil rounds small DA away.
        return st / (1.0 + min(s["B"], 1.0))  # DA caps at 100% (1.0)

    def steps_lower_bound(self, S0, kappa, WE_level, s, R):
        # Point 1: cap achievable CAP_AXIS at the tightest reachable value
        # (level + gear + suffix reserve, clamped) instead of pinning at kappa,
        # so sub-cap branches get a much tighter (still admissible) bound.
        eff = min(WE_level + s[self.CAP_AXIS] + R[self.CAP_AXIS], kappa)
        b = S0 / (1.0 + eff)
        st = max(math.ceil(b * (1.0 + s["S_pct"] + R["S_pct"]) + s["S_add"] + R["S_add"] - STEP_NOISE), self.STEP_FLOOR)
        return st / (1.0 + min(s["B"] + R["B"], 1.0))  # DA caps at 100% (admissible: capped <= reserve sum)

    def score(self, X0, S0, kappa, WE_level, s):
        return self.numerator(X0, s) / self.steps(S0, kappa, WE_level, s)

    def bound_value(self, X0, S0, kappa, WE_level, s, R):
        return self.numerator_bound(X0, s, R) / self.steps_lower_bound(S0, kappa, WE_level, s, R)

    # ── helpers ─────────────────────────────────────────────────────────────
    def _vec(self, stats):
        v = {ax: float(stats[k]) for k, ax in self.AXIS_MAP.items() if k in stats}
        # One-time activities: DA never averages out over a single action, so
        # get_expected_drop_rate zeroes it. Mirror that here so B (double_action)
        # doesn't wrongly reduce the modeled steps and over-value DA gear.
        if getattr(self, "_one_time", False):
            v["B"] = 0.0
        return v

    @staticmethod
    def _rel(v):
        return any(abs(x) > 1e-12 for x in v.values())

    def _dom(self, A, B, reqs, ignore_w=False):
        # ignore_w: past the CAP_AXIS cap, extra CAP_AXIS is free, so it stops
        # being a domination axis (collapses items differing only in it).
        ga = A.stats.get; gb = B.stats.get
        for a in self.MAX_AXES:
            if ignore_w and a == self.CAP_AXIS:
                continue
            if ga(a, 0) < gb(a, 0):
                return False
        for a in self.MIN_AXES:
            if ga(a, 0) > gb(a, 0):
                return False
        if any(A.keywords.count(k) < B.keywords.count(k) for k in reqs):
            return False
        if not A.tokens <= B.tokens:
            return False
        # Secondary tie-break ONLY on exact ties across every axis (skip
        # CAP_AXIS when ignore_w). Keeps the frontier small — a full tb
        # dimension blows up the B&B.
        eq = all(ga(a, 0) == gb(a, 0) for a in self.AXES
                 if not (ignore_w and a == self.CAP_AXIS))
        if eq and A.tb < B.tb:
            return False
        return True

    def _prune(self, items, reqs, ignore_w=False):
        kept = []
        for it in items:
            if any(self._dom(k, it, reqs, ignore_w) for k in kept):
                continue
            kept = [k for k in kept if not self._dom(it, k, reqs, ignore_w)]
            kept.append(it)
        return kept

    def _prune_tool_candidates(self, tools, refs_single, reqs, excluded_kw, set_names):
        """Exact pre-frontier pruning of the tool pool (runs before
        pool_frontier). Three passes, each provably exact — every removed tool
        can never appear in an optimal bundle:

          #1 Relaxed mutual-exclusion dominance. A prunes B when A >= B on every
             scored axis, A covers B's required keywords, A and B share a banned
             token (so at most one is ever worn -> pruning the loser is safe),
             and A's EXTRA tokens are non-required, non-set, and appear only on
             tools that also conflict with B (so A's extra bans can't cost a
             companion B could have kept). Gated on mutual exclusion, so tools
             that CAN coexist (e.g. skydiscs -- 'skydisc' is excluded from
             tokens) are never pruned. Collapses interchangeable fishing tools
             (rod/net/spear/cage all share 'fishing tool') to the single best,
             and Wintry pan over Gold pan (both tokens {gold pan}).

          #2 Drop net-harmful tools. A tool with no beneficial objective stat
             (nothing positive on a MAX axis and nothing negative on a MIN
             axis — e.g. only -WE + bonus-XP) can only hurt the objective, so
             drop it unless it provides a required keyword or is a set piece.

          #3 Required-keyword conflict cull. For each required keyword, take the
             intersection of the full keyword lists of ALL its providers; any
             banned keyword in that intersection is guaranteed to be in every
             valid bundle's ban set (a provider is mandatory), so any tool that
             shares it and provides NO required keyword can never be worn — cull
             it. Tools providing some required keyword are never culled (they
             may be needed for that role).
        """
        if not tools:
            return tools
        from collections import defaultdict

        def full_kws(it):
            raw = refs_single.get(it.id)
            return frozenset(str(k).lower() for k in (getattr(raw, "keywords", []) or []))

        MAXA = self.MAX_AXES; MINA = self.MIN_AXES; AXES = self.AXES

        # #1 — relaxed mutual-exclusion dominance. Precompute token -> bearers so
        # a dominator's EXTRA tokens can be verified to only ban B-incompatible
        # tools.
        _bearers = defaultdict(list)
        for it in tools:
            for t in it.tokens:
                _bearers[t].append(it)

        def _conflict(a, b):
            return bool(a.tokens & b.tokens)

        def _dom_tool(A, B):
            # Prune B iff A dominates it AND they mutually exclude (share a
            # banned token). Exact: tools that can coexist are never pruned.
            if not _conflict(A, B):
                return False
            ga = A.stats.get; gb = B.stats.get
            for a in MAXA:
                if ga(a, 0.) < gb(a, 0.):
                    return False
            for a in MINA:
                if ga(a, 0.) > gb(a, 0.):
                    return False
            if any(A.keywords.count(k) < B.keywords.count(k) for k in reqs):
                return False
            # A's extra tokens must be harmless relative to B: non-required,
            # non-set, and every pool tool bearing them also conflicts with B
            # (so banning them removes only tools that can't coexist with B).
            for t in (A.tokens - B.tokens):
                if t in reqs or t in set_names:
                    return False
                if any(not _conflict(Z, B) for Z in _bearers.get(t, ())):
                    return False
            if all(ga(a, 0.) == gb(a, 0.) for a in AXES) and A.tb < B.tb:
                return False   # exact tie -> keep the higher-tb one
            return True

        kept = []
        for i, B in enumerate(tools):
            dominated = False
            for j, A in enumerate(tools):
                if i == j:
                    continue
                if _dom_tool(A, B):
                    if j > i and _dom_tool(B, A):   # equal pair: keep earlier index
                        continue
                    dominated = True
                    break
            if not dominated:
                kept.append(B)
        tools = kept

        # #2 — drop net-harmful tools (no beneficial axis, no keyword, no set)
        MAXA = self.MAX_AXES; MINA = self.MIN_AXES
        kept = []
        for it in tools:
            beneficial = (any(it.stats.get(a, 0.0) > 0 for a in MAXA)
                          or any(it.stats.get(a, 0.0) < 0 for a in MINA))
            if beneficial or it.keywords or (full_kws(it) & set_names):
                kept.append(it)
        tools = kept

        # #3 — required-keyword conflict cull
        for rk in reqs:
            providers = [it for it in tools if rk in it.keywords]
            if not providers:
                continue
            inter = set(full_kws(providers[0]))
            for it in providers[1:]:
                inter &= full_kws(it)
            guaranteed_banned = {k for k in inter if k not in excluded_kw}
            if not guaranteed_banned:
                continue
            tools = [it for it in tools
                     if it.keywords or not (it.tokens & guaranteed_banned)]
        return tools

    # ── core branch-and-bound ────────────────────────────────────────────────
    def _optimize(self, slots, metas, X0, S0, kappa, WE_level, reqs, excl, base_stats, lambda_val=None):
        AXES = self.AXES
        order = list(slots)
        _strat = getattr(self, "SLOT_ORDER_STRATEGY", "constrained")
        _tool_ring = {"tools", "ring1", "ring2"}

        def key(sn):
            cands = slots[sn]
            sup = sum(1 for k in reqs if any(it.keywords.count(k) > 0 for it in cands))
            n_c = len(cands)
            base = (0 if sn in excl else 1, -sup, n_c)   # the default tie-breakers
            if _strat == "tools_first":
                return (0 if sn in _tool_ring else 1,) + base
            if _strat == "tools_last":
                return (1 if sn in _tool_ring else 0,) + base
            if _strat == "we_first":
                mx = max([it.stats.get(self.CAP_AXIS, 0.) for it in cands], default=0.)
                return (-round(mx, 6),) + base
            if _strat == "impact_first":
                ms = max([self.score(X0, S0, kappa, WE_level,
                                     {a: it.stats.get(a, 0.) for a in AXES}) for it in cands],
                         default=0.)
                return (-round(ms, 6),) + base
            return base                                   # "constrained" (unchanged default)
        order.sort(key=key)
        idx_of = {sn: i for i, sn in enumerate(order)}
        n = len(order); cand = [slots[sn] for sn in order]

        # Point 4: best-first per-slot ordering -> strong incumbent on the first
        # descent -> bound() prunes almost everything after. Order-only.
        def _item_score(it):
            return self.score(X0, S0, kappa, WE_level, {a: it.stats.get(a, 0.) for a in AXES})
        for _c in cand:
            _c.sort(key=_item_score, reverse=True)
        # Point 2: W-ignoring frontier used once the CAP_AXIS cap is hit.
        cand_capped = [self._prune(list(c), reqs, ignore_w=True) for c in cand]
        for _c in cand_capped:
            _c.sort(key=_item_score, reverse=True)

        metas_at = [[] for _ in range(n)]
        meta_idxs = {}
        for m in metas:
            idxs = [idx_of[sn] for sn in m.slots]; mask = 0
            for i in idxs:
                mask |= (1 << i)
            metas_at[min(idxs)].append((m, mask))
            meta_idxs[m.id] = idxs

        # Suffix reserves per axis (max for MAX_AXES, min for MIN_AXES) + keywords.
        # Multi-slot set metas fill ALL their constituent slots (each j >= min(idxs)),
        # so they can only contribute their EXCESS above the sum of those slots'
        # individual reserves — avoiding 2x double-counting in the B&B upper bound.
        slot_max = [{a: max([o.stats.get(a, 0.) for o in cand[i]] + [0.]) for a in self.MAX_AXES}
                    for i in range(n)]
        slot_min = [{a: min([o.stats.get(a, 0.) for o in cand[i]] + [0.]) for a in self.MIN_AXES}
                    for i in range(n)]
        slot_kw = [{k: max([o.keywords.count(k) for o in cand[i]] + [0]) for k in reqs}
                   for i in range(n)]

        R = {a: [0.] * (n + 1) for a in AXES}
        RKW = [{k: 0 for k in reqs} for _ in range(n + 1)]
        for i in range(n - 1, -1, -1):
            ms = metas_at[i]
            for a in self.MAX_AXES:
                ex = 0.0
                for m, _ in ms:
                    d = m.stats.get(a, 0.) - sum(slot_max[j][a] for j in meta_idxs[m.id])
                    if d > ex:
                        ex = d
                R[a][i] = R[a][i + 1] + slot_max[i][a] + ex
            for a in self.MIN_AXES:
                ex = 0.0
                for m, _ in ms:
                    d = m.stats.get(a, 0.) - sum(slot_min[j][a] for j in meta_idxs[m.id])
                    if d < ex:
                        ex = d
                R[a][i] = R[a][i + 1] + slot_min[i][a] + ex
            for k in reqs:
                ex_k = 0
                for m, _ in ms:
                    dk = m.keywords.count(k) - sum(slot_kw[j][k] for j in meta_idxs[m.id])
                    if dk > ex_k:
                        ex_k = dk
                RKW[i][k] = RKW[i + 1][k] + slot_kw[i][k] + ex_k

        # Per-index reserve dicts, and each candidate's stat vector in AXES order
        # (rec's state dicts are always built in AXES order, so s.values()
        # lines up with it) plus its (keyword, count) contributions to reqs.
        Rs = [{a: R[a][i] for a in AXES} for i in range(n + 1)]
        RKWi = [tuple(RKW[i][k] for k in reqs) for i in range(n + 1)]
        req_t = tuple(reqs.items())

        def _prep(o):
            kw = tuple((k, o.keywords.count(k)) for k in reqs) \
                if any(k in o.keywords for k in reqs) else None
            return o, tuple(o.stats.get(a, 0.) for a in AXES), kw
        pool_full = [[_prep(it) for it in c] for c in cand]
        pool_capped = [[_prep(it) for it in c] for c in cand_capped]
        metas_v = [[(m, mask) + _prep(m)[1:] for m, mask in ms] for ms in metas_at]

        _NEG_INF = float("-inf")
        best = {"r": _NEG_INF, "tb": _NEG_INF, "nfill": _NEG_INF, "load": None, "s": None}
        # Warm start: a known-good score seeds the incumbent, so only strictly
        # better gearsets are kept (None when nothing beats it).
        _floor = getattr(self, "SCORE_FLOOR", None)
        if _floor is not None and lambda_val is None:
            best["r"] = float(_floor); best["tb"] = float("inf"); best["nfill"] = float("inf")
        _nodes = [0]; _aborted = [False]; _seed_stop = [False]
        cap_axis = self.CAP_AXIS
        node_budget = self.NODE_BUDGET
        _add = operator.add

        # Ring-pair permutation symmetry breaking. _pair_rA/_pair_rB are the
        # (earlier, later) slot indices of the interchangeable ring pair;
        # _ring_canon maps item id -> stable rank. _rA_pick tracks the earlier
        # slot's pick while inside its subtree: None = not a single ring (meta
        # or not yet chosen), -1 = empty, >=0 = the chosen ring's rank.
        _pair_rA = _pair_rB = -1
        _ring_canon = {}
        if self.DEDUP_RING_ORDER:
            for a, b in self.PAIR_SLOTS:
                if a in idx_of and b in idx_of:
                    ia, ib = idx_of[a], idx_of[b]
                    _pair_rA, _pair_rB = (ia, ib) if ia < ib else (ib, ia)
                    _ring_canon = {iid: rk for rk, iid in
                                   enumerate(sorted({it.id for it in cand[_pair_rA]}))}
                    break
        _rA_pick = [None]

        def bound(idx, s):
            Ri = Rs[idx]
            if lambda_val is None:
                return self.bound_value(X0, S0, kappa, WE_level, s, Ri)
            # Dinkelbach subproblem: admissible upper bound on (num - lambda*steps)
            # = upper_bound(num) - lambda * lower_bound(steps),  lambda >= 0.
            return (self.numerator_bound(X0, s, Ri)
                    - lambda_val * self.steps_lower_bound(S0, kappa, WE_level, s, Ri))

        def rec(idx, filled, s, tally, used, ban, chosen, tb):
            if _aborted[0] or _seed_stop[0]:
                return
            _nodes[0] += 1
            if _nodes[0] > node_budget:
                _aborted[0] = True
                return
            if req_t:
                rk = RKWi[idx]
                for j, (k, t) in enumerate(req_t):
                    if tally[k] + rk[j] < t:
                        return
            if best["r"] > _NEG_INF and bound(idx, s) < best["r"]:
                return
            if idx == n:
                if lambda_val is None:
                    r = self.score(X0, S0, kappa, WE_level, s)
                else:
                    r = self.numerator(X0, s) - lambda_val * self.steps(S0, kappa, WE_level, s)
                # Plateau-dump diagnostic (ratio path only): record complete
                # gearsets within _PLATEAU_REL_EPS of the running best. best["r"]
                # rises monotonically, so early over-collection (vs a lower best)
                # is filtered post-hoc; compaction keeps the list bounded.
                if self._dump_active and lambda_val is None:
                    self._plateau_seen += 1
                    if best["r"] > _NEG_INF and r >= best["r"] * (1.0 - self._PLATEAU_REL_EPS):
                        self._plateau_hits += 1
                        self._plateau_dump.append(
                            (r, {a: s[a] for a in AXES},
                             [(_l, _c) for _l, _c in chosen if _c != "(empty)"]))
                        if len(self._plateau_dump) > self._PLATEAU_CAP:
                            _thr = best["r"] * (1.0 - self._PLATEAU_REL_EPS)
                            self._plateau_dump = [e for e in self._plateau_dump if e[0] >= _thr]
                # Tie-break after (r, tb): prefer FEWER equipped pieces so a
                # stat-neutral fill never beats an empty slot on a true tie.
                nfill = -sum(1 for _lbl, _cid in chosen if _cid != "(empty)")
                if (r, tb, nfill) > (best["r"], best["tb"], best["nfill"]):
                    best["r"] = r; best["tb"] = tb; best["nfill"] = nfill
                    best["load"] = list(chosen); best["s"] = dict(s)
                # Fast (greedy-seed) mode: the best-first descent just produced a
                # complete feasible gearset — its greedy per-slot pick. Stop here
                # and return it instead of exploring the rest of the tree.
                if self.GREEDY_SEED_ONLY and best["load"] is not None:
                    _seed_stop[0] = True
                return
            if filled & (1 << idx):
                rec(idx + 1, filled, s, tally, used, ban, chosen, tb); return
            sn = order[idx]
            is_rA = (idx == _pair_rA); is_rB = (idx == _pair_rB)
            _pool = pool_capped[idx] if (WE_level + s[cap_axis] >= kappa - 1e-12) else pool_full[idx]
            for it, itv, kwc in _pool:
                if used.get(it.id, 0) >= it.qty:
                    continue
                if is_rB and _rA_pick[0] is not None:
                    # Canonical order: filled ring goes in the earlier slot, and
                    # the later slot's rank must be >= the earlier slot's. Skips
                    # the [B,A] / [empty,A] permutation twins of kept states.
                    if _rA_pick[0] == -1 or _ring_canon.get(it.id, -1) < _rA_pick[0]:
                        continue
                nt = tally
                if kwc is not None:
                    nt = dict(tally)
                    for k, c in kwc:
                        nt[k] += c
                ns = dict(zip(AXES, map(_add, s.values(), itv)))
                used[it.id] = used.get(it.id, 0) + 1; chosen.append((sn, it.id))
                if is_rA:
                    _prev_pick = _rA_pick[0]; _rA_pick[0] = _ring_canon.get(it.id, None)
                rec(idx + 1, filled | (1 << idx), ns, nt, used, ban, chosen, tb + it.tb)
                if is_rA:
                    _rA_pick[0] = _prev_pick
                chosen.pop(); used[it.id] -= 1
            for m, mask, mv, kwc in metas_v[idx]:
                if mask & filled or any(used.get(c, 0) > 0 for c in m.component_ids):
                    continue
                ns = dict(zip(AXES, map(_add, s.values(), mv)))
                nt = tally
                if kwc is not None:
                    nt = dict(tally)
                    for k, c in kwc:
                        nt[k] += c
                for c in m.component_ids:
                    used[c] = used.get(c, 0) + 1
                chosen.append(("+".join(m.slots), m.id))
                rec(idx + 1, filled | mask, ns, nt, used, ban, chosen, tb + m.tb)
                chosen.pop()
                for c in m.component_ids:
                    used[c] -= 1
            # Empty slot explored LAST (Point 4).
            if is_rA:
                _prev_pick = _rA_pick[0]; _rA_pick[0] = -1
            chosen.append((sn, "(empty)")); rec(idx + 1, filled, s, tally, used, ban, chosen, tb); chosen.pop()
            if is_rA:
                _rA_pick[0] = _prev_pick

        s0 = {a: float(base_stats.get(a, 0.)) for a in AXES}
        rec(0, 0, s0, {k: 0 for k in reqs}, {}, frozenset(), [], 0.0)
        self.last_run_budget_exhausted = bool(_aborted[0])
        self.last_run_greedy_seed = bool(_seed_stop[0])
        self._last_opt_nodes = _nodes[0]
        if _aborted[0]:
            print(f"[EXACT] node budget {self.NODE_BUDGET} exhausted -> "
                  f"returning best-first incumbent (R={best['r']}, not proof-optimal)")
        return best["r"], best["load"], best["s"]

    def _optimize_dinkelbach(self, slots, metas, X0, S0, kappa, WE_level, reqs, excl, base_stats):
        """Maximize num/steps via Dinkelbach: iterate max(num - lambda*steps),
        raising lambda to the achieved ratio until the subproblem max is <= 0
        (optimality certificate). Reuses _optimize per subproblem."""
        lam = 0.0                       # 0 <= lambda* always (all feasible scores > 0)
        best_load = None; best_s = None
        exhausted = False
        per_iter_nodes = []
        iters = 0
        for iters in range(1, self.DINKELBACH_MAX_ITERS + 1):
            F, load, s_win = self._optimize(slots, metas, X0, S0, kappa, WE_level,
                                            reqs, excl, base_stats, lambda_val=lam)
            per_iter_nodes.append(self._last_opt_nodes)
            exhausted = exhausted or bool(self.last_run_budget_exhausted)
            if load is None:
                break
            best_load = load; best_s = s_win
            if F is None or F <= self.DINKELBACH_EPS:      # g(lambda) ~ 0 -> optimal
                break
            new_lam = self.numerator(X0, s_win) / self.steps(S0, kappa, WE_level, s_win)
            if new_lam <= lam + self.DINKELBACH_EPS:        # no further progress
                lam = new_lam
                break
            lam = new_lam
        self.last_run_budget_exhausted = exhausted
        self.last_run_diag = {"mode": "dinkelbach", "iters": iters,
                              "nodes": list(per_iter_nodes), "total_nodes": sum(per_iter_nodes),
                              "lambda": round(lam, 6), "exhausted": exhausted}
        r = self.score(X0, S0, kappa, WE_level, best_s) if best_s is not None else float("-inf")
        print(f"[DINKELBACH] iters={iters} lambda={lam:.6f} nodes={per_iter_nodes} exhausted={exhausted}")
        return r, best_load, best_s

    # ── meet-in-the-middle / group-DP ────────────────────────────────────────
    def _compute_headroom(self, kappa, base, WE_level, comp_slot_lists, comp_metas):
        """Exact saturation-headroom caps H_a = C_a - F_a - L_comp_a for a group
        whose complement consists of `comp_slot_lists` and `comp_metas`. Any state
        in the group with raw axis value >= H_a is guaranteed to saturate C_a in
        EVERY completion, so capping its dominance key at H_a is provably exact."""
        sat_caps = self._saturation_caps(kappa, base)
        hv = _Headroom()
        if self._factor_groups()[0]:
            hv.box = {a: (lo + base.get(a, 0.0), hi + base.get(a, 0.0))
                      for a, (lo, hi) in self._axis_box(comp_slot_lists, comp_metas).items()}
        if not sat_caps:
            return hv
        cap_axis = self.CAP_AXIS
        for ax, cap in sat_caps.items():
            if cap is None or (ax == cap_axis and self._share_caps):
                continue
            fa = base.get(ax, 0.0) + (float(WE_level) if ax == cap_axis else 0.0)
            la = 0.0
            for lst in comp_slot_lists:
                lo = 0.0
                for it in lst:
                    val = it.stats.get(ax, 0.0)
                    if val < lo:
                        lo = val
                la += lo
            for m in comp_metas:
                mv = m.stats.get(ax, 0.0)
                if mv < 0.0:
                    la += mv
            hv[ax] = cap - fa - la
        return hv

    @staticmethod
    def _sfs_prune_tuples(items, tails=()):
        """Pareto prune of tuples whose indices 0, 3 and 4 are (dt, comp, tb),
        where higher is better on every coordinate of `dt` (see _dominance_src
        for its last _tail_len(tails) entries). Of states with equal
        `dt` it keeps the highest tb, then the fewest pieces.

        Sorting by (fsum(dt), dt) descending puts every dominator before the
        states it dominates (fsum rounds correctly, so it is monotone), so each
        state is only checked against those already kept. Kept states are
        grouped in blocks of 64 with a running maximum, so most blocks are
        skipped without a scan."""
        if len(items) <= 1:
            return items
        by_dt = {}
        for s in items:
            prev = by_dt.get(s[0])
            if (prev is None or s[4] > prev[4]
                    or (s[4] == prev[4] and len(s[3]) < len(prev[3]))):
                by_dt[s[0]] = s
        uniq = list(by_dt.values())
        if len(uniq) <= 1:
            return uniq
        ncoord = len(uniq[0][0]) - _tail_len(tails)
        _dt_sum = _sum_key(ncoord, tails)
        uniq.sort(key=lambda s: (_dt_sum(s[0]), s[0]), reverse=True)

        dominated = _unrolled_scan(ncoord, tails)
        kept = []
        blocks = []
        tree_dominated = _unrolled_tree_scan(ncoord, tails)
        nd = len(uniq[0][0])
        tree = None
        kept_dts = []
        tail_count = 0
        rebuild_at = 256
        for s in uniq:
            sdt = s[0]
            if (tree is not None and tree_dominated(tree, sdt)) or dominated(blocks, sdt):
                continue
            kept.append(s)
            kept_dts.append(sdt)
            tail_count += 1
            if tail_count >= rebuild_at:
                tree = _build_dom_tree(kept_dts, nd)
                blocks.clear()
                tail_count = 0
                rebuild_at = max(256, len(kept_dts) >> 1)
            elif blocks and len(blocks[-1][1]) < 64:
                blk = blocks[-1]
                blk[0] = tuple(map(max, blk[0], sdt))
                blk[1].append(sdt)
            else:
                blocks.append([sdt, [sdt]])
        return kept

    @staticmethod
    def _build_kd_blocks(items, max_idxs, min_idxs, has_reqs, n_reqs, leaf_size=32):
        """Partition combine-side frontier items into tight spatial KD-blocks of
        size <= `leaf_size` with per-block axis bounding boxes and keyword maxima.
        Each item is (v_tup, kw_tup, nfill, tb, comp, ub)."""
        if not items:
            return []
        nax = len(items[0][0])
        all_idxs = tuple(max_idxs) + tuple(min_idxs)
        leaves = []

        def _split(sub):
            if len(sub) <= leaf_size:
                leaves.append(sub)
                return
            best_ax = -1
            best_spread = 0.0
            for ax in all_idxs:
                lo = hi = sub[0][0][ax]
                for x in sub:
                    v = x[0][ax]
                    if v < lo:
                        lo = v
                    elif v > hi:
                        hi = v
                sp = hi - lo
                if sp > 1e-12:
                    norm = sp / (abs(hi) + abs(lo) + 1e-9)
                    if norm > best_spread:
                        best_spread = norm
                        best_ax = ax
            if best_ax < 0:
                leaves.append(sub)
                return
            sub.sort(key=lambda x: x[0][best_ax])
            mid = len(sub) // 2
            _split(sub[:mid])
            _split(sub[mid:])

        _split(list(items))

        blocks = []
        for sub in leaves:
            box = [0.0] * nax
            for ax in max_idxs:
                mx = sub[0][0][ax]
                for x in sub:
                    v = x[0][ax]
                    if v > mx:
                        mx = v
                box[ax] = mx
            for ax in min_idxs:
                mn = sub[0][0][ax]
                for x in sub:
                    v = x[0][ax]
                    if v < mn:
                        mn = v
                box[ax] = mn
            if has_reqs:
                bkw = tuple(max(x[1][r] for x in sub) for r in range(n_reqs))
            else:
                bkw = ()
            max_ub = max(x[5] for x in sub)
            blocks.append((max_ub, tuple(box), bkw, sub))
        blocks.sort(key=lambda b: b[0], reverse=True)
        return [(b[1], b[2], b[3]) for b in blocks]

    def _group_collapse(self, slot_defs, metas=(), reqs=None, headroom=None, min_req=None):
        """Collapse a set of slots into their Pareto frontier of partial
        gearsets. Uses flat tuples + blocked SFS dominance, optional saturation-
        headroom caps, group-local active keyword dimensions, suffix keyword-
        infeasibility pruning, and a final (mask, used)-free prune."""
        from collections import defaultdict
        AXES = self.AXES
        nax = len(AXES)
        reqs = reqs or {}
        rk = tuple(reqs)
        nrk = len(rk)
        req_caps = tuple(reqs[k] for k in rk)
        labels = [lbl for lbl, _ in slot_defs]
        cands = [c for _, c in slot_defs]
        idx_of = {lbl: i for i, lbl in enumerate(labels)}
        n = len(labels)

        seen_in = defaultdict(int); qty_of = {}
        for cl in cands:
            for _cid in {c.id for c in cl}:
                seen_in[_cid] += 1
            for c in cl:
                qty_of[c.id] = c.qty
        shared_ids = tuple(sorted(i for i, c in seen_in.items()
                                  if c > 1 and qty_of.get(i, 1) < c))

        metas_at = [[] for _ in range(n)]
        meta_idxs = {}
        for m in metas:
            idxs = sorted(idx_of[s] for s in m.slots)
            mask = 0
            for i in idxs:
                mask |= (1 << i)
            metas_at[idxs[0]].append((m, mask))
            meta_idxs[m.id] = idxs

        # Pre-extract candidate vectors
        cands_prep = [
            [(it, tuple(it.stats.get(a, 0.0) for a in AXES),
              tuple(it.keywords.count(k) for k in rk) if nrk else ())
             for it in cl]
            for cl in cands
        ]
        metas_prep = [
            [(m, mask, tuple(m.stats.get(a, 0.0) for a in AXES),
              tuple(m.keywords.count(k) for k in rk) if nrk else ())
             for m, mask in ms]
            for ms in metas_at
        ]

        # Suffix upper bound on keyword supply for slots > i (exact conservative
        # bound: slot_max + max meta excess at each slot). Also detect which req
        # keywords are actually supplied by this group (omit constant-0 keywords
        # from `dt` to reduce skyline dimensionality).
        min_req_t = tuple(min_req.get(k, 0) for k in rk) if (min_req and nrk) else ((0,) * nrk)
        rem_kw = [[0] * nrk for _ in range(n + 1)]
        if nrk:
            slot_kw_max = [[max([itkw[j] for _, _, itkw in cands_prep[i]] + [0]) for j in range(nrk)]
                           for i in range(n)]
            for i in range(n - 1, -1, -1):
                for j in range(nrk):
                    ex = 0
                    for m, _, _, mkw in metas_prep[i]:
                        d = mkw[j] - sum(slot_kw_max[u][j] for u in meta_idxs[m.id])
                        if d > ex:
                            ex = d
                    rem_kw[i][j] = rem_kw[i + 1][j] + slot_kw_max[i][j] + ex
            # Early exit if this group cannot even meet its minimum keyword obligation
            for j in range(nrk):
                if rem_kw[0][j] < min_req_t[j]:
                    return []
            active_kw_idxs = tuple(j for j in range(nrk) if rem_kw[0][j] > 0)
        else:
            active_kw_idxs = ()
        has_min_req = any(x > 0 for x in min_req_t)

        hv = headroom or {}
        box = getattr(headroom, "box", None)
        max_axes, min_axes, tails, _ = self._dominance_axes(box)
        max_idxs = tuple(AXES.index(a) for a in max_axes)
        min_idxs = tuple(AXES.index(a) for a in min_axes)
        max_caps = tuple(hv.get(a, None) for a in max_axes)
        has_caps = any(c is not None for c in max_caps)

        # `headroom` covers the other groups only. A partial state can still lose
        # value to this group's later slots and metas, so the cap after slot i is
        # raised by their most negative contributions; it reaches `headroom`
        # once every slot is filled.
        step_caps = [max_caps] * (n + 1)
        if has_caps:
            drag = [0.0] * len(max_idxs)
            for i in range(n - 1, -1, -1):
                step_caps[i + 1] = tuple(None if c is None else c - d
                                         for c, d in zip(max_caps, drag))
                for p, ax in enumerate(max_idxs):
                    lo = min([itv[ax] for _, itv, _ in cands_prep[i]] + [0.0])
                    for _, _, mv, _ in metas_prep[i]:
                        if mv[ax] < 0.0:
                            lo += mv[ax]
                    drag[p] += lo
        cur_caps = max_caps

        # boxes[i]: what the outside box plus slots i and later can still add.
        boxes = [box] * (n + 1)
        if tails:
            for i in range(n - 1, -1, -1):
                here = self._axis_box([cands[i]], [m for m, _ in metas_at[i]])
                boxes[i] = {a: (lo + here[a][0], hi + here[a][1]) for a, (lo, hi) in boxes[i + 1].items()}

        def _dt_after(i):
            """make_dt for states with slots before i filled."""
            if not tails:
                return _unrolled_dt_maker(max_idxs, min_idxs, active_kw_idxs, has_caps)
            *_, opts = self._dominance_axes(boxes[i])
            return _unrolled_dt_maker(max_idxs, min_idxs, active_kw_idxs, has_caps, **opts)

        _dt_fn = _dt_after(0)
        _vec_add = _unrolled_vec_add(nax)

        def _make_dt(vt, kwt):
            return _dt_fn(vt, kwt, cur_caps)

        def _prune_sfs(sts):
            return self._sfs_prune_tuples(sts, tails)

        # States are (dt, vt, kwt, comp, tb, used, mask).
        def _prune_grouped(sts):
            if not shared_ids and not metas:
                return _prune_sfs(sts)
            groups = defaultdict(list)
            for s in sts:
                gk = (s[6], tuple(s[5].get(i, 0) for i in shared_ids)) if shared_ids else s[6]
                groups[gk].append(s)
            out = []
            for g in groups.values():
                if len(g) <= 1:
                    out.extend(g)
                else:
                    out.extend(_prune_sfs(g))
            return out

        def _uinc(used, ids):
            if not shared_ids and not metas:
                return used
            nu = dict(used)
            for c in ids:
                nu[c] = nu.get(c, 0) + 1
            return nu

        z_v = (0.0,) * nax
        z_kw = (0,) * nrk
        z_dt = _make_dt(z_v, z_kw)
        states = [(z_dt, z_v, z_kw, (), 0.0, {}, 0)]
        rng_ax = range(nax)
        rng_rk = range(nrk)
        need_used = bool(shared_ids or metas)

        def _recap(st):
            return (_make_dt(st[1], st[2]), st[1], st[2], st[3], st[4], st[5], st[6])

        for i in range(n):
            label = labels[i]
            bit = 1 << i
            cp = cands_prep[i]
            mp = metas_prep[i]
            rem_after = rem_kw[i + 1] if has_min_req else None
            recap = tails or (has_caps and step_caps[i + 1] != cur_caps)
            cur_caps = step_caps[i + 1]
            if tails:
                _dt_fn = _dt_after(i + 1)
            if recap:
                states = [_recap(st) for st in states]
            if not cp and not mp:
                if has_min_req:
                    states = [st for st in states
                              if all(st[2][j] + rem_after[j] >= min_req_t[j] for j in rng_rk)]
                continue
            nxt = []
            for st in states:
                mask = st[6]
                skw = st[2]
                if mask & bit:
                    if not has_min_req or all(skw[j] + rem_after[j] >= min_req_t[j] for j in rng_rk):
                        nxt.append(st)
                    continue
                # Empty choice for slot i (skip immediately if remaining slots can't meet min_req)
                if not has_min_req or all(skw[j] + rem_after[j] >= min_req_t[j] for j in rng_rk):
                    nxt.append(st)
                sv, scomp, stb, sused = st[1], st[3], st[4], st[5]
                for it, itv, itkw in cp:
                    if need_used and sused.get(it.id, 0) >= it.qty:
                        continue
                    if nrk:
                        nkw = tuple(min(skw[j] + itkw[j], req_caps[j]) for j in rng_rk)
                        if has_min_req and any(nkw[j] + rem_after[j] < min_req_t[j] for j in rng_rk):
                            continue
                    else:
                        nkw = z_kw
                    nv = _vec_add(sv, itv)
                    ndt = _dt_fn(nv, nkw, cur_caps)
                    nu = _uinc(sused, (it.id,)) if need_used else sused
                    nxt.append((ndt, nv, nkw, scomp + ((label, it.id),),
                                stb + it.tb, nu, mask))
                for m, mmask, mv, mkw in mp:
                    if (mask & mmask) or any(sused.get(c, 0) > 0 for c in m.component_ids):
                        continue
                    if nrk:
                        nkw = tuple(min(skw[j] + mkw[j], req_caps[j]) for j in rng_rk)
                        if has_min_req and any(nkw[j] + rem_after[j] < min_req_t[j] for j in rng_rk):
                            continue
                    else:
                        nkw = z_kw
                    nv = _vec_add(sv, mv)
                    ndt = _dt_fn(nv, nkw, cur_caps)
                    nu = _uinc(sused, m.component_ids)
                    nxt.append((ndt, nv, nkw, scomp + (("+".join(m.slots), m.id),),
                                stb + m.tb, nu, mask | mmask))
            if not nxt:
                return []
            states = _prune_grouped(nxt)

        # Final ungrouped Pareto prune: once all slots in this group are filled,
        # mask and used cannot affect any other (disjoint) group.
        # If every surviving state has identical kw on an axis (e.g. min_req == req),
        # _sfs_prune_tuples collapses automatically.
        final_tups = _prune_sfs(states)
        return [
            {
                "v": dict(zip(AXES, s[1])),
                "vt": s[1],
                "kw": dict(zip(rk, s[2])) if nrk else {},
                "kwt": s[2],
                "comp": s[3],
                "tb": s[4],
            }
            for s in final_tups
        ]

    _MITM_COMBINE_CAP = 100_000_000
    _FA_BUILD_CAP = 150_000

    @staticmethod
    def _max_kw_supply(k, slot_lists, metas):
        """Upper bound on how many `k` keywords one pick per slot list plus any
        of `metas` can supply."""
        return (sum(max([it.keywords.count(k) for it in lst] + [0]) for lst in slot_lists)
                + sum(m.keywords.count(k) for m in metas))

    def _partition_mitm_groups(self, slots, metas):
        """Partition slots + metas into 3 disjoint groups (G_slots, T_slots, R_slots)
        with their local metas (g_metas, t_metas, r_metas), or return None if a
        set meta cannot be contained in one group cleanly."""
        g_slots = list(self.SINGLE)
        t_slots = ["tools", "pet", "consumable"]
        r_slots = ["ring1", "ring2"]
        g_set = set(g_slots); t_set = set(t_slots); r_set = set(r_slots)

        g_metas = []; t_metas = []; r_metas = []; cross = []
        for m in metas:
            ms = set(m.slots)
            if ms <= g_set:
                g_metas.append(m)
            elif ms <= r_set:
                r_metas.append(m)
            elif ms <= t_set:
                t_metas.append(m)
            else:
                cross.append(m)

        ring_side = getattr(self, "_ring_side", ())
        if cross or ring_side:
            # Handle cross-group armor+ring set metas (e.g. Adventuring amulet
            # neck + Adventuring ring) by moving the armor slot(s) into R_slots.
            move_to_r = set(ring_side)
            for m in cross:
                ms = set(m.slots)
                if ms <= (g_set | r_set):
                    move_to_r |= (ms & g_set)
                else:
                    return None
            if len(move_to_r) > 3:
                return None
            g_slots = [s for s in g_slots if s not in move_to_r]
            r_slots = r_slots + sorted(move_to_r)
            g_set = set(g_slots); r_set = set(r_slots)
            g_metas = []; r_metas = []
            for m in metas:
                ms = set(m.slots)
                if ms <= g_set:
                    g_metas.append(m)
                elif ms <= r_set:
                    r_metas.append(m)
                elif ms <= t_set:
                    pass
                else:
                    return None
        return (g_slots, g_metas), (t_slots, t_metas), (r_slots, r_metas)

    def _optimize_mitm(self, slots, metas, reqs, X0, S0, kappa, WE_level, base_stats):
        """Meet-in-the-middle: collapse 3 disjoint groups to Pareto frontiers
        with saturation headroom caps, dynamically merge the smallest pair, then
        combine with KD-blocked upper-bound pruning."""
        reqs = reqs or {}
        fr = self._mitm_frontiers(slots, metas, reqs, kappa=kappa,
                                  WE_level=WE_level, base_stats=base_stats,
                                  incumbent_ctx=(X0, S0))
        if fr is None:
            return float("-inf"), None, None
        F1, _FT, _FR, F2 = fr
        return self._combine_best(F1, F2, reqs, X0, S0, kappa, WE_level, base_stats)

    def _mitm_frontiers(self, slots, metas, reqs, kappa=None, WE_level=0.0,
                        base_stats=None, part=None, joint=None, incumbent_ctx=None):
        """Build the MITM Pareto frontiers for `slots` + `metas`. When `kappa`
        and `base_stats` are provided, applies exact per-group saturation
        headroom caps and dynamically merges the smallest pair among (FG, FT, FR).
        Returns (F1, FT, FR, F2) where (F1, F2) are the two frontiers to combine,
        or None to bail."""
        reqs = reqs or {}
        if part is None:
            part = self._partition_mitm_groups(slots, metas)
            if part is None:
                return None
        (g_slots, g_metas), (t_slots, t_metas), (r_slots, r_metas) = part

        use_hr = (kappa is not None and base_stats is not None)
        g_lists = [slots.get(sl, []) for sl in g_slots]
        t_lists = [slots.get(sl, []) for sl in t_slots]
        top, variants, boosted_ids = joint or ({}, (), ())
        r_lists = [[*slots.get(sl, []), *(it for _, v in variants for it in v.get(sl, ()))]
                   for sl in r_slots]

        hr_g = self._compute_headroom(kappa, base_stats, WE_level, t_lists + r_lists, t_metas + r_metas) if use_hr else None
        hr_t = self._compute_headroom(kappa, base_stats, WE_level, g_lists + r_lists, g_metas + r_metas) if use_hr else None
        hr_r = self._compute_headroom(kappa, base_stats, WE_level, g_lists + t_lists, g_metas + t_metas) if use_hr else None

        # Per-group max keyword supply upper bounds -> per-group minimum keyword
        # obligations so _group_collapse drops infeasible branches early.
        min_req_g = min_req_t = min_req_r = None
        if reqs:
            mk_g = {k: self._max_kw_supply(k, g_lists, g_metas) for k in reqs}
            mk_t = {k: self._max_kw_supply(k, t_lists, t_metas) for k in reqs}
            mk_r = {k: self._max_kw_supply(k, r_lists, r_metas) for k in reqs}
            mk_r.update(top)
            for k, need in reqs.items():
                if mk_g[k] + mk_t[k] + mk_r[k] < need:
                    return None
            min_req_g = {k: max(0, reqs[k] - mk_t[k] - mk_r[k]) for k in reqs}
            min_req_t = {k: max(0, reqs[k] - mk_g[k] - mk_r[k]) for k in reqs}
            min_req_r = {k: 0 if k in top else max(0, reqs[k] - mk_g[k] - mk_t[k]) for k in reqs}

        FG = self._group_collapse([(sl, slots.get(sl, [])) for sl in g_slots], g_metas, reqs, headroom=hr_g, min_req=min_req_g)
        if not FG:
            return None
        FT = self._group_collapse([(sl, slots.get(sl, [])) for sl in t_slots], t_metas, reqs, headroom=hr_t, min_req=min_req_t)
        if not FT:
            return None
        FR = []
        for supply, vslots in ((top, {}), *variants):
            part_r = self._group_collapse([(sl, vslots.get(sl, slots.get(sl, []))) for sl in r_slots],
                                          r_metas, reqs, headroom=hr_r, min_req=min_req_r)
            if vslots:
                part_r = [st for st in part_r if any(iid in boosted_ids for _, iid in st["comp"])]
            if joint:
                part_r = [{**st, "kw": {**st["kw"], **supply},
                           "kwt": tuple(supply.get(k, n) for k, n in zip(reqs, st["kwt"]))}
                          for st in part_r]
            FR += part_r
        if not FR:
            return None

        # Merge the pair with the smallest product; the third group, whose pools
        # bound the merge's headroom, stays as the other side of the combine.
        # Gear is always the first side.
        (Fa, Fb), (F_rest, rest_lists, rest_metas) = min(
            (((FT, FR), (FG, g_lists, g_metas)),
             ((FG, FR), (FT, t_lists, t_metas)),
             ((FG, FT), (FR, r_lists, r_metas))),
            key=lambda o: len(o[0][0]) * len(o[0][1]))
        if len(Fa) * len(Fb) > self._FA_BUILD_CAP:
            return None
        hr_m = (self._compute_headroom(kappa, base_stats, WE_level, rest_lists, rest_metas)
                if use_hr else None)

        ub_filter = None
        if incumbent_ctx is not None and use_hr and len(Fa) * len(Fb) > 512:
            Fa, Fb, F_rest, ub_filter = self._incumbent_prune_frontiers(
                Fa, Fb, F_rest, reqs, base_stats, kappa, WE_level, incumbent_ctx)

        FM = self._merge_accessories(Fa, Fb, reqs, headroom=hr_m, ub_filter=ub_filter)
        if not FM:
            return None
        F1, F2 = (F_rest, FM) if rest_lists is g_lists else (FM, F_rest)

        if len(F1) * len(F2) > self._MITM_COMBINE_CAP:
            return None
        return (F1, FT, FR, F2)

    def _incumbent_prune_frontiers(self, Fa, Fb, F_rest, reqs, base_stats,
                                   kappa, WE_level, incumbent_ctx):
        """Seed a feasible 3-way incumbent from top candidates and prune each
        group frontier against the remaining groups' bounding boxes."""
        X0_i, S0_i = incumbent_ctx
        AXES = self.AXES
        nax = len(AXES)
        max_idxs = tuple(AXES.index(a) for a in self.MAX_AXES)
        min_idxs = tuple(AXES.index(a) for a in self.MIN_AXES)
        rk = tuple(reqs)
        nrk = len(rk)
        req_caps = tuple(reqs[k] for k in rk)
        rng_rk = range(nrk)
        s0v = tuple(float(base_stats.get(a, 0.0)) for a in AXES)
        _vadd = _unrolled_vec_add(nax)

        def _fbox(fr):
            b = [0.0] * nax
            for j in max_idxs:
                b[j] = max(st["vt"][j] for st in fr)
            for j in min_idxs:
                b[j] = min(st["vt"][j] for st in fr)
            kw = tuple(max(st["kwt"][j] for st in fr) for j in rng_rk) if nrk else ()
            return tuple(b), kw

        box_a, _ = _fbox(Fa)
        box_b, _ = _fbox(Fb)
        box_r, kw_r = _fbox(F_rest)
        pair_ub, gear = self._combine_objective(s0v, X0_i, S0_i, kappa, WE_level)

        a_ub = [(pair_ub(st["vt"], _vadd(box_b, box_r)), st) for st in Fa]
        b_ub = [(pair_ub(st["vt"], _vadd(box_a, box_r)), st) for st in Fb]
        r_ub = [(pair_ub(st["vt"], _vadd(box_a, box_b)), st) for st in F_rest]
        if nrk:
            def _top_by_kw(scored, per_kw=4, total_cap=24):
                by_k = defaultdict(list)
                for item in scored:
                    by_k[item[1]["kwt"]].append(item)
                out = []
                for lst in by_k.values():
                    lst.sort(key=lambda x: x[0], reverse=True)
                    out.extend(lst[:per_kw])
                if len(out) > total_cap:
                    out.sort(key=lambda x: x[0], reverse=True)
                    by_k2 = defaultdict(list)
                    for item in out:
                        if len(by_k2[item[1]["kwt"]]) < 2:
                            by_k2[item[1]["kwt"]].append(item)
                    out = [x for lst in by_k2.values() for x in lst][:total_cap]
                return out
            a_top, b_top, r_top = _top_by_kw(a_ub), _top_by_kw(b_ub), _top_by_kw(r_ub)
        else:
            a_top = sorted(a_ub, key=lambda x: x[0], reverse=True)[:16]
            b_top = sorted(b_ub, key=lambda x: x[0], reverse=True)[:16]
            r_top = sorted(r_ub, key=lambda x: x[0], reverse=True)[:16]

        ab_seed = []
        for _, sa in a_top:
            va = sa["vt"]; ka = sa["kwt"]
            for _, sb in b_top:
                if nrk:
                    kab = tuple(min(ka[j] + sb["kwt"][j], req_caps[j]) for j in rng_rk)
                    if any(kab[j] + kw_r[j] < req_caps[j] for j in rng_rk):
                        continue
                else:
                    kab = ()
                vab = _vadd(va, sb["vt"])
                ab_seed.append((pair_ub(vab, box_r), vab, kab))
        if nrk:
            ab_by_k = defaultdict(list)
            for item in ab_seed:
                ab_by_k[item[2]].append(item)
            ab_pick = []
            for lst in ab_by_k.values():
                lst.sort(key=lambda x: x[0], reverse=True)
                ab_pick.extend(lst[:4])
            ab_pick.sort(key=lambda x: x[0], reverse=True)
            ab_pick = ab_pick[:32]
        else:
            ab_seed.sort(key=lambda x: x[0], reverse=True)
            ab_pick = ab_seed[:24]

        best_r = float("-inf")
        r_avs = [sr["vt"] for _, sr in r_top]
        r_kws = [sr["kwt"] for _, sr in r_top]
        for _, vab, kab in ab_pick:
            sc = gear(vab)[1](r_avs)
            if nrk:
                for j, rv in enumerate(sc):
                    if rv > best_r and all(kab[k] + r_kws[j][k] >= req_caps[k] for k in rng_rk):
                        best_r = rv
            else:
                mx = max(sc)
                if mx > best_r:
                    best_r = mx

        if best_r <= float("-inf"):
            return Fa, Fb, F_rest, None
        eps_r = best_r / (1.0 + 1e-12) if best_r > 0 else best_r * (1.0 + 1e-12)
        Fa = [st for u, st in a_ub if u >= eps_r]
        Fb = [st for u, st in b_ub if u >= eps_r]
        F_rest = [st for u, st in r_ub if u >= eps_r]
        box_r, kw_r = _fbox(F_rest)
        return Fa, Fb, F_rest, (gear(box_r)[0], eps_r, kw_r)

    # ── frontier reuse cache (recipe-gated) ──────────────────────────────────
    def _frontier_key(self, character, skill, location, reqs, pets, consumables):
        """Cache key for the MITM frontiers. Frontiers depend on the item pools
        (skill+location+character) and the keyword requirements — NOT on the
        recipe's base_steps/kappa/WE_level/base_stats (combine-time). Character
        is fixed within a run (keyed by identity), and the pet/consumable pools
        are skill-scoped, so (char, skill, location, reqs, pet-sig, consumable-sig)
        uniquely identifies the frontier build, except for the headroom that
        callers prune the tools with. The cache is run-scoped (cleared
        per run) so character identity never collides across runs."""
        if isinstance(location, str):
            loc_id = location
        else:
            loc_id = getattr(location, "id", None) or getattr(location, "name", None) or str(location)
        pet_sig = tuple(sorted(
            f"{getattr(p, 'species', getattr(p, 'name', ''))}:{getattr(p, 'level', '')}"
            for p in (pets or [])))
        con_sig = tuple(sorted(getattr(c, "name", str(c)) for c in (consumables or [])))
        return (id(character), tuple(sorted(self._tool_set_counts.items())), str(skill).lower(), str(loc_id).lower(),
                tuple(sorted(reqs.items())), pet_sig, con_sig)

    def _rescale_acoins(self, states, factor):
        """Return frontier states with the aggregated find-axis (A_coins)
        rescaled by `factor`. Cached frontiers embed A_coins at the build
        recipe's k-scale (k = C0 = base_chest_rate/base_steps for the recipe
        chest target); a reusing recipe has a different base_steps, so its
        numerator axis must be rescaled by C0_now/C0_build. Pareto dominance is
        scale-invariant, so the cached frontier SET is valid for the reusing
        recipe — only the stored A_coins VALUE needs correcting. No-ops when
        A_coins isn't an axis or factor≈1."""
        if "A_coins" not in self.AXES or abs(factor - 1.0) < 1e-15:
            return states
        iAc = self.AXES.index("A_coins")
        out = []
        for s in states:
            v = dict(s["v"]); new_ac = v.get("A_coins", 0.0) * factor
            v["A_coins"] = new_ac
            ns = dict(s); ns["v"] = v; ns.pop("dt", None)
            if "vt" in ns:
                vt = list(ns["vt"]); vt[iAc] = new_ac
                ns["vt"] = tuple(vt)
            out.append(ns)
        return out

    def _build_base_axis(self, base_stats, character, skill, location, input_item):
        """Baseline axis-stat vector (service base_stats + always-on collectibles
        + input-item stats), folded through _vec at the CURRENT recipe's k-scale.
        Independent of the item pools, so it's recomputed fresh per recipe even
        on a frontier cache hit."""
        # base_stats arrives with RAW stat keys (work_efficiency, chest_finding,
        # steps_add, …) from service.get_stats_for_skill — NOT axis keys. Fold it
        # through _vec (the same raw→axis mapping used for collectibles/items,
        # which also routes find-axes into A_coins) instead of an axis-key lookup
        # that silently dropped every service stat. Without this the engine
        # ignored service work_efficiency/steps_add/chest_finding and mis-ranked
        # below-cap gearsets (e.g. proper set inflated at cursed services with
        # negative WE). (Thread 2026-07-28.)
        base = {a: 0.0 for a in self.AXES}
        if base_stats:
            for ax, val in self._vec(base_stats).items():
                base[ax] = base.get(ax, 0.) + val
        coll_tot = self._pool_cache.collectible_total_stats(skill, location)
        if coll_tot:
            for ax, val in self._vec(coll_tot).items():
                base[ax] = base.get(ax, 0.) + val
        if input_item is not None and hasattr(input_item, "get_stats_for_skill"):
            try:
                for ax, val in self._vec(input_item.get_stats_for_skill(
                        skill=skill, location=location, character=character)).items():
                    base[ax] = base.get(ax, 0.) + val
            except Exception:
                pass
        return base

    def _reconstruct_gearset(self, load, refs_single, refs_meta, refs_pool, n_tools):
        """Map a combine `load` (list of (slot_label, cid)) back to a
        {slot: Item} gearset using the reference maps. Shared by the fresh-build
        and frontier-cache-hit paths."""
        all_slots = list(self.SINGLE) + ["ring1", "ring2", "pet", "consumable"] + \
            [f"tool{i}" for i in range(n_tools)]
        gearset = {s: None for s in all_slots}
        for label, cid in load:
            if cid == "(empty)":
                continue
            if cid in refs_pool:
                for j, itm in enumerate(refs_pool[cid]):
                    if j < n_tools:
                        gearset[f"tool{j}"] = itm
            elif cid in refs_meta:
                for slot, itm in refs_meta[cid]:
                    gearset[slot] = itm
            elif cid in refs_single:
                gearset[label] = refs_single[cid]
        return gearset

    def _steps_fn(self, S0, kappa, WE_level):
        """steps() as a function of (W, S_add, S_pct, B), memoized for one combine."""
        step_floor = self.STEP_FLOOR
        _ceil = math.ceil
        cache = {}

        def _steps(w, sa, sp, b):
            key = (w, sa, sp, b)
            st = cache.get(key)
            if st is None:
                eff = WE_level + w
                if eff > kappa:
                    eff = kappa
                stp = _ceil((S0 / (1.0 + eff)) * (1.0 + sp) + sa - STEP_NOISE)
                if stp < step_floor:
                    stp = step_floor
                st = stp / (1.0 + min(b, 1.0))  # DA caps at 100% (1.0)
                cache[key] = st
            return st
        return _steps

    def _combine_objective(self, s0v, X0, S0, kappa, WE_level):
        """The objective as the combine evaluates it, given the base stats s0v.

        Returns (pair_ub, gear):
          pair_ub(a, b): score of s0v + a + b, an upper bound when either is a
            bounding box (MAX axes at their maximum, MIN axes at their minimum);
          gear(gv) -> (block_ub, scores): with s0v + gv fixed, block_ub(box)
            bounds every accessory inside box and scores(avs) scores each
            accessory vector exactly as score() does.
        Subclasses inline their formula here; this version calls score()."""
        AXES = self.AXES
        rng = range(len(AXES))
        score = self.score

        def _score_sv(sv):
            return score(X0, S0, kappa, WE_level, dict(zip(AXES, sv)))

        def pair_ub(a, b):
            return _score_sv(tuple(s0v[j] + a[j] + b[j] for j in rng))

        def gear(gv):
            gbase = tuple(s0v[j] + gv[j] for j in rng)

            def block_ub(box):
                return _score_sv(tuple(gbase[j] + box[j] for j in rng))

            def scores(avs):
                return [_score_sv(tuple(gbase[j] + av[j] for j in rng)) for av in avs]
            return block_ub, scores
        return pair_ub, gear

    def _combine_best(self, FG, FA, reqs, X0, S0, kappa, WE_level, base_stats):
        """Best FG x FA pair by score, then higher tb, then fewer pieces.

        Each side is sorted by an upper bound against the other side's bounding
        box; the accessories are split into KD blocks so whole blocks are skipped
        once their bound falls below the incumbent. Exact when the objective is
        monotone in MAX_AXES / MIN_AXES (see _combine_objective)."""
        AXES = self.AXES
        nax = len(AXES)
        s0v = tuple(float(base_stats.get(a, 0.)) for a in AXES)
        max_idxs = tuple(AXES.index(a) for a in self.MAX_AXES)
        min_idxs = tuple(AXES.index(a) for a in self.MIN_AXES)
        rk = tuple(reqs)
        nrk = len(rk)
        req_caps = tuple(reqs[k] for k in rk)
        has_reqs = nrk > 0
        rng_rk = range(nrk)

        def _extract(fr):
            out = []
            for st in fr:
                vt = st.get("vt")
                if vt is None:
                    v = st["v"]
                    vt = tuple(v[a] for a in AXES)
                kwt = st.get("kwt")
                if kwt is None:
                    kw = st["kw"]
                    kwt = tuple(kw[k] for k in rk) if has_reqs else ()
                comp = st["comp"]
                out.append((vt, kwt, -len(comp), st.get("tb", 0.0), comp))
            return out

        FGv = _extract(FG)
        FAv = _extract(FA)
        if not FGv or not FAv:
            return float("-inf"), None, None

        # Drop states that can't meet a requirement even with the other side's best supply.
        if has_reqs:
            max_kwA = tuple(max(x[1][j] for x in FAv) for j in rng_rk)
            FGv = [x for x in FGv if all(x[1][j] + max_kwA[j] >= req_caps[j] for j in rng_rk)]
            if not FGv:
                return float("-inf"), None, None
            max_kwG = tuple(max(x[1][j] for x in FGv) for j in rng_rk)
            FAv = [x for x in FAv if all(x[1][j] + max_kwG[j] >= req_caps[j] for j in rng_rk)]
            if not FAv:
                return float("-inf"), None, None

        boxA = [0.0] * nax
        boxG = [0.0] * nax
        for j in max_idxs:
            boxA[j] = max(x[0][j] for x in FAv)
            boxG[j] = max(x[0][j] for x in FGv)
        for j in min_idxs:
            boxA[j] = min(x[0][j] for x in FAv)
            boxG[j] = min(x[0][j] for x in FGv)

        pair_ub, gear = self._combine_objective(s0v, X0, S0, kappa, WE_level)
        FG_ub = [(*x, pair_ub(x[0], boxA)) for x in FGv]
        FA_ub = [(*x, pair_ub(boxG, x[0])) for x in FAv]
        FG_ub.sort(key=lambda x: x[5], reverse=True)
        FA_ub.sort(key=lambda x: x[5], reverse=True)

        best_r = float("-inf"); best_tb = float("-inf"); best_nfill = float("-inf")
        best_load = None; best_gv = None; best_av = None

        def _take(gx, scored):
            nonlocal best_r, best_tb, best_nfill, best_load, best_gv, best_av
            gv, kG, nfG, tbG, cG, _ = gx
            for x, r in scored:
                if not r >= best_r:
                    continue
                if has_reqs:
                    kA = x[1]
                    if any(kG[j] + kA[j] < req_caps[j] for j in rng_rk):
                        continue
                tb = tbG + x[3]; nf = nfG + x[2]
                if r > best_r or (tb, nf) > (best_tb, best_nfill):
                    best_r = r; best_tb = tb; best_nfill = nf
                    best_load = list(cG) + list(x[4]); best_gv = gv; best_av = x[0]

        # Seed the incumbent from the most promising 16 x 16.
        seed = FA_ub[:16]
        seed_avs = [x[0] for x in seed]
        for gx in FG_ub[:16]:
            _take(gx, zip(seed, gear(gx[0])[1](seed_avs)))

        if best_load is not None:
            eps_r = best_r / (1.0 + 1e-12) if best_r > 0 else best_r * (1.0 + 1e-12)
            FG_ub = [x for x in FG_ub if x[5] >= eps_r]
            FA_ub = [x for x in FA_ub if x[5] >= eps_r]

        blocks = [(b_box, b_kw, b_items, [x[0] for x in b_items])
                  for b_box, b_kw, b_items in self._build_kd_blocks(
                      FA_ub, max_idxs, min_idxs, has_reqs, nrk, leaf_size=32)]

        for gx in FG_ub:
            if best_load is not None and gx[5] * (1.0 + 1e-12) < best_r:
                break
            kG = gx[1]
            block_ub, scores = gear(gx[0])
            scan_hits = getattr(scores, "_scan_hits", None)
            for b_box, b_kw, b_items, b_avs in blocks:
                if has_reqs and any(kG[j] + b_kw[j] < req_caps[j] for j in rng_rk):
                    continue
                if best_load is not None and block_ub(b_box) * (1.0 + 1e-12) < best_r:
                    continue
                if scan_hits is None:
                    _take(gx, zip(b_items, scores(b_avs)))
                else:
                    hits = scan_hits(b_items, best_r)
                    if hits is not None:
                        _take(gx, hits)

        if best_load is None:
            return float("-inf"), None, None
        bsv = tuple(s0v[j] + best_gv[j] + best_av[j] for j in range(nax))
        return best_r, best_load, dict(zip(AXES, bsv))

    def _merge_accessories(self, FT, FR, reqs, headroom=None, ub_filter=None):
        """Pareto-merge two disjoint frontiers FT and FR using flat tuples +
        SFS (Sort-Filter-Skyline) and optional saturation-headroom caps."""
        AXES = self.AXES
        nax = len(AXES)
        reqs = reqs or {}
        rk = tuple(reqs)
        nrk = len(rk)
        req_caps = tuple(reqs[k] for k in rk)
        hv = headroom or {}
        max_axes, min_axes, tails, dt_opts = self._dominance_axes(getattr(headroom, "box", None))
        max_idxs = tuple(AXES.index(a) for a in max_axes)
        min_idxs = tuple(AXES.index(a) for a in min_axes)
        max_caps = tuple(hv.get(a, None) for a in max_axes)
        has_caps = any(c is not None for c in max_caps)
        rng_rk = range(nrk)

        def _prep(fr):
            out = []
            for st in fr:
                vt = st.get("vt")
                if vt is None:
                    v = st["v"]
                    vt = tuple(v[a] for a in AXES)
                kwt = st.get("kwt")
                if kwt is None:
                    kw = st["kw"]
                    kwt = tuple(kw[k] for k in rk) if nrk else ()
                out.append((vt, kwt, tuple(st["comp"]), st.get("tb", 0.0)))
            return out

        pT = _prep(FT)
        pR = _prep(FR)
        cand = []
        append = cand.append
        z_kw = ()
        _vec_add = _unrolled_vec_add(nax)
        _dt_fn = _unrolled_dt_maker(max_idxs, min_idxs, tuple(rng_rk), has_caps, **dt_opts)
        ub_fn, eps_r, kw_rest = ub_filter or (None, None, req_caps)
        for vT, kT, cT, tbT in pT:
            for vR, kR, cR, tbR in pR:
                nkw = z_kw
                if nrk:
                    nkw = tuple(min(kT[j] + kR[j], req_caps[j]) for j in rng_rk)
                    if any(nkw[j] + kw_rest[j] < req_caps[j] for j in rng_rk):
                        continue
                nv = _vec_add(vT, vR)
                if ub_fn is not None and ub_fn(nv) < eps_r:
                    continue
                append((_dt_fn(nv, nkw, max_caps), nv, nkw, cT + cR, tbT + tbR))

        kept = self._sfs_prune_tuples(cand, tails)
        return [
            {
                "v": dict(zip(AXES, s[1])),
                "vt": s[1],
                "kw": dict(zip(rk, s[2])) if nrk else {},
                "kwt": s[2],
                "comp": s[3],
                "tb": s[4],
            }
            for s in kept
        ]

    # ── public entry ─────────────────────────────────────────────────────────
    def optimize(self, activity, character, skill=None, location=None, base_stats=None,
                 pets=None, consumables=None, input_item=None, frontier_cache=None,
                 tool_frontier_cache=None, mitm_cache=None, pool_cache=None):
        """Return {slot: Item|None} for controlled slots, or None to fall back."""
        self.last_run_budget_exhausted = False
        self._frontier_cache = frontier_cache
        self._tool_frontier_cache = tool_frontier_cache
        self._mitm_cache = mitm_cache
        try:
            self._pool_cache = (pool_cache if pool_cache is not None and pool_cache.character is character
                                else ExactPoolCache(character))
            self._sol_key = None; self._sol_hit = False
            self._fixed_stats = (base_stats or {}, input_item)
            best = None; exhausted = False
            # One solve for all tool set counts at once if the groups allow it,
            # else one solve per count.
            self._joint = (getattr(self, "_MITM_ENABLED", False)
                           and not getattr(self, "_MITM_VALIDATE", True)
                           and not getattr(self, "PINNED", None))
            self._joint_failed = False
            for self._tool_set_counts in self._tool_set_solves(activity, character, skill, location):
                self.last_run_budget_exhausted = False
                self._solved_r = float("-inf")
                gearset = self._run(activity, character, skill, location, base_stats or {},
                                    pets, consumables, input_item)
                if self._sol_hit:
                    return gearset
                exhausted = exhausted or self.last_run_budget_exhausted
                if gearset and (best is None or self._solved_r > best[0] + 1e-12 * abs(best[0])):
                    best = (self._solved_r, gearset, self._solve_state())
            self.last_run_budget_exhausted = exhausted
            if best is None:
                return None
            if self._sol_key is not None and not exhausted:
                self._pool_cache.solutions[self._sol_key] = (dict(best[1]), self._sol_refs)
            self._restore_solve_state(best[2])
            return best[1]
        except Exception:
            return None

    def _tool_set_solves(self, activity, character, skill, location):
        if self._joint:
            yield {}
            if not self._joint_failed:
                return
            self._joint = False
        yield from self._tool_set_levels(activity, character, skill, location)

    def _solve_state(self):
        """What a solve leaves behind besides its gearset, for subclasses."""
        return None

    def _restore_solve_state(self, state):
        pass

    def _tool_set_levels(self, activity, character, skill, location):
        """Yield {set name: count} for each solve needed. Sets counted by tools
        strengthen the rings and amulet that name them, by how many different
        tools of the set are worn. Solving for "at least n such tools" with the
        bonuses of exactly n, for every n, covers every gearset at its true
        score."""
        yield {}
        if getattr(self, "GREEDY_SEED_ONLY", False) or getattr(self, "_ESTIMATE_ONLY", False):
            return
        skill = skill or getattr(activity, "primary_skill", None)
        if location is None:
            location = next(iter(getattr(activity, "locations", None) or ()), None)
        n_tools = character.get_tool_slots()
        sets = self._pool_cache.tool_sets()

        def vecs(counts):
            return [self._vec(it.get_stats_for_skill(skill=skill, location=location, activity=activity,
                                                     character=character, set_piece_counts=counts))
                    for pieces, _ in sets.values() for it in pieces]

        seen = {name: 0 for name in sets}
        last = vecs(seen) if sets else None
        ranges = [range(min(n, n_tools) + 1) for _, n in sets.values()]
        for ns in itertools.product(*ranges):
            counts = dict(zip(sets, ns))
            if not any(ns):
                continue
            now = vecs(counts)
            if len(sets) > 1 or now != last:
                yield {name: n for name, n in counts.items() if n}
            last = now

    def _run(self, activity, character, skill, location, base_stats,
             pets=None, consumables=None, input_item=None):
        skill = skill or getattr(activity, "primary_skill", None)
        if not skill:
            return None
        if location is None:
            locs = getattr(activity, "locations", None)
            location = locs[0] if locs else None
        X0 = float(activity.base_xp); S0 = int(activity.base_steps); kappa = float(activity.max_efficiency)
        # One-time activities (Venture/Explore/emergency escapes) complete in a
        # single action, so Double Action never averages out —
        # get_expected_drop_rate zeroes DA for them. Flag it so _vec neutralizes
        # the B (double_action) axis on every candidate; otherwise the optimizer
        # over-values DA gear and picks a worse real gearset on these activities.
        self._one_time = bool(getattr(activity, "one_time", False))
        try:
            lvl = character.get_skill_level(str(skill).lower())
        except Exception:
            lvl = 0
        sr = getattr(activity, "skill_requirements", {}) or {}
        req_lvl = (sr.get(skill) or (list(sr.values())[0] if sr else 1)) or 1
        WE_level = min(max(0, lvl - req_lvl), 20) * 0.0125
        # Innate (non-gear, non-service) work-efficiency the engine credits before
        # gear/service WE. The default above is the ACTIVITY level-WE rule. Crafting
        # recipes have a DIFFERENT innate level-WE bonus (e.g. 0.125 vs the activity
        # formula's 0.25 at Carpentry L62), so the recipe adapter supplies the
        # correct value via `we_level_override`; without it the engine over-credits
        # innate WE, thinks WE gear hits the max_efficiency cap sooner, and picks
        # DA-heavy gearsets the real crafting metric rates worse. Activities never
        # set this attr, so their path is unchanged. (Thread 2026-07-27.)
        _we_ov = getattr(activity, "we_level_override", None)
        if _we_ov is not None:
            WE_level = float(_we_ov)
        # Per-solve step floor: crafting floors at 1 step (vs activity 10). The
        # adapter can override via `step_floor`; activities never set it.
        _sf = getattr(activity, "step_floor", None)
        if _sf is not None:
            self.STEP_FLOOR = int(_sf)
        n_tools = character.get_tool_slots()
        self._pets = tuple(pets or ())
        self._consumables = tuple(consumables or ())
        self.prepare(activity, character, skill, location, X0, S0, kappa, WE_level)
        if not self._tool_set_counts:
            self._sol_key, self._sol_refs = self._solution_key(
                activity, skill, location, base_stats, pets, consumables, input_item)
            hit = self._pool_cache.solutions.get(self._sol_key)
            if hit is not None:
                self._sol_hit = True
                return dict(hit[0])
        # Capture the axis model AFTER prepare() — a category's prepare() (e.g.
        # coins) may extend AXES/AXIS_MAP with per-activity numerator axes.
        AXES = self.AXES; AXIS_MAP = self.AXIS_MAP

        kc = dict((getattr(activity, "requirements", {}) or {}).get("keyword_counts", {}))
        input_kw = {str(getattr(ii, "reference", "")).lower()
                    for ii in (getattr(activity, "input_items", []) or [])
                    if getattr(ii, "type", None) == "keyword"}
        reqs = {k.lower(): v for k, v in kc.items() if k.lower() not in input_kw}
        for name, n in self._tool_set_counts.items():
            reqs[name] = max(n, reqs.get(name, 0))
        # A joint solve needs the highest count of each set. Ring-side states
        # supply whatever part of it their own bonuses don't need, so a pair
        # meets it when the tools have the count the ring side was scored with.
        _levels = (list(self._tool_set_levels(activity, character, skill, location))[1:]
                   if self._joint else [])
        _top = {}
        for counts in _levels:
            for name, n in counts.items():
                _top[name] = max(n, _top.get(name, 0))
        _boosted_slots = {sl for sl, lst in self._pool_cache.by_slot.items() for it in lst
                          if any(any(it is p for p in self._pool_cache.tool_sets()[name][0]) for name in _top)}
        if any(name in reqs for name in _top) or not _boosted_slots <= {"ring", *self.SINGLE}:
            self._joint_failed = True
            return None
        reqs.update(_top)
        self._ring_side = tuple(sorted(_boosted_slots - {"ring"})) if _levels else ()
        _level_sig = tuple(tuple(sorted(c.items())) for c in _levels)
        excl = {"primary", "secondary"}
        _excluded_kw = {str(x).lower() for x in getattr(wc, "EXCLUDED_TOOL_KEYWORDS", set())}
        _kwlr = tuple(sorted(
            (str(r.get("keyword", "")).lower(), str(r.get("skill", "")).lower(), int(r.get("level", 0) or 0))
            for r in ((getattr(activity, "requirements", {}) or {}).get("keyword_level_requirements") or [])
        ))

        # Locked items (column-3 exact seed). Locked tools leave the tool pool:
        # their stats join the base, their keywords count toward reqs, and they
        # free up tool slots. A locked ring is pinned to ring1 further down.
        pins = {sl: it for sl, it in (getattr(self, "PINNED", None) or {}).items() if it is not None}
        pin_tools = [it for sl, it in pins.items() if sl.startswith("tool")]
        pin_ring = next((pins[sl] for sl in ("ring1", "ring2") if sl in pins), None)
        if pins:
            self._frontier_cache = self._mitm_cache = self._tool_frontier_cache = None
        pin_tool_toks = set()
        if pin_tools:
            n_tools = max(0, n_tools - len(pin_tools))
            base_stats = dict(base_stats)
            for it in pin_tools:
                try:
                    st = it.get_stats_for_skill(skill=skill, location=location,
                                                activity=activity, character=character)
                except Exception:
                    st = {}
                for k, v in st.items():
                    if isinstance(v, (int, float)):
                        base_stats[k] = base_stats.get(k, 0) + v
                kws, toks = self._pool_cache.item_kws_tokens(it)
                pin_tool_toks |= set(toks)
                for k in set(kws):
                    if k in reqs:
                        reqs[k] -= 1
                        if reqs[k] <= 0:
                            del reqs[k]

        # ── frontier reuse fast-path (recipe-gated) ─────────────────────────
        # If a frontier cache is provided (recipe-chest solves only) and we've
        # already built the frontiers for this (skill, location, reqs, pools),
        # skip the whole expensive build (make / pool_frontier / group_collapse)
        # and go straight to the combine on the cached frontiers, rescaling the
        # A_coins numerator axis for this recipe's k.
        self._share_caps = False
        _fcache = getattr(self, "_frontier_cache", None)
        _fkey = None
        if (_fcache is not None and not getattr(self, "_ESTIMATE_ONLY", False)
                and getattr(self, "_C0", None)
                and getattr(self, "_form", "linear") == "linear"):
            # A hit rescales A_coins by C0 / (the build's C0), so the find-axis
            # weights must stand in the same proportion to C0 as the build's.
            _k_sig = tuple(sorted((a, round(float(v) / self._C0, 8))
                                  for a, v in (getattr(self, "_k", None) or {}).items()))
            # Shared frontiers are pruned with the base stats but not the
            # efficiency cap, which differs between recipes.
            self._share_caps = True
            _base = self._build_base_axis(base_stats, character, skill, location, input_item)
            _fkey = (
                self._frontier_key(character, skill, location, reqs, pets, consumables),
                tuple(self.AXES), tuple(self.MAX_AXES), tuple(self.MIN_AXES),
                _kwlr, _level_sig,
                bool(self._one_time),
                _k_sig,
                tuple(round(v / self._C0 if a == "A_coins" else v, 8)
                      for a, v in sorted(_base.items())),
            )
            _hit = _fcache.get(_fkey)
            if _hit is not None:
                _FG, _FT, _FR, _FA, _rs, _rm, _rp, _nt, _C0b = _hit
                _f = self._C0 / _C0b
                _FGr = self._rescale_acoins(_FG, _f)
                _FAr = self._rescale_acoins(_FA, _f)
                _r, _load, _s = self._combine_best(_FGr, _FAr, reqs, X0, S0, kappa, WE_level, _base)
                if _load is None:
                    return None
                self._solved_r = _r
                return self._reconstruct_gearset(_load, _rs, _rm, _rp, _nt)

        # ── generic MITM frontier cache fast-path (e.g. craft quality re-solves)
        # Reuses (F1, F2, refs) across solves with identical pools, reqs, axes,
        # kappa, WE_level, and base_axis (e.g. Good/Great/Excellent/Perfect/
        # Eternal craft cells where only target_quality/m0/use_fine vary).
        _mcache = getattr(self, "_mitm_cache", None)
        _mkey = None
        _base_pre = None
        if (_mcache is not None and getattr(self, "_MITM_ENABLED", False)
                and not getattr(self, "GREEDY_SEED_ONLY", False)
                and not getattr(self, "_ESTIMATE_ONLY", False)):
            _base_pre = self._build_base_axis(base_stats, character, skill, location, input_item)
            _mkey = (
                self._frontier_key(character, skill, location, reqs, pets, consumables),
                int(n_tools),
                tuple(self.AXES), tuple(self.MAX_AXES), tuple(self.MIN_AXES),
                round(float(kappa), 8), round(float(WE_level), 8),
                tuple((a, round(float(_base_pre.get(a, 0.0)), 8)) for a in AXES),
                _kwlr, _level_sig,
                bool(self._one_time),
            )
            _mhit = _mcache.get(_mkey)
            if _mhit is not None:
                _F1, _F2, _rs, _rm, _rp, _nt = _mhit
                self._last_opt_nodes = 0
                if _F1 is None:
                    return None
                _r, _load, _s = self._combine_best(_F1, _F2, reqs, X0, S0, kappa, WE_level, _base_pre)
                # With no feasible pair, rebuild so the branch-and-bound
                # fallback runs exactly as on a cache miss.
                if _load is not None:
                    self._solved_r = _r
                    return self._reconstruct_gearset(_load, _rs, _rm, _rp, _nt)

        _pc = self._pool_cache
        owned_qty = _pc.owned_qty
        # Drop candidates that can never satisfy the activity's tool
        # keyword-level requirement (e.g. a Mining-40 Tarsilium pickaxe for
        # "Mine adamant ore", which requires a pickaxe that itself requires
        # Mining 50). Such a tool carries the gated keyword but is invalid, so
        # it must not be a candidate — otherwise the objective (xp/coins/chest)
        # picks it whenever it out-scores a valid pickaxe and the report shows
        # an impossible gearset. Tool-keyword uniqueness guarantees only one
        # such tool is ever worn, so removing the under-level ones is exact.
        if (getattr(activity, "requirements", {}) or {}).get("keyword_level_requirements"):
            from util.optimization_utils import filter_items_failing_keyword_level_requirements
            by_slot = {
                _sl: filter_items_failing_keyword_level_requirements(_lst, activity)
                for _sl, _lst in _pc.by_slot.items()
            }
        else:
            by_slot = _pc.by_slot
        if pin_tools:
            _pin_ids = {id(x) for x in pin_tools}
            by_slot = dict(by_slot)
            by_slot["tools"] = [
                t for t in by_slot.get("tools", [])
                if id(t) not in _pin_ids
                and not (set(_pc.item_kws_tokens(t)[1]) & pin_tool_toks)]
        _ctx_item_stats = _pc.item_stats_map(skill, location, activity)

        refs_single = {}; refs_meta = {}; refs_pool = {}
        _tool_sets = _pc.tool_sets()
        _set_boosted = {id(it) for name in (*self._tool_set_counts, *_top) for it in _tool_sets[name][0]}
        # Offered even when none of their stats score, so that they fill a slot
        # that would otherwise stay empty.
        _set_fillers = {id(it) for pieces, _ in _tool_sets.values() for it in pieces}

        def make(data_items, force=False, counts=self._tool_set_counts):
            out = []
            for it in data_items:
                stats = _ctx_item_stats.get(id(it)) if id(it) not in _set_boosted else None
                if stats is None:
                    try:
                        stats = it.get_stats_for_skill(skill=skill, location=location, activity=activity,
                                                       character=character,
                                                       set_piece_counts=counts or None)
                    except Exception:
                        continue
                    if id(it) not in _set_boosted:
                        _ctx_item_stats[id(it)] = stats
                v = self._vec(stats)
                tb = 0.0
                for _sk, _sv in stats.items():
                    if _sk in AXIS_MAP:
                        continue
                    try:
                        tb += abs(float(_sv))
                    except (TypeError, ValueError):
                        pass
                kws, toks = _pc.item_kws_tokens(it)
                keep = [k for k in kws if k in reqs] if reqs else []
                if not force and not self._rel(v) and not keep and id(it) not in _set_fillers:
                    continue
                iid = _item_id(it)
                refs_single[iid] = it
                out.append(_It(iid, v, keep, toks, tb, owned_qty.get(iid, 1)))
            return out

        slots = {sl: make(by_slot.get(sl, [])) for sl in self.SINGLE}
        ring = make(by_slot.get("ring", []))
        slots["ring1"] = list(ring); slots["ring2"] = list(ring)
        if pin_ring is not None:
            # One locked ring sits in ring1; ring2 stays free. Turn off ring
            # order dedup since the two ring lists are no longer the same.
            self.DEDUP_RING_ORDER = False
            slots["ring1"] = make([pin_ring], force=True)
            if owned_qty.get(_item_id(pin_ring), 1) < 2:
                slots["ring2"] = [r for r in ring if r.id != _item_id(pin_ring)]

        def pool_frontier(items, K, headroom=None):
            """Exact tool-bundle Pareto DP with:
              1. Bitmask conflict tokens (unique tokens ignored completely).
              2. Conflict-grouped item ordering + dead-token masking (tokens
                 that cannot appear on any remaining tool are cleared immediately).
              3. Terminal (size == K) ban-free collapse during DP.
              4. Flat-tuple SFS (Sort-Filter-Skyline) Pareto merge.
              5. Final ban-free & size-free Pareto prune with empty output
                 tokens (tool tokens never affect any non-tool slot)."""
            _HV = headroom or {}
            _box = getattr(headroom, "box", None)
            _dp_box = _box and {a: (_box[a][0] + lo, _box[a][1] + hi) for a, (lo, hi) in
                                self._axis_box((), (), [(items, K)]).items()}
            _PMAXA, _PMINA, tails, _dt_opts = self._dominance_axes(_dp_box)
            _PRK = tuple(reqs)
            nax = len(AXES)
            nrk = len(_PRK)
            req_caps = tuple(reqs[k] for k in _PRK)
            max_idxs = tuple(AXES.index(a) for a in _PMAXA)
            min_idxs = tuple(AXES.index(a) for a in _PMINA)
            max_caps = tuple(_HV.get(a, None) for a in _PMAXA)
            has_caps = any(c is not None for c in max_caps)
            rng_ax = range(nax)
            rng_rk = range(nrk)

            # Identify tokens that appear on >= 2 tools (unique tokens can never conflict)
            tok_counts = defaultdict(int)
            for it in items:
                for t in it.tokens:
                    tok_counts[t] += 1
            conflict_toks = {t: (1 << b) for b, t in enumerate(
                sorted(t for t, c in tok_counts.items() if c >= 2))}

            raw_masks = []
            for it in items:
                m = 0
                for t in it.tokens:
                    bit = conflict_toks.get(t)
                    if bit:
                        m |= bit
                raw_masks.append(m)

            # Order items: non-conflicting (mask==0) first, then grouped by
            # connected component of conflict tokens (smallest components first)
            # so each token dies as early as possible.
            non_conf = [i for i, m in enumerate(raw_masks) if m == 0]
            conf_idxs = [i for i, m in enumerate(raw_masks) if m != 0]
            visited = set()
            comps = []
            for ci in conf_idxs:
                if ci in visited:
                    continue
                comp = [ci]
                visited.add(ci)
                cmask = raw_masks[ci]
                changed = True
                while changed:
                    changed = False
                    for cj in conf_idxs:
                        if cj not in visited and (raw_masks[cj] & cmask):
                            visited.add(cj)
                            comp.append(cj)
                            cmask |= raw_masks[cj]
                            changed = True
                comps.append(comp)
            comps.sort(key=len)
            ordered_idxs = non_conf + [i for comp in comps for i in comp]
            ord_items = [items[i] for i in ordered_idxs]
            ord_masks = [raw_masks[i] for i in ordered_idxs]
            ord_vecs = [tuple(it.stats.get(a, 0.0) for a in AXES) for it in ord_items]
            n_items = len(ord_items)

            # future_mask[idx] = OR of conflict masks for all items strictly after idx
            future_mask = [0] * n_items
            acc_m = 0
            for idx in range(n_items - 1, -1, -1):
                future_mask[idx] = acc_m
                acc_m |= ord_masks[idx]

            # `headroom` covers the non-tool slots only. A partial tool bundle can
            # still lose value to later tools with negative stats on a capped axis,
            # so raise the cap after item idx by their negative drag; it reaches
            # `headroom` once the last negative tool passes.
            step_caps = [max_caps] * (n_items + 1)
            if has_caps:
                drag = [0.0] * len(max_idxs)
                for idx in range(n_items - 1, -1, -1):
                    step_caps[idx + 1] = tuple(None if c is None else c - d
                                               for c, d in zip(max_caps, drag))
                    itv = ord_vecs[idx]
                    for p, ax in enumerate(max_idxs):
                        if itv[ax] < 0.0:
                            drag[p] += itv[ax]
            cur_caps = step_caps[1] if n_items else max_caps

            _ncoord = len(max_idxs) + len(min_idxs) + nrk
            _dt_sum = _sum_key(_ncoord, tails)
            _dt_fn = _unrolled_dt_maker(max_idxs, min_idxs, tuple(rng_rk), has_caps, **_dt_opts)

            def _make_dt(vt, kwt):
                dt = _dt_fn(vt, kwt, cur_caps)
                return dt, _dt_sum(dt)

            # States are (dt, ban, size, vt, kwt, comp, tb, dt_sum), kept sorted by
            # dt_sum descending; fsum rounds monotonically so a dominator's dt_sum
            # is never below the state it dominates.
            _covers = _unrolled_pair_dom(_ncoord, tails)

            def _dom(k, s):
                """k makes s redundant: at least as good on every dt coordinate
                and, while s can still take tools, no larger and banning no
                token s doesn't. Of equal dt, the higher tb survives."""
                if s[2] < K and (k[2] > s[2] or (k[1] & ~s[1])):
                    return False
                kdt = k[0]; sdt = s[0]
                if not _covers(kdt, sdt):
                    return False
                return not (k[6] < s[6] and kdt == sdt)

            _dominated = _unrolled_pool_scan(_ncoord, K, tails)
            _dominated_blk = _unrolled_pool_block_scan(_ncoord, K, tails)
            _vec_add = _unrolled_vec_add(nax)

            def _pool_blocks(lst):
                out = []
                for i in range(0, len(lst), 64):
                    sub = lst[i:i + 64]
                    bmax = sub[0][0]
                    min_sz = sub[0][2]
                    and_ban = sub[0][1]
                    for st in sub[1:]:
                        bmax = tuple(map(max, bmax, st[0]))
                        if st[2] < min_sz:
                            min_sz = st[2]
                        and_ban &= st[1]
                    out.append((bmax, sub[0][7], min_sz, and_ban, sub))
                return out

            def _drop_tail(lst, s):
                thr = s[7]
                p = len(lst) - 1
                while p >= 0 and lst[p][7] <= thr:
                    if _dom(s, lst[p]):
                        del lst[p]
                    p -= 1

            def _pool_key(s):
                return (-s[7], s[2], -s[6])

            def _prune_pool(sts):
                if len(sts) <= 1:
                    return sts
                sts.sort(key=_pool_key)
                pblocks = []
                tail = []
                for s in sts:
                    if (pblocks and _dominated_blk(s, pblocks, _NEG_INF)) or _dominated(s, tail, _NEG_INF):
                        continue
                    _drop_tail(tail, s)
                    if len(tail) >= 64 and tail[-1][7] > s[7]:
                        pblocks.extend(_pool_blocks(tail))
                        tail = [s]
                    else:
                        tail.append(s)
                kept = [st for blk in pblocks for st in blk[4]]
                kept.extend(tail)
                return kept

            def _merge_pool(fr_list, add_list):
                add_list.sort(key=_pool_key)
                fr_blk = _pool_blocks(fr_list)
                surv_blk = []
                surv_tail = []
                for a in add_list:
                    lo = a[7]
                    if _dominated_blk(a, fr_blk, lo):
                        continue
                    if (surv_blk and _dominated_blk(a, surv_blk, lo)) or _dominated(a, surv_tail, lo):
                        continue
                    _drop_tail(surv_tail, a)
                    if len(surv_tail) >= 64 and surv_tail[-1][7] > lo:
                        surv_blk.extend(_pool_blocks(surv_tail))
                        surv_tail = [a]
                    else:
                        surv_tail.append(a)
                if not surv_blk and not surv_tail:
                    return fr_list
                surv = [st for blk in surv_blk for st in blk[4]] + surv_tail
                s_blk = surv_blk + _pool_blocks(surv_tail)
                kept_fr = [s for s in fr_list if not _dominated_blk(s, s_blk, s[7])]
                kept_fr.extend(surv)
                kept_fr.sort(key=_pool_key)
                return kept_fr

            import time as _pt
            z_v = (0.0,) * nax
            z_kw = (0,) * nrk
            z_dt, z_sum = _make_dt(z_v, z_kw)
            fr = [(z_dt, 0, 0, z_v, z_kw, (), 0.0, z_sum)]
            _gen = 0; _peak = 1; _t0 = _pt.perf_counter()
            live_prev = acc_m
            for idx, it in enumerate(ord_items):
                ib = ord_masks[idx]
                fmask = future_mask[idx]
                recap = has_caps and step_caps[idx + 1] != cur_caps
                cur_caps = step_caps[idx + 1]
                itv = ord_vecs[idx]
                itkw = tuple(it.keywords.count(k) for k in _PRK) if nrk else z_kw
                it_id = it.id
                it_tb = it.tb
                add = []
                for st in fr:
                    sz = st[2]
                    if sz >= K or (ib & st[1]):
                        continue
                    nsz = sz + 1
                    nban = 0 if nsz >= K else ((st[1] | ib) & fmask)
                    nv = _vec_add(st[3], itv)
                    if nrk:
                        skw = st[4]
                        nkw = tuple(min(skw[j] + itkw[j], req_caps[j]) for j in rng_rk)
                    else:
                        nkw = z_kw
                    ndt, nsum = _make_dt(nv, nkw)
                    add.append((ndt, nban, nsz, nv, nkw, st[5] + (it_id,), st[6] + it_tb, nsum))
                _gen += len(add)
                dead_bits = live_prev & ~fmask
                if dead_bits or recap:
                    # Mask dead conflict tokens and/or tighten caps on existing fr states, then re-prune
                    if recap:
                        fr = [(ndt, s[1] & fmask, s[2], s[3], s[4], s[5], s[6], nsum)
                              for s in fr for ndt, nsum in (_make_dt(s[3], s[4]),)]
                    else:
                        fr = [(s[0], s[1] & fmask, s[2], s[3], s[4], s[5], s[6], s[7]) for s in fr]
                    if add:
                        fr.extend(add)
                    fr = _prune_pool(fr)
                elif add:
                    fr = _merge_pool(fr, add)
                live_prev = fmask
                if len(fr) > _peak:
                    _peak = len(fr)

            # Final ban-free & size-free Pareto prune (no more tools can be added,
            # and tool tokens never conflict with any non-tool slot).
            if tails:
                _dt_fn = _unrolled_dt_maker(max_idxs, min_idxs, tuple(rng_rk), has_caps,
                                            **self._dominance_axes(_box)[3])
                fr = [(_dt_fn(s[3], s[4], cur_caps), *s[1:]) for s in fr]
            final_tups = [(s[0], s[3], s[4], s[5], s[6]) for s in fr]
            final_tups = self._sfs_prune_tuples(final_tups, tails)

            _merge_ms = (_pt.perf_counter() - _t0) * 1000.0
            if _peak > 50000:
                print(f"[POOL-WARN] frontier peak {_peak} > 50000 on "
                      f"{getattr(self, '_cur_activity_name', '?')} — investigate objective-aware DP")
            if getattr(self, "_POOL_DIAG", False):
                print(f"[POOL] items={len(items)} K={K} subsets_generated={_gen} "
                      f"final_frontier={len(final_tups)} peak_frontier={_peak} "
                      f"merge_ms={_merge_ms:.0f}")
            out = []
            for i, st in enumerate(final_tups):
                pid = f"toolpool#{i}"
                refs_pool[pid] = [refs_single[c] for c in st[3]]
                kws = [k for k_i, k in enumerate(_PRK) for _ in range(st[2][k_i])] if nrk else []
                # Empty tokens: tool mutual-exclusion was already enforced inside
                # pool_frontier, so keeping tokens here would only block cand_capped.
                out.append(_It(pid, dict(zip(AXES, st[1])), kws, frozenset(), st[4]))
            return out

        # Set-piece keyword names (for the #2 prune's set exception): any key of
        # gated_stats['set_pieces'] on ANY owned item is a set keyword, so a
        # tool bearing it (e.g. an 'Adventuring Tool Set' rod) is never dropped.
        _set_names = set()
        for _lst in by_slot.values():
            for _it in _lst:
                _gs = getattr(_it, "gated_stats", None)
                if isinstance(_gs, dict) and _gs.get("set_pieces"):
                    for _sn in _gs["set_pieces"].keys():
                        _set_names.add(str(_sn).lower())
        _tool_its = make(by_slot.get("tools", []))
        self._last_tool_pool_in = len(_tool_its)   # diag (fc-preopt [FC-BNB])
        if getattr(self, "_TOOL_CAND_PRUNE", True):
            _n0 = len(_tool_its)
            _tool_its = self._prune_tool_candidates(
                _tool_its, refs_single, reqs, _excluded_kw, _set_names)
            if getattr(self, "_POOL_DIAG", False):
                print(f"[TOOL-PRUNE] {getattr(activity, 'name', '?')} "
                      f"tools {_n0} -> {len(_tool_its)}")
        if getattr(self, "_ESTIMATE_ONLY", False):
            # Cheap solve-cost estimate for shard load-balancing (LPT): the tool
            # BUNDLE-count upper bound C(T_pruned, tool_slots), computed WITHOUT
            # building the (expensive) tool frontier or the MITM combine. Reuses
            # the exact prep + prune above, so the estimate matches exactly what
            # the real solve would prune to (no divergent second code path). The
            # frontier grows combinatorially in the number of surviving tools, so
            # C(T, slots) tracks solve cost far better than a raw tool count.
            import math as _math
            _T = len(_tool_its)
            self.last_estimate_weight = _math.comb(_T, min(int(n_tools), _T)) if _T > 0 else 1
            return None
        # Tool FRONTIER build deferred (fc-preopt Step 2): it now runs after
        # base + all non-tool slot pools + set-metas are known, so the
        # saturation-headroom caps H_a = C_a - F_a - L_a can be computed and
        # applied in pool_frontier's dominance tuple. See the build below.
        self._last_tool_pool_pruned = len(_tool_its)
        self._last_n_tools = int(n_tools)
        for sl in self.SINGLE:
            slots[sl] = self._prune(slots[sl], reqs)
        # NOTE: pets/consumables are NOT quality-variant gear — pets have no
        # quality tiers and consumable "Fine" variants are distinct items (not
        # dominated), so filter_items_by_quality must NOT be applied here. It
        # also assumes objects with .name, but pets arrive as plain dicts, so
        # filtering them raised AttributeError that optimize()'s blanket except
        # swallowed to None -> every job (coins/xp/chests/new_items) silently
        # fell back to greedy. The gear/tool quality-dedup (the Wanderlust fix)
        # lives on by_slot above and is unaffected. (regression from 35a18bf1)
        _variants = []
        for counts in _levels:
            ring = make(by_slot.get("ring", []), counts=counts)
            _variants.append(({name: n - counts.get(name, 0) for name, n in _top.items()},
                              {"ring1": ring, "ring2": ring,
                               **{sl: self._prune(make(by_slot.get(sl, []), counts=counts), reqs)
                                  for sl in self._ring_side}}))
        _boosted_ids = {iid for iid, it in refs_single.items() if id(it) in _set_boosted}

        slots["pet"] = self._prune(make(pets or []), reqs)
        slots["consumable"] = self._prune(make(consumables or []), reqs)
        base = (_base_pre if _base_pre is not None
                else self._build_base_axis(base_stats, character, skill, location, input_item))

        # dynamic set meta-items from gated_stats['set_pieces'] over OWNED pieces.
        # Filter out metas whose set bonus adds ZERO gain on self.AXES beyond the
        # sum of their individual pieces: wearing the pieces separately scores the
        # same, and each extra meta grows the search.
        SLOTMAP = {"ring": "ring1", "tools": "tool0"}
        setsd = defaultdict(lambda: defaultdict(list)); thr = defaultdict(set)
        for lst in by_slot.values():
            for it in lst:
                gs = getattr(it, "gated_stats", None)
                if not isinstance(gs, dict) or not gs.get("set_pieces"):
                    continue
                for sname, ths in gs["set_pieces"].items():
                    if sname.lower() in _tool_sets:
                        continue
                    mapped_sl = SLOTMAP.get(it.slot, it.slot)
                    if mapped_sl == "tool0":
                        continue
                    setsd[sname][mapped_sl].append(it)
                    thr[sname].update(int(k) for k in ths)
        _base_vec_cache = {}
        def _item_base_vec(itm):
            k = id(itm)
            v = _base_vec_cache.get(k)
            if v is None:
                try:
                    st0 = itm.get_stats_for_skill(skill=skill, location=location, activity=activity, character=character)
                except Exception:
                    st0 = {}
                v = self._vec(st0)
                _base_vec_cache[k] = v
            return v

        metas = []
        for sname, bys in setsd.items():
            mn = min(thr[sname]) if thr[sname] else 1
            sl_list = list(bys.keys())
            for r in range(max(1, mn), len(sl_list) + 1):
                for combo in itertools.combinations(sl_list, r):
                    for chosen in itertools.product(*[bys[s] for s in combo]):
                        tot = {}; base_tot = {}; meta_tb = 0.0
                        for itm in chosen:
                            bv = _item_base_vec(itm)
                            for ax, val in bv.items():
                                base_tot[ax] = base_tot.get(ax, 0.) + val
                            try:
                                st = itm.get_stats_for_skill(skill=skill, location=location,
                                                             character=character,
                                                             set_piece_counts={sname: r})
                            except Exception:
                                st = {}
                            for ax, val in self._vec(st).items():
                                tot[ax] = tot.get(ax, 0.) + val
                            for _sk, _sv in st.items():
                                if _sk in AXIS_MAP:
                                    continue
                                try:
                                    meta_tb += abs(float(_sv))
                                except (TypeError, ValueError):
                                    pass
                        has_gain = (
                            any(tot.get(a, 0.) > base_tot.get(a, 0.) + 1e-12 for a in self.MAX_AXES)
                            or any(tot.get(a, 0.) < base_tot.get(a, 0.) - 1e-12 for a in self.MIN_AXES)
                        )
                        if not has_gain:
                            continue
                        meta_kws = [
                            str(k).lower() for x in chosen
                            for k in (getattr(x, "keywords", []) or [])
                            if str(k).lower() in reqs
                        ]
                        if pin_ring is not None and "ring1" in combo:
                            continue
                        mid = f"{sname}|{r}|" + "/".join(combo)
                        if mid in refs_meta:
                            mid += f"#{len(metas)}"
                        refs_meta[mid] = [(combo[j], chosen[j]) for j in range(len(combo))]
                        metas.append(_Meta(mid, list(combo), tot, meta_kws, [_item_id(x) for x in chosen], meta_tb,
                                           {a: v - base_tot.get(a, 0.) for a, v in tot.items()}))

        # ── tool frontier build with saturation-headroom caps (fc-preopt Step 2)
        # Now that base (incl service + level + collectibles + input), every
        # non-tool slot pool (SINGLE pruned, ring pair, pet, consumable) and the
        # set-metas are all known, compute the per-axis headroom H_a and build
        # the tool frontier capped at it. Exact per-completion (util.
        # saturation_headroom + tests/test_headroom_transform_exact.py).
        #
        # C_a (objective cap): W upper-saturates at kappa; subclasses add others
        # (DR=1.0, NMC=0.99, QO=sat) via _saturation_caps. F_a (fixed): base[a]
        # plus WE_level for the W axis. L_a (remaining-slot lower bound): the sum
        # over every non-tool slot of its cheapest candidate on axis a INCLUDING
        # the empty choice (0), plus every set-meta's min(0, contribution) — all
        # terms <= 0 so L_a is a true lower bound (conservative; extra negative
        # terms only relax the cap, never over-clip). W keeps max(.,0) so the cap
        # never goes below the old kappa-WE_level ceiling on normal stations.
        _nontool_slot_lists = [
            [*slots.get(sl, []), *(it for _, v in _variants for it in v.get(sl, ()))]
            for sl in (*self.SINGLE, "ring1", "ring2", "pet", "consumable")]

        # Early global keyword-feasibility check: if even the conservative upper
        # bound across all non-tool slots + metas + top-n_tools tools cannot
        # satisfy a required keyword count, bail immediately (skips pool_frontier
        # and MITM builds on infeasible activities/services).
        if reqs:
            _nt_cap = int(n_tools)
            for _rk, _rneed in reqs.items():
                if _rk in _top:
                    continue
                _max_sup = self._max_kw_supply(_rk, _nontool_slot_lists, metas)
                if _nt_cap > 0 and _tool_its:
                    _tks = sorted((it.keywords.count(_rk) for it in _tool_its), reverse=True)
                    _max_sup += sum(_tks[:_nt_cap])
                if _max_sup < _rneed:
                    if _mkey is not None:
                        _mcache[_mkey] = (None, None, None, None, None, 0)
                    return None
        _HV = self._compute_headroom(kappa, base, WE_level, _nontool_slot_lists, metas)
        if self.CAP_AXIS in _HV:
            _HV[self.CAP_AXIS] = max(_HV[self.CAP_AXIS], 0.0)
        # Frontier hoist (fc-preopt Step 4b): the capped tool frontier is a pure
        # function of the pruned tool pool (via skill/location), n_tools, reqs,
        # the axis model (MAX/MIN_AXES), and the headroom _HV (which folds in
        # kappa/WE_level/base/service + remaining-slot drag). Cache + reuse it
        # across an item's quality/variant cells instead of rebuilding (~132s/run
        # for a toolbox). CRUCIAL: pool_frontier has a SIDE EFFECT — it populates
        # refs_pool[bundle_id] (the map used to reconstruct the gearset). So the
        # cache stores BOTH the frontier list AND its refs_pool entries, and a hit
        # restores both; otherwise reconstruction sees empty tool slots and the
        # objective silently changes (the bug the earlier hoist attempts hit).
        _tfc = getattr(self, "_tool_frontier_cache", None)
        _tfkey = None
        _cached = None
        if _tfc is not None:
            _tfkey = (skill, str(location), int(n_tools),
                      tuple(sorted((it.id, it.qty) for it in _tool_its)),
                      frozenset(reqs.items()),
                      tuple(self.MAX_AXES), tuple(self.MIN_AXES),
                      tuple(sorted((a, round(float(h), 6)) for a, h in _HV.items())),
                      (tuple(sorted(_HV.box.items())), repr(self._factor_groups())) if _HV.box else None)
            _cached = _tfc.get(_tfkey)
        if _cached is not None:
            _cf, _crefs = _cached
            slots["tools"] = list(_cf)
            refs_pool.update(_crefs)
        else:
            slots["tools"] = pool_frontier(_tool_its, n_tools, headroom=_HV)
            if _tfkey is not None:
                _tfc[_tfkey] = (list(slots["tools"]),
                                {it.id: refs_pool[it.id]
                                 for it in slots["tools"] if it.id in refs_pool})
        self._last_tool_frontier = len(slots["tools"])

        # ── plateau-dump gating (target activity only) ────────────────────
        self._cur_activity_name = str(getattr(activity, "name", "") or "").lower()
        self._dump_active = bool(self._DUMP_PLATEAU and self._PLATEAU_TARGET
                                 and self._PLATEAU_TARGET in self._cur_activity_name)
        self._plateau_dump = []; self._plateau_seen = 0; self._plateau_hits = 0
        if self._dump_active:
            # Guarantee a COMPLETE plateau (true optimum) for just this activity
            # by lifting the node budget — a valve abort would truncate the
            # plateau and leave `best` non-optimal, breaking the incomparability
            # check. Every other activity keeps its normal budget.
            self.NODE_BUDGET = max(self.NODE_BUDGET, 30_000_000)

        if getattr(self, "_GROUP_FRONTIER_DIAG", False):
            self._measure_group_frontiers(str(getattr(activity, "name", "?")), slots, reqs)

        _want_mitm = (getattr(self, "_MITM_ENABLED", False)
                      and not getattr(self, "GREEDY_SEED_ONLY", False))
        _mitm_part = self._partition_mitm_groups(slots, metas) if _want_mitm else None
        _use_mitm = _mitm_part is not None
        if _levels and not _use_mitm:
            self._joint_failed = True
            return None
        _joint = (_top, _variants, _boosted_ids) if _levels else None
        if _want_mitm and not _use_mitm:
            print(f"[MITM-SKIP] {getattr(activity, 'name', '?')} reqs={len(reqs)} "
                  f"metas={len(metas)} partition=None")
        if _use_mitm and _fkey is not None:
            # Recipe frontier cache MISS: build the frontiers once and store them
            # (plus the reference maps needed to reconstruct the gearset) so the
            # sibling recipes at this (skill, location, reqs, pools) reuse them.
            _fr = self._mitm_frontiers(slots, metas, reqs, kappa=kappa,
                                       WE_level=WE_level, base_stats=base,
                                       part=_mitm_part, joint=_joint)
            if _levels and _fr is None:
                self._joint_failed = True
                return None
            if _fr is not None:
                _FG, _FT, _FR, _FA = _fr
                _fcache[_fkey] = (_FG, _FT, _FR, _FA, refs_single, refs_meta, refs_pool,
                                  n_tools, self._C0)
                r, load, _sm = self._combine_best(_FG, _FA, reqs, X0, S0, kappa, WE_level, base)
            else:
                # frontier over cap -> exact B&B fallback (not cacheable)
                r, load, _sb = self._optimize(slots, metas, X0, S0, kappa, WE_level, reqs, excl, base)
        elif _use_mitm:
            import time as _t
            _t0 = _t.perf_counter()
            _fr_m = self._mitm_frontiers(slots, metas, reqs, kappa=kappa,
                                         WE_level=WE_level, base_stats=base,
                                         part=_mitm_part, joint=_joint,
                                         incumbent_ctx=(X0, S0) if _mkey is None else None)
            if _levels and _fr_m is None:
                self._joint_failed = True
                return None
            if _fr_m is not None:
                _F1m, _FTm, _FRm, _F2m = _fr_m
                if _mkey is not None:
                    _mcache[_mkey] = (_F1m, _F2m, refs_single, refs_meta, refs_pool, n_tools)
                r_m, load_m, _sm = self._combine_best(_F1m, _F2m, reqs, X0, S0, kappa, WE_level, base)
            else:
                r_m, load_m, _sm = float("-inf"), None, None
            _tm = (_t.perf_counter() - _t0) * 1000.0
            _validate = getattr(self, "_MITM_VALIDATE", True)
            if load_m is None:
                # MITM bailed (combine product over cap, or no feasible combine).
                # Fall back to the B&B ALWAYS — even in MITM-only mode — so these
                # activities still get an exact result.
                _t1 = _t.perf_counter()
                r_b, load_b, _sb = self._optimize(slots, metas, X0, S0, kappa, WE_level, reqs, excl, base)
                _tb = (_t.perf_counter() - _t1) * 1000.0
                print(f"[MITM-BAIL] {getattr(activity, 'name', '?')} reqs={len(reqs)} "
                      f"-> B&B t_bnb={_tb:.0f}ms")
                r, load = r_b, load_b
            elif not _validate:
                # MITM-only: trust the (proven-exact) MITM result and SKIP the
                # slow side-by-side B&B. This is where the real speedup lands.
                print(f"[MITM-ONLY] {getattr(activity, 'name', '?')} reqs={len(reqs)} "
                      f"r_mitm={r_m:.6f} t_mitm={_tm:.0f}ms")
                r, load = r_m, load_m
            else:
                # Side-by-side validation: run the B&B too and compare.
                _t1 = _t.perf_counter()
                r_b, load_b, _sb = self._optimize(slots, metas, X0, S0, kappa, WE_level, reqs, excl, base)
                _tb = (_t.perf_counter() - _t1) * 1000.0
                _match = (abs(r_m - r_b) < 1e-9) if (r_m > float("-inf") and r_b > float("-inf")) else (r_m == r_b)
                _spd = (_tb / _tm) if _tm > 0 else 0.0
                print(f"[MITM] {getattr(activity, 'name', '?')} reqs={len(reqs)} "
                      f"r_mitm={r_m:.6f} r_bnb={r_b:.6f} match={_match} "
                      f"t_mitm={_tm:.0f}ms t_bnb={_tb:.0f}ms speedup={_spd:.1f}x")
                if _match:
                    r, load = r_m, load_m
                else:
                    print(f"[MITM] MISMATCH on {getattr(activity, 'name', '?')} -> using B&B result")
                    r, load = r_b, load_b
        elif getattr(self, "USE_DINKELBACH", False):
            r, load, _sw = self._optimize_dinkelbach(slots, metas, X0, S0, kappa, WE_level, reqs, excl, base)
        else:
            r, load, _sw = self._optimize(slots, metas, X0, S0, kappa, WE_level, reqs, excl, base)
        if self._dump_active:
            self._run_slot_order_ab(slots, metas, X0, S0, kappa, WE_level, reqs, excl, base, r)
        if load is None:
            return None
        self._solved_r = r
        gearset = self._reconstruct_gearset(load, refs_single, refs_meta, refs_pool, n_tools)
        if self.debug:
            self._debug_log(activity, character, skill, location, gearset, slots, refs_single,
                            base, X0, S0, kappa, WE_level)
        if self._dump_active:
            self._write_plateau_dump(refs_single, refs_pool, refs_meta, S0, kappa, WE_level, r)
        return gearset

    def _run_slot_order_ab(self, slots, metas, X0, S0, kappa, WE_level, reqs, excl, base, ref_r):
        """Diagnostic A/B: re-run the exact B&B under each slot-ordering strategy
        for the target activity and log node counts. Order is a pure heuristic,
        so every strategy MUST return the same optimum — a mismatch is a bug."""
        _orig = self.SLOT_ORDER_STRATEGY
        rows = []
        for strat in self._ORDER_STRATEGIES:
            self.SLOT_ORDER_STRATEGY = strat
            try:
                rr, _ld, _s = self._optimize(slots, metas, X0, S0, kappa, WE_level, reqs, excl, base)
                rows.append((strat, self._last_opt_nodes, rr, bool(self.last_run_budget_exhausted)))
            except Exception:
                rows.append((strat, -1, float("nan"), False))
        self.SLOT_ORDER_STRATEGY = _orig
        best = min((n for _s, n, _r, _e in rows if n >= 0), default=0)
        parts = []
        for strat, n, rr, exh in rows:
            mark = "*" if (n == best and n >= 0) else " "
            ok = "OK" if abs(rr - ref_r) < 1e-9 else f"R-MISMATCH({rr:.5f})"
            parts.append(f"{mark}{strat}:nodes={n}{'!' if exh else ''} {ok}")
        print(f"[SLOT-ORDER] {self._cur_activity_name} ref_r={ref_r:.5f} | " + " | ".join(parts))

    def _measure_group_frontiers(self, name, slots, reqs):
        """MITM viability probe: collapse each proposed slot-group to a Pareto
        frontier and log the sizes + combine product. Diagnostic only — never
        used by the search. Capped (bail on explosion) to bound cost."""
        try:
            AXES = self.AXES
            CAP = 5000

            def grp(cand_lists):
                fr = [{"v": {a: 0. for a in AXES}, "kw": {k: 0 for k in reqs},
                       "ban": frozenset(), "size": 0}]

                def pdom(A, B):
                    v, w = A["v"], B["v"]
                    for a in self.MAX_AXES:
                        if v[a] < w[a]:
                            return False
                    for a in self.MIN_AXES:
                        if v[a] > w[a]:
                            return False
                    if any(A["kw"][k] < B["kw"][k] for k in reqs):
                        return False
                    if not A["ban"] <= B["ban"]:
                        return False
                    return A["size"] <= B["size"]

                def prune(states):
                    kept = []
                    for s in states:
                        if any(pdom(k, s) for k in kept):
                            continue
                        kept = [k for k in kept if not pdom(s, k)]
                        kept.append(s)
                    return kept

                for cands in cand_lists:
                    add = []
                    for st in fr:
                        for it in cands:
                            if it.tokens & st["ban"]:
                                continue
                            add.append({
                                "v": {a: st["v"][a] + it.stats.get(a, 0.) for a in AXES},
                                "kw": {k: min(st["kw"][k] + it.keywords.count(k), reqs[k]) for k in reqs},
                                "ban": st["ban"] | it.tokens, "size": st["size"] + 1})
                    if len(fr) + len(add) > 6 * CAP:
                        return (CAP, True)
                    fr = prune(fr + add)
                    if len(fr) > CAP:
                        return (CAP, True)
                return (len(fr), False)

            armor = [slots.get(sl, []) for sl in self.SINGLE]
            gear_n, gear_cap = grp(armor)
            tb_n, tb_cap = grp([slots.get("tools", []), slots.get("pet", []), slots.get("consumable", [])])
            ring = slots.get("ring1", [])
            rings_n, rings_cap = grp([ring, ring])
            combine = gear_n * tb_n * rings_n
            reqinfo = "none"
            if reqs:
                reqslots = [sl for sl in slots if any(any(k in it.keywords for k in reqs) for it in slots[sl])]
                reqinfo = f"{dict(reqs)} slots={reqslots}"
            perslot = ",".join(f"{sl}={len(slots.get(sl, []))}"
                               for sl in (list(self.SINGLE) + ["ring1", "tools", "pet", "consumable"]))

            def tag(n, c):
                return f"{n}{'+' if c else ''}"
            print(f"[GROUP-FRONTIER] {name} | reqs={reqinfo} | "
                  f"gear={tag(gear_n, gear_cap)} tools_bundle={tag(tb_n, tb_cap)} "
                  f"rings={tag(rings_n, rings_cap)} | combine_product={combine}"
                  f"{'+' if (gear_cap or tb_cap or rings_cap) else ''} | perslot=[{perslot}]")
        except Exception as _e:
            print(f"[GROUP-FRONTIER] {name} error: {_e}")

    def _write_plateau_dump(self, refs_single, refs_pool, refs_meta, S0, kappa, WE_level, best_r):
        """Serialize the near-optimal plateau (item names + 6-axis vectors) to
        _PLATEAU_OUT for post-hoc Pareto-incomparability analysis."""
        import json
        AXES = self.AXES

        def _cid_name(cid):
            if cid in refs_pool:
                return "tools:[" + ", ".join(getattr(x, "name", str(x)) for x in refs_pool[cid]) + "]"
            if cid in refs_meta:
                return "set:" + str(cid)
            if cid in refs_single:
                return getattr(refs_single[cid], "name", str(cid))
            return str(cid)

        thr = best_r * (1.0 - self._PLATEAU_REL_EPS) if best_r > float("-inf") else float("-inf")
        entries = [e for e in self._plateau_dump if e[0] >= thr]
        entries.sort(key=lambda e: e[0], reverse=True)
        entries = entries[:500]
        out = {
            "activity": self._cur_activity_name,
            "best_r": best_r,
            "rel_eps": self._PLATEAU_REL_EPS,
            "leaves_seen": self._plateau_seen,
            "plateau_hits_within_eps": self._plateau_hits,
            "budget_exhausted": bool(self.last_run_budget_exhausted),
            "node_budget": self.NODE_BUDGET,
            "written": len(entries),
            "entries": [
                {"r": r, "steps": self.steps(S0, kappa, WE_level, sv),
                 "axes": {a: round(sv.get(a, 0.), 6) for a in AXES},
                 "items": [_cid_name(c) for _l, c in ch]}
                for (r, sv, ch) in entries
            ],
        }
        try:
            with open(self._PLATEAU_OUT, "w") as fh:
                json.dump(out, fh, indent=2, default=str)
            print(f"[PLATEAU] {self._cur_activity_name}: seen={self._plateau_seen} "
                  f"within_eps={self._plateau_hits} wrote={len(entries)} "
                  f"nodes={self._last_opt_nodes} dedup_ring={self.DEDUP_RING_ORDER} "
                  f"-> {self._PLATEAU_OUT} exhausted={self.last_run_budget_exhausted}")
        except Exception as _e:
            print(f"[PLATEAU] write failed: {_e}")

    def _debug_log(self, activity, character, skill, location, gearset, slots, refs_single,
                   base, X0, S0, kappa, WE_level):
        AXES = self.AXES
        _dbg_slot = self.debug_slot
        try:
            def _gv(it):
                try:
                    return self._vec(it.get_stats_for_skill(skill=skill, location=location, activity=activity, character=character))
                except Exception:
                    return {}
            s_win = {a: base.get(a, 0.) for a in AXES}
            for _sl, _it in gearset.items():
                if _it is None:
                    continue
                for a, v in _gv(_it).items():
                    s_win[a] = s_win.get(a, 0.) + v
            _raw_we = WE_level + s_win.get(self.CAP_AXIS, 0.)
            _eff = min(_raw_we, kappa)
            print(f"[EXACT_DBG] {getattr(activity, 'name', '?')} skill={skill} "
                  f"kappa(cap)={kappa} WE_level={WE_level:.4f} "
                  f"base_W={base.get(self.CAP_AXIS, 0.):.4f} base_Pxp={base.get('P_xp', 0.):.4f}")
            print(f"[EXACT_DBG]   WIN total_W={s_win.get(self.CAP_AXIS, 0.):.4f} raw_WE(lvl+gear+base)={_raw_we:.4f} "
                  f"eff={_eff:.4f} over_cap={_raw_we > kappa + 1e-9} "
                  f"Pxp={s_win.get('P_xp', 0.):.4f} B={s_win.get('B', 0.):.4f} "
                  f"R={self.score(X0, S0, kappa, WE_level, s_win):.5f} "
                  f"{_dbg_slot}={getattr(gearset.get(_dbg_slot), 'name', 'None')}")
            _chosen = gearset.get(_dbg_slot)
            _chosen_vec = _gv(_chosen) if _chosen is not None else {}
            _s_base = {a: s_win.get(a, 0.) - _chosen_vec.get(a, 0.) for a in AXES}
            _cands = slots.get(_dbg_slot) or []
            if not _cands:
                print(f"[EXACT_DBG]   (no surviving candidates for slot '{_dbg_slot}')")
            for _cand in _cands:
                _it = refs_single.get(_cand.id)
                _cv = _gv(_it) if _it is not None else dict(_cand.stats)
                _s_try = {a: _s_base.get(a, 0.) + _cv.get(a, 0.) for a in AXES}
                _raw = WE_level + _s_try.get(self.CAP_AXIS, 0.)
                print(f"[EXACT_DBG]   cand {getattr(_it, 'name', '?'):34} "
                      f"W={_cv.get(self.CAP_AXIS, 0.):.4f} B={_cv.get('B', 0.):.4f} Pxp={_cv.get('P_xp', 0.):.4f} "
                      f"tb={_cand.tb:.4f} | raw_WE={_raw:.4f} eff={min(_raw, kappa):.4f} "
                      f"over_cap={_raw > kappa + 1e-9} R={self.score(X0, S0, kappa, WE_level, _s_try):.5f}")
        except Exception as _dbg_e:
            print(f"[EXACT_DBG] logging error: {_dbg_e}")
