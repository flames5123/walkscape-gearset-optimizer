"""XP per Recipe oracle math: score matches the per-item formula and the B&B
bound is admissible (never below any completion's score)."""
from __future__ import annotations

import math
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from util.exact_gearset_optimizer import ExactGearsetOptimizer  # noqa: E402
from util.exact_craft_xp_optimizer import ExactCraftXpOptimizer  # noqa: E402
from ui import xp_per_recipe as xpr  # noqa: E402

S0, KAPPA, WE = 120.0, 1.0, 0.1
X0 = 30.0


def _opt(**kw):
    base = dict(output_qty=2, alpha=1.0, beta=0.8, xm=50.0, sm=40.0, count_xp=True)
    base.update(kw)
    return ExactCraftXpOptimizer(**base)


def _vec(opt, raw):
    v = {a: 0.0 for a in opt.AXES}
    v.update(opt._vec(raw))
    return v


RAW = {'work_efficiency': 0.3, 'double_action': 0.2, 'double_rewards': 0.25,
       'no_materials_consumed': 0.1, 'bonus_xp_percent': 0.15, 'bonus_xp_add': 2.0}


def _per_item(opt, raw, xm, sm, beta):
    s = _vec(opt, raw)
    st = ExactGearsetOptimizer.steps(opt, S0, KAPPA, WE, s)
    xp_a = (X0 + raw.get('bonus_xp_add', 0)) * (1 + raw.get('bonus_xp_percent', 0))
    K = xm - beta * sm
    mat = K if K >= 0 else (1 - raw.get('no_materials_consumed', 0)) * K
    top = xp_a - beta * st + mat
    d = 2 * (1 + raw.get('double_rewards', 0)) if top < 0 else 2
    return opt.score(X0, S0, KAPPA, WE, s), top / d


def test_score_negative_top_uses_dr_and_nmc():
    # Children cost more than they pay (K < 0): NMC and DR both help.
    got, want = _per_item(_opt(xm=10.0, sm=60.0), RAW, 10.0, 60.0, 0.8)
    assert want < 0 and math.isclose(got, want, rel_tol=1e-12)


def test_score_positive_top_ignores_dr_and_nmc():
    # XP-rich subtree: keep full inputs and ignore extra outputs.
    got, want = _per_item(_opt(beta=0.1, xm=80.0, sm=10.0), RAW, 80.0, 10.0, 0.1)
    assert want > 0 and math.isclose(got, want, rel_tol=1e-12)


def test_dr_and_nmc_are_one_way():
    opt = _opt(xm=10.0, sm=60.0)
    assert 'dr' in opt.MAX_AXES and 'nmc' in opt.MAX_AXES
    assert 'dr_n' not in opt.AXES and 'nmc_n' not in opt.AXES
    rng = random.Random(3)
    for _ in range(200):
        o = _opt(beta=rng.uniform(0, 3), xm=rng.uniform(0, 80), sm=rng.uniform(0, 80))
        raw = _rand_item(rng)
        lo = o.score(X0, S0, KAPPA, WE, _vec(o, raw))
        hi = o.score(X0, S0, KAPPA, WE, _vec(o, dict(raw, double_rewards=raw['double_rewards'] + 0.2,
                                                     no_materials_consumed=raw['no_materials_consumed'] + 0.1)))
        assert hi >= lo - 1e-12


def test_non_counting_node_drops_xp_axes():
    opt = _opt(count_xp=False)
    assert 'A_xp' not in opt.AXES and 'P_xp' not in opt.AXES


def _rand_item(rng):
    return {'work_efficiency': rng.uniform(-0.1, 0.3), 'double_action': rng.uniform(0, 0.15),
            'double_rewards': rng.uniform(-0.05, 0.2), 'no_materials_consumed': rng.uniform(-0.05, 0.15),
            'bonus_xp_percent': rng.uniform(0, 0.1), 'bonus_xp_add': rng.uniform(0, 2),
            'steps_percent': rng.uniform(-0.05, 0.05)}


def test_bound_is_admissible_random():
    rng = random.Random(7)
    for trial in range(300):
        opt = _opt(beta=rng.uniform(0, 3), xm=rng.uniform(0, 80), sm=rng.uniform(0, 80),
                   alpha=1.0)
        prefix = _vec(opt, _rand_item(rng))
        rest = [_vec(opt, _rand_item(rng)) for _ in range(3)]
        R = {}
        for a in opt.AXES:
            if a in opt.MAX_AXES:
                R[a] = sum(max(r.get(a, 0.0), 0.0) for r in rest)
            else:
                R[a] = sum(min(r.get(a, 0.0), 0.0) for r in rest)
        ub = opt.bound_value(X0, S0, KAPPA, WE, prefix, R)
        # every completion (any subset of the remaining items)
        for mask in range(8):
            s = dict(prefix)
            for i, r in enumerate(rest):
                if mask & (1 << i):
                    for a in opt.AXES:
                        s[a] = s.get(a, 0.0) + r.get(a, 0.0)
            assert opt.score(X0, S0, KAPPA, WE, s) <= ub + 1e-9, (trial, mask)


def test_metric_skill_sets():
    arts = xpr.artisan_skills()
    assert {'carpentry', 'smithing', 'crafting'} <= arts
    assert xpr.counting_skills('total', 'crafting') is None
    assert xpr.counting_skills('artisan', 'crafting') == frozenset(arts)
    assert xpr.counting_skills('final', 'Crafting'.lower()) == frozenset({'crafting'})
    xp = {'crafting': 10.0, 'mining': 5.0}
    assert xpr.metric_xp(xp, None) == 15.0
    assert xpr.metric_xp(xp, frozenset({'crafting'})) == 10.0


def test_skill_chips_follow_artisan_set():
    ids = {c['id'] for c in xpr.skill_chips()}
    assert ids == {f'skill:{s}' for s in xpr.artisan_skills()}


def test_disposal_points_never_worse():
    kid = xpr.Point(20.0, {'mining': 40.0})
    p = xpr.Point(30.0, {'smithing': 6.0, 'mining': 32.0}, None, (kid,), (0.8,), dr=0.25, nmc=0.2)
    pts = xpr._disposal_points(p, [1.0], is_root=False)
    assert len(pts) == 4
    # NMC ignored: child share grows by 1/(1-NMC); DR ignored: all x (1+DR).
    nmc_ign = pts[1]
    assert math.isclose(nmc_ign.s, 30.0 + 0.25 * 0.8 * 20.0)
    assert math.isclose(nmc_ign.xp['mining'], 32.0 + 0.25 * 0.8 * 40.0)
    assert math.isclose(pts[2].s, 30.0 * 1.25)
    for R in (0.5, 1.0, 1.5, 3.0):
        best = max(pts, key=lambda q: q.val(R, None))
        assert best.val(R, None) >= p.val(R, None)
    root = xpr.Point(30.0, {'smithing': 6.0}, None, (kid,), (0.8,), dr=0.25, nmc=0.2, opc=1.25)
    rpts = xpr._disposal_points(root, [1.0], is_root=True)
    assert len(rpts) == 4
    # DR ignored at the root: same ratio, same per-craft totals.
    q = rpts[2]
    assert math.isclose(q.x(None) / q.s, root.x(None) / root.s)
    assert math.isclose(q.s * q.opc, root.s * root.opc)


def test_gear_map_round_trip():
    nodes = [{'node_id': 'r', 'parent_id': None, 'item_id': 'Item.A'},
             {'node_id': 'c', 'parent_id': 'r', 'item_id': 'Material.B'}]
    kid = xpr.Point(5.0, {}, {'optimized_export': 'K'})
    root = xpr.Point(9.0, {}, None, (kid,), (1.0,))
    gm = xpr.gear_map(nodes, root)
    assert gm == {'Item.A>Material.B#0': {'optimized_export': 'K'}}
    assert xpr.apply_gear_map(nodes, gm) == 1
    assert nodes[1]['gear_config']['optimized_export'] == 'K'


def test_fine_input_xp_bonus():
    import util.walkscape_constants  # noqa: F401
    from ui.crafting_tree import _uses_fine_inputs, _xp_per_action
    # Game order: (base * (1 + 0.75 fine) + add) * (1 + pct).
    assert math.isclose(_xp_per_action(100, 2, 0.1), 110.0 + 2.2)
    assert math.isclose(_xp_per_action(100, 2, 0.1, True), (175 + 2) * 1.1)
    assert _uses_fine_inputs(['Material.PINE_LOGS'], True)
    assert not _uses_fine_inputs(['Material.PINE_LOGS'], False)
    assert not _uses_fine_inputs(['Item.NOT_A_MATERIAL'], True)
