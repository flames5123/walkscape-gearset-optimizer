"""Property-ish tests for activity sorting migration behavior.

Covers the pristine-detection logic in ui/optimization_settings_migration.py
used to decide whether legacy deprecated metrics (steps_for_chest,
steps_for_fine_material, steps_for_collectible) should be stripped, migrated,
or left alone.
"""
import os
import sys

import pytest

# Make project root importable
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from ui.optimization_settings_migration import (  # noqa: E402
    migrate_activity_sorting,
    detect_pristine_deprecated,
    TOP_N_CUTOFF,
)


def test_pristine_legacy_at_bottom_is_removed():
    """Three deprecated keys at bottom of list, weight 100, no target."""
    before = [
        ['current_steps_activity', 100, None],
        ['steps_per_reward_roll', 100, None],
        ['primary_xp_per_step', 100, None],
        ['reward_rolls_per_step', 100, None],
        ['xp_per_step', 100, None],
        ['drops_per_1000_steps', 100, None],
        ['bonus_xp_per_step', 100, None],
        ['steps_for_chest', 100, None],
        ['steps_for_fine_material', 100, None],
        ['steps_for_collectible', 100, None],
    ]
    after, action = migrate_activity_sorting(before)
    assert action == 'removed'
    assert len(after) == 7
    keys = [e[0] for e in after]
    assert 'steps_for_chest' not in keys
    assert 'steps_for_fine_material' not in keys
    assert 'steps_for_collectible' not in keys


def test_pristine_legacy_at_top_is_migrated():
    """Deprecated entries in top 5 get migrated (not stripped)."""
    before = [
        ['steps_for_chest', 100, None],
        ['steps_for_fine_material', 100, None],
        ['steps_for_collectible', 100, None],
        ['steps_per_reward_roll', 100, None],
        ['current_steps_activity', 100, None],
    ]
    after, action = migrate_activity_sorting(before)
    assert action == 'migrated'
    assert after[0] == ['steps_per_reward_roll', 100, 'cat:chests']
    assert after[1] == ['steps_per_reward_roll', 100, 'cat:fine']
    assert after[2] == ['steps_per_reward_roll', 100, 'cat:collectibles']


def test_customized_weight_is_custom_migrated():
    """Any non-100 weight on the deprecated keys marks as non-pristine."""
    before = [
        ['steps_for_chest', 80, None],
        ['steps_for_fine_material', 100, None],
        ['steps_for_collectible', 100, None],
    ]
    after, action = migrate_activity_sorting(before)
    assert action == 'custom'
    # Weights and order preserved, keys migrated
    assert after[0][0] == 'steps_per_reward_roll'
    assert after[0][1] == 80
    assert after[0][2] == 'cat:chests'


def test_reordered_deprecated_keys_is_custom():
    """Deprecated keys not in default relative order → not pristine."""
    before = [
        ['steps_for_fine_material', 100, None],  # fine first — out of order
        ['steps_for_chest', 100, None],
        ['steps_for_collectible', 100, None],
    ]
    after, action = migrate_activity_sorting(before)
    assert action == 'custom'


def test_already_migrated_pristine_at_bottom_is_removed():
    """Session that saved settings once post-migration without touching them."""
    before = [
        ['current_steps_activity', 100, None],
        ['primary_xp_per_step', 100, None],
        ['reward_rolls_per_step', 100, None],
        ['xp_per_step', 100, None],
        ['drops_per_1000_steps', 100, None],
        ['bonus_xp_per_step', 100, None],
        ['steps_per_reward_roll', 100, None],  # raw rewards — kept
        ['steps_per_reward_roll', 100, 'cat:chests'],
        ['steps_per_reward_roll', 100, 'cat:fine'],
        ['steps_per_reward_roll', 100, 'cat:collectibles'],
    ]
    after, action = migrate_activity_sorting(before)
    assert action == 'removed'
    assert len(after) == 7
    # The raw-rewards entry remains
    assert any(e[0] == 'steps_per_reward_roll' and e[2] is None for e in after)
    # Cat-targeted entries are gone
    cat_targets = {'cat:chests', 'cat:fine', 'cat:collectibles'}
    assert not any(
        e[0] == 'steps_per_reward_roll' and e[2] in cat_targets for e in after
    )


def test_no_deprecated_entries_is_noop():
    """List without any deprecated content should return unchanged."""
    before = [
        ['steps_per_reward_roll', 100, None],
        ['primary_xp_per_step', 100, None],
    ]
    after, action = migrate_activity_sorting(before)
    assert action == 'none'
    assert len(after) == len(before)


def test_pristine_with_one_in_top_n_is_migrated():
    """If any of the three sits within the top TOP_N_CUTOFF, migrate all."""
    # Put the last deprecated at position TOP_N_CUTOFF - 1 (just inside top N)
    before = [
        ['primary_xp_per_step', 100, None],
        ['reward_rolls_per_step', 100, None],
        ['steps_for_chest', 100, None],
        ['steps_for_fine_material', 100, None],
        ['steps_for_collectible', 100, None],  # position TOP_N_CUTOFF - 1
    ]
    assert TOP_N_CUTOFF == 5
    after, action = migrate_activity_sorting(before)
    assert action == 'migrated'


def test_pristine_all_just_outside_top_n_is_removed():
    """When every deprecated entry sits at or after TOP_N_CUTOFF, strip them."""
    before = [
        ['primary_xp_per_step', 100, None],
        ['reward_rolls_per_step', 100, None],
        ['xp_per_step', 100, None],
        ['drops_per_1000_steps', 100, None],
        ['bonus_xp_per_step', 100, None],
        ['steps_for_chest', 100, None],           # position 5
        ['steps_for_fine_material', 100, None],   # position 6
        ['steps_for_collectible', 100, None],     # position 7
    ]
    after, action = migrate_activity_sorting(before)
    assert action == 'removed'
    assert len(after) == 5


def test_explicit_target_is_not_pristine():
    """Setting a non-default target on any deprecated key breaks pristine."""
    before = [
        ['steps_for_chest', 100, 'primary_chest'],
        ['steps_for_fine_material', 100, None],
        ['steps_for_collectible', 100, None],
    ]
    after, action = migrate_activity_sorting(before)
    assert action == 'custom'


def test_detect_pristine_returns_positions():
    """detect_pristine_deprecated returns the positions of the 3 entries."""
    before = [
        ['primary_xp_per_step', 100, None],
        ['steps_for_chest', 100, None],
        ['steps_for_fine_material', 100, None],
        ['steps_for_collectible', 100, None],
    ]
    is_pristine, positions = detect_pristine_deprecated(before)
    assert is_pristine is True
    assert positions == [1, 2, 3]


def test_only_two_of_three_is_not_pristine():
    """Must have all three to be pristine."""
    before = [
        ['steps_for_chest', 100, None],
        ['steps_for_fine_material', 100, None],
    ]
    is_pristine, _ = detect_pristine_deprecated(before)
    assert is_pristine is False
    # Falls through to 'custom' since deprecated keys exist
    _after, action = migrate_activity_sorting(before)
    assert action == 'custom'


def test_empty_list_is_noop():
    after, action = migrate_activity_sorting([])
    assert action == 'none'
    assert after == []


# ===========================================================================
# Recipe X-per-Y migration tests
# ===========================================================================

from ui.optimization_settings_migration import (  # noqa: E402
    DEFAULT_RECIPE_ORDER,
    LEGACY_RECIPE_KEY_MIGRATION,
    default_recipe_sorting,
    is_new_form_recipe_entry,
    migrate_recipe_sorting,
)


# --- default_recipe_sorting() ------------------------------------------------

def test_default_recipe_sorting_has_all_legacy_metrics():
    """Fresh defaults include an entry for every legacy key in the default order."""
    defaults = default_recipe_sorting()
    assert len(defaults) == len(DEFAULT_RECIPE_ORDER)
    # Every entry is a dict with a valid mode
    for entry in defaults:
        assert is_new_form_recipe_entry(entry)


def test_default_recipe_sorting_default_visible_set():
    """Only materials/quality, total_crafts/quality, expected_steps/quality, and budget are visible by default."""
    defaults = default_recipe_sorting()
    visible = [e for e in defaults if not e['hiddenInQuick']]
    # Expected 4 default-visible entries
    assert len(visible) == 4
    sigs = set()
    for e in visible:
        if e['mode'] == 'budget':
            sigs.add('budget')
        else:
            sigs.add((e['x'], e['y']))
    assert sigs == {
        ('materials', 'quality'),
        ('total_crafts', 'quality'),
        ('expected_steps', 'quality'),
        'budget',
    }


def test_default_recipe_sorting_default_hidden_set():
    """Everything else is hidden in Quick by default."""
    defaults = default_recipe_sorting()
    hidden = [e for e in defaults if e['hiddenInQuick']]
    # 7 legacy hidden metrics (default_recipe_sorting doesn't dedup) —
    # expected_steps_per_item and current_steps both now map to
    # (expected_steps, craft) but are retained as separate list entries
    # here. migrate_recipe_sorting deduplicates on load.
    assert len(hidden) == 7
    sigs = {(e['x'], e['y']) for e in hidden}
    # Unique (x, y) pairs — displayed_steps was collapsed into expected_steps
    # so the (displayed_steps, craft) pair no longer appears.
    assert sigs == {
        ('expected_steps', 'craft'),
        ('materials', 'craft'),
        ('xp', 'step'),
        ('xp', 'action'),
        ('materials', 'target_item'),
        ('xp', 'materials'),
    }


def test_default_quality_is_perfect():
    """Quality-targeted entries default to Perfect."""
    defaults = default_recipe_sorting()
    for e in defaults:
        if e.get('y') == 'quality':
            assert e['quality'] == 'Perfect'


def test_default_chest_target_is_cat_chests():
    """The target_item entry defaults to cat:chests."""
    defaults = default_recipe_sorting()
    chest_entries = [e for e in defaults if e.get('y') == 'target_item']
    assert len(chest_entries) == 1
    assert chest_entries[0]['targetItem'] == 'cat:chests'


def test_default_budget_entry_has_empty_inputs():
    """Budget entry ships with empty budgetMats/budgetTarget."""
    defaults = default_recipe_sorting()
    budget = [e for e in defaults if e['mode'] == 'budget']
    assert len(budget) == 1
    assert budget[0]['budgetMats'] == ''
    assert budget[0]['budgetTarget'] == ''


# --- migrate_recipe_sorting: empty input ------------------------------------

def test_migrate_empty_list_returns_fresh_defaults():
    result, action = migrate_recipe_sorting([])
    assert action == 'new_defaults'
    assert len(result) == len(DEFAULT_RECIPE_ORDER)


def test_migrate_none_returns_fresh_defaults():
    result, action = migrate_recipe_sorting(None)
    assert action == 'new_defaults'
    assert len(result) == len(DEFAULT_RECIPE_ORDER)


def test_migrate_empty_with_removed_keys_applies_hidden():
    """Removed keys on empty input → those default entries come back hidden."""
    result, action = migrate_recipe_sorting(
        [], removed_keys={'materials_for_target', 'total_crafts'}
    )
    assert action == 'new_defaults'
    # materials/quality and total_crafts/quality should both be hidden now
    hidden_sigs = {
        (e['x'], e['y'])
        for e in result
        if e['mode'] == 'ratio' and e['hiddenInQuick']
    }
    assert ('materials', 'quality') in hidden_sigs
    assert ('total_crafts', 'quality') in hidden_sigs


# --- migrate_recipe_sorting: legacy shape -----------------------------------

def test_migrate_legacy_tuples_converts_all_keys():
    """Legacy [key, weight, target] tuples for each supported key all migrate."""
    legacy = [[k, 100, None] for k in LEGACY_RECIPE_KEY_MIGRATION]
    result, action = migrate_recipe_sorting(legacy)
    assert action == 'migrated'
    # Every result is new-form
    assert all(is_new_form_recipe_entry(e) for e in result)
    # One fewer than the 11 legacy keys because current_steps now collapses
    # onto (expected_steps, craft) which expected_steps_per_item already
    # produces — the dedup keeps the first.
    assert len(result) == len(LEGACY_RECIPE_KEY_MIGRATION) - 1


def test_migrate_preserves_weights():
    """Non-100 weights on legacy entries carry over to new entries."""
    legacy = [
        ['materials_for_target', 80, 'Perfect'],
        ['total_crafts', 50, 'Great'],
        ['steps_for_budget', 30, None],
    ]
    result, _ = migrate_recipe_sorting(legacy)
    # Find the migrated ones in order (original entries come first, defaults added after)
    mats = next(e for e in result if e.get('x') == 'materials' and e.get('y') == 'quality')
    tc = next(e for e in result if e.get('x') == 'total_crafts' and e.get('y') == 'quality')
    budget = next(e for e in result if e['mode'] == 'budget')
    assert mats['weight'] == 80
    assert tc['weight'] == 50
    assert budget['weight'] == 30


def test_migrate_weight_clamping():
    """Weights outside 0-100 are clamped; non-numeric defaults to 100."""
    legacy = [
        ['materials_for_target', -10, None],
        ['total_crafts', 250, None],
        ['expected_steps_per_item', 'foo', None],
    ]
    result, _ = migrate_recipe_sorting(legacy)
    mats = next(e for e in result if e.get('x') == 'materials' and e.get('y') == 'quality')
    tc = next(e for e in result if e.get('x') == 'total_crafts' and e.get('y') == 'quality')
    es = next(e for e in result if e.get('x') == 'expected_steps' and e.get('y') == 'craft')
    assert mats['weight'] == 0
    assert tc['weight'] == 100
    assert es['weight'] == 100


def test_migrate_preserves_quality_target():
    """The 3rd legacy element (quality name) is preserved for y=quality entries."""
    legacy = [
        ['materials_for_target', 100, 'Great'],
        ['total_crafts', 100, 'Eternal'],
        ['steps_for_target', 100, 'Normal'],
    ]
    result, _ = migrate_recipe_sorting(legacy)
    mats = next(e for e in result if e.get('x') == 'materials' and e.get('y') == 'quality')
    tc = next(e for e in result if e.get('x') == 'total_crafts' and e.get('y') == 'quality')
    steps = next(e for e in result if e.get('x') == 'expected_steps' and e.get('y') == 'quality')
    assert mats['quality'] == 'Great'
    assert tc['quality'] == 'Eternal'
    assert steps['quality'] == 'Normal'


def test_migrate_invalid_quality_defaults_to_perfect():
    """Garbage values in the target slot for quality entries default to Perfect."""
    legacy = [['materials_for_target', 100, 'bogus']]
    result, _ = migrate_recipe_sorting(legacy)
    mats = next(e for e in result if e.get('x') == 'materials' and e.get('y') == 'quality')
    assert mats['quality'] == 'Perfect'


def test_migrate_materials_per_chest_with_target():
    """materials_per_chest target, if present, is preserved as targetItem."""
    legacy = [['materials_per_chest', 100, 'cat:chests']]
    result, _ = migrate_recipe_sorting(legacy)
    chest = next(e for e in result if e.get('y') == 'target_item')
    assert chest['targetItem'] == 'cat:chests'
    assert chest['x'] == 'materials'


def test_migrate_materials_per_chest_default_target():
    """materials_per_chest without explicit target falls back to cat:chests."""
    legacy = [['materials_per_chest', 100, None]]
    result, _ = migrate_recipe_sorting(legacy)
    chest = next(e for e in result if e.get('y') == 'target_item')
    assert chest['targetItem'] == 'cat:chests'


def test_migrate_plain_string_keys():
    """Plain string entries (pre-tuple format) migrate with default weight."""
    legacy = ['materials_for_target', 'total_crafts']
    result, _ = migrate_recipe_sorting(legacy)
    mats = next(e for e in result if e.get('x') == 'materials' and e.get('y') == 'quality')
    assert mats['weight'] == 100


def test_migrate_unknown_key_is_dropped():
    """A legacy key that isn't in the migration table is silently dropped."""
    legacy = [
        ['materials_for_target', 100, None],
        ['obsolete_metric', 100, None],  # unknown — should vanish
        ['total_crafts', 100, None],
    ]
    seen_drops: list = []
    result, _ = migrate_recipe_sorting(legacy, logger=seen_drops.append)
    # The unknown key was logged and dropped
    assert any('obsolete_metric' in m for m in seen_drops)
    # Only legit entries + add-back defaults should be present
    all_xs = [(e.get('x'), e.get('y')) for e in result if e['mode'] == 'ratio']
    # No entry with 'obsolete' in it
    assert not any('obsolete' in str(xy) for xy in all_xs)


def test_migrate_order_preserves_user_ordering():
    """The user's legacy ordering is preserved for the entries they had."""
    legacy = [
        ['total_crafts', 100, 'Perfect'],          # user put this first
        ['materials_for_target', 100, 'Perfect'],  # this second
    ]
    result, _ = migrate_recipe_sorting(legacy)
    # First two entries should match the legacy order
    assert result[0].get('x') == 'total_crafts'
    assert result[1].get('x') == 'materials'
    assert result[0]['y'] == 'quality'
    assert result[1]['y'] == 'quality'


def test_migrate_adds_back_missing_defaults_hidden():
    """After migrating a partial list, missing defaults are appended with hiddenInQuick based on default-hidden status."""
    legacy = [['materials_for_target', 100, 'Perfect']]
    result, _ = migrate_recipe_sorting(legacy)
    # Result has all default signatures (11 DEFAULT_RECIPE_ORDER entries
    # minus 1 because current_steps dedups onto expected_steps_per_item).
    assert len(result) == len(DEFAULT_RECIPE_ORDER) - 1
    # The user's original entry is first and visible
    assert result[0].get('x') == 'materials' and result[0].get('y') == 'quality'
    assert result[0]['hiddenInQuick'] is False
    # materials_per_craft was added back as hidden (default-hidden metric)
    mpc = next(e for e in result if e.get('x') == 'materials' and e.get('y') == 'craft')
    assert mpc['hiddenInQuick'] is True


def test_migrate_removed_keys_flip_existing_to_hidden():
    """If a removed key is already in the sorting list, flip its hiddenInQuick to True."""
    legacy = [
        ['materials_for_target', 100, 'Perfect'],
        ['total_crafts', 100, 'Perfect'],
    ]
    result, _ = migrate_recipe_sorting(legacy, removed_keys={'total_crafts'})
    tc = next(e for e in result if e.get('x') == 'total_crafts' and e.get('y') == 'quality')
    assert tc['hiddenInQuick'] is True
    mats = next(e for e in result if e.get('x') == 'materials' and e.get('y') == 'quality')
    assert mats['hiddenInQuick'] is False  # not removed, stays visible


def test_migrate_removed_keys_adds_back_hidden():
    """If a removed key is NOT already in the list, it's added back as hidden."""
    legacy = [['materials_for_target', 100, 'Perfect']]
    result, _ = migrate_recipe_sorting(legacy, removed_keys={'total_crafts'})
    tc = next(e for e in result if e.get('x') == 'total_crafts' and e.get('y') == 'quality')
    assert tc['hiddenInQuick'] is True


def test_migrate_removed_keys_budget():
    """Budget can be removed too — it comes back hidden."""
    legacy = [['materials_for_target', 100, 'Perfect']]
    result, _ = migrate_recipe_sorting(legacy, removed_keys={'steps_for_budget'})
    budget = next(e for e in result if e['mode'] == 'budget')
    assert budget['hiddenInQuick'] is True


def test_migrate_duplicable_entries():
    """Users who duplicated materials_for_target for multiple qualities keep both."""
    legacy = [
        ['materials_for_target', 100, 'Perfect'],
        ['materials_for_target', 80, 'Normal'],
    ]
    result, _ = migrate_recipe_sorting(legacy)
    mat_entries = [e for e in result if e.get('x') == 'materials' and e.get('y') == 'quality']
    # Both entries should be preserved
    assert len(mat_entries) == 2
    qualities = sorted(e['quality'] for e in mat_entries)
    assert qualities == ['Normal', 'Perfect']
    weights = sorted(e['weight'] for e in mat_entries)
    assert weights == [80, 100]


# --- migrate_recipe_sorting: new-form input --------------------------------

def test_migrate_new_form_is_already_migrated():
    """An already-migrated list round-trips with action='already_migrated'.

    Defaults are NOT re-added when the input is already in new form —
    the user's list is authoritative. Re-adding would undo user deletions
    on every reload.
    """
    already = [
        {'mode': 'ratio', 'x': 'materials', 'y': 'quality', 'weight': 100,
         'quality': 'Perfect', 'targetItem': None, 'hiddenInQuick': False},
        {'mode': 'budget', 'weight': 90, 'budgetMats': '100',
         'budgetTarget': '5', 'hiddenInQuick': False},
    ]
    result, action = migrate_recipe_sorting(already)
    assert action == 'already_migrated'
    # Exactly the user's two entries — no defaults appended.
    assert len(result) == 2
    assert result[0]['x'] == 'materials' and result[0]['y'] == 'quality'
    assert result[1]['mode'] == 'budget'
    assert result[1]['budgetMats'] == '100'


def test_migrate_new_form_respects_user_deletions_across_reload():
    """Regression: once on new form, defaults must NOT be re-added.

    Simulates the reload flow — GET returns what the user saved (no
    legacy entries). If defaults leak back in, the list grows on every
    reload and deletions never stick.
    """
    user_list = [
        {'mode': 'ratio', 'x': 'materials', 'y': 'quality', 'weight': 100,
         'quality': 'Perfect', 'targetItem': None, 'hiddenInQuick': False},
        {'mode': 'ratio', 'x': 'total_crafts', 'y': 'quality', 'weight': 100,
         'quality': 'Perfect', 'targetItem': None, 'hiddenInQuick': False},
    ]
    result, _ = migrate_recipe_sorting(user_list)
    assert len(result) == 2, (
        f"Expected exactly 2 entries (user's list), got {len(result)}: {result}"
    )


def test_migrate_new_form_removed_keys_hides_existing_only():
    """Removed keys flip matching entries to hidden but don't add missing ones."""
    user_list = [
        {'mode': 'ratio', 'x': 'materials', 'y': 'quality', 'weight': 100,
         'quality': 'Perfect', 'targetItem': None, 'hiddenInQuick': False},
        {'mode': 'ratio', 'x': 'total_crafts', 'y': 'quality', 'weight': 100,
         'quality': 'Perfect', 'targetItem': None, 'hiddenInQuick': False},
    ]
    # The user previously had these in their list and removed them; those
    # that match existing entries should be hidden. Missing ones (like
    # xp_per_material) must NOT be re-added.
    result, _ = migrate_recipe_sorting(
        user_list, removed_keys={'total_crafts', 'xp_per_material'},
    )
    # total_crafts was in the list → now hidden
    tc = next(e for e in result if e.get('x') == 'total_crafts' and e.get('y') == 'quality')
    assert tc['hiddenInQuick'] is True
    # materials is still visible (not removed)
    mats = next(e for e in result if e.get('x') == 'materials' and e.get('y') == 'quality')
    assert mats['hiddenInQuick'] is False
    # xp_per_material is NOT in result (removed + not in input → do nothing)
    assert not any(e.get('x') == 'xp' and e.get('y') == 'materials' for e in result)
    assert len(result) == 2


def test_migrate_new_form_invalid_entries_are_dropped():
    """New-form entries with invalid x/y are dropped."""
    bad = [
        {'mode': 'ratio', 'x': 'not_an_axis', 'y': 'craft', 'weight': 100},
        {'mode': 'ratio', 'x': 'materials', 'y': 'craft', 'weight': 100},
    ]
    result, _ = migrate_recipe_sorting(bad)
    # Only the valid one survives in the first slot
    ratios = [e for e in result if e['mode'] == 'ratio']
    assert all(e['x'] in {'materials', 'total_crafts', 'expected_steps',
                          'displayed_steps', 'xp', 'action'} for e in ratios)


def test_migrate_new_form_target_item_default():
    """New-form target_item entry without targetItem defaults to cat:chests."""
    bad = [{'mode': 'ratio', 'x': 'materials', 'y': 'target_item',
            'weight': 100, 'quality': 'Perfect', 'targetItem': None,
            'hiddenInQuick': False}]
    result, _ = migrate_recipe_sorting(bad)
    ti = next(e for e in result if e.get('y') == 'target_item')
    assert ti['targetItem'] == 'cat:chests'


# --- migrate_recipe_sorting: mixed input -----------------------------------

def test_migrate_mixed_legacy_and_new_form():
    """Mixed input (both shapes) → action='mixed', each entry migrated independently."""
    mixed = [
        ['materials_for_target', 100, 'Perfect'],  # legacy
        {'mode': 'budget', 'weight': 50, 'budgetMats': '200',
         'budgetTarget': '10', 'hiddenInQuick': False},  # new-form
    ]
    result, action = migrate_recipe_sorting(mixed)
    assert action == 'mixed'
    # Both preserved
    mats = next(e for e in result if e.get('x') == 'materials' and e.get('y') == 'quality')
    budget = next(e for e in result if e['mode'] == 'budget')
    assert mats['weight'] == 100
    assert budget['weight'] == 50
    assert budget['budgetMats'] == '200'


# --- Shape validation on result --------------------------------------------

def test_every_migrated_entry_is_new_form():
    """Regardless of input shape, every output entry is a valid new-form dict."""
    legacy = [
        ['materials_for_target', 100, 'Perfect'],
        'total_crafts',
        ['xp_per_material', 70, None],
    ]
    result, _ = migrate_recipe_sorting(legacy)
    for e in result:
        assert is_new_form_recipe_entry(e)
        assert 'weight' in e
        assert 'hiddenInQuick' in e
        if e['mode'] == 'ratio':
            assert 'x' in e and 'y' in e
            assert 'quality' in e
            assert 'targetItem' in e
        if e['mode'] == 'budget':
            assert 'budgetMats' in e
            assert 'budgetTarget' in e


def test_is_new_form_recipe_entry_detects_modes():
    """is_new_form_recipe_entry() identifies dicts with mode ratio|budget."""
    assert is_new_form_recipe_entry({'mode': 'ratio', 'x': 'materials', 'y': 'craft'})
    assert is_new_form_recipe_entry({'mode': 'budget', 'weight': 100})
    assert not is_new_form_recipe_entry({'mode': 'bogus'})
    assert not is_new_form_recipe_entry({})
    assert not is_new_form_recipe_entry(['materials_for_target', 100, None])
    assert not is_new_form_recipe_entry('materials_for_target')
    assert not is_new_form_recipe_entry(None)



# ===========================================================================
# Activity X-per-Y migration tests
# ===========================================================================

from ui.optimization_settings_migration import (  # noqa: E402
    DEFAULT_ACTIVITY_ORDER,
    LEGACY_ACTIVITY_KEY_MIGRATION,
    _ACTIVITY_QUICK_VISIBLE_TARGETS,
    default_activity_sorting,
    is_new_form_activity_entry,
    migrate_activity_to_xy_form,
)
from util.walkscape_constants import (  # noqa: E402
    Sorting,
    xy_activity_entry_to_sorting_entry,
    xy_activity_entries_to_sorting_entries,
    xy_activity_is_maximize,
)


# --- default_activity_sorting() ----------------------------------------------

def test_default_activity_sorting_has_six_entries():
    """Fresh defaults have 6 entries matching DEFAULT_ACTIVITY_ORDER —
    the legacy default order minus the dropped DISPLAYED_STEPS_PER_ACTION."""
    defaults = default_activity_sorting()
    assert len(defaults) == 6
    assert len(defaults) == len(DEFAULT_ACTIVITY_ORDER)


def test_default_activity_sorting_only_normal_items_visible():
    """Per user spec: only the (steps, target_item, cat:normal_items)
    entry is visible in Quick by default. Everything else starts hidden."""
    defaults = default_activity_sorting()
    visible = [e for e in defaults if not e['hiddenInQuick']]
    assert len(visible) == 1
    assert visible[0]['x'] == 'steps'
    assert visible[0]['y'] == 'target_item'
    assert visible[0]['targetItem'] == 'cat:normal_items'


def test_default_activity_sorting_no_quality_or_budget_fields():
    """Activity entries must not carry recipe-only fields (quality/budget)."""
    for entry in default_activity_sorting():
        assert entry['mode'] == 'ratio', "activities have no budget mode"
        assert 'quality' not in entry
        assert 'budgetMats' not in entry
        assert 'budgetTarget' not in entry


def test_default_activity_sorting_matches_legacy_order():
    """The 6 default entries match the legacy default order exactly:
    steps/target (cat:normal_items), total_xp/steps, xp/steps,
    total_xp/action, steps/action, xp/action."""
    defaults = default_activity_sorting()
    pairs = [(e['x'], e['y'], e.get('targetItem')) for e in defaults]
    expected = [
        ('steps',    'target_item', 'cat:normal_items'),
        ('total_xp', 'steps',       None),
        ('xp',       'steps',       None),
        ('total_xp', 'action',      None),
        ('steps',    'action',      None),
        ('xp',       'action',      None),
    ]
    assert pairs == expected


# --- migrate_activity_to_xy_form: empty input --------------------------------

def test_migrate_activity_empty_returns_defaults():
    """Empty input → fresh defaults, action='new_defaults'."""
    result, action = migrate_activity_to_xy_form([])
    assert action == 'new_defaults'
    assert len(result) == 6


def test_migrate_activity_none_treated_as_empty():
    """None input → fresh defaults, action='new_defaults'."""
    result, action = migrate_activity_to_xy_form(None)
    assert action == 'new_defaults'
    assert len(result) == 6


def test_migrate_activity_empty_with_removed_keys_marks_them_hidden():
    """removed_keys honored on fresh defaults — matching entries flip hidden."""
    result, action = migrate_activity_to_xy_form(
        [], removed_keys=['primary_xp_per_step']
    )
    assert action == 'new_defaults'
    xp_step = next(e for e in result if e['x'] == 'xp' and e['y'] == 'steps')
    assert xp_step['hiddenInQuick'] is True


# --- migrate_activity_to_xy_form: legacy shape -------------------------------

def test_migrate_activity_legacy_chests_target_visible():
    """Legacy steps_per_reward_roll + cat:chests → (steps, target_item) visible."""
    legacy = [['steps_per_reward_roll', 100, 'cat:chests']]
    result, action = migrate_activity_to_xy_form(legacy)
    assert action == 'migrated'
    chests = next(e for e in result if e.get('targetItem') == 'cat:chests')
    assert chests == {
        'mode': 'ratio',
        'x': 'steps',
        'y': 'target_item',
        'weight': 100,
        'targetItem': 'cat:chests',
        'hiddenInQuick': False,
        'editing': False,
    }


def test_migrate_activity_legacy_fine_and_collectibles_visible():
    """Both cat:fine and cat:collectibles targets default visible."""
    legacy = [
        ['steps_per_reward_roll', 100, 'cat:fine'],
        ['steps_per_reward_roll', 100, 'cat:collectibles'],
    ]
    result, _ = migrate_activity_to_xy_form(legacy)
    fine = next(e for e in result if e.get('targetItem') == 'cat:fine')
    coll = next(e for e in result if e.get('targetItem') == 'cat:collectibles')
    assert fine['hiddenInQuick'] is False
    assert coll['hiddenInQuick'] is False


def test_migrate_activity_legacy_if_target_starts_hidden():
    """cat:if:* targets are NOT in the quick-visible set — start hidden."""
    legacy = [['steps_per_reward_roll', 100, 'cat:if:adventurers_guild_tokens']]
    result, _ = migrate_activity_to_xy_form(legacy)
    agt = next(
        e for e in result
        if e.get('targetItem') == 'cat:if:adventurers_guild_tokens'
    )
    assert agt['hiddenInQuick'] is True


def test_migrate_activity_legacy_no_target_steps_per_reward_roll_hidden():
    """steps_per_reward_roll without a target → (steps, target_item, cat:normal_items).

    Updated 2026-05-23: legacy reward_roll Y axis is no longer produced by
    migration. The no-target form is collapsed to cat:normal_items so the
    user sees a single "Steps / Normal Items" entry instead of the more
    confusing "Steps / Reward Roll".
    """
    legacy = [['steps_per_reward_roll', 100, None]]
    result, _ = migrate_activity_to_xy_form(legacy)
    raw = next(
        e for e in result
        if e['x'] == 'steps' and e['y'] == 'target_item'
        and e.get('targetItem') == 'cat:normal_items'
    )
    # cat:normal_items is in the visible-by-default set, so this entry
    # is now visible in Quick (was hidden under the old reward_roll Y).
    assert raw['hiddenInQuick'] is False
    # The legacy reward_roll Y axis must NOT appear anywhere in the
    # migrated output.
    assert not any(e['y'] == 'reward_roll' for e in result)


def test_migrate_activity_legacy_steps_per_reward_roll_y_axis_flips():
    """Critical: legacy (key=steps_per_reward_roll, target=cat:*) must
    set y='target_item' (not 'reward_roll'), with the cat:* on targetItem."""
    legacy = [['steps_per_reward_roll', 100, 'cat:chests']]
    result, _ = migrate_activity_to_xy_form(legacy)
    chests = next(e for e in result if e.get('targetItem') == 'cat:chests')
    assert chests['y'] == 'target_item', \
        "Y axis must flip from reward_roll to target_item when cat:* present"


def test_migrate_activity_legacy_xp_per_step():
    """primary_xp_per_step → (xp, steps), hidden by default."""
    legacy = [['primary_xp_per_step', 80, None]]
    result, _ = migrate_activity_to_xy_form(legacy)
    xp_step = next(e for e in result if e['x'] == 'xp' and e['y'] == 'steps')
    assert xp_step['weight'] == 80
    assert xp_step['hiddenInQuick'] is True


def test_migrate_activity_legacy_total_xp_per_action():
    """total_xp_for_action → (total_xp, action)."""
    legacy = [['total_xp_for_action', 100, None]]
    result, _ = migrate_activity_to_xy_form(legacy)
    tx_action = next(
        e for e in result if e['x'] == 'total_xp' and e['y'] == 'action'
    )
    assert tx_action['weight'] == 100


def test_migrate_activity_drops_current_steps_activity_entirely():
    """Per user: 'displayed steps/action' (current_steps_activity) is
    REMOVED entirely, NOT collapsed onto expected_steps_per_action.
    Distinct behavior from recipe (which collapses current_steps onto
    expected_steps_per_item)."""
    legacy = [
        ['expected_steps_per_action', 100, None],
        ['current_steps_activity', 100, None],
    ]
    result, _ = migrate_activity_to_xy_form(legacy)
    steps_action = [
        e for e in result if e['x'] == 'steps' and e['y'] == 'action'
    ]
    # First-time migration auto-fills defaults, but there must be exactly
    # ONE (steps, action) entry — no duplicate from current_steps_activity.
    assert len(steps_action) == 1


def test_migrate_activity_legacy_unknown_key_dropped():
    """Unknown legacy keys are silently dropped."""
    legacy = [
        ['totally_made_up_metric', 100, None],
        ['primary_xp_per_step', 100, None],
    ]
    result, _ = migrate_activity_to_xy_form(legacy)
    # The unknown key produces no entry
    keys = [(e['x'], e['y']) for e in result]
    assert ('xp', 'steps') in keys
    # First-time migration adds defaults too — verify the made-up key
    # didn't accidentally land somewhere
    assert all(e['x'] in {'action', 'steps', 'reward_roll', 'xp', 'total_xp'} for e in result)


def test_migrate_activity_legacy_weights_clamped():
    """Out-of-range weights clamp to 0-100."""
    legacy = [
        ['primary_xp_per_step', 200, None],
        ['expected_steps_per_action', -50, None],
    ]
    result, _ = migrate_activity_to_xy_form(legacy)
    xp_step = next(e for e in result if e['x'] == 'xp' and e['y'] == 'steps')
    steps_action = next(e for e in result if e['x'] == 'steps' and e['y'] == 'action')
    assert xp_step['weight'] == 100
    assert steps_action['weight'] == 0


def test_migrate_activity_legacy_does_not_fill_defaults():
    """Legacy migration is per-entry only — the user's list is
    authoritative. No defaults are added back. Mirrors the bug report
    scenario: a user with 1 entry should end up with 1 entry (not
    7 with surprise defaults appended).
    """
    legacy = [['steps_per_reward_roll', 100, 'cat:chests']]
    result, _ = migrate_activity_to_xy_form(legacy)
    # Exactly 1 entry — user's only priority, migrated to dict form.
    assert len(result) == 1, f'expected 1 entry, got {len(result)}: {result}'
    pairs = {(e['x'], e['y'], e.get('targetItem')) for e in result}
    # Legacy chests entry preserved
    assert ('steps', 'target_item', 'cat:chests') in pairs
    # NO surprise defaults
    assert ('steps', 'target_item', 'cat:normal_items') not in pairs
    assert ('total_xp', 'steps') not in {(e['x'], e['y']) for e in result}
    assert ('xp', 'action') not in {(e['x'], e['y']) for e in result}


def test_migrate_activity_legacy_drops_displayed_steps_and_preserves_rest():
    """Bug report scenario: user had 6 legacy entries including
    displayed_steps_per_action. Migration drops displayed_steps and
    keeps the other 5 entries — does NOT add new defaults.
    """
    legacy = [
        ['steps_per_reward_roll', 100, 'cat:fine'],
        ['primary_xp_per_step', 100, None],
        ['total_xp_per_step', 100, None],
        ['expected_steps_per_action', 100, None],
        ['current_steps_activity', 100, None],   # displayed_steps — DROPPED
        ['primary_xp_per_action', 100, None],
    ]
    result, _ = migrate_activity_to_xy_form(legacy)
    # Exactly 5 entries (6 input - 1 dropped). NO new defaults added.
    assert len(result) == 5, f'expected 5 entries, got {len(result)}: {result}'
    pairs = [(e['x'], e['y'], e.get('targetItem')) for e in result]
    expected = [
        ('steps',    'target_item', 'cat:fine'),
        ('xp',       'steps',       None),
        ('total_xp', 'steps',       None),
        ('steps',    'action',      None),
        ('xp',       'action',      None),
    ]
    assert pairs == expected
    # Specifically: no surprise total_xp/action or steps/target/normal_items
    sigs = {(e['x'], e['y'], e.get('targetItem')) for e in result}
    assert ('total_xp', 'action', None) not in sigs
    assert ('steps', 'target_item', 'cat:normal_items') not in sigs


# --- migrate_activity_to_xy_form: new dict form ------------------------------

def test_migrate_activity_already_migrated_passes_through():
    """When input is entirely new dict form, action='already_migrated'
    and user list is authoritative — defaults are NOT re-added."""
    new_form = default_activity_sorting()
    # Remove the (xp, steps) entry to simulate user deletion
    new_form = [e for e in new_form if not (e['x'] == 'xp' and e['y'] == 'steps')]
    result, action = migrate_activity_to_xy_form(new_form)
    assert action == 'already_migrated'
    # The deleted entry stays deleted (key behavior — fresh defaults must
    # NOT silently re-add user-removed entries).
    has_xp_steps = any(e['x'] == 'xp' and e['y'] == 'steps' for e in result)
    assert not has_xp_steps


def test_migrate_activity_already_migrated_preserves_order():
    """Already-migrated input preserves user's order."""
    new_form = default_activity_sorting()
    # Reverse the order
    reversed_form = list(reversed(new_form))
    result, _ = migrate_activity_to_xy_form(reversed_form)
    assert [(e['x'], e['y']) for e in result] == [(e['x'], e['y']) for e in reversed_form]


def test_migrate_activity_mixed_legacy_and_dict():
    """Mixed legacy + dict input → action='mixed', both forms preserved."""
    mixed = [
        {
            'mode': 'ratio', 'x': 'steps', 'y': 'target_item',
            'targetItem': 'cat:chests', 'weight': 100, 'hiddenInQuick': False,
            'editing': False,
        },
        ['primary_xp_per_action', 75, None],
    ]
    result, action = migrate_activity_to_xy_form(mixed)
    assert action == 'mixed'
    chests = next(e for e in result if e.get('targetItem') == 'cat:chests')
    assert chests['weight'] == 100
    xp_action = next(e for e in result if e['x'] == 'xp' and e['y'] == 'action')
    assert xp_action['weight'] == 75


def test_migrate_activity_rejects_budget_mode():
    """Activities have no budget mode — budget dict entries are dropped."""
    budget = [
        {'mode': 'budget', 'weight': 100, 'budgetMats': '', 'budgetTarget': ''}
    ]
    result, _ = migrate_activity_to_xy_form(budget)
    assert all(e.get('mode') == 'ratio' for e in result)
    assert not any(e.get('mode') == 'budget' for e in result)


def test_migrate_activity_rejects_recipe_only_axes():
    """Entries with recipe-only X/Y axes (materials, quality, craft) are dropped."""
    recipe_form = [
        {
            'mode': 'ratio', 'x': 'materials', 'y': 'quality',
            'quality': 'Perfect', 'weight': 100, 'hiddenInQuick': False,
        },
    ]
    result, _ = migrate_activity_to_xy_form(recipe_form)
    # The materials/quality entry is invalid for activity → dropped
    assert not any(e['x'] == 'materials' for e in result)
    assert not any(e['y'] == 'quality' for e in result)


def test_migrate_activity_normalizes_dict_target_item_default():
    """y='target_item' with no targetItem defaults to cat:chests."""
    incomplete = [
        {
            'mode': 'ratio', 'x': 'steps', 'y': 'target_item',
            'weight': 100, 'hiddenInQuick': False,
        },
    ]
    result, _ = migrate_activity_to_xy_form(incomplete)
    e = next(e for e in result if e['x'] == 'steps' and e['y'] == 'target_item')
    assert e['targetItem'] == 'cat:chests'


def test_migrate_activity_dict_dedup_by_signature():
    """Two dict entries with the same (x, y, targetItem) — only first kept."""
    dupes = [
        {
            'mode': 'ratio', 'x': 'steps', 'y': 'target_item',
            'targetItem': 'cat:chests', 'weight': 80, 'hiddenInQuick': False,
        },
        {
            'mode': 'ratio', 'x': 'steps', 'y': 'target_item',
            'targetItem': 'cat:chests', 'weight': 50, 'hiddenInQuick': True,
        },
    ]
    result, _ = migrate_activity_to_xy_form(dupes)
    chests = [e for e in result if e.get('targetItem') == 'cat:chests']
    assert len(chests) == 1
    assert chests[0]['weight'] == 80  # earlier wins


def test_migrate_activity_dict_y_reward_roll_collapses_to_target_item():
    """Persisted dict entry with y='reward_roll' → (steps, target_item, cat:normal_items)."""
    persisted = [
        {
            'mode': 'ratio', 'x': 'steps', 'y': 'reward_roll',
            'weight': 75, 'hiddenInQuick': False,
        },
    ]
    result, _ = migrate_activity_to_xy_form(persisted)
    assert len(result) == 1
    e = result[0]
    assert e['x'] == 'steps'
    assert e['y'] == 'target_item'
    assert e['targetItem'] == 'cat:normal_items'
    assert e['weight'] == 75
    # No reward_roll axis should leak through after migration
    assert 'reward_roll' not in (e['x'], e['y'])


def test_migrate_activity_dict_x_reward_roll_collapses_to_target_item():
    """Persisted dict entry with x='reward_roll' → (steps, target_item, cat:normal_items)."""
    persisted = [
        {
            'mode': 'ratio', 'x': 'reward_roll', 'y': 'action',
            'weight': 60, 'hiddenInQuick': True,
        },
    ]
    result, _ = migrate_activity_to_xy_form(persisted)
    assert len(result) == 1
    e = result[0]
    assert e['x'] == 'steps'
    assert e['y'] == 'target_item'
    assert e['targetItem'] == 'cat:normal_items'
    assert e['weight'] == 60
    assert e['hiddenInQuick'] is True
    assert 'reward_roll' not in (e['x'], e['y'])


def test_migrate_activity_dict_reward_roll_preserves_explicit_target():
    """If a reward_roll entry already had a targetItem, the migration keeps it.
    
    This shouldn't happen in practice (reward_roll + targetItem is a weird
    combo), but if it does, we honor the user's explicit target rather
    than overwriting it with cat:normal_items.
    """
    persisted = [
        {
            'mode': 'ratio', 'x': 'steps', 'y': 'reward_roll',
            'targetItem': 'cat:chests', 'weight': 100, 'hiddenInQuick': False,
        },
    ]
    result, _ = migrate_activity_to_xy_form(persisted)
    e = result[0]
    assert e['x'] == 'steps'
    assert e['y'] == 'target_item'
    assert e['targetItem'] == 'cat:chests'  # explicit target preserved


def test_migrate_activity_dict_reward_roll_axes_dedup():
    """Multiple reward_roll entries collapse to the same canonical form,
    so duplicate-signature dedup kicks in and only one survives."""
    persisted = [
        {
            'mode': 'ratio', 'x': 'steps', 'y': 'reward_roll',
            'weight': 90, 'hiddenInQuick': False,
        },
        {
            'mode': 'ratio', 'x': 'reward_roll', 'y': 'action',
            'weight': 50, 'hiddenInQuick': True,
        },
    ]
    result, _ = migrate_activity_to_xy_form(persisted)
    canonical = [e for e in result
                 if e['x'] == 'steps' and e['y'] == 'target_item'
                 and e['targetItem'] == 'cat:normal_items']
    assert len(canonical) == 1
    assert canonical[0]['weight'] == 90  # earlier wins


# --- is_new_form_activity_entry() --------------------------------------------

def test_is_new_form_activity_entry_accepts_ratio_only():
    """Activity is_new_form_X is stricter than recipe — only ratio mode."""
    assert is_new_form_activity_entry({'mode': 'ratio', 'x': 'steps', 'y': 'action'})
    # Budget dicts are NOT valid activity entries
    assert not is_new_form_activity_entry({'mode': 'budget', 'weight': 100})
    assert not is_new_form_activity_entry({'mode': 'bogus'})
    assert not is_new_form_activity_entry({})
    assert not is_new_form_activity_entry(['steps_per_reward_roll', 100, None])
    assert not is_new_form_activity_entry('steps_per_reward_roll')
    assert not is_new_form_activity_entry(None)


# ===========================================================================
# xy_activity_entry_to_sorting_entry tests (bridge to legacy Sorting enum)
# ===========================================================================

def test_xy_activity_bridge_steps_action():
    """(steps, action) → EXPECTED_STEPS_PER_ACTION."""
    entry = {'mode': 'ratio', 'x': 'steps', 'y': 'action', 'weight': 100}
    se = xy_activity_entry_to_sorting_entry(entry)
    assert se is not None
    assert se.sort == Sorting.EXPECTED_STEPS_PER_ACTION
    assert se.target is None
    assert se.weight == 100


def test_xy_activity_bridge_steps_reward_roll_no_target():
    """(steps, reward_roll, no targetItem) → STEPS_PER_REWARD_ROLL no target."""
    entry = {'mode': 'ratio', 'x': 'steps', 'y': 'reward_roll', 'weight': 100}
    se = xy_activity_entry_to_sorting_entry(entry)
    assert se is not None
    assert se.sort == Sorting.STEPS_PER_REWARD_ROLL
    assert se.target is None
    assert se.metric_key == 'steps_per_reward_roll'


def test_xy_activity_bridge_steps_target_item_chests():
    """(steps, target_item, cat:chests) → STEPS_PER_REWARD_ROLL::cat:chests (duplicable)."""
    entry = {
        'mode': 'ratio', 'x': 'steps', 'y': 'target_item',
        'targetItem': 'cat:chests', 'weight': 100,
    }
    se = xy_activity_entry_to_sorting_entry(entry)
    assert se is not None
    assert se.sort == Sorting.STEPS_PER_REWARD_ROLL
    assert se.target == 'cat:chests'
    assert se.metric_key == 'steps_per_reward_roll::cat:chests'


def test_xy_activity_bridge_steps_target_item_if_category():
    """(steps, target_item, cat:if:*) — IF categories propagate as targets."""
    entry = {
        'mode': 'ratio', 'x': 'steps', 'y': 'target_item',
        'targetItem': 'cat:if:bird_nest', 'weight': 100,
    }
    se = xy_activity_entry_to_sorting_entry(entry)
    assert se is not None
    assert se.sort == Sorting.STEPS_PER_REWARD_ROLL
    assert se.target == 'cat:if:bird_nest'


def test_xy_activity_bridge_xp_steps():
    """(xp, steps) → XP_PER_STEP (primary)."""
    entry = {'mode': 'ratio', 'x': 'xp', 'y': 'steps', 'weight': 50}
    se = xy_activity_entry_to_sorting_entry(entry)
    assert se is not None
    assert se.sort == Sorting.XP_PER_STEP
    assert se.weight == 50


def test_xy_activity_bridge_xp_action():
    """(xp, action) → PRIMARY_XP."""
    entry = {'mode': 'ratio', 'x': 'xp', 'y': 'action'}
    se = xy_activity_entry_to_sorting_entry(entry)
    assert se is not None
    assert se.sort == Sorting.PRIMARY_XP


def test_xy_activity_bridge_total_xp_steps():
    """(total_xp, steps) → TOTAL_XP_PER_STEP."""
    entry = {'mode': 'ratio', 'x': 'total_xp', 'y': 'steps'}
    se = xy_activity_entry_to_sorting_entry(entry)
    assert se is not None
    assert se.sort == Sorting.TOTAL_XP_PER_STEP


def test_xy_activity_bridge_total_xp_action():
    """(total_xp, action) → TOTAL_XP (per action, all skills)."""
    entry = {'mode': 'ratio', 'x': 'total_xp', 'y': 'action'}
    se = xy_activity_entry_to_sorting_entry(entry)
    assert se is not None
    assert se.sort == Sorting.TOTAL_XP


def test_xy_activity_bridge_unsupported_combo_returns_none():
    """Novel combos (e.g. xp/target_item, reward_roll/action) return None.

    Note: (action, steps) and (steps, xp) DO resolve now via the
    inverse-pair fallback in _resolve_xy_pair — they describe the same
    dominance ordering as (steps, action) and (xp, steps) respectively.
    See test_xy_symmetry_a2f841c8.py for the symmetric-resolver design.
    """
    cases = [
        {'mode': 'ratio', 'x': 'xp', 'y': 'target_item', 'targetItem': 'cat:chests'},  # XP/chest (new)
        {'mode': 'ratio', 'x': 'total_xp', 'y': 'reward_roll'},  # total XP/roll (new)
        {'mode': 'ratio', 'x': 'reward_roll', 'y': 'action'},    # rolls/action (new)
        {'mode': 'ratio', 'x': 'action', 'y': 'reward_roll'},    # actions/roll (new, no inverse either)
    ]
    for case in cases:
        assert xy_activity_entry_to_sorting_entry(case) is None, \
            f"unsupported combo {case} should return None"


def test_xy_activity_bridge_rejects_budget_mode():
    """Activities have no budget mode — rejected at the bridge."""
    assert xy_activity_entry_to_sorting_entry(
        {'mode': 'budget', 'weight': 100}
    ) is None


def test_xy_activity_bridge_rejects_non_dict():
    """Non-dict inputs return None."""
    assert xy_activity_entry_to_sorting_entry(None) is None
    assert xy_activity_entry_to_sorting_entry('foo') is None
    assert xy_activity_entry_to_sorting_entry(['steps', 'action']) is None


def test_xy_activity_bridge_clamps_weight():
    """Out-of-range weights clamp to 0-100."""
    over = xy_activity_entry_to_sorting_entry(
        {'mode': 'ratio', 'x': 'xp', 'y': 'action', 'weight': 9999}
    )
    under = xy_activity_entry_to_sorting_entry(
        {'mode': 'ratio', 'x': 'xp', 'y': 'action', 'weight': -50}
    )
    bad = xy_activity_entry_to_sorting_entry(
        {'mode': 'ratio', 'x': 'xp', 'y': 'action', 'weight': 'not a number'}
    )
    assert over is not None and over.weight == 100
    assert under is not None and under.weight == 0
    assert bad is not None and bad.weight == 100  # default fallback


def test_xy_activity_is_maximize_directions():
    """Activity X axis directions: xp/total_xp maximize; everything else minimize."""
    assert xy_activity_is_maximize('xp') is True
    assert xy_activity_is_maximize('total_xp') is True
    assert xy_activity_is_maximize('steps') is False
    assert xy_activity_is_maximize('action') is False
    assert xy_activity_is_maximize('reward_roll') is False
    # Unknown axis → False (safe default)
    assert xy_activity_is_maximize('bogus') is False


# --- xy_activity_entries_to_sorting_entries (batch) --------------------------

def test_xy_activity_entries_batch_skips_unsupported():
    """Batch helper drops unsupported combos and keeps supported ones in order.

    Note: (action, reward_roll) is the unsupported combo here — it has
    no direct, inverse, or alias mapping in the activity table. Earlier
    versions of this test used (action, steps), but that now resolves
    via inverse-pair fallback to EXPECTED_STEPS_PER_ACTION (same
    dominance ordering as steps/action).
    """
    entries = [
        {'mode': 'ratio', 'x': 'steps', 'y': 'target_item', 'targetItem': 'cat:chests'},
        {'mode': 'ratio', 'x': 'action', 'y': 'reward_roll'},  # unsupported novel combo
        {'mode': 'ratio', 'x': 'xp', 'y': 'steps'},
    ]
    result = xy_activity_entries_to_sorting_entries(entries)
    assert len(result) == 2
    assert result[0].sort == Sorting.STEPS_PER_REWARD_ROLL
    assert result[0].target == 'cat:chests'
    assert result[1].sort == Sorting.XP_PER_STEP


def test_xy_activity_entries_batch_skips_hidden_when_requested():
    """include_hidden=False filters hiddenInQuick=True entries."""
    entries = [
        {
            'mode': 'ratio', 'x': 'steps', 'y': 'target_item',
            'targetItem': 'cat:chests', 'hiddenInQuick': False,
        },
        {
            'mode': 'ratio', 'x': 'xp', 'y': 'steps', 'hiddenInQuick': True,
        },
    ]
    visible_only = xy_activity_entries_to_sorting_entries(entries, include_hidden=False)
    assert len(visible_only) == 1
    assert visible_only[0].target == 'cat:chests'

    # Default include_hidden=True keeps both
    all_entries = xy_activity_entries_to_sorting_entries(entries)
    assert len(all_entries) == 2


def test_xy_activity_entries_batch_empty_returns_empty():
    """Empty / None input returns []."""
    assert xy_activity_entries_to_sorting_entries([]) == []
    assert xy_activity_entries_to_sorting_entries(None) == []


# --- End-to-end: defaults round-trip through the bridge ----------------------

def test_default_activity_sorting_roundtrips_through_bridge():
    """Every default entry produced by default_activity_sorting() must be
    convertible to a SortingEntry by the bridge — i.e. the defaults can
    actually be scored by the optimizer."""
    defaults = default_activity_sorting()
    entries = xy_activity_entries_to_sorting_entries(defaults)
    assert len(entries) == 6, \
        "all 6 defaults should resolve to SortingEntry objects"
    # The single visible target-item entry maps to STEPS_PER_REWARD_ROLL with
    # target=cat:normal_items.
    target_entries = [e for e in entries if e.target and e.target.startswith('cat:')]
    assert len(target_entries) == 1
    assert target_entries[0].target == 'cat:normal_items'
    assert target_entries[0].sort == Sorting.STEPS_PER_REWARD_ROLL



# --- Regression: unhide-in-Quick survives reload (testing+main both broken) --

def test_migrate_activity_already_migrated_does_not_apply_removed_keys():
    """Once a user is on the new dict form, per-entry hiddenInQuick is the
    source of truth. removed_keys must NOT clobber unhid entries on reload.

    Regression: the save handler in app.py had a bug where it computed
    optimize_removed_activity using `isinstance(entry, (list, tuple))` on
    dict-form entries, so `saved_activity_keys` was always empty and the
    field got rewritten to include EVERY activity key on every save. The
    migrate_activity_to_xy_form `removed_keys` loop then ran unconditionally
    and forced hiddenInQuick=True on every matching entry on the next load
    — so unhide actions silently reverted on reload.

    Fix: the load-side honors removed_keys ONLY on first_time_migration
    (mirrors recipe). The save-side stops rewriting the field. Together,
    a user's hiddenInQuick=False survives the round-trip even with a
    legacy-corrupt optimize_removed_activity sitting in the session.
    """
    # User has unhid total_xp_per_step (xp/steps) in the Quick panel and
    # saved. Their session also contains a corrupt optimize_removed_activity
    # listing every activity metric key (the save bug).
    new_form = default_activity_sorting()
    for e in new_form:
        if e['x'] == 'xp' and e['y'] == 'steps':
            e['hiddenInQuick'] = False
    corrupt_removed_keys = [
        'steps_per_reward_roll',
        'total_xp_per_step',
        'primary_xp_per_step',
        'total_xp_for_action',
        'expected_steps_per_action',
        'primary_xp_per_action',
    ]

    result, action = migrate_activity_to_xy_form(
        new_form, removed_keys=corrupt_removed_keys
    )

    # Already-migrated input → action stays 'already_migrated'.
    assert action == 'already_migrated'
    # The user's unhide must survive the reload.
    xp_steps = next(e for e in result if e['x'] == 'xp' and e['y'] == 'steps')
    assert xp_steps['hiddenInQuick'] is False, \
        "unhid entries must NOT get re-hidden on reload via removed_keys"
    # Sanity: the visible default also stays visible.
    target_entry = next(e for e in result if e.get('targetItem') == 'cat:normal_items')
    assert target_entry['hiddenInQuick'] is False


def test_migrate_activity_legacy_first_time_still_honors_removed_keys():
    """First-time migration of legacy tuples must still honor removed_keys
    so users coming from the pre-XY world don't lose their previous
    'remove' preferences. Mirror of the recipe behavior.
    """
    legacy = [
        ['steps_per_reward_roll', 100, 'cat:normal_items'],
        ['primary_xp_per_step', 100, None],
    ]
    result, action = migrate_activity_to_xy_form(
        legacy, removed_keys=['primary_xp_per_step']
    )
    assert action == 'migrated'
    xp_step = next(e for e in result if e['x'] == 'xp' and e['y'] == 'steps')
    assert xp_step['hiddenInQuick'] is True, \
        "first-time migration must still flip removed legacy keys to hidden"


def test_migrate_activity_mixed_first_time_honors_removed_keys():
    """Mixed input (legacy + dict) is also a first-time migration — removed_keys
    are still honored for the legacy half."""
    mixed = [
        {
            'mode': 'ratio', 'x': 'steps', 'y': 'target_item',
            'targetItem': 'cat:chests', 'weight': 100, 'hiddenInQuick': False,
            'editing': False,
        },
        ['primary_xp_per_step', 100, None],
    ]
    result, action = migrate_activity_to_xy_form(
        mixed, removed_keys=['primary_xp_per_step']
    )
    assert action == 'mixed'
    xp_step = next(e for e in result if e['x'] == 'xp' and e['y'] == 'steps')
    assert xp_step['hiddenInQuick'] is True
    # The dict entry's hiddenInQuick=False is preserved.
    chests = next(e for e in result if e.get('targetItem') == 'cat:chests')
    assert chests['hiddenInQuick'] is False
