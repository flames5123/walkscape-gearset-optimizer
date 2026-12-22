"""Saved node shapes (5.5): gear sets round-trip through the DB, unworn gear
is dropped, and a run seeded from saved shapes gives the same answers."""
from __future__ import annotations

import contextlib
import io
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import util.walkscape_constants  # noqa: E402,F401
from ui import xp_per_recipe as xpr  # noqa: E402

_FIX = ROOT / 'tests' / 'fixtures' / 'crafting_tree_status_inf_5ada5cbc.json'
_REFS = ('Material.PINE_PLANK', 'Item.PINE_TOOLBOX')


class _FakeDb:
    def __init__(self):
        self.row = None

    def get_fastest_craft_results(self, session_uuid, item_refs=None, result_type='steps'):
        return [self.row] if (self.row and result_type == xpr.HULL_TYPE) else []

    def upsert_fastest_craft_result(self, session_uuid, item_ref, variant, quality, *,
                                    result_type='steps', optimization_version=1,
                                    metrics=None, **_k):
        self.row = {'item_ref': item_ref, 'variant': variant,
                    'optimization_version': optimization_version,
                    'metrics': json.loads(json.dumps(metrics))}


def _solve(cc, ctxs, saved=None):
    out = {}
    for ref in _REFS:
        with contextlib.redirect_stdout(io.StringIO()):
            det, _k = xpr.solve_xp_unit(ref, 'normal', cc, {}, db=None, ctxs=ctxs,
                                        saved_shapes=saved)
        out[ref] = {m: round(e['xp_per_step'], 9) for m, e in det['metrics'].items() if e}
    return out


def test_key_round_trip():
    k = ('Material.X', 'recipe', 'Cut x', None, 'None', False,
         frozenset({'carpentry', 'smithing'}), True, '')
    assert xpr._key_from_str(xpr._key_to_str(k)) == k
    k2 = k[:6] + (None,) + k[7:]
    assert xpr._key_from_str(xpr._key_to_str(k2)) == k2


def test_saved_shapes_same_answers_and_unowned_dropped():
    cc = json.loads(_FIX.read_text())['character_config']
    db = _FakeDb()
    ctxs = {}
    cold = _solve(cc, ctxs)
    assert xpr.save_shapes(db, 'u', ctxs) > 0
    saved = xpr.load_shapes(db, 'u')
    assert saved
    ctxs2 = {}
    warm = _solve(cc, ctxs2, saved=saved)
    assert warm == cold
    # Gear the character no longer owns is never seeded.
    ctx = next(iter(ctxs2.values()))
    one = list(saved['corners'])[:1]
    assert xpr.seed_shapes(ctx, {'corners': {k: [{'optimized_export': 'not-an-export'}]
                                             for k in one}}) == 0
    # Same character + settings: saved proofs skip searches, same answers.
    assert saved.get('fp') and saved.get('recs')
    ctxs3 = {}
    assert _solve(cc, ctxs3, saved=saved) == cold
    c3 = next(iter(ctxs3.values()))
    c1 = next(iter(ctxs.values()))
    assert c3.solves < c1.solves
    # Changed character: proofs are not used.
    cc2 = dict(cc, _probe_change=1)
    ctxs4 = {}
    _solve(cc2, ctxs4, saved=saved)
    assert not next(iter(ctxs4.values())).saved_recs


def test_worker_delta_round_trip():
    """Browser path: each unit sends only new gear sets; the server merge of
    the deltas equals saving the contexts directly."""
    cc = json.loads(_FIX.read_text())['character_config']
    ctxs, sent = {}, set()
    db_delta, db_full = _FakeDb(), _FakeDb()
    for ref in _REFS:
        with contextlib.redirect_stdout(io.StringIO()):
            xpr.solve_xp_unit(ref, 'normal', cc, {}, db=None, ctxs=ctxs)
        d = xpr.shapes_delta(ctxs, sent)
        xpr.save_shapes(db_delta, 'u', blob=d)
    assert xpr.shapes_delta(ctxs, sent)['corners'] == {}
    xpr.save_shapes(db_full, 'u', ctxs)
    a, b = xpr.load_shapes(db_delta, 'u'), xpr.load_shapes(db_full, 'u')
    norm = lambda s: {k: sorted(json.dumps(p, sort_keys=True) for p in v)
                      for k, v in s['corners'].items()}
    assert norm(a) == norm(b) and a['fp'] == b['fp']
