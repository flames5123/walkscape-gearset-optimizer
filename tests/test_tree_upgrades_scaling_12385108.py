"""Regression tests for crafting-tree "Non-owned/Locked Upgrades" fixes
reported 2026-07-13 (session 6e774780), all on the Spectral chisel tree:

  * 15435d68 — gathering-step upgrades (a better sickle/pickaxe on a
    Mine/Forage node) were MISSING from the summary list because activity
    nodes optimize on `steps_per_reward_roll`, which was excluded from
    _TREE_UPGRADE_STEP_METRICS. Fix: include `steps_per_reward_roll`.

  * 12385108 — tool upgrade deltas were ~1000x too small (a perfect
    Spectral hammer showed "-6 steps" but re-running the tree with it
    saved ~-3522). Root cause: the aggregator rescaled each alt delta
    against node.metrics.total_steps — the PER-ONE-OUTPUT cost — instead
    of the node subtree's WHOLE-TREE lp_data step total. Fix: rescale
    against the subtree lp_data.steps total, which already includes
    effective_qty (so no extra effective_qty multiply on that path).

These use synthetic nodes with the exact metric/lp_data shapes the real
snapshot carried (see the report investigation), so they pin the fix
without needing game data.
"""

import os
import sys
import unittest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from ui.crafting_tree import _aggregate_tree_upgrades  # noqa: E402


def _alt(name, uuid=None, quality=None, slot='tool0', delta=-100.0,
         delta_pct=-1.0, primary_metric='total_tree_steps_for_target::Normal',
         old_value=1000.0, rarity='ethereal', replaces='Old tool'):
    return {
        'name': name, 'uuid': uuid, 'quality': quality, 'rarity': rarity,
        'slot': slot, 'replaces': replaces,
        'primary_metric': primary_metric,
        'primary_display': 'Total Tree Steps',
        'old_value': old_value,
        'new_value': (old_value + delta) if old_value is not None else None,
        'delta': delta, 'delta_pct': delta_pct,
    }


def _node(node_id, item_name, parent_id=None, lp_steps=None,
          total_steps=None, slot_alternatives=None,
          source_type='recipe', source_id='SomeRecipe'):
    metrics = {}
    if total_steps is not None:
        metrics['total_steps'] = total_steps
    if lp_steps is not None:
        metrics['lp_data'] = {'steps': lp_steps, 'actions': 1.0}
    return {
        'node_id': node_id,
        'item_name': item_name,
        'parent_id': parent_id,
        'icon_path': f'/assets/icons/items/{item_name.lower()}.svg',
        'source_type': source_type,
        'source_id': source_id,
        'underlying_source_type': source_type,
        'underlying_source_id': source_id,
        'metrics': metrics,
        'gear_config': {'slot_alternatives': slot_alternatives or {}},
    }


class TestGatheringMetricIncluded(unittest.TestCase):
    """Bug 15435d68: steps_per_reward_roll alts (gathering nodes) must
    NOT be filtered out of the summary upgrade list."""

    def test_steps_per_reward_roll_alt_is_included(self):
        # Mining activity leaf node: metric = steps_per_reward_roll::cat:fine
        node = _node(
            'mine', 'Ectoplasm rock', parent_id='root',
            lp_steps=61644.09, total_steps=403.55,
            source_type='activity', source_id='Mine ectoplasm rocks',
            slot_alternatives={
                'alternatives': {
                    'tool0': [_alt(
                        'Spectral pickaxe (Eternal)', uuid='pick',
                        quality='Eternal', slot='tool0',
                        primary_metric='steps_per_reward_roll::cat:fine',
                        old_value=40700.04, delta=-4665.06, delta_pct=-11.46)],
                },
            },
        )
        result = _aggregate_tree_upgrades([node])
        names = [e['name'] for e in result]
        self.assertIn('Spectral pickaxe (Eternal)', names)

    def test_gathering_and_recipe_upgrades_both_present(self):
        root = _node('root', 'Spectral chisel', parent_id=None,
                     lp_steps=14132.46, total_steps=14132.46)
        forage = _node(
            'forage', 'Bones', parent_id='root',
            lp_steps=103253.64, total_steps=383.38,
            source_type='activity', source_id='Graveyard foraging',
            slot_alternatives={
                'alternatives': {
                    'tool1': [_alt(
                        'Spectral sickle (Eternal)', uuid='sick',
                        quality='Eternal', slot='tool1',
                        primary_metric='steps_per_reward_roll::cat:fine',
                        old_value=27882.20, delta=-3129.30, delta_pct=-11.22)],
                },
            },
        )
        result = _aggregate_tree_upgrades([root, forage])
        names = [e['name'] for e in result]
        self.assertIn('Spectral sickle (Eternal)', names)


class TestWholeTreeSubtreeScaling(unittest.TestCase):
    """Bug 12385108: an upgrade's saving must be scaled by the node
    subtree's WHOLE-TREE lp step total, not its per-one-output cost."""

    def _hammer_tree(self):
        # Mirrors the real snapshot: root chisel -> smelt ectoplasm -> mine.
        root = _node('root', 'Spectral chisel', parent_id=None,
                     lp_steps=14132.46, total_steps=210182.69)
        smelt = _node(
            'smelt', 'Ectoplasm', parent_id='root',
            lp_steps=21692.41, total_steps=114.85,  # per-one-output cost
            source_type='recipe', source_id='Smelt into ectoplasm',
            slot_alternatives={
                'alternatives': {
                    'tool0': [_alt(
                        'Spectral hammer (Eternal)', uuid='hammer',
                        quality='Eternal', slot='tool0',
                        primary_metric='total_tree_steps_for_target::Normal',
                        old_value=142.9515, delta=-6.4533, delta_pct=-4.51)],
                },
            },
        )
        mine = _node('mine', 'Ectoplasm rock', parent_id='smelt',
                     lp_steps=61644.09, total_steps=403.55,
                     source_type='activity', source_id='Mine ectoplasm rocks')
        return [root, smelt, mine]

    def test_hammer_delta_is_whole_tree_scale(self):
        result = _aggregate_tree_upgrades(self._hammer_tree(), effective_qty=1.0)
        hammer = next(e for e in result if e['name'] == 'Spectral hammer (Eternal)')
        # Subtree(smelt) = smelt lp 21692.41 + mine lp 61644.09 = 83336.5.
        # saving = delta_pct/100 * subtree = -0.0451 * 83336.5 ≈ -3758.
        # Must be in the thousands (matches user's observed ~-3522), NOT
        # the ~-5 the per-output base produced.
        self.assertAlmostEqual(hammer['total_delta'], -3758.0, delta=60.0)
        self.assertLess(hammer['total_delta'], -1000.0)

    def test_not_scaled_to_per_output_cost(self):
        # Guard the specific regression: with the old per-output base
        # (node.metrics.total_steps = 114.85) the answer was ~-5.18.
        result = _aggregate_tree_upgrades(self._hammer_tree(), effective_qty=1.0)
        hammer = next(e for e in result if e['name'] == 'Spectral hammer (Eternal)')
        self.assertGreater(abs(hammer['total_delta']), 100.0,
                           'delta must not collapse to the per-output scale')

    def test_effective_qty_not_double_applied_with_lp_data(self):
        # lp_data.steps already bakes in effective_qty, so passing a larger
        # effective_qty must NOT further multiply the whole-tree deltas.
        tree = self._hammer_tree()
        a = _aggregate_tree_upgrades(tree, effective_qty=1.0)
        b = _aggregate_tree_upgrades(tree, effective_qty=5.0)
        ha = next(e for e in a if e['name'] == 'Spectral hammer (Eternal)')
        hb = next(e for e in b if e['name'] == 'Spectral hammer (Eternal)')
        self.assertAlmostEqual(ha['total_delta'], hb['total_delta'], delta=0.01)

    def test_saving_never_exceeds_tree_total(self):
        # Invariant carried over from bd68b544.
        result = _aggregate_tree_upgrades(self._hammer_tree(), effective_qty=1.0)
        whole_tree = 14132.46 + 21692.41 + 61644.09
        for e in result:
            self.assertLess(abs(e['total_delta']), whole_tree)


class TestLegacyFallbackPreserved(unittest.TestCase):
    """Nodes without lp_data still use the per-node total_steps rescale
    and the effective_qty multiply (backward compatibility)."""

    def test_no_lp_data_uses_total_steps_and_effective_qty(self):
        node = _node('n', 'Widget', parent_id=None, total_steps=10000.0,
                     slot_alternatives={
                         'alternatives': {
                             'head': [_alt('Hat', uuid='h', slot='head',
                                           old_value=None, delta=-500000.0,
                                           delta_pct=-5.0)],
                         },
                     })
        # No lp_data -> legacy: delta_pct/100 * total_steps = -500, then
        # effective_qty (2.0) multiply -> -1000.
        result = _aggregate_tree_upgrades([node], effective_qty=2.0)
        self.assertAlmostEqual(result[0]['total_delta'], -1000.0, delta=0.5)


if __name__ == '__main__':
    unittest.main()
