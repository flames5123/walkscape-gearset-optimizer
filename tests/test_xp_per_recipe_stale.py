"""XP per Recipe stale reasons, run planning and the skipped-row marker."""
from __future__ import annotations

import os
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import util.walkscape_constants  # noqa: E402,F401
from ui.database import DatabaseManager  # noqa: E402
from ui import xp_per_recipe as xpr  # noqa: E402

SID = "sess-xp-stale"


def _scope(cat, ref, reason):
    return SimpleNamespace(category=cat, source_name=ref, reason=reason)


class StaleReasonsTest(unittest.TestCase):
    def test_only_xp_scopes_count(self):
        scopes = [_scope('fastest_craft', 'Item.A', 'item_change'),
                  _scope('xp_per_recipe', 'Item.A', 'version_bump'),
                  _scope('fastest_craft', 'Item.B', 'item_change'),
                  _scope('xp', 'mining', 'input_change')]
        db = DatabaseManager(":memory:")
        with mock.patch('util.stats_report.stale_detector.detect_stale_scopes',
                        return_value=scopes):
            self.assertEqual(xpr.xp_stale_reasons(db, SID, None), {'Item.A': 'version_bump'})
        with mock.patch('util.stats_report.stale_detector.detect_stale_scopes',
                        return_value=scopes):
            self.assertEqual(xpr.xp_stale_items(db, SID, None), {'Item.A'})


class PlanTest(unittest.TestCase):
    def setUp(self):
        self.db = DatabaseManager(":memory:")
        self.items = [{'output_ref': 'Material.P', 'recipe_name': 'Cut p', 'skills': ['carpentry']},
                      {'output_ref': 'Material.Q', 'recipe_name': 'Cut q', 'skills': ['carpentry']}]

    def _plan(self, stale=None):
        with mock.patch.object(xpr, 'enumerate_xp_items', return_value=self.items), \
                mock.patch.object(xpr, 'variants_for', return_value=['normal']):
            return xpr.plan_xp_units(self.db, SID, {'carpentry'}, stale_refs=stale)

    def test_missing_rows_are_planned(self):
        self.assertEqual([u['ref'] for u in self._plan()], ['Material.P', 'Material.Q'])

    def test_fresh_row_skipped_stale_row_kept(self):
        xpr.persist_xp_row(self.db, SID, 'Material.P', 'normal', {'skipped': 'x'})
        self.assertEqual([u['ref'] for u in self._plan()], ['Material.Q'])
        self.assertEqual([u['ref'] for u in self._plan({'Material.P'})],
                         ['Material.P', 'Material.Q'])
        self.assertEqual(self._plan()[0]['recipe_name'], 'Cut q')


class SkippedMarkerTest(unittest.TestCase):
    def test_none_detail_stores_hidden_marker(self):
        db = DatabaseManager(":memory:")
        self.assertFalse(xpr.persist_xp_unit(db, SID, 'Cut x', 'Material.X', 'normal',
                                             None, [], {}, {}))
        rows = db.get_fastest_craft_results(SID, result_type=xpr.RESULT_TYPE)
        self.assertEqual([r['item_ref'] for r in rows], ['Material.X'])
        self.assertEqual(xpr.group_xp_results_for_ui(rows), [])
        self.assertFalse(xpr.owned_is_stale(rows[0], {}))


if __name__ == '__main__':
    unittest.main()


def test_input_craft_stale_any_depth():
    """An XP row goes stale when a crafted input at any depth has a changed
    Steps per Recipe row (6.2)."""
    import util.walkscape_constants  # noqa: F401
    from ui import xp_per_recipe as xpr
    out = xpr.input_craft_stale({'Item.PINE_TOOLBOX', 'Material.PINE_PLANK'},
                                {'Material.PINE_PLANK': 'item_change'})
    assert 'Item.PINE_TOOLBOX' in out and 'pine plank' in out['Item.PINE_TOOLBOX']
    assert 'Material.PINE_PLANK' not in out
    assert xpr.input_craft_stale({'Item.PINE_TOOLBOX'}, {'Material.ADAMANT_BAR': 'x'}) == {}


def test_xp_gather_keys_cover_deep_gathers():
    """3.2: every gather of every route, any depth, incl. fine keys."""
    import util.walkscape_constants  # noqa: F401
    from ui import xp_per_recipe as xpr
    keys = xpr.xp_gather_keys({'Item.PINE_TOOLBOX'})
    assert 'target_items::log::pine_logs::NONE::NONE' in keys
    assert 'target_items::log::pine_logs_(fine)::NONE::NONE' in keys
    assert not any('toolbox' in k for k in keys)
