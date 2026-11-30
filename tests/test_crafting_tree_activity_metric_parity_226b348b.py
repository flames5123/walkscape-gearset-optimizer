"""Regression test for crafting-tree bug 226b348b (2026-07-13).

The crafting-tree activity/chest node step metric diverged from the
standalone activity optimizer (403.6 vs 408 steps per fine ectoplasm
rock for the same gear). Root cause: `_get_activity_drop_steps` /
`_get_chest_steps_per_item` called `activity.get_expected_drop_rate(
stats, character=None)`, which:

  1. fell back to my_config.get_character() — a HARDCODED default
     character, not the session's — so the level bonus was computed
     from the wrong skill level; and
  2. used the DEFAULT include_collectibles_from_character=True, which
     re-added that default character's collectibles on top of `stats`
     (which already carries the SESSION's collectibles, merged in
     calculate_node_metrics via _get_collectible_stats) — a double count.

The standalone optimizer pre-merges collectibles and calls with
include_collectibles_from_character=False, using the character only for
get_skill_level. The fix makes the tree do the same via a skill shim.

These tests assert the tree helper's call is parity-equal to the
standalone-style call (include_collectibles_from_character=False + a
skill-level provider) and is NOT equal to the old buggy
character=None / include_collectibles_from_character=True call whenever
those differ. Deterministic: no dependence on the hardcoded default
character's contents.
"""

import os
import sys
import unittest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from ui.crafting_tree import (  # noqa: E402
    _get_activity_drop_steps, _load_game_data, _SkillLevelShim,
)


def _pick_activity_and_target(game_data):
    """Find an activity + a droppable target name that get_expected_drop_rate
    returns a finite positive value for, so the test is data-drift resilient."""
    prefer = 'Mine ectoplasm rocks'
    acts = game_data.get('activities', {})
    ordered = ([prefer] if prefer in acts else []) + [k for k in acts if k != prefer]
    shim = _SkillLevelShim(70)
    for name in ordered:
        act = acts[name]
        if not getattr(act, 'drop_table', None):
            continue
        try:
            dr = act.get_expected_drop_rate(
                {}, character=shim, include_collectibles_from_character=False)
        except Exception:
            continue
        for item_name, steps in dr.items():
            if steps and steps > 0 and steps != float('inf'):
                # Resolve an item_ref that _get_activity_drop_steps can match.
                for drop in act.drop_table:
                    ref = getattr(drop, 'item_ref', None)
                    if ref:
                        return act, ref, item_name
    return None, None, None


class TestActivityDropStepsCollectibleParity(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.gd = _load_game_data()

    def test_shim_class_only_provides_skill_level(self):
        shim = _SkillLevelShim(63)
        self.assertEqual(shim.get_skill_level('mining'), 63)
        self.assertEqual(shim.get_skill_level('anything'), 63)
        self.assertEqual(shim.collectibles, [])

    def test_drop_steps_matches_no_double_count_call(self):
        act, ref, target_name = _pick_activity_and_target(self.gd)
        if act is None:
            self.skipTest('no suitable activity/target in game data')
        # `stats` deliberately carries a collectible-style WE/DR bump so a
        # double-counting re-add would visibly change the result.
        stats = {'work_efficiency': 0.5, 'double_rewards': 0.3,
                 'fine_material_finding': 2.0}
        skill_level = 70

        got = _get_activity_drop_steps(act, ref, stats, skill_level)
        # The canonical (standalone-style) computation: real level via shim,
        # collectibles NOT re-added (already the caller's responsibility).
        want = act.get_expected_drop_rate(
            stats, target_item=None,
            character=_SkillLevelShim(skill_level),
            include_collectibles_from_character=False,
        ).get(target_name)

        self.assertIsNotNone(got)
        self.assertIsNotNone(want)
        self.assertAlmostEqual(got, want, places=6)

    def test_not_using_default_character_double_count(self):
        """When the hardcoded default character HAS collectibles for the
        skill, the old (character=None, include_collectibles=True) call
        differs from the fixed call. Assert the tree helper follows the
        fixed (no double-count) path. Skipped only if the two calls happen
        to coincide for the chosen activity (nothing to distinguish)."""
        act, ref, target_name = _pick_activity_and_target(self.gd)
        if act is None:
            self.skipTest('no suitable activity/target in game data')
        stats = {'work_efficiency': 0.5, 'double_rewards': 0.3,
                 'fine_material_finding': 2.0}
        skill_level = 70

        old_buggy = act.get_expected_drop_rate(
            stats, target_item=None, character=None,
            include_collectibles_from_character=True,
        ).get(target_name)
        fixed = _get_activity_drop_steps(act, ref, stats, skill_level)

        if old_buggy is None or fixed is None:
            self.skipTest('target not resolvable in both calls')
        if abs(old_buggy - fixed) < 1e-9:
            self.skipTest('default character contributes nothing to '
                          'distinguish the two calls for this activity')
        # They differ -> the helper must be on the fixed side, i.e. equal to
        # the no-double-count computation, not the buggy one.
        want = act.get_expected_drop_rate(
            stats, target_item=None,
            character=_SkillLevelShim(skill_level),
            include_collectibles_from_character=False,
        ).get(target_name)
        self.assertAlmostEqual(fixed, want, places=6)
        self.assertNotAlmostEqual(fixed, old_buggy, places=6)


if __name__ == '__main__':
    unittest.main()
