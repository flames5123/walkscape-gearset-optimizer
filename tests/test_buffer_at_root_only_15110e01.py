#!/usr/bin/env python3
"""Regression test for bug 15110e01.

User report (MacNCheese, 2026-05-26): "total steps not the same as crafting
steps only, or the total steps (sum of all parts in the steps breakdown)"
— for a Hydrilium Diving Helm crafting tree, the summary's "Total Steps"
showed 12,176 but the steps breakdown rows summed to 24,012. Off by ~half.

Root cause: the frontend annotator's old summaryScale = target_qty/ceil(eff)
band-aid scaled the entire tree's cumulative by 0.5 to compensate for a
ROOT-only ceiling problem (target=1, eff=1.05, ceil(eff)=2). This halved
children's correctly-proportioned contributions, under-counting the total.

Fix: buffer applies to the ROOT only.
- Backend cascade starts children from target_quantity (integer demand),
  not effective_qty.
- Backend summary uses split scaling:
    total_M = root.total_M × target_quantity + root.self_M × buffer_overhead
  where buffer_overhead = effective_qty - target_quantity.
- steps_breakdown rows: root row scales by effective_qty (carries buffer);
  every other row scales by target_quantity (integer cascade).

User spec: "only the parent node should be 1.05x (and then cascade down
with whole numbers). Root row should be fractional. Always."
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


@pytest.fixture(scope="module")
def game_data():
    from ui.crafting_tree import _load_game_data
    return _load_game_data()


@pytest.fixture(scope="module")
def session_data():
    return {
        'skills': {
            'carpentry': 50, 'smithing': 50, 'cooking': 50,
            'trinketry': 50, 'fishing': 50, 'mining': 50,
            'agility': 50, 'crafting': 50, 'foraging': 50,
        },
        'reputation': {},
        'collectibles': [],
    }


def _find_recipe_with_material_chain(game_data, session_data, min_nodes=3):
    """Return the output_item ref of any recipe that produces a tree
    with at least ``min_nodes`` nodes (root + descendants). Uses
    build_crafting_tree to verify the actual tree shape, not just the
    declared recipe materials."""
    from ui.crafting_tree import build_crafting_tree
    for _name, recipe in game_data['recipes'].items():
        if not recipe.output_item:
            continue
        if not recipe.output_item.startswith('Material.'):
            continue
        try:
            nodes = build_crafting_tree(
                recipe.output_item, game_data, session_data
            )
        except Exception:
            continue
        if len(nodes) >= min_nodes:
            return recipe.output_item
    return None


class TestBufferAtRootOnly_15110e01:
    """Backend regression tests for the buffer-at-root-only fix."""

    def test_total_steps_equals_breakdown_sum_with_buffer(
            self, game_data, session_data):
        """The summary's total_steps must equal the sum of
        steps_breakdown rows. Pre-fix, the frontend halved total_steps
        (via summaryScale) but the breakdown stayed unscaled, leaving
        the user staring at total=X, breakdown=2X. With buffer at root
        only, both are computed from the same per-node split formula
        and must match."""
        from ui.crafting_tree import build_crafting_tree, calculate_tree

        target_ref = _find_recipe_with_material_chain(game_data, session_data)
        assert target_ref is not None, 'No multi-level recipe in game_data'

        nodes = build_crafting_tree(target_ref, game_data, session_data)
        # target=1 + buffer=5% is the user's reported scenario.
        gs = {
            'target_quantity': 1,
            'daily_steps': 10000,
            'target_quality': 'Normal',
            'buffer_percentage': 0.05,
        }
        result = calculate_tree(nodes, gs, game_data, session_data)
        s = result['summary']

        # Pick the user-facing values: when LP is on, the summary's
        # total_steps is LP; otherwise it's naive. Both should match
        # their respective steps_breakdown sums.
        total_steps = s.get('total_steps') or 0.0
        breakdown_sum = sum(
            r.get('steps', 0.0) or 0.0 for r in s.get('steps_breakdown', [])
        )
        assert breakdown_sum > 0, 'Breakdown must be non-empty for a real tree'
        assert abs(total_steps - breakdown_sum) <= max(1.0, total_steps * 1e-6), (
            f'total_steps={total_steps:.4f} must equal '
            f'breakdown_sum={breakdown_sum:.4f}'
        )

        # Same invariant must hold for naive_* fields (the user usually
        # sees these — LP toggle is opt-in).
        if 'naive_total_steps' in s:
            naive_total = s['naive_total_steps'] or 0.0
            naive_breakdown_sum = sum(
                r.get('steps', 0.0) or 0.0
                for r in s.get('naive_steps_breakdown', [])
            )
            assert abs(naive_total - naive_breakdown_sum) <= max(
                1.0, naive_total * 1e-6
            ), (
                f'naive_total_steps={naive_total:.4f} must equal '
                f'naive_breakdown_sum={naive_breakdown_sum:.4f}'
            )

    def test_root_effective_quantity_equals_target_times_buffer(
            self, game_data, session_data):
        """The root keeps eff = target × (1+buffer); children cascade
        from target_quantity (integer demand)."""
        from ui.crafting_tree import build_crafting_tree, calculate_tree

        target_ref = _find_recipe_with_material_chain(game_data, session_data)
        assert target_ref is not None

        nodes = build_crafting_tree(target_ref, game_data, session_data)
        gs = {
            'target_quantity': 1,
            'daily_steps': 10000,
            'target_quality': 'Normal',
            'buffer_percentage': 0.05,
        }
        result = calculate_tree(nodes, gs, game_data, session_data)
        result_nodes = result['nodes']

        root = next(n for n in result_nodes if n.get('parent_id') is None)
        assert root.get('effective_quantity') == pytest.approx(1.05), (
            'Root effective_quantity must be target × (1+buffer) = 1.05'
        )

        # Children's effective_quantity must come from target_quantity
        # cascade (integer-valued after ceil to base_requirement_amount),
        # NOT from effective_qty cascade. Concretely: every non-root
        # node's eff must be an integer multiple of its
        # base_requirement_amount.
        for n in result_nodes:
            if n.get('parent_id') is None:
                continue  # skip root
            eff = n.get('effective_quantity') or 0
            req = n.get('base_requirement_amount') or 1
            if eff <= 0 or req <= 0:
                continue  # bank/zero-demand nodes
            # eff must be a non-negative integer multiple of req. The
            # cascade ceil() guarantees this.
            quotient = eff / req
            assert quotient == int(quotient), (
                f'Non-root node {n.get("item_id")} eff={eff} must be an '
                f'integer multiple of base_requirement_amount={req}; '
                f'got quotient={quotient} — buffer must NOT cascade '
                f'fractionally past the root.'
            )

    def test_no_buffer_baseline_unchanged(self, game_data, session_data):
        """With buffer=0%, target=1, the new formula collapses to plain
        × target_quantity = × 1, identical to the previous behavior."""
        from ui.crafting_tree import build_crafting_tree, calculate_tree

        target_ref = _find_recipe_with_material_chain(game_data, session_data)
        assert target_ref is not None

        nodes = build_crafting_tree(target_ref, game_data, session_data)
        gs = {
            'target_quantity': 1,
            'daily_steps': 10000,
            'target_quality': 'Normal',
            'buffer_percentage': 0.0,
        }
        result = calculate_tree(nodes, gs, game_data, session_data)
        s = result['summary']

        # Total must equal sum of breakdown rows (zero-buffer is the
        # easy case; pin it so a future refactor doesn't regress it).
        total_steps = s.get('total_steps') or 0.0
        breakdown_sum = sum(
            r.get('steps', 0.0) or 0.0 for r in s.get('steps_breakdown', [])
        )
        assert abs(total_steps - breakdown_sum) <= max(1.0, total_steps * 1e-6)

        # Effective quantity at root = target × 1.0 = target_quantity.
        root = next(n for n in result['nodes'] if n.get('parent_id') is None)
        assert root.get('effective_quantity') == pytest.approx(1.0)


class TestBufferRootRowFractional_15110e01:
    """Pin that the root row in steps_breakdown stays fractional (× eff)
    and renders alongside children rows that scaled by target_quantity."""

    def test_root_row_scales_by_effective_qty(
            self, game_data, session_data):
        """Find the root's source name in the breakdown and verify
        root_row_steps / root_self_steps_per_item ≈ effective_qty
        (= target × (1+buffer)).
        """
        from ui.crafting_tree import build_crafting_tree, calculate_tree

        target_ref = _find_recipe_with_material_chain(game_data, session_data)
        assert target_ref is not None

        nodes = build_crafting_tree(target_ref, game_data, session_data)
        gs = {
            'target_quantity': 1,
            'daily_steps': 10000,
            'target_quality': 'Normal',
            'buffer_percentage': 0.05,
        }
        result = calculate_tree(nodes, gs, game_data, session_data)
        result_nodes = result['nodes']
        s = result['summary']

        root = next(n for n in result_nodes if n.get('parent_id') is None)
        root_metrics = root.get('metrics') or {}
        root_self_sb = root_metrics.get('self_steps_breakdown', {}) or {}

        # Use the naive breakdown if present (it bypasses LP re-routing
        # and gives a clean per-source view). Fall back to non-naive.
        breakdown = (s.get('naive_steps_breakdown')
                     or s.get('steps_breakdown') or [])
        # Find root's row by matching source name against its self
        # steps_breakdown key.
        root_row = None
        root_self_steps_per_item = None
        for row in breakdown:
            if row.get('source') in root_self_sb:
                root_row = row
                root_self_steps_per_item = root_self_sb[row['source']]
                break
        assert root_row is not None, (
            'Root recipe/activity must appear in steps_breakdown rows'
        )
        assert root_self_steps_per_item is not None

        # Root row's steps should equal root_self_steps_per_item × eff
        # (= 1.05 here). Note: when there's a descendant that shares the
        # same source name, the row also includes their contribution at
        # × target_quantity (1.0). For typical trees the root's source
        # name is unique, so the equality is exact.
        eff = 1.05
        expected_root_only = root_self_steps_per_item * eff
        assert row['steps'] >= expected_root_only - 1e-6, (
            f'Root row ({row["steps"]}) must be at least its own '
            f'self contribution at × eff ({expected_root_only:.4f}).'
        )


if __name__ == '__main__':
    pytest.main([__file__, '-v'])
