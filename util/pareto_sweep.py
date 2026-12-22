"""Trade-off (Pareto) sweep between two recipe optimization goals.

The craft optimizer already handles "keep goal A above X% of its best,
then optimize goal B" (threshold weights, see Sorting.is_better_with_floors).
Sliding that X% from 0 to 100 traces the trade-off curve between A and B.
This module runs that sweep and keeps only the non-dominated points.
"""
from dataclasses import replace

# Floors are measured from the no-gear baseline, so low weights are
# usually already met. Most of the curve lives near 100%.
DEFAULT_WEIGHTS = (0, 50, 70, 80, 87, 92, 95, 98, 100)

MAX_POINTS = 12


def entry_label(entry):
    name = entry.display_name
    target = getattr(entry, 'target', None)
    return f"{name} ({target})" if target else name


def metric_value(metrics, entry):
    """Raw (un-negated) value of `entry` in a metrics dict, or None."""
    if not metrics:
        return None
    v = metrics.get(entry.metric_key)
    if v is None and getattr(entry, 'target', None):
        v = metrics.get(entry.sort.metric_key)
    if v is None:
        return None
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    if v != v or v in (float('inf'), float('-inf')):
        return None
    return v


def sweep_priorities(a, b, weights=DEFAULT_WEIGHTS):
    """[(weight, priority_list)] for each sweep step.

    weight 0   -> B first, A as tiebreak (the "all B" end)
    weight 100 -> A first, B as tiebreak (the "all A" end)
    otherwise  -> A must clear weight% of its range, then maximize B
    """
    out = []
    for w in weights:
        if w <= 0:
            pr = [replace(b, weight=100), replace(a, weight=100)]
        elif w >= 100:
            pr = [replace(a, weight=100), replace(b, weight=100)]
        else:
            pr = [replace(a, weight=int(w)), replace(b, weight=100)]
        out.append((int(w), pr))
    return out


def _better_or_equal(x, y, maximize):
    return x >= y if maximize else x <= y


def _strictly_better(x, y, maximize):
    return x > y if maximize else x < y


def pareto_front(points, a_max, b_max):
    """Drop duplicate and dominated points.

    points: dicts with numeric 'a' and 'b' (plus anything else).
    a_max / b_max: True when bigger is better for that goal.
    Returns the survivors sorted from best-A to best-B.
    """
    clean = [p for p in points if p.get('a') is not None and p.get('b') is not None]

    # Dedupe on rounded values (same trade-off = same point), keep first.
    seen = set()
    uniq = []
    for p in clean:
        k = (round(p['a'], 9), round(p['b'], 9))
        if k in seen:
            continue
        seen.add(k)
        uniq.append(p)

    front = []
    for p in uniq:
        dominated = False
        for q in uniq:
            if q is p:
                continue
            if (_better_or_equal(q['a'], p['a'], a_max) and _better_or_equal(q['b'], p['b'], b_max)
                    and (_strictly_better(q['a'], p['a'], a_max) or _strictly_better(q['b'], p['b'], b_max))):
                dominated = True
                break
        if not dominated:
            front.append(p)

    front.sort(key=lambda p: -p['a'] if a_max else p['a'])
    return front[:MAX_POINTS]


def run_pareto_sweep(opt_mod, recipe, service, character, a, b, describe,
                     weights=DEFAULT_WEIGHTS, extra_points=None, log=print):
    """Run the sweep on `opt_mod` (optimize_craft_gearsets) and return
    {'a': {...}, 'b': {...}, 'points': [...]}.

    describe(gearset, metrics) -> dict with at least 'export'; its output is
    merged into each point. extra_points are already-computed points (e.g.
    the user's own run) that join the front.
    Module globals on opt_mod are restored afterwards.
    """
    saved = (
        list(opt_mod.SORTING_PRIORITY),
        opt_mod.SORTING_WEIGHTS,
        getattr(opt_mod, 'FLOOR_BOUNDS_CACHE', None),
    )
    points = list(extra_points or [])
    try:
        # The legacy weights dict overrides per-entry weights in the
        # comparator, so it must be empty for the sweep to mean anything.
        opt_mod.SORTING_WEIGHTS = {}
        opt_mod.FLOOR_BOUNDS_CACHE = {}
        for w, pr in sweep_priorities(a, b, weights):
            opt_mod.SORTING_PRIORITY = pr
            try:
                gs, metrics, _ = opt_mod.optimize_for_service(recipe, service, character, consumable=None)
            except Exception as e:  # one bad step should not lose the curve
                log(f"[pareto] weight={w} failed: {e}")
                continue
            av, bv = metric_value(metrics, a), metric_value(metrics, b)
            log(f"[pareto] weight={w} {a.metric_key}={av} {b.metric_key}={bv}")
            if av is None or bv is None or not gs:
                continue
            pt = {'weight': w, 'a': av, 'b': bv}
            try:
                pt.update(describe(gs, metrics) or {})
            except Exception as e:
                log(f"[pareto] describe failed at weight={w}: {e}")
                continue
            points.append(pt)
    finally:
        opt_mod.SORTING_PRIORITY, opt_mod.SORTING_WEIGHTS, opt_mod.FLOOR_BOUNDS_CACHE = saved

    front = pareto_front(points, a.is_reverse, b.is_reverse)
    return {
        'a': {'key': a.metric_key, 'label': entry_label(a), 'maximize': bool(a.is_reverse)},
        'b': {'key': b.metric_key, 'label': entry_label(b), 'maximize': bool(b.is_reverse)},
        'points': front,
    }
