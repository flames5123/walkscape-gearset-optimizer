"""Regression tests for the _aggregate_tree_upgrades helper that
builds summary.tree_upgrades from per-node gear_config.slot_alternatives.

Feature requested 2026-05-19: a summary "Non-owned/Locked Upgrades"
section that lists each upgrade item once with the TOTAL step savings
across every node it improves, plus a per-node breakdown.

Scope of tests:
  - Aggregates non-owned + locked alternatives
  - Groups by (uuid, quality) so qualities are distinct
  - Sums delta across nodes that share the same item
  - Skips alts whose primary_metric isn't in step units (defensive
    against future regressions where MATERIALS or other non-step
    metrics slip into the alt list)
  - Locked-sticky: if any node sees the item as locked, the aggregate
    is locked and missing_requirements union all unique strings
  - Sorted ascending by total_delta so biggest savings (most-negative)
    are first
"""

import os
import sys
import unittest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from ui.crafting_tree import _aggregate_tree_upgrades  # noqa: E402


def _alt(name, uuid=None, quality=None, slot='hands', delta=-100.0,
         delta_pct=-1.0, primary_metric='total_tree_steps_for_target::Perfect',
         missing_requirements=None, rarity='common', replaces='Tree scaling claws'):
    """Build an alt dict matching what compute_slot_alternatives emits."""
    out = {
        'name': name,
        'uuid': uuid,
        'quality': quality,
        'rarity': rarity,
        'slot': slot,
        'replaces': replaces,
        'primary_metric': primary_metric,
        'primary_display': 'Total Tree Steps for X Quality',
        'old_value': 1000.0,
        'new_value': 1000.0 + delta,
        'delta': delta,
        'delta_pct': delta_pct,
    }
    if missing_requirements is not None:
        out['missing_requirements'] = missing_requirements
        out['is_locked'] = True
    return out


def _node(node_id, item_name, source_type='recipe', source_id='SomeRecipe',
          slot_alternatives=None):
    return {
        'node_id': node_id,
        'item_name': item_name,
        'icon_path': f'/assets/icons/items/{item_name.lower()}.svg',
        'source_type': source_type,
        'source_id': source_id,
        'underlying_source_type': source_type,
        'underlying_source_id': source_id,
        'gear_config': {
            'slot_alternatives': slot_alternatives or {},
        },
    }


class TestAggregateTreeUpgrades(unittest.TestCase):

    def test_empty_input_returns_empty_list(self):
        self.assertEqual(_aggregate_tree_upgrades([]), [])
        self.assertEqual(_aggregate_tree_upgrades(None), [])

    def test_node_without_slot_alternatives_skipped(self):
        nodes = [{'node_id': 'a', 'item_name': 'X', 'gear_config': {}}]
        self.assertEqual(_aggregate_tree_upgrades(nodes), [])

    def test_single_node_single_alt(self):
        nodes = [_node('n1', 'Bamboo toolbox', slot_alternatives={
            'alternatives': {
                'hands': [_alt('Spectral handwear (Eternal)',
                               uuid='u1', quality='Eternal',
                               delta=-1500.0, delta_pct=-2.5)],
            },
        })]
        result = _aggregate_tree_upgrades(nodes)
        self.assertEqual(len(result), 1)
        entry = result[0]
        self.assertEqual(entry['name'], 'Spectral handwear (Eternal)')
        self.assertEqual(entry['quality'], 'Eternal')
        self.assertEqual(entry['total_delta'], -1500.0)
        self.assertFalse(entry['is_locked'])
        self.assertEqual(len(entry['nodes']), 1)
        self.assertEqual(entry['nodes'][0]['node_id'], 'n1')
        self.assertEqual(entry['nodes'][0]['delta'], -1500.0)

    def test_same_item_quality_aggregates_across_nodes(self):
        """A ring that's an upgrade in 3 different nodes should appear
        once with the SUMMED total_delta and 3 entries in nodes[]."""
        ring = lambda d: _alt('Wholly ring', uuid='ring-uuid', slot='ring1',
                              delta=d, replaces='Gold ring')
        nodes = [
            _node('n1', 'Toolbox', slot_alternatives={
                'alternatives': {'ring1': [ring(-200)]},
            }),
            _node('n2', 'Plank', slot_alternatives={
                'alternatives': {'ring1': [ring(-150)]},
            }),
            _node('n3', 'Logs', slot_alternatives={
                'alternatives': {'ring1': [ring(-300)]},
            }),
        ]
        result = _aggregate_tree_upgrades(nodes)
        self.assertEqual(len(result), 1)
        entry = result[0]
        self.assertEqual(entry['name'], 'Wholly ring')
        self.assertEqual(entry['total_delta'], -650.0)
        self.assertEqual(len(entry['nodes']), 3)
        node_ids = [n['node_id'] for n in entry['nodes']]
        self.assertEqual(set(node_ids), {'n1', 'n2', 'n3'})

    def test_different_qualities_kept_separate(self):
        """Spectral handwear (Perfect) and (Eternal) are distinct
        upgrades; aggregator must not merge them."""
        nodes = [_node('n1', 'Toolbox', slot_alternatives={
            'alternatives': {
                'hands': [
                    _alt('Spectral handwear (Perfect)', uuid='hw',
                         quality='Perfect', delta=-2500),
                    _alt('Spectral handwear (Eternal)', uuid='hw',
                         quality='Eternal', delta=-4400),
                ],
            },
        })]
        result = _aggregate_tree_upgrades(nodes)
        self.assertEqual(len(result), 2)
        names = sorted(e['name'] for e in result)
        self.assertEqual(names, ['Spectral handwear (Eternal)',
                                 'Spectral handwear (Perfect)'])

    def test_locked_sticky_and_missing_requirements_unioned(self):
        """If an item is locked on any node the aggregate stays locked
        and missing_requirements is the union across nodes."""
        nodes = [
            _node('n1', 'Toolbox', slot_alternatives={
                'locked_alternatives': {
                    'hands': [_alt('Bogwood gloves', uuid='bg',
                                   delta=-300,
                                   missing_requirements=['Halfling Rebels reputation 30 (have 10)'])],
                },
            }),
            _node('n2', 'Plank', slot_alternatives={
                'locked_alternatives': {
                    'hands': [_alt('Bogwood gloves', uuid='bg',
                                   delta=-200,
                                   missing_requirements=['Carpentry Lv.40'])],
                },
            }),
        ]
        result = _aggregate_tree_upgrades(nodes)
        self.assertEqual(len(result), 1)
        entry = result[0]
        self.assertTrue(entry['is_locked'])
        self.assertEqual(set(entry['missing_requirements']),
                         {'Halfling Rebels reputation 30 (have 10)',
                          'Carpentry Lv.40'})
        self.assertEqual(entry['total_delta'], -500)

    def test_locked_in_one_node_unlocked_in_another_stays_locked(self):
        """If user has the item but it's locked behind requirements on
        ONE node (e.g. a different skill on that node), the aggregate
        flag should reflect the locked state — pragmatically the user
        can't use it as a tree-wide upgrade without unlocking."""
        nodes = [
            _node('n1', 'Toolbox', slot_alternatives={
                'alternatives': {  # non-owned (or non-locked here)
                    'hands': [_alt('Item X', uuid='xx', delta=-500)],
                },
            }),
            _node('n2', 'Plank', slot_alternatives={
                'locked_alternatives': {
                    'hands': [_alt('Item X', uuid='xx', delta=-300,
                                   missing_requirements=['Crafting Lv.50'])],
                },
            }),
        ]
        result = _aggregate_tree_upgrades(nodes)
        self.assertEqual(len(result), 1)
        entry = result[0]
        self.assertTrue(entry['is_locked'])
        self.assertEqual(entry['missing_requirements'], ['Crafting Lv.50'])
        self.assertEqual(entry['total_delta'], -800)

    def test_skips_non_step_metrics(self):
        """Alts with materials_for_target / steps_per_reward_roll
        primary_metric have deltas in non-step units; aggregating them
        with tree-step alts would produce nonsense totals. The
        aggregator must skip them entirely."""
        nodes = [_node('n1', 'Plank', slot_alternatives={
            'alternatives': {
                'head': [
                    _alt('Tinted woodworking glasses (Normal)',
                         uuid='tw', quality='Normal',
                         primary_metric='materials_for_target',
                         delta=-0.0086),
                    _alt('Should be included',
                         uuid='ok',
                         primary_metric='total_tree_steps_for_target::Perfect',
                         delta=-1500),
                ],
            },
        })]
        result = _aggregate_tree_upgrades(nodes)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]['name'], 'Should be included')

    def test_sorted_by_total_delta_descending(self):
        """List output puts least-negative (smallest savings) first.
        User feedback 2026-05-19: worst is most-achievable, surface it
        first; users scroll for bigger goals."""
        nodes = [_node('n1', 'Toolbox', slot_alternatives={
            'alternatives': {
                'hands': [
                    _alt('Small saving', uuid='a', delta=-100),
                    _alt('Big saving', uuid='b', delta=-2000),
                    _alt('Tiny saving', uuid='c', delta=-50),
                    _alt('Medium saving', uuid='d', delta=-500),
                ],
            },
        })]
        result = _aggregate_tree_upgrades(nodes)
        names_in_order = [e['name'] for e in result]
        self.assertEqual(names_in_order,
                         ['Tiny saving', 'Small saving',
                          'Medium saving', 'Big saving'])

    def test_non_owned_and_locked_merge_under_same_key(self):
        """If the SAME item appears as non-owned on one node and locked
        on another, they aggregate under the same key with the
        locked-sticky rule applied."""
        nodes = [
            _node('n1', 'Toolbox', slot_alternatives={
                'alternatives': {
                    'hands': [_alt('Same item', uuid='same', delta=-500)],
                },
            }),
            _node('n2', 'Plank', slot_alternatives={
                'locked_alternatives': {
                    'hands': [_alt('Same item', uuid='same', delta=-200,
                                   missing_requirements=['Some req'])],
                },
            }),
        ]
        result = _aggregate_tree_upgrades(nodes)
        self.assertEqual(len(result), 1)
        entry = result[0]
        self.assertTrue(entry['is_locked'])
        self.assertEqual(entry['total_delta'], -700)
        self.assertEqual(len(entry['nodes']), 2)

    def test_node_breakdown_carries_source_metadata(self):
        """Per-node entries should include source_type + source_id +
        slot so the UI can label "Recipe: Woodwork a bamboo toolbox /
        Hands". underlying_source_* preferred over source_*."""
        nodes = [_node('n1', 'Toolbox',
                       source_type='best',
                       source_id='__best__',
                       slot_alternatives={
                           'alternatives': {
                               'ring1': [_alt('Wholly ring', uuid='wr',
                                              slot='ring1', delta=-100)],
                           },
                       })]
        # Override underlying_* to specific values
        nodes[0]['underlying_source_type'] = 'recipe'
        nodes[0]['underlying_source_id'] = 'Woodwork a bamboo toolbox'
        result = _aggregate_tree_upgrades(nodes)
        self.assertEqual(len(result), 1)
        n = result[0]['nodes'][0]
        # The aggregator prefers underlying_source_* so a "Best (auto)"
        # parent resolves to the concrete recipe.
        self.assertEqual(n['source_type'], 'recipe')
        self.assertEqual(n['source_id'], 'Woodwork a bamboo toolbox')
        self.assertEqual(n['slot'], 'ring1')
        self.assertEqual(n['replaces'], 'Tree scaling claws')

    def test_per_node_breakdown_sorted_by_savings(self):
        """Within an entry, the nodes list is sorted biggest savings
        first so the per-node detail table reads top-down by impact."""
        ring = lambda d: _alt('Wholly ring', uuid='wr', slot='ring1',
                              delta=d)
        nodes = [
            _node('n1', 'A', slot_alternatives={
                'alternatives': {'ring1': [ring(-100)]},
            }),
            _node('n2', 'B', slot_alternatives={
                'alternatives': {'ring1': [ring(-300)]},
            }),
            _node('n3', 'C', slot_alternatives={
                'alternatives': {'ring1': [ring(-200)]},
            }),
        ]
        result = _aggregate_tree_upgrades(nodes)
        self.assertEqual(len(result), 1)
        deltas_in_order = [n['delta'] for n in result[0]['nodes']]
        self.assertEqual(deltas_in_order, [-300, -200, -100])

    def test_summary_field_initialised_in_empty_summary(self):
        """_empty_summary() should include 'tree_upgrades': [] so
        clients (frontend, callers expecting the field) don't crash on
        a pre-aggregation summary shape."""
        from ui.crafting_tree import _empty_summary
        s = _empty_summary()
        self.assertIn('tree_upgrades', s)
        self.assertEqual(s['tree_upgrades'], [])


# ---------------------------------------------------------------------------
# Frontend source pinning — ensure the SummaryDashboard render method
# wires the new section after the existing sections (per user spec
# "under the final section") and the click handlers are present.
# ---------------------------------------------------------------------------

class TestFrontendSourceHasUpgradesSection(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        path = os.path.join(_ROOT, 'ui', 'static', 'js', 'components',
                            'crafting-tree-summary.js')
        with open(path, encoding='utf-8') as fh:
            cls.src = fh.read()

    def test_render_calls_render_tree_upgrades(self):
        body = self.src
        self.assertIn('_renderTreeUpgrades(rawSummary.tree_upgrades)', body,
                      'render() must call _renderTreeUpgrades and pass '
                      'rawSummary.tree_upgrades.')
        # Ensure it's after _renderStepsBreakdown so the new section
        # lands UNDER the final existing section.
        idx_steps = body.index('_renderStepsBreakdown(summary.steps_breakdown)')
        idx_upgrades = body.index('_renderTreeUpgrades(rawSummary.tree_upgrades)')
        self.assertLess(idx_steps, idx_upgrades,
                        '_renderTreeUpgrades must be invoked AFTER '
                        '_renderStepsBreakdown so the new section is the '
                        'last one in the summary.')

    def test_render_method_present(self):
        self.assertIn('_renderTreeUpgrades(treeUpgrades)', self.src,
                      'SummaryDashboard must define _renderTreeUpgrades.')

    def test_wire_method_present(self):
        self.assertIn('_wireTreeUpgrades()', self.src,
                      'SummaryDashboard must define _wireTreeUpgrades.')

    def test_render_creates_collapsible_section(self):
        # Source has the section call split across lines via this._section(\n
        # so check for the key instead of the exact one-liner.
        self.assertIn("'tree_upgrades'", self.src,
                      'Section uses _section() with key "tree_upgrades" so '
                      'collapse state persists in localStorage like other '
                      'sections.')


# ---------------------------------------------------------------------
# 2026-05-19 follow-up: 7 issues from user feedback. Tests below pin
# regressions per fix.
# ---------------------------------------------------------------------


class TestReverseSortOrder(unittest.TestCase):
    """Worst (least-negative) upgrades surface first so easy-to-attain
    items aren't buried under giant Eternal upgrades."""

    def test_smallest_savings_first(self):
        nodes = [
            _node('n_big', 'Toolbox', slot_alternatives={
                'alternatives': {'chest': [_alt('Big upgrade', uuid='big',
                                                 slot='chest', delta=-5000.0)]},
            }),
            _node('n_small', 'Plank', slot_alternatives={
                'alternatives': {'hands': [_alt('Small upgrade', uuid='small',
                                                  slot='hands', delta=-50.0)]},
            }),
        ]
        result = _aggregate_tree_upgrades(nodes)
        self.assertEqual(result[0]['name'], 'Small upgrade')
        self.assertEqual(result[-1]['name'], 'Big upgrade')


class TestToolsMultiSlotDedupe(unittest.TestCase):
    """Same item appearing in multiple tool slots within ONE node must
    NOT triple-count savings (you can only equip one per activity)."""

    def test_same_tool_three_slots_one_node_keeps_best_only(self):
        saw = lambda slot, delta: _alt('Spectral saw (Perfect)',
                                       uuid='saw-uuid', quality='Perfect',
                                       slot=slot, delta=delta,
                                       replaces='Adventuring saw')
        nodes = [_node('n1', 'Logs', source_type='activity',
                       slot_alternatives={
            'alternatives': {
                'tool0': [saw('tool0', -100)],
                'tool1': [saw('tool1', -300)],   # best
                'tool2': [saw('tool2', -200)],
            },
        })]
        result = _aggregate_tree_upgrades(nodes)
        self.assertEqual(len(result), 1)
        entry = result[0]
        # Only the best slot delta should count, not the sum.
        self.assertEqual(entry['total_delta'], -300.0)
        self.assertEqual(len(entry['nodes']), 1)
        self.assertEqual(entry['nodes'][0]['slot'], 'tool1')

    def test_same_item_across_multiple_nodes_still_aggregates(self):
        """The dedupe is per-node only — across nodes the sum still
        applies. Confirms the user's other complaint that savings
        across nodes WERE adding up correctly (they will be once the
        per-node dedupe is in place)."""
        saw = lambda slot, delta: _alt('Spectral saw (Perfect)',
                                       uuid='saw-uuid', quality='Perfect',
                                       slot=slot, delta=delta)
        nodes = [
            _node('n_root', 'Wooden sword', source_type='recipe',
                  slot_alternatives={
                'alternatives': {
                    'tool0': [saw('tool0', -100)],
                    'tool1': [saw('tool1', -200)],
                },
            }),
            _node('n_child', 'Birch plank', source_type='recipe',
                  slot_alternatives={
                'alternatives': {
                    'tool0': [saw('tool0', -50)],
                    'tool2': [saw('tool2', -150)],
                },
            }),
        ]
        result = _aggregate_tree_upgrades(nodes)
        self.assertEqual(len(result), 1)
        # Best from each node: -200 (root tool1) + -150 (child tool2) = -350
        self.assertEqual(result[0]['total_delta'], -350.0)
        self.assertEqual(len(result[0]['nodes']), 2)
        node_ids = {n['node_id'] for n in result[0]['nodes']}
        self.assertEqual(node_ids, {'n_root', 'n_child'})


class TestLockedNonOwnedDedupe(unittest.TestCase):
    """An item appearing in BOTH alternatives and locked_alternatives
    for the same node must be counted once."""

    def test_same_item_in_both_groups_counted_once(self):
        nonowned = _alt('Eternal saw', uuid='es-uuid', quality='Eternal',
                        slot='tool0', delta=-500.0,
                        replaces='Adventuring saw')
        locked = _alt('Eternal saw', uuid='es-uuid', quality='Eternal',
                      slot='tool0', delta=-500.0,
                      replaces='Adventuring saw',
                      missing_requirements=['Carpentry 80'])
        nodes = [_node('n1', 'Logs', slot_alternatives={
            'alternatives': {'tool0': [nonowned]},
            'locked_alternatives': {'tool0': [locked]},
        })]
        result = _aggregate_tree_upgrades(nodes)
        self.assertEqual(len(result), 1)
        # NOT -1000 (which would be the doubled count).
        self.assertEqual(result[0]['total_delta'], -500.0)
        # Locked-sticky carries through.
        self.assertTrue(result[0]['is_locked'])
        self.assertEqual(result[0]['missing_requirements'],
                         ['Carpentry 80'])


class TestRingSlotsKeepBoth(unittest.TestCase):
    """Rings are physically distinct slots — both ring1 and ring2 can
    be filled with the same item if you own two. The aggregation splits
    a ring upgrade into two entries: ×1 (best single ring slot per node)
    and ×2 (both ring slots per node). A single copy can only fill one
    slot, so summing both into one figure overstated the saving
    (user report 2026-09-21)."""

    def test_same_ring_in_both_slots_split_into_1x_and_2x(self):
        ring1 = _alt('Wholly ring', uuid='wr-uuid', slot='ring1',
                     delta=-200.0)
        ring2 = _alt('Wholly ring', uuid='wr-uuid', slot='ring2',
                     delta=-180.0)
        nodes = [_node('n1', 'Plank', slot_alternatives={
            'alternatives': {
                'ring1': [ring1],
                'ring2': [ring2],
            },
        })]
        result = _aggregate_tree_upgrades(nodes)
        # Two entries now: ×1 and ×2.
        self.assertEqual(len(result), 2)
        by_copies = {e.get('copies'): e for e in result}
        self.assertIn(1, by_copies)
        self.assertIn(2, by_copies)
        one = by_copies[1]
        two = by_copies[2]
        # ×1 = best single ring slot (most-negative): -200, one node row.
        self.assertEqual(one['total_delta'], -200.0)
        self.assertEqual(len(one['nodes']), 1)
        self.assertEqual(one['nodes'][0]['slot'], 'ring1')
        # ×2 = both ring slots: -200 + -180 = -380, two node rows.
        self.assertEqual(two['total_delta'], -380.0)
        self.assertEqual(len(two['nodes']), 2)
        self.assertEqual({n['slot'] for n in two['nodes']}, {'ring1', 'ring2'})

    def test_single_ring_slot_no_2x_entry_no_badge(self):
        # A ring that only upgrades ONE ring slot has no ×2 distinction:
        # exactly one entry, and no copies badge (copies is None).
        ring1 = _alt('Wholly ring', uuid='wr-uuid', slot='ring1',
                     delta=-200.0)
        nodes = [_node('n1', 'Plank', slot_alternatives={
            'alternatives': {'ring1': [ring1]},
        })]
        result = _aggregate_tree_upgrades(nodes)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]['total_delta'], -200.0)
        self.assertIsNone(result[0].get('copies'))

    def test_ring_1x_takes_best_slot_per_node_across_nodes(self):
        # Two nodes, each with both ring slots upgraded. ×1 sums the best
        # single slot per node; ×2 sums both slots on both nodes.
        nodes = [
            _node('n1', 'A', slot_alternatives={'alternatives': {
                'ring1': [_alt('Wholly ring', uuid='wr', slot='ring1', delta=-153.0)],
                'ring2': [_alt('Wholly ring', uuid='wr', slot='ring2', delta=-251.0)],
            }}),
            _node('n2', 'B', slot_alternatives={'alternatives': {
                'ring1': [_alt('Wholly ring', uuid='wr', slot='ring1', delta=-112.0)],
                'ring2': [_alt('Wholly ring', uuid='wr', slot='ring2', delta=-139.0)],
            }}),
        ]
        result = _aggregate_tree_upgrades(nodes)
        by_copies = {e.get('copies'): e for e in result}
        # ×1: best per node = -251 (n1) + -139 (n2) = -390.
        self.assertAlmostEqual(by_copies[1]['total_delta'], -390.0)
        # ×2: both slots both nodes = -(153+251+112+139) = -655.
        self.assertAlmostEqual(by_copies[2]['total_delta'], -655.0)


class TestArrowCss(unittest.TestCase):
    """The bad rotate(180deg) override caused the arrow to do a 270°
    spin. The fix removes the override so the shared base class handles
    rotation."""

    @classmethod
    def setUpClass(cls):
        path = os.path.join(_ROOT, 'ui', 'static', 'css', 'styles.css')
        with open(path) as f:
            cls.src = f.read()

    def test_tree_upgrade_row_arrow_no_180deg_override(self):
        # Find the .tree-upgrade-row .expand-arrow block.
        m = self.src.find('.tree-upgrade-row .expand-arrow')
        self.assertGreater(m, 0,
                           'Block must exist with size/opacity tweak.')
        # Slice the next ~200 chars and assert no actual transform: rotate(180deg)
        # rule is present (a comment mentioning 180deg is fine).
        slc = self.src[m:m + 400]
        self.assertNotIn('transform: rotate(180deg)', slc,
                         '.tree-upgrade-row .expand-arrow must not '
                         'override rotation — shared base class handles '
                         'collapsed (-90deg) and expanded (0deg).')

    def test_tree_upgrade_sources_btn_arrow_no_override(self):
        # Either the .expanded override is gone entirely, or it
        # doesn't use a transform:rotate(180deg) rule. Comments
        # mentioning rotate(180deg) are fine.
        idx = self.src.find('.tree-upgrade-sources-btn .source-arrow.expanded {')
        self.assertEqual(idx, -1,
                         'Source-arrow .expanded override must be removed '
                         'entirely so the shared .source-arrow rules '
                         '(collapsed -90deg, .open 0deg) handle rotation.')


class TestActionButtonsAtTop(unittest.TestCase):
    """Sources and Stats buttons should be in a row at the TOP of the
    expanded details (above the per-node table)."""

    @classmethod
    def setUpClass(cls):
        path = os.path.join(_ROOT, 'ui', 'static', 'js', 'components',
                            'crafting-tree-summary.js')
        with open(path) as f:
            cls.src = f.read()

    def test_sources_btn_uses_btn_source_dropdown_class(self):
        # Same class as column 1 owned items (item-row.js).
        self.assertIn(
            'btn-source-dropdown tree-upgrade-sources-btn',
            self.src,
            'Sources button must use btn-source-dropdown class to '
            'match column 1 owned items styling.',
        )

    def test_stats_btn_present_with_drop_anchor(self):
        self.assertIn('tree-upgrade-stats-btn tree-summary-drop-anchor',
                      self.src,
                      'Stats button must be a tree-summary-drop-anchor '
                      'so wireDropAnchor in drop-item-popover.js binds '
                      'the same hover/click popover used by side drops.')

    def test_wire_calls_wireDropAnchor_for_stats(self):
        # The wire method imports wireDropAnchor at top of file and
        # iterates anchors after rebinding click handlers.
        self.assertIn('wireDropAnchor', self.src,
                      'wireDropAnchor must be imported and called.')
        self.assertIn(".tree-upgrade-stats-btn[data-drop-name]",
                      self.src,
                      'Wire must select stats anchors by their data-drop-name.')

    def test_actions_row_appears_before_nodes_table(self):
        # In the rendered HTML template, ${actionsHtml} must come before
        # the per-node table so buttons sit at top.
        idx_actions = self.src.find('${actionsHtml}')
        idx_table = self.src.find('tree-upgrade-nodes-table')
        self.assertGreater(idx_actions, 0)
        self.assertGreater(idx_table, 0)
        self.assertLess(idx_actions, idx_table,
                        'actionsHtml must render before the per-node '
                        'table so Sources/Stats buttons sit at the TOP.')

    def test_sources_arrow_uses_open_class_not_expanded(self):
        # btn-source-dropdown's .source-arrow CSS uses `.open` not
        # `.expanded` to rotate.
        self.assertIn("$arrow.addClass('open')", self.src,
                      'Sources arrow must toggle .open to match the '
                      'shared .source-arrow CSS convention.')
        self.assertIn("$arrow.removeClass('open')", self.src)


class TestSourceNodeLabelUsesItemName(unittest.TestCase):
    """The per-node breakdown table should show the NODE'S item name
    (Wooden sword, Birch plank) up front, with (Recipe)/(Activity) as
    a small suffix — not 'Recipe: Make a wooden sword' for everything."""

    @classmethod
    def setUpClass(cls):
        path = os.path.join(_ROOT, 'ui', 'static', 'js', 'components',
                            'crafting-tree-summary.js')
        with open(path) as f:
            cls.src = f.read()

    def test_label_starts_with_item_name(self):
        # Pin: primaryLabel = n.item_name || n.source_id || '?'
        self.assertIn("const primaryLabel = n.item_name || n.source_id",
                      self.src,
                      'Source-node label must use n.item_name first, '
                      'falling back to source_id only when item_name '
                      'is missing.')

    def test_source_type_is_parenthetical_suffix(self):
        # Pin: ` (Recipe)` / ` (Activity)` suffix style.
        self.assertIn('` (${n.source_type.charAt(0).toUpperCase()}',
                      self.src,
                      'Source type must be a small (Recipe)/(Activity) '
                      'suffix, not a "Recipe: " prefix.')


class TestTopNQualityPreservation(unittest.TestCase):
    """The slot-alternatives top_n cap must NOT drop quality variants
    of items that have at least one variant in the cap."""

    @classmethod
    def setUpClass(cls):
        path = os.path.join(_ROOT, 'ui', 'optimize_worker.py')
        with open(path) as f:
            cls.src = f.read()

    def test_helper_function_exists(self):
        self.assertIn('def _base_name_strip_quality(name)', self.src,
                      '_base_name_strip_quality helper must be defined '
                      'at module level so the cap logic can group '
                      'quality variants by base name.')

    def test_cap_expands_kept_set_with_quality_variants(self):
        # The non-owned cap block must expand kept set with quality
        # variants of base items already in kept.
        # Pin a key snippet from the new logic.
        self.assertIn('kept_base_names = {', self.src,
                      'Cap logic must compute kept_base_names so it '
                      'can preserve quality variants.')
        self.assertIn('_base_name_strip_quality(a.get(\'name\', \'\'))',
                      self.src,
                      'Cap logic must call _base_name_strip_quality '
                      'when expanding the kept set.')

    def test_tree_node_call_sites_pass_top_n_30(self):
        # All 3 tree-node call sites bump the cap from default 10 to 30.
        # Find the no-service recipe call site by its unique top_n=30
        # next to selected_location=best_loc.
        self.assertIn('selected_location=best_loc,\n                                hidden_items=hidden_items,\n                                top_n=30,',
                      self.src,
                      'No-service recipe tree-node call must pass top_n=30.')
        # Recipe-with-service call site.
        self.assertIn("selected_location=getattr(optimize_craft_gearsets, 'SELECTED_LOCATION', None),\n                        hidden_items=hidden_items,\n                        top_n=30,",
                      self.src,
                      'Recipe-with-service tree-node call must pass top_n=30.')
        # Activity tree-node call site.
        self.assertIn("use_fine_inputs=use_fine_inputs,\n                        hidden_items=hidden_items,\n                        top_n=30,",
                      self.src,
                      'Activity tree-node call must pass top_n=30.')


class TestBaseNameStripQualityHelper(unittest.TestCase):
    """Direct unit test for the helper used by the top_n cap."""

    def test_strips_known_qualities(self):
        from ui.optimize_worker import _base_name_strip_quality as f
        self.assertEqual(f('Spectral vest (Eternal)'), 'Spectral vest')
        self.assertEqual(f('Spectral vest (Perfect)'), 'Spectral vest')
        self.assertEqual(f('Wholly ring (Good)'), 'Wholly ring')

    def test_idempotent_on_no_suffix(self):
        from ui.optimize_worker import _base_name_strip_quality as f
        self.assertEqual(f('Pearl bracelet'), 'Pearl bracelet')
        self.assertEqual(f(''), '')
        self.assertEqual(f(None), '')

    def test_does_not_strip_other_parens(self):
        from ui.optimize_worker import _base_name_strip_quality as f
        # "(Fine)" is not a quality suffix (it's a fine-material flag);
        # the regex must not strip it.
        self.assertEqual(f('Hardened kelp (Fine)'),
                         'Hardened kelp (Fine)')


class TestDisplayedStepRescaling(unittest.TestCase):
    """Regression for bug bd68b544: a single non-owned upgrade reported
    step savings (e.g. 1.5M) far larger than the whole tree (~74k).

    Root cause: the alt `delta` is denominated in the per-node optimizer's
    INTERNAL metric units (total_tree_steps_for_target), whose baseline
    (`old_value`) for an Eternal-quality target was ~50x the user-facing
    displayed step total. _aggregate_tree_upgrades summed the raw deltas
    and the summary rendered them as "steps saved", dwarfing the tree.

    Fix: rescale each delta into displayed-step units via
    delta * (node.metrics.total_steps / old_value) before aggregating.
    """

    def _node_with_metrics(self, node_id, item_name, total_steps,
                           slot_alternatives):
        n = _node(node_id, item_name, slot_alternatives=slot_alternatives)
        n['metrics'] = {'total_steps': total_steps}
        return n

    def test_internal_delta_rescaled_to_displayed_units(self):
        # Root node: displayed subtree = 73,390 steps, but the internal
        # metric baseline is 3,671,489 (the bd68b544 numbers). A head item
        # with delta_pct -0.93% has raw internal delta -34,300 — which is
        # ~46% of the displayed tree and was shown as the "savings".
        node = self._node_with_metrics(
            'node_root', 'Basic hatchet', 73390.9,
            {
                'alternatives': {
                    'head': [
                        _alt('Merfolk dance circlet', uuid='u-circlet',
                             quality=None, slot='head',
                             delta=-34300.1, delta_pct=-0.93),
                    ],
                },
            },
        )
        # old_value must reflect the inflated internal baseline.
        node['gear_config']['slot_alternatives']['alternatives']['head'][0]['old_value'] = 3671489.5

        result = _aggregate_tree_upgrades([node])
        self.assertEqual(len(result), 1)
        entry = result[0]
        # Rescaled saving = -34300.1 * (73390.9 / 3671489.5) ≈ -685.7,
        # NOT the raw -34300. Must be in displayed-step units.
        self.assertAlmostEqual(entry['total_delta'], -685.7, delta=2.0)
        self.assertLess(abs(entry['total_delta']), 73390.9,
                        'savings must never exceed the node displayed steps')
        # Per-node row delta is rescaled too (frontend renders it directly).
        self.assertAlmostEqual(entry['nodes'][0]['delta'], -685.7, delta=2.0)

    def test_no_upgrade_exceeds_tree_total_after_rescale(self):
        # Two upgrades on a 74k-step root node with a 3.67M internal
        # baseline. Even an aggressive -41.59% head swap (the Candlehat
        # case) must land under the tree total once rescaled.
        node = self._node_with_metrics(
            'node_root', 'Basic hatchet', 74045.9,
            {
                'alternatives': {
                    'head': [
                        _alt('Candlehat', uuid='u-candle', quality=None,
                             slot='head', delta=-1526984.9, delta_pct=-41.59),
                    ],
                    'tool0': [
                        _alt('Spectral wrench', uuid='u-wrench',
                             quality='Eternal', slot='tool0',
                             delta=-1157653.3, delta_pct=-31.53),
                    ],
                },
            },
        )
        sa = node['gear_config']['slot_alternatives']['alternatives']
        sa['head'][0]['old_value'] = 3671489.5
        sa['tool0'][0]['old_value'] = 3671489.5

        result = _aggregate_tree_upgrades([node])
        for entry in result:
            self.assertLess(
                abs(entry['total_delta']), 74045.9,
                f"{entry['name']} savings {entry['total_delta']} "
                f"exceeds tree total")
        # Candlehat ≈ 0.4159 * 74045.9 ≈ -30,795 (sanity on magnitude).
        candle = next(e for e in result if e['name'] == 'Candlehat')
        self.assertAlmostEqual(candle['total_delta'], -30795.0, delta=50.0)

    def test_delta_pct_fallback_when_old_value_missing(self):
        # If old_value is absent/zero we fall back to delta_pct * disp_steps
        # rather than leaving the inflated raw delta in place.
        node = self._node_with_metrics(
            'node_root', 'Basic hatchet', 10000.0,
            {
                'alternatives': {
                    'head': [
                        _alt('Mystery hat', uuid='u-mystery', quality=None,
                             slot='head', delta=-500000.0, delta_pct=-5.0),
                    ],
                },
            },
        )
        node['gear_config']['slot_alternatives']['alternatives']['head'][0]['old_value'] = None
        result = _aggregate_tree_upgrades([node])
        # -5.0% of 10,000 displayed steps = -500.
        self.assertAlmostEqual(result[0]['total_delta'], -500.0, delta=0.1)

    def test_no_metrics_leaves_delta_untouched(self):
        # Defensive: nodes without metrics.total_steps (legacy/partial
        # trees) must not crash and must leave delta as-is.
        node = _node('node_x', 'Widget', slot_alternatives={
            'alternatives': {
                'hands': [_alt('Gloves', uuid='u-g', delta=-123.0,
                               delta_pct=-2.0)],
            },
        })  # no 'metrics' key
        result = _aggregate_tree_upgrades([node])
        self.assertAlmostEqual(result[0]['total_delta'], -123.0, delta=0.01)


class TestEffectiveQuantityScaling(unittest.TestCase):
    """Regression for bug 2026-06-30: the Non-owned/Locked Upgrades
    section showed per-ONE-target-item savings (e.g. "-4 steps total")
    on a tree that builds `target_quantity` items. The per-node deltas
    are denominated per one target item (same basis as
    node.metrics.total_steps); calculate_tree multiplies node steps by
    effective_qty = target_quantity * (1 + buffer) for the headline
    total, but the upgrade aggregation never applied that factor.

    Fix: _aggregate_tree_upgrades(tree_nodes, effective_qty) scales both
    total_delta and each per-node delta by effective_qty.
    """

    def _node_with_metrics(self, node_id, item_name, total_steps,
                           slot_alternatives):
        n = _node(node_id, item_name, slot_alternatives=slot_alternatives)
        n['metrics'] = {'total_steps': total_steps}
        return n

    def test_default_effective_qty_is_identity(self):
        # No effective_qty arg -> defaults to 1.0 -> deltas unchanged
        # (keeps every other test in this module valid).
        nodes = [_node('n1', 'Toolbox', slot_alternatives={
            'alternatives': {'hands': [_alt('Gloves', uuid='g', delta=-100.0)]},
        })]
        result = _aggregate_tree_upgrades(nodes)
        self.assertEqual(result[0]['total_delta'], -100.0)

    def test_total_and_node_deltas_scaled_by_effective_qty(self):
        # Per-one-target delta -2.0 on a tree making 3000 items with 5%
        # buffer => effective_qty 3150 => displayed total -6300.
        nodes = [_node('n1', 'Toolbox', slot_alternatives={
            'alternatives': {'hands': [_alt('Gloves', uuid='g', delta=-2.0)]},
        })]
        result = _aggregate_tree_upgrades(nodes, effective_qty=3150.0)
        self.assertEqual(len(result), 1)
        self.assertAlmostEqual(result[0]['total_delta'], -6300.0, delta=0.01)
        self.assertAlmostEqual(result[0]['nodes'][0]['delta'], -6300.0,
                               delta=0.01)

    def test_scaling_composes_with_displayed_rescale(self):
        # Node carries metrics.total_steps so the per-one-target rescale
        # (delta * total_steps/old_value) runs first, THEN effective_qty
        # scales the per-one-target result up to the whole build.
        node = self._node_with_metrics(
            'node_root', 'Hydrilium sickle', 128.0,
            {
                'alternatives': {
                    'neck': [
                        _alt('Amulet of the animal kingdom (Eternal)',
                             uuid='aak', quality='Eternal', slot='neck',
                             delta=-3.7181, delta_pct=-2.4,
                             primary_metric='total_tree_steps_for_target::Normal'),
                    ],
                },
            },
        )
        node['gear_config']['slot_alternatives']['alternatives']['neck'][0]['old_value'] = 154.6481
        # per-one-target rescaled delta = -3.7181 * (128.0 / 154.6481)
        per_one = -3.7181 * (128.0 / 154.6481)
        result = _aggregate_tree_upgrades([node], effective_qty=3150.0)
        self.assertAlmostEqual(result[0]['total_delta'], per_one * 3150.0,
                               delta=1.0)
        # And it is a meaningful whole-build total, not a per-item sliver.
        self.assertLess(result[0]['total_delta'], -5000.0)

    def test_invalid_or_nonpositive_effective_qty_falls_back_to_identity(self):
        nodes = [_node('n1', 'Toolbox', slot_alternatives={
            'alternatives': {'hands': [_alt('Gloves', uuid='g', delta=-100.0)]},
        })]
        for bad in (0, -5, None, 'x'):
            result = _aggregate_tree_upgrades(nodes, effective_qty=bad)
            self.assertEqual(result[0]['total_delta'], -100.0,
                             f'effective_qty={bad!r} should fall back to 1.0')

    def test_sort_order_preserved_under_scaling(self):
        # Positive constant scaling preserves the smallest-savings-first
        # ordering.
        nodes = [_node('n1', 'Toolbox', slot_alternatives={
            'alternatives': {'hands': [
                _alt('Small', uuid='a', delta=-1.0),
                _alt('Big', uuid='b', delta=-20.0),
                _alt('Tiny', uuid='c', delta=-0.5),
            ]},
        })]
        result = _aggregate_tree_upgrades(nodes, effective_qty=3150.0)
        self.assertEqual([e['name'] for e in result],
                         ['Tiny', 'Small', 'Big'])


class TestAggregateTreeUpgradesHidden(unittest.TestCase):
    """The 'hidden' bucket (items the user hid via the eye icon) aggregates
    into tree_upgrades entries flagged is_hidden=True, carrying is_owned."""

    def test_hidden_entry_flagged_and_owned(self):
        nodes = [_node('n1', 'Bamboo toolbox', slot_alternatives={
            'hidden_alternatives': {
                'hands': [{
                    **_alt('Spectral handwear (Eternal)', uuid='u9',
                           quality='Eternal', delta=-900.0, delta_pct=-1.5),
                    'is_hidden': True,
                    'is_owned': True,
                }],
            },
        })]
        result = _aggregate_tree_upgrades(nodes)
        self.assertEqual(len(result), 1)
        entry = result[0]
        self.assertEqual(entry['name'], 'Spectral handwear (Eternal)')
        self.assertTrue(entry['is_hidden'])
        self.assertTrue(entry['is_owned'])
        self.assertFalse(entry['is_locked'])
        self.assertEqual(entry['total_delta'], -900.0)

    def test_non_hidden_entries_not_flagged_hidden(self):
        nodes = [_node('n1', 'Toolbox', slot_alternatives={
            'alternatives': {'hands': [_alt('Plain gloves', uuid='u1')]},
        })]
        result = _aggregate_tree_upgrades(nodes)
        self.assertEqual(len(result), 1)
        self.assertFalse(result[0]['is_hidden'])


if __name__ == '__main__':
    unittest.main()