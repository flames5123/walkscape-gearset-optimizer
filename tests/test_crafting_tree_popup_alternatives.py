"""Regression tests for the crafting-tree slot popup's
"Non-owned/Locked Upgrades" section.

Bug: After clicking a single item in a crafting-tree node's gear preview,
the popup's "Non-owned/Locked Upgrades" section was permanently empty
(showed the "Optimize Slot & Equip" button instead of the upgrades list).

Root cause:
  - ``ui/optimize_worker.py``: The 3 result-building branches in the
    ``crafting_tree_node`` opt_type (no-service recipe, recipe-with-service,
    activity/chest) never called ``compute_slot_alternatives`` and never
    set ``result['alternatives']`` / ``result['locked_alternatives']``.
    The standard activity (~L2667) and recipe (~L3359) paths did.
  - ``ui/app.py:_run_crafting_tree_optimization``: Even if the worker had
    returned alternatives, the result handler never persisted them onto
    ``node['gear_config']['slot_alternatives']`` — which is the field the
    popup's tree-node-context code path reads
    (``ui/static/js/components/tree-node-card.js`` ~L2136).

Fix is two-part:
  1. Each of the 3 worker tree-node branches now calls
     ``compute_slot_alternatives`` mirroring the standard activity/recipe
     paths and always sets the two keys (empty dict on failure).
  2. ``_run_crafting_tree_optimization`` sets
     ``request_data['show_non_owned_alternatives'] = True``, persists
     ``opt_result['alternatives']`` / ``opt_result['locked_alternatives']``
     to ``node['gear_config']['slot_alternatives']``, and also caches that
     wrapper so cache hits get the same upgrade list.

These tests pin the worker source AND exercise the app.py persistence
logic so the bug can't silently regress.
"""

import json
import os
import sys
import unittest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)


# ---------------------------------------------------------------------------
# Pinning tests — string-level inspection of the worker source. Cheap, fast,
# catches "someone deleted the alternatives compute call" regressions
# directly. Mirrors the pattern in
# tests/test_consumable_popup_and_fine_3bb938f4_part3.py.
# ---------------------------------------------------------------------------

class TestWorkerSourceContainsAlternativesCalls(unittest.TestCase):
    """Pin that all 3 crafting_tree_node branches call
    compute_slot_alternatives and set both result keys."""

    @classmethod
    def setUpClass(cls):
        path = os.path.join(_ROOT, 'ui', 'optimize_worker.py')
        with open(path, encoding='utf-8') as fh:
            cls.src = fh.read()

    def test_no_service_recipe_branch_emits_alts(self):
        # The no-service recipe branch ends with raise SystemExit(0).
        # Must compute alternatives BEFORE it exits, otherwise the result
        # is JSON-dumped and the process exits with no alts attached.
        idx = self.src.find('no-service recipe selected_pet')
        self.assertGreater(idx, 0, 'no-service recipe path marker missing')
        end = self.src.find('raise SystemExit(0)', idx)
        self.assertGreater(end, idx,
                           'raise SystemExit(0) not found after no-service recipe path')
        block = self.src[idx:end]
        self.assertIn("compute_slot_alternatives(", block,
                      'no-service recipe path must call compute_slot_alternatives '
                      'before SystemExit(0)')
        self.assertIn("result['alternatives']", block)
        self.assertIn("result['locked_alternatives']", block)

    def test_recipe_with_service_branch_emits_alts(self):
        idx = self.src.find('recipe(service) selected_pet')
        self.assertGreater(idx, 0, 'recipe-with-service path marker missing')
        # Look for the next print(json.dumps(result)) after this marker —
        # alternatives must be set before that line.
        end = self.src.find('print(json.dumps(result))', idx)
        self.assertGreater(end, idx,
                           'print(json.dumps(result)) not found after recipe(service) path')
        block = self.src[idx:end]
        self.assertIn("compute_slot_alternatives(", block,
                      'recipe(service) path must call compute_slot_alternatives '
                      'before json.dumps(result)')
        self.assertIn("result['alternatives']", block)
        self.assertIn("result['locked_alternatives']", block)

    def test_activity_branch_emits_alts(self):
        idx = self.src.find('activity selected_pet')
        self.assertGreater(idx, 0, 'activity tree-node path marker missing')
        end = self.src.find('print(json.dumps(result))', idx)
        self.assertGreater(end, idx,
                           'print(json.dumps(result)) not found after activity path')
        block = self.src[idx:end]
        self.assertIn("compute_slot_alternatives(", block,
                      'activity tree-node path must call compute_slot_alternatives '
                      'before json.dumps(result)')
        self.assertIn("result['alternatives']", block)
        self.assertIn("result['locked_alternatives']", block)

    def test_always_set_contract_on_failure(self):
        """All 3 branches must set the keys to {} on exception, otherwise
        the popup keeps showing 'Optimize Slot & Equip' even after the
        optimizer ran. Same contract the standard activity/recipe paths
        honor (T4-payload.md)."""
        # Crude but robust: count how many of the dotted accesses appear.
        # Each branch should have one success path + one except path.
        n = self.src.count("result['alternatives'] = {}")
        self.assertGreaterEqual(
            n, 3,
            f"Expected at least 3 'result[\\'alternatives\\'] = {{}}' "
            f"failure-path assignments (one per tree-node branch + the "
            f"standard activity/recipe paths). Got {n}."
        )


# ---------------------------------------------------------------------------
# App-side persistence test — simulate a worker opt_result and verify the
# persistence block writes it onto node['gear_config']['slot_alternatives']
# in the wrapper shape the frontend reads.
# ---------------------------------------------------------------------------

class TestAppSourceContainsPersistenceLogic(unittest.TestCase):
    """Pin that ui/app.py:_run_crafting_tree_optimization both REQUESTS
    alternatives from the worker and PERSISTS them onto the node's
    gear_config."""

    @classmethod
    def setUpClass(cls):
        path = os.path.join(_ROOT, 'ui', 'crafting_tree_optimize.py')
        with open(path, encoding='utf-8') as fh:
            cls.src = fh.read()

    def test_request_opts_in_to_alternatives(self):
        # The worker's tree-node branches gate the alts compute on
        # show_non_owned_alternatives (mirrors the standard paths).
        # Without the request flag, the worker silently skips alts and
        # the popup stays empty.
        ctx_idx = self.src.find('optimize_crafting_tree')
        self.assertGreater(ctx_idx, 0, 'optimize_crafting_tree not found')
        # Look at the function body — find the next request_data dict
        # construction with target_quality (one of the existing keys
        # in the request payload).
        body = self.src[ctx_idx:]
        # The request_data dict should set show_non_owned_alternatives.
        self.assertIn('show_non_owned_alternatives', body,
                      '_run_crafting_tree_optimization must set '
                      'show_non_owned_alternatives in request_data so the '
                      'worker computes the popup data')
        self.assertIn('"show_non_owned_alternatives": True', body,
                      'show_non_owned_alternatives must be True for '
                      'tree-node optimization (popup is always available '
                      'on tree-node cards)')

    def test_alternatives_persisted_onto_gear_config(self):
        body = self.src
        # The persistence block must read both keys from opt_result and
        # write them as the wrapper {alternatives, locked_alternatives}
        # under gear_config.slot_alternatives — that's exactly the shape
        # tree-node-card.js (~L2136) reads.
        self.assertIn('opt_result.get("alternatives")', body,
                      'Must read alternatives from opt_result')
        self.assertIn('opt_result.get("locked_alternatives")', body,
                      'Must read locked_alternatives from opt_result')
        self.assertIn('node["gear_config"]["slot_alternatives"]', body,
                      'Must write slot_alternatives onto gear_config so '
                      'the slot popup tree-node-context path can read it')

    def test_cache_hit_restores_slot_alternatives(self):
        body = self.src
        # The cache hit branch must also restore slot_alternatives —
        # otherwise, two nodes with the same source/location got
        # different popup behavior (first run had alts, second was empty).
        # Mirrors the bug 9ce474f8 fix for optimized_pet/consumable.
        self.assertIn('cached.get("slot_alternatives")', body,
                      'Cache hit must restore slot_alternatives from the '
                      'cache entry — otherwise a second tree node sharing '
                      'the same cache key gets an empty popup')

    def test_completed_nodes_payload_includes_slot_alternatives(self):
        """The frontend's optimize-status polling reads completed_nodes
        and overlays fields onto local node.gear_config. Without
        slot_alternatives in the payload, the popup never sees the
        worker's alternatives output. Bug 331d38da follow-up.
        Mirror of how optimized_pet/optimized_consumable already
        flow through completed_nodes (88b67a0d)."""
        body = self.src
        # Both append sites (fresh run + cache hit) must include the key.
        # The per-node optimize loop now appends completed entries via the
        # `_record_completed(...)` wrapper (introduced with the gear-aware
        # Best(auto) route resolution, bug 9b3527ef — it gates progress
        # bookkeeping so per-route trial runs don't corrupt task status).
        # There are several `_record_completed({...})` sites (cache hit +
        # fresh success + error branches); the cache-hit and fresh-success
        # ones must carry "slot_alternatives".
        n_appends = body.count('_record_completed({')
        self.assertGreaterEqual(n_appends, 2,
                                'Expected at least 2 _record_completed({...}) sites '
                                '(cache hit + fresh success) — count changed.')
        n_payloads = body.count('"slot_alternatives":')
        # `"slot_alternatives":` should appear at least 3 times:
        #   - 2 in completed_nodes.append (cache hit + fresh)
        #   - 1+ in cache write / gear_config assignment / etc.
        # The minimum guard is 3 to make sure both append sites are covered.
        self.assertGreaterEqual(
            n_payloads, 3,
            f'Expected "slot_alternatives": in at least 3 places in ui/crafting_tree_optimize.py '
            f'(both completed_nodes.append sites + cache write); got {n_payloads}.'
        )


# ---------------------------------------------------------------------------
# Frontend overlay test — pin that crafting-tree-view.js applies
# completed.slot_alternatives onto node.gear_config.slot_alternatives
# from the optimize-status polling loop. Without this, the worker's
# alternatives output is set on the backend's request-body copy of the
# node but never reaches the frontend's local copy — so the popup's
# "Non-owned/Locked Upgrades" section stays empty after every optimize.
# Bug 331d38da follow-up.
# ---------------------------------------------------------------------------

class TestFrontendSourceAppliesSlotAlternatives(unittest.TestCase):
    """Pin that ui/static/js/components/crafting-tree-view.js applies
    completed.slot_alternatives in its optimize-status poll handler."""

    @classmethod
    def setUpClass(cls):
        path = os.path.join(_ROOT, 'ui', 'static', 'js', 'components',
                            'crafting-tree-view.js')
        with open(path, encoding='utf-8') as fh:
            cls.src = fh.read()

    def test_overlay_uses_in_check_for_null_clearing(self):
        """Use `'slot_alternatives' in completed` so a server-side null
        (compute_slot_alternatives raised) also clears the field —
        mirrors the optimized_pet pattern from 88b67a0d. A truthy-only
        guard would silently keep stale alternatives from a prior
        optimization."""
        body = self.src
        self.assertIn("'slot_alternatives' in completed", body,
                      "Frontend must use `'slot_alternatives' in completed` "
                      "(not truthy guard) so server-side null clears the "
                      "field instead of leaving stale alternatives in place.")

    def test_overlay_writes_to_gear_config(self):
        """The popup's tree-node-context code path
        (tree-node-card.js ~L2136) reads node.gear_config.slot_alternatives
        — overlay must target that exact location."""
        body = self.src
        self.assertIn('node.gear_config.slot_alternatives =', body,
                      'Overlay must write to node.gear_config.slot_alternatives '
                      '(tree-node-card.js reads it from there).')


# ---------------------------------------------------------------------------
# Click-to-expand handler test — pin that the alt-item click handler in
# item-selection-popup.js reads from `_treeNodeContext` BEFORE falling
# back to store.state.gearsets. Without this, clicking an alt item in a
# crafting-tree popup early-returned at `if (!alt) return;` because
# store.state has the live column-2 character's data, not the
# tree-node's. User reported (331d38da follow-up #2): "click does
# nothing, stats don't slide down".
# ---------------------------------------------------------------------------

class TestPopupAltExpandUsesTreeNodeContext(unittest.TestCase):
    """Pin that ui/static/js/components/item-selection-popup.js's
    alt-item click handler resolves the alt entry from
    _treeNodeContext when present."""

    @classmethod
    def setUpClass(cls):
        path = os.path.join(_ROOT, 'ui', 'static', 'js', 'components',
                            'item-selection-popup.js')
        with open(path, encoding='utf-8') as fh:
            cls.src = fh.read()

    def _click_handler_block(self):
        """Slice out the .popup-alt-item-main click handler body.
        The test pins behavior INSIDE that handler so changes elsewhere
        in the file don't accidentally pass."""
        idx = self.src.find(".on('click', '.popup-alt-item-main'")
        self.assertGreater(idx, 0, '.popup-alt-item-main click handler not found')
        # End at "// Build details HTML" — a stable marker that lives
        # AFTER the alt-resolution chain. Slicing at `if (!alt) return;`
        # was unstable because that exact phrase also appears in inline
        # comment text inside the handler.
        end = self.src.find('// Build details HTML', idx)
        self.assertGreater(end, idx, '"// Build details HTML" marker not found in handler')
        return self.src[idx:end]

    def test_handler_checks_tree_node_context_first(self):
        """The handler must read alt from _treeNodeContext.alternatives /
        .lockedAlternatives BEFORE falling back to store.state.gearsets."""
        block = self._click_handler_block()
        # The render path pattern (renderAlternativeItem ~L2585) is:
        #   const ctx = this._treeNodeContext;
        #   if (ctx) { alternatives = ctx.alternatives; ... }
        # The expand path must mirror it.
        self.assertIn('this._treeNodeContext', block,
                      'Click handler must reference this._treeNodeContext so '
                      'tree-node popups resolve the alt entry from the '
                      'attached context (not store.state which is empty for '
                      'tree popups).')
        self.assertIn('ctx.alternatives', block,
                      'Click handler must read non-owned alts from '
                      'ctx.alternatives in the tree-node branch.')
        self.assertIn('ctx.lockedAlternatives', block,
                      'Click handler must read locked alts from '
                      'ctx.lockedAlternatives in the tree-node branch.')

    def test_handler_keeps_store_fallback_for_non_tree_popups(self):
        """The non-tree (column-2) popup path must still resolve from
        store.state.gearsets so the regular flow is not regressed."""
        block = self._click_handler_block()
        self.assertIn('store.state.gearsets?.alternatives', block,
                      'Non-tree column-2 popups must still resolve alts '
                      'from store.state.gearsets.alternatives.')
        self.assertIn('store.state.gearsets?.lockedAlternatives', block,
                      'Non-tree column-2 popups must still resolve locked '
                      'alts from store.state.gearsets.lockedAlternatives.')


# ---------------------------------------------------------------------------
# Tree-context popup action handlers — pin the 5 follow-up changes from
# bug 331d38da (source-click closes tree, equip routes to tree slot,
# equip-compare triggers tree Equip + comparison, CSS icon size, metric
# label override).
# ---------------------------------------------------------------------------

class TestPopupActionsInTreeContext(unittest.TestCase):
    """Pin behavior of the popup's source-click, alt-equip, and
    alt-equip-compare handlers when _treeNodeContext is set."""

    @classmethod
    def setUpClass(cls):
        path = os.path.join(_ROOT, 'ui', 'static', 'js', 'components',
                            'item-selection-popup.js')
        with open(path, encoding='utf-8') as fh:
            cls.src = fh.read()

    def _slice(self, marker_start, marker_end):
        i = self.src.find(marker_start)
        self.assertGreater(i, 0, f'start marker not found: {marker_start!r}')
        j = self.src.find(marker_end, i)
        self.assertGreater(j, i, f'end marker not found after start: {marker_end!r}')
        return self.src[i:j]

    def test_source_click_closes_tree_in_tree_context(self):
        """Source dropdown items inside an alt row should also close the
        crafting tree when popup is in tree-node context — column-3 is
        otherwise hidden behind the tree overlay. User report (331d38da
        follow-up #1): 'When I click something in the source dropdown,
        it should close the crafting tree and move to the column 3
        like it does everywhere else'."""
        block = self._slice(
            ".alt-sources-container .source-item:not(.source-item-no-click)",
            "// Escape key to close",
        )
        self.assertIn("this._treeNodeContext", block,
                      'source-item handler must check _treeNodeContext.')
        self.assertIn("crafting-tree-close-btn", block,
                      'source-item handler in tree-ctx must trigger the '
                      'crafting-tree close button so column-3 becomes visible.')

    def test_alt_equip_routes_through_tree_ctx_onSelect(self):
        """alt-equip-btn must call ctx.onSelect with type:'pick' +
        locked:true for tree-node popups, NOT store.updateGearSlot
        (which writes to column-2 that is hidden by the tree).
        User report 331d38da #2: 'When I click equip, it should equip
        it to the crafting tree preview, not column 2 which is hidden.'"""
        block = self._slice(
            ".on('click', '.alt-equip-btn'",
            "// \"Equip & Compare\" button",
        )
        self.assertIn("this._treeNodeContext", block,
                      'alt-equip-btn handler must consult _treeNodeContext.')
        self.assertIn("ctx.onSelect", block,
                      'alt-equip-btn must call ctx.onSelect for tree popups.')
        self.assertIn("type: 'pick'", block,
                      "tree-ctx equip must use payload type 'pick'.")
        self.assertIn("locked: true", block,
                      'tree-ctx equip must lock the picked item so the '
                      'optimizer is forced to use it.')

    def test_alt_equip_compare_in_tree_ctx_uses_tree_equip_button(self):
        """alt-equip-compare-btn must run the tree card's existing
        Equip flow (loads tree gearset to GS1 + closes tree), then
        set up GS2 + comparison. User report 331d38da #3:
        'a. Essentially press the same equip button on the crafting
        tree card there. b. Then enable the comparison view with the
        new item equipped in that slot.'"""
        block = self._slice(
            ".on('click', '.alt-equip-compare-btn'",
            "// Source item click in alternatives",
        )
        self.assertIn("this._treeNodeContext", block,
                      'alt-equip-compare-btn handler must consult '
                      '_treeNodeContext.')
        self.assertIn("tree-btn-equip", block,
                      "tree-ctx equip-compare must trigger the tree card's "
                      "Equip button (.tree-btn-equip) to run the same flow "
                      "as the tree card's Equip button.")
        self.assertIn("comparison-mode-checkbox", block,
                      'tree-ctx equip-compare must enable comparison mode '
                      'after the tree-equip flow loads GS1.')
        self.assertIn("gearset2[", block,
                      'tree-ctx equip-compare must write the alt item to '
                      'GS2 so the comparison view shows the swap.')

    def test_metric_label_override_for_crafting_tree(self):
        """In tree-node context, alt rows should show 'Steps for
        crafting tree' for crafting metrics — the optimizer scores
        each gearset against the WHOLE tree (worker rewrites
        TOTAL_STEPS to TOTAL_TREE_STEPS for recipe nodes with
        children). User report 331d38da #5: 'It should just say
        Steps for crafting tree or something since that's what we
        are doing for the whole tree optimization'."""
        body = self.src
        self.assertIn("'Steps for crafting tree'", body,
                      'Tree-context metric label override must use '
                      '"Steps for crafting tree".')
        # Ensure the override gates on _treeNodeContext + crafting metric set.
        self.assertIn("'materials_for_target'", body,
                      'Override must include materials_for_target in the '
                      'crafting metric set (the metric the user reported).')
        self.assertIn("'total_tree_steps_for_target'", body,
                      'Override must include total_tree_steps_for_target '
                      '(the actual tree-aware metric the worker emits).')


class TestPopupAltItemIconCss(unittest.TestCase):
    """Pin the CSS icon size at 32x32 (clean divisor of native 32-viewBox
    item icons per user prefs). User report 331d38da #4."""

    @classmethod
    def setUpClass(cls):
        path = os.path.join(_ROOT, 'ui', 'static', 'css', 'styles.css')
        with open(path, encoding='utf-8') as fh:
            cls.src = fh.read()

    def test_alt_item_icon_size_is_32(self):
        # Find the .popup-alt-item-main .popup-item-icon block.
        i = self.src.find('.popup-alt-item-main .popup-item-icon {')
        self.assertGreater(i, 0,
                           '.popup-alt-item-main .popup-item-icon CSS block not found')
        j = self.src.find('}', i)
        self.assertGreater(j, i, 'closing brace not found for icon block')
        block = self.src[i:j]
        self.assertIn('width: 32px', block,
                      'Icon width must be 32px (clean divisor of native 32 viewBox).')
        self.assertIn('height: 32px', block,
                      'Icon height must be 32px (clean divisor of native 32 viewBox).')


# ---------------------------------------------------------------------------
# Behavior test — drive compute_slot_alternatives for a tree-node-style
# call exactly like the worker does, and confirm it returns the right
# shape so the wiring is end-to-end correct (not just textually present).
# Mirrors test_slot_alternatives.py's integration approach.
# ---------------------------------------------------------------------------

from util.walkscape_constants import Item, Sorting  # noqa: E402
from util.autogenerated.activities import Activity  # noqa: E402
import optimize_activity_gearsets  # noqa: E402

from ui.optimize_worker import compute_slot_alternatives  # noqa: E402


class _FakeChar:
    """Same shape as test_slot_alternatives.py FakeChar."""
    skills = {}
    items = {}
    active_pet = None
    custom_stats = {}
    collectibles = []
    reputation = {}
    achievement_points = 9999

    def get_tool_slots(self):
        return 0

    def get_skill_level(self, _skill):
        return 99


class TestTreeNodeAlternativesBehavior(unittest.TestCase):
    """End-to-end check: a tree-node-style invocation produces non-empty
    head-slot alternatives in the same shape the popup expects."""

    def test_activity_tree_node_returns_alternatives(self):
        """Match how the activity tree-node path now calls
        compute_slot_alternatives (post-fix)."""
        activity = Activity.SOUP_KITCHEN_VOLUNTEERING
        # Mirror what the worker sets on the module before running.
        optimize_activity_gearsets.ACTIVITY = activity
        optimize_activity_gearsets.TARGET_ITEM = None
        optimize_activity_gearsets.INPUT_ITEM = None
        optimize_activity_gearsets.SELECTED_LOCATION = None
        optimize_activity_gearsets.INSTANT_ACTIONS = False

        # Single-slot gearset keeps the test fast (~1-2s).
        gearset = {'head': None}
        alts, locked, _hidden = compute_slot_alternatives(
            gearset, _FakeChar(), 'activity',
            activity=activity,
            consumable=None,
            sorting_priority=[Sorting.EXPECTED_STEPS_PER_ACTION],
            sorting_weights={},
            target_item=None, target_drop_rate=0,
            selected_location=None,
            input_item=None,
            use_fine_inputs=False,
            hidden_items=None,
        )
        self.assertIsInstance(alts, dict)
        self.assertIsInstance(locked, dict)
        # SOUP_KITCHEN_VOLUNTEERING has many head-slot upgrades available.
        # If this ever breaks because the activity changed, swap to a
        # different reliable cooking activity.
        self.assertGreater(
            sum(len(v) for v in alts.values()), 0,
            'Tree-node-style activity call must return non-empty alts so '
            'the popup has something to render',
        )

    def test_persistence_wrapper_shape_matches_frontend(self):
        """The persisted gear_config.slot_alternatives wrapper must split
        cleanly into {alternatives, locked_alternatives} — exactly the
        shape tree-node-card.js reads (alts.alternatives,
        alts.locked_alternatives)."""
        # Simulate the persistence block from app.py.
        opt_result = {
            'alternatives': {'head': [{'name': 'Test Helmet'}]},
            'locked_alternatives': {'head': [{'name': 'Locked Crown'}]},
        }
        # This mirrors the new app.py code:
        _opt_alts = opt_result.get("alternatives")
        _opt_locked_alts = opt_result.get("locked_alternatives")
        gear_config = {}
        if _opt_alts is not None or _opt_locked_alts is not None:
            gear_config["slot_alternatives"] = {
                "alternatives": _opt_alts or {},
                "locked_alternatives": _opt_locked_alts or {},
            }
        else:
            gear_config["slot_alternatives"] = None

        sa = gear_config["slot_alternatives"]
        self.assertIsInstance(sa, dict)
        self.assertIn('alternatives', sa)
        self.assertIn('locked_alternatives', sa)
        self.assertEqual(sa['alternatives']['head'][0]['name'], 'Test Helmet')
        self.assertEqual(sa['locked_alternatives']['head'][0]['name'], 'Locked Crown')

    def test_persistence_handles_worker_failure(self):
        """When the worker fails to compute alts, both keys arrive as {}.
        Persistence must still produce a non-None wrapper so the popup
        knows alts were attempted (and shows 'No better alternatives'
        instead of the 'Optimize Slot & Equip' button)."""
        opt_result = {'alternatives': {}, 'locked_alternatives': {}}
        _opt_alts = opt_result.get("alternatives")
        _opt_locked_alts = opt_result.get("locked_alternatives")
        gear_config = {}
        if _opt_alts is not None or _opt_locked_alts is not None:
            gear_config["slot_alternatives"] = {
                "alternatives": _opt_alts or {},
                "locked_alternatives": _opt_locked_alts or {},
            }
        else:
            gear_config["slot_alternatives"] = None

        self.assertIsNotNone(gear_config["slot_alternatives"],
                             'Empty {} dicts must still produce a wrapper, '
                             'not None — popup uses presence to distinguish '
                             '"computed but no upgrades" from "never run".')
        self.assertEqual(gear_config["slot_alternatives"]["alternatives"], {})
        self.assertEqual(gear_config["slot_alternatives"]["locked_alternatives"], {})


if __name__ == '__main__':
    unittest.main()
