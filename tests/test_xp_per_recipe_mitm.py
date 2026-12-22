"""The XP recipe oracle's meet-in-the-middle combine gives the same answers
as its branch-and-bound (the score is monotone in every axis under free
disposal), with and without the per-run frontier cache."""
from __future__ import annotations

import contextlib
import io
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import util.walkscape_constants  # noqa: E402,F401
import util.exact_craft_xp_optimizer as xo  # noqa: E402
from ui import xp_per_recipe as xpr  # noqa: E402

_FIX = ROOT / 'tests' / 'fixtures' / 'crafting_tree_status_inf_5ada5cbc.json'
_REFS = ('Material.PINE_PLANK', 'Item.PINE_TOOLBOX')


def _run(mitm, cache):
    cc = json.loads(_FIX.read_text())['character_config']
    old = (xo.MITM_ON, xo.MITM_VALIDATE)
    xo.MITM_ON, xo.MITM_VALIDATE = mitm, False
    out, ctx = {}, None
    try:
        for ref in _REFS:
            with contextlib.redirect_stdout(io.StringIO()):
                nodes, gs, gd = xpr.base_tree(ref, 'normal', cc, {}, db=None)
                if ctx is None:
                    ctx = xpr.XpContext('t', cc, {}, gs, gd)
                    if not cache:
                        ctx.mitm_memo = None
                ctx.gs = gs
                det = xpr.solve_xp_item_variant(ref, 'normal', ctx, nodes)
            out[ref] = {m: round(e['xp_per_step'], 9)
                        for m, e in det['metrics'].items() if e}
    finally:
        xo.MITM_ON, xo.MITM_VALIDATE = old
    return out


def test_gather_mitm_matches_branch_and_bound(monkeypatch):
    """The quick one-way gather run is only trusted below 0; the result must
    equal always running the two-way (finds not disposable) search."""
    cc = json.loads(_FIX.read_text())['character_config']
    ref = 'Material.PINE_PLANK'

    def solve():
        with contextlib.redirect_stdout(io.StringIO()):
            nodes, gs, gd = xpr.base_tree(ref, 'fine', cc, {}, db=None)
            ctx = xpr.XpContext('t', cc, {}, gs, gd)
            det = xpr.solve_xp_item_variant(ref, 'fine', ctx, nodes)
        return {m: round(e['xp_per_step'], 9) for m, e in det['metrics'].items() if e}

    fast = solve()
    # Same answers from the gather branch-and-bound (no MITM).
    monkeypatch.setattr(xo, 'GATHER_MITM', False)
    assert solve() == fast


def test_mitm_matches_branch_and_bound():
    bnb = _run(False, False)
    assert bnb[_REFS[0]]
    assert _run(True, False) == bnb
    assert _run(True, True) == bnb


def test_tree_shows_disposal_plan():
    """The stored gear map (with DR/NMC ignore flags) rebuilds a tree whose
    root XP/step equals the reported number."""
    from ui.crafting_tree import calculate_tree
    cc = json.loads(_FIX.read_text())['character_config']
    ref = 'Item.PINE_TOOLBOX'
    with contextlib.redirect_stdout(io.StringIO()):
        nodes, gs, gd = xpr.base_tree(ref, 'normal', cc, {}, db=None)
        ctx = xpr.XpContext('t', cc, {}, gs, gd)
        det = xpr.solve_xp_item_variant(ref, 'normal', ctx, nodes)
    e = det['metrics']['total']
    assert any(v.get('xp_ignore_dr') or v.get('xp_ignore_nmc') for v in e['gear_map'].values())
    with contextlib.redirect_stdout(io.StringIO()):
        n2, gs2, gd2 = xpr.base_tree(ref, 'normal', cc, {}, db=None)
        xpr.apply_gear_map(n2, e['gear_map'])
        calculate_tree(n2, gs2, gd2, cc)
    m = xpr._root(n2)['metrics']
    assert abs(xpr.metric_xp(m['xp'], None) / m['total_steps'] - e['xp_per_step']) < 1e-9
