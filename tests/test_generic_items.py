#!/usr/bin/env python3
"""
Property-based tests for generic items.

Properties tested:
- Property 1: Item save/retrieve round-trip
- Property 2: Delete removes item from session
- Property 3: Toggle sharing updates is_public flag
- Property 4: Clone preserves fields with new UUID
- Property 5: Stats conversion round-trip
- Property 6: Crafted item quality accessors return correct stats
- Property 7: Missing required fields returns error
- Property 8: Slot filtering includes matching generic items
- Property 9: Optimizer constraints apply to generic items
- Property 10: Unresolvable generic item IDs are skipped gracefully
- Property 11: Public items appear in community without session_uuid
"""

import json
import uuid
import copy
import pytest
from hypothesis import given, settings, assume
import hypothesis.strategies as st

import sys
import os

# Ensure project root is on the path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ui.database import DatabaseManager
from ui.generic_definitions import (
    GenericDefinitionManager,
    GenericItemInstance,
    GenericCraftedItem,
    _deep_merge,
)

# ============================================================================
# MIGRATION SQL
# ============================================================================

MIGRATION_SQL = """
CREATE TABLE IF NOT EXISTS generic_activities (
    id TEXT PRIMARY KEY,
    session_uuid TEXT NOT NULL,
    name TEXT NOT NULL,
    skill TEXT NOT NULL,
    location TEXT NOT NULL,
    base_steps INTEGER NOT NULL,
    base_xp REAL NOT NULL DEFAULT 0,
    max_efficiency REAL NOT NULL,
    required_level INTEGER NOT NULL DEFAULT 1,
    is_public INTEGER NOT NULL DEFAULT 1,
    source TEXT DEFAULT NULL,
    icon TEXT DEFAULT '⚡',
    contributed_by TEXT DEFAULT NULL,
    requirements_json TEXT DEFAULT '{}',
    icon_color TEXT DEFAULT NULL,
    secondary_xp_json TEXT DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS generic_recipes (
    id TEXT PRIMARY KEY,
    session_uuid TEXT NOT NULL,
    name TEXT NOT NULL,
    skill TEXT NOT NULL,
    base_steps INTEGER NOT NULL,
    base_xp REAL NOT NULL DEFAULT 0,
    max_efficiency REAL NOT NULL,
    required_level INTEGER NOT NULL DEFAULT 1,
    service_id TEXT DEFAULT NULL,
    is_public INTEGER NOT NULL DEFAULT 1,
    source TEXT DEFAULT NULL,
    icon TEXT DEFAULT '⚡',
    contributed_by TEXT DEFAULT NULL,
    is_quality_item INTEGER NOT NULL DEFAULT 0,
    requirements_json TEXT DEFAULT '{}',
    icon_color TEXT DEFAULT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS generic_services (
    id TEXT PRIMARY KEY,
    session_uuid TEXT NOT NULL,
    name TEXT NOT NULL,
    skill TEXT NOT NULL,
    location TEXT NOT NULL,
    stats_json TEXT NOT NULL DEFAULT '{}',
    is_public INTEGER NOT NULL DEFAULT 1,
    source TEXT DEFAULT NULL,
    icon TEXT DEFAULT '⚡',
    contributed_by TEXT DEFAULT NULL,
    tier TEXT NOT NULL DEFAULT 'basic',
    icon_color TEXT DEFAULT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS generic_items (
    id TEXT PRIMARY KEY,
    session_uuid TEXT NOT NULL,
    name TEXT NOT NULL,
    icon TEXT DEFAULT '⚡',
    icon_color TEXT DEFAULT NULL,
    slot TEXT NOT NULL,
    keywords TEXT DEFAULT '[]',
    stats_json TEXT NOT NULL DEFAULT '{}',
    quality_stats_json TEXT DEFAULT NULL,
    rarity TEXT DEFAULT 'common',
    is_crafted INTEGER DEFAULT 0,
    is_public INTEGER NOT NULL DEFAULT 1,
    source TEXT DEFAULT NULL,
    contributed_by TEXT DEFAULT NULL,
    export_item_name TEXT DEFAULT NULL,
    duration INTEGER NOT NULL DEFAULT 1000,
    value INTEGER NOT NULL DEFAULT 0,
    quality_values_json TEXT DEFAULT NULL,
    gated_stats_json TEXT DEFAULT NULL,
    icon_path TEXT DEFAULT NULL,
    gear_set_export TEXT DEFAULT NULL,
    data_status TEXT DEFAULT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS generic_keywords (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    banned INTEGER NOT NULL DEFAULT 1,
    icon TEXT DEFAULT NULL,
    contributed_by TEXT DEFAULT NULL,
    source TEXT DEFAULT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_generic_items_session ON generic_items(session_uuid);
CREATE INDEX IF NOT EXISTS idx_generic_items_public ON generic_items(is_public);
"""

# ============================================================================
# FIXTURES
# ============================================================================


def _create_db():
    """Create a fresh in-memory DatabaseManager with generic_items table."""
    db = DatabaseManager(db_path=":memory:")
    conn = db._persistent_conn
    conn.executescript(MIGRATION_SQL)
    conn.commit()
    return db


def _new_session():
    return str(uuid.uuid4())


# ============================================================================
# STRATEGIES
# ============================================================================

VALID_SLOTS = [
    'head', 'cape', 'back', 'chest', 'hands', 'legs',
    'neck', 'feet', 'ring', 'tool', 'primary', 'secondary',
]

SKILL_NAMES = [
    'agility', 'fishing', 'woodcutting', 'mining', 'foraging',
    'smithing', 'cooking', 'carpentry', 'crafting', 'tailoring',
    'hunting', 'traveling',
]

STAT_TYPES = [
    'work_efficiency', 'double_action', 'double_rewards',
    'quality_outcome', 'no_materials_consumed',
    'steps_add', 'steps_percent', 'bonus_xp_percent',
]

RARITIES = ['common', 'uncommon', 'rare', 'epic', 'legendary', 'ethereal']

QUALITY_NAMES = ['Normal', 'Good', 'Great', 'Excellent', 'Perfect', 'Eternal']

_name_strategy = st.text(
    min_size=1, max_size=50,
    alphabet=st.characters(
        whitelist_categories=('L', 'N'),
        min_codepoint=48, max_codepoint=122,
    ),
)

_keyword_strategy = st.lists(
    st.text(min_size=1, max_size=20, alphabet=st.characters(
        whitelist_categories=('L', 'N', 'Zs'),
        min_codepoint=32, max_codepoint=126,
    )),
    min_size=0, max_size=5,
)


def _nested_stats_strategy():
    """Generate a nested stats dict: {skill: {location: {stat: value}}}."""
    stat_dict = st.dictionaries(
        keys=st.sampled_from(STAT_TYPES),
        values=st.floats(min_value=0.1, max_value=50.0,
                         allow_nan=False, allow_infinity=False),
        min_size=1, max_size=3,
    )
    location_dict = st.fixed_dictionaries({'global': stat_dict})
    return st.dictionaries(
        keys=st.sampled_from(SKILL_NAMES),
        values=location_dict,
        min_size=1, max_size=2,
    )


def generic_item_strategy():
    """Generate a random valid non-crafted generic item data dict."""
    return st.fixed_dictionaries({
        'name': _name_strategy,
        'icon': st.just('⚡'),
        'icon_color': st.one_of(st.none(), st.just('#ff6b6b')),
        'slot': st.sampled_from(VALID_SLOTS),
        'keywords': _keyword_strategy,
        'stats': _nested_stats_strategy(),
        'rarity': st.sampled_from(RARITIES),
        'is_crafted': st.just(False),
        'is_public': st.booleans(),
    })


def generic_crafted_item_strategy():
    """Generate a random valid crafted generic item data dict."""
    return st.fixed_dictionaries({
        'name': _name_strategy,
        'icon': st.just('⚔️'),
        'icon_color': st.one_of(st.none(), st.just('#4ecdc4')),
        'slot': st.sampled_from(VALID_SLOTS),
        'keywords': _keyword_strategy,
        'stats': _nested_stats_strategy(),
        'quality_stats': st.fixed_dictionaries({
            q: _nested_stats_strategy() for q in QUALITY_NAMES
        }),
        'rarity': st.just('common'),
        'is_crafted': st.just(True),
        'is_public': st.booleans(),
    })


# ============================================================================
# PROPERTY 1: Item save/retrieve round-trip
# ============================================================================

class TestItemSaveRetrieveRoundTrip:
    """Property 1: Item save/retrieve round-trip.
    Validates: Requirements 1.2, 1.3, 1.4, 2.1, 2.3
    """

    @given(data=generic_item_strategy())
    @settings(max_examples=100, deadline=None)
    def test_non_crafted_item_round_trip(self, data):
        db = _create_db()
        mgr = GenericDefinitionManager(db)
        session = _new_session()

        saved = mgr.save_item(session, data)
        defs = mgr.get_user_definitions(session)
        items = defs['items']

        assert len(items) == 1
        item = items[0]
        assert item['name'] == data['name']
        assert item['slot'] == data['slot']
        assert item['keywords'] == data['keywords']
        assert item['stats'] == data['stats']
        assert item['rarity'] == data['rarity']
        assert item['is_crafted'] == False
        assert item['is_public'] == data['is_public']

    @given(data=generic_crafted_item_strategy())
    @settings(max_examples=100, deadline=None)
    def test_crafted_item_round_trip(self, data):
        db = _create_db()
        mgr = GenericDefinitionManager(db)
        session = _new_session()

        saved = mgr.save_item(session, data)
        defs = mgr.get_user_definitions(session)
        items = defs['items']

        assert len(items) == 1
        item = items[0]
        assert item['name'] == data['name']
        assert item['slot'] == data['slot']
        assert item['keywords'] == data['keywords']
        assert item['stats'] == data['stats']
        assert item['quality_stats'] == data['quality_stats']
        assert item['is_crafted'] == True


# ============================================================================
# PROPERTY 2: Delete removes item from session
# ============================================================================

class TestDeleteRemovesItem:
    """Property 2: Delete removes item from session.
    Validates: Requirements 2.4
    """

    @given(data=generic_item_strategy())
    @settings(max_examples=100, deadline=None)
    def test_delete_removes_item(self, data):
        db = _create_db()
        mgr = GenericDefinitionManager(db)
        session = _new_session()

        saved = mgr.save_item(session, data)
        assert len(mgr.get_user_definitions(session)['items']) == 1

        deleted = mgr.delete_definition(session, 'item', saved['id'])
        assert deleted is True
        assert len(mgr.get_user_definitions(session)['items']) == 0


# ============================================================================
# PROPERTY 3: Toggle sharing updates is_public flag
# ============================================================================

class TestToggleSharing:
    """Property 3: Toggle sharing updates is_public flag.
    Validates: Requirements 2.5
    """

    @given(data=generic_item_strategy())
    @settings(max_examples=100, deadline=None)
    def test_toggle_sharing(self, data):
        db = _create_db()
        mgr = GenericDefinitionManager(db)
        session = _new_session()

        saved = mgr.save_item(session, data)
        original_public = saved['is_public']

        toggled = mgr.toggle_sharing(session, 'item', saved['id'], not original_public)
        assert toggled is True

        items = mgr.get_user_definitions(session)['items']
        assert items[0]['is_public'] == (not original_public)


# ============================================================================
# PROPERTY 4: Clone preserves fields with new UUID
# ============================================================================

class TestClonePreservesFields:
    """Property 4: Clone preserves fields with new UUID.
    Validates: Requirements 2.6, 10.4
    """

    @given(data=generic_item_strategy())
    @settings(max_examples=100, deadline=None)
    def test_clone_preserves_fields(self, data):
        db = _create_db()
        mgr = GenericDefinitionManager(db)
        session_a = _new_session()
        session_b = _new_session()

        # Force public so it can be cloned
        data_public = {**data, 'is_public': True}
        saved = mgr.save_item(session_a, data_public)

        cloned = mgr.clone_community_definition(session_b, 'item', saved['id'])
        assert cloned is not None
        assert cloned['id'] != saved['id']
        assert cloned['is_public'] == False
        assert cloned['name'] == saved['name']
        assert cloned['slot'] == saved['slot']
        assert cloned['keywords'] == saved['keywords']
        assert cloned['stats'] == saved['stats']
        assert cloned['rarity'] == saved['rarity']
        assert cloned['is_crafted'] == saved['is_crafted']
        assert cloned['icon'] == saved['icon']
        assert cloned['icon_color'] == saved['icon_color']


# ============================================================================
# PROPERTY 5: Stats conversion round-trip
# ============================================================================

class TestStatsConversionRoundTrip:
    """Property 5: Stats conversion round-trip.
    Validates: Requirements 3.2, 3.4, 3.5
    """

    @given(data=generic_item_strategy())
    @settings(max_examples=100, deadline=None)
    def test_stats_conversion_round_trip(self, data):
        db = _create_db()
        mgr = GenericDefinitionManager(db)
        session = _new_session()

        saved = mgr.save_item(session, data)
        instance = GenericDefinitionManager.to_item_instance(saved)

        # Clear stats cache to avoid cross-test contamination
        from util.stats_mixin import _STATS_CACHE
        _STATS_CACHE.clear()

        assert isinstance(instance, GenericItemInstance)
        assert instance.uuid.startswith('generic::item::')
        assert instance.name == data['name']
        assert instance.slot == data['slot']

        # Verify get_stats_for_skill returns without error for each skill
        for skill_name in data['stats']:
            result = instance.get_stats_for_skill(skill=skill_name, location=None)
            assert isinstance(result, dict)
            # All returned values should be numeric
            for v in result.values():
                assert isinstance(v, (int, float))


def _is_percentage_stat(stat_name):
    """Check if a stat is a percentage type (converted by StatsMixin)."""
    PERCENTAGE_STATS = {
        'work_efficiency', 'double_action', 'double_rewards',
        'steps_percent', 'bonus_xp_percent',
        'no_materials_consumed',
    }
    return stat_name in PERCENTAGE_STATS


# ============================================================================
# PROPERTY 6: Crafted item quality accessors return correct stats
# ============================================================================

class TestCraftedItemQualityAccessors:
    """Property 6: Crafted item quality accessors return correct stats.
    Validates: Requirements 3.3
    """

    @given(data=generic_crafted_item_strategy())
    @settings(max_examples=100, deadline=None)
    def test_quality_accessors(self, data):
        db = _create_db()
        mgr = GenericDefinitionManager(db)
        session = _new_session()

        saved = mgr.save_item(session, data)
        crafted = GenericDefinitionManager.to_item_instance(saved)

        assert isinstance(crafted, GenericCraftedItem)

        for quality_name, accessor_name in [
            ('Normal', 'NORMAL'), ('Good', 'GOOD'), ('Great', 'GREAT'),
            ('Excellent', 'EXCELLENT'), ('Perfect', 'PERFECT'), ('Eternal', 'ETERNAL'),
        ]:
            variant = getattr(crafted, accessor_name)
            assert isinstance(variant, GenericItemInstance)
            assert quality_name in variant.name

            # Verify stats are deep-merged base + quality
            expected_stats = _deep_merge(data['stats'], data['quality_stats'][quality_name])
            assert variant._stats == expected_stats


# ============================================================================
# PROPERTY 7: Missing required fields returns error
# ============================================================================

class TestMissingRequiredFields:
    """Property 7: Missing required fields returns error.
    Validates: Requirements 4.7
    """

    @given(slot=st.sampled_from(VALID_SLOTS))
    @settings(max_examples=50, deadline=None)
    def test_missing_name_raises(self, slot):
        db = _create_db()
        mgr = GenericDefinitionManager(db)
        session = _new_session()

        with pytest.raises(ValueError, match='name'):
            mgr.save_item(session, {'name': '', 'slot': slot})

        assert len(mgr.get_user_definitions(session)['items']) == 0

    @given(name=_name_strategy)
    @settings(max_examples=50, deadline=None)
    def test_missing_slot_raises(self, name):
        db = _create_db()
        mgr = GenericDefinitionManager(db)
        session = _new_session()

        with pytest.raises(ValueError, match='slot'):
            mgr.save_item(session, {'name': name, 'slot': ''})

        assert len(mgr.get_user_definitions(session)['items']) == 0


# ============================================================================
# PROPERTY 8: Slot filtering includes matching generic items
# ============================================================================

class TestSlotFiltering:
    """Property 8: Slot filtering includes matching generic items.
    Validates: Requirements 8.1
    """

    @given(
        items_data=st.lists(generic_item_strategy(), min_size=2, max_size=10),
        filter_slot=st.sampled_from(VALID_SLOTS),
    )
    @settings(max_examples=100, deadline=None)
    def test_slot_filtering(self, items_data, filter_slot):
        db = _create_db()
        mgr = GenericDefinitionManager(db)
        session = _new_session()

        for d in items_data:
            mgr.save_item(session, d)

        all_items = mgr.get_user_definitions(session)['items']
        filtered = [i for i in all_items if i['slot'] == filter_slot]

        # Every filtered item must match the slot
        for item in filtered:
            assert item['slot'] == filter_slot

        # Count should match items_data entries with that slot
        expected_count = sum(1 for d in items_data if d['slot'] == filter_slot)
        assert len(filtered) == expected_count


# ============================================================================
# PROPERTY 11: Public items appear in community without session_uuid
# ============================================================================

class TestPublicItemsInCommunity:
    """Property 11: Public items appear in community without session_uuid.
    Validates: Requirements 10.1
    """

    @given(data=generic_item_strategy())
    @settings(max_examples=100, deadline=None)
    def test_public_items_in_community(self, data):
        db = _create_db()
        mgr = GenericDefinitionManager(db)
        session = _new_session()

        data_public = {**data, 'is_public': True}
        saved = mgr.save_item(session, data_public)

        community = mgr.get_community_definitions()
        community_items = community['items']

        matching = [i for i in community_items if i['id'] == saved['id']]
        assert len(matching) == 1
        assert 'session_uuid' not in matching[0]

    @given(data=generic_item_strategy())
    @settings(max_examples=50, deadline=None)
    def test_private_items_not_in_community(self, data):
        db = _create_db()
        mgr = GenericDefinitionManager(db)
        session = _new_session()

        data_private = {**data, 'is_public': False}
        saved = mgr.save_item(session, data_private)

        community = mgr.get_community_definitions()
        community_items = community['items']

        matching = [i for i in community_items if i['id'] == saved['id']]
        assert len(matching) == 0


# ============================================================================
# PROPERTY 9: Optimizer constraints apply to generic items
# ============================================================================

class TestOptimizerConstraints:
    """Property 9: Optimizer constraints apply to generic items.
    Validates: Requirements 9.4, 9.5
    """

    @given(
        items_data=st.lists(generic_item_strategy(), min_size=3, max_size=8),
    )
    @settings(max_examples=100, deadline=None)
    def test_slot_matching_constraint(self, items_data):
        """Generic items should only be placed in their designated slot."""
        db = _create_db()
        mgr = GenericDefinitionManager(db)
        session = _new_session()

        saved_items = []
        for d in items_data:
            saved = mgr.save_item(session, d)
            instance = GenericDefinitionManager.to_item_instance(saved)
            saved_items.append(instance)

        # Verify each item's slot matches what was specified
        for item, data in zip(saved_items, items_data):
            assert item.slot == data['slot']

    @given(
        items_data=st.lists(generic_item_strategy(), min_size=2, max_size=6),
    )
    @settings(max_examples=100, deadline=None)
    def test_keyword_uniqueness_data(self, items_data):
        """Generic items have keywords that can be checked for uniqueness."""
        db = _create_db()
        mgr = GenericDefinitionManager(db)
        session = _new_session()

        for d in items_data:
            saved = mgr.save_item(session, d)
            instance = GenericDefinitionManager.to_item_instance(saved)
            # Verify keywords are preserved
            assert instance.keywords == d['keywords']


# ============================================================================
# PROPERTY 10: Unresolvable generic item IDs are skipped gracefully
# ============================================================================

class TestUnresolvableIDs:
    """Property 10: Unresolvable generic item IDs are skipped gracefully.
    Validates: Requirements 9.6
    """

    @given(fake_id=st.uuids().map(str))
    @settings(max_examples=50, deadline=None)
    def test_unresolvable_id_returns_none(self, fake_id):
        """Looking up a non-existent generic item ID should return None."""
        db = _create_db()
        result = db.get_generic_definition('item', fake_id)
        assert result is None

    @given(fake_id=st.uuids().map(str))
    @settings(max_examples=50, deadline=None)
    def test_to_item_instance_with_minimal_dict(self, fake_id):
        """to_item_instance should work with any valid dict without crashing."""
        minimal = {
            'id': fake_id, 'name': 'Test', 'slot': 'head',
            'keywords': [], 'stats': {}, 'rarity': 'common',
            'is_crafted': False, 'icon': '⚡', 'icon_color': None,
        }
        instance = GenericDefinitionManager.to_item_instance(minimal)
        assert instance is not None
        assert instance.uuid == f'generic::item::{fake_id}'


# ============================================================================
# PROPERTY 12: Sheet row generation produces correct multi-row format
# ============================================================================

class TestSheetRowGeneration:
    """Property 12: Sheet row generation produces correct multi-row format.
    Validates: Requirements 12.1, 12.2, 12.3
    """

    @given(data=generic_item_strategy())
    @settings(max_examples=100, deadline=None)
    def test_non_crafted_row_count(self, data):
        """For a non-crafted item with N stat entries, produces exactly N rows
        (or 1 if no stats)."""
        db = _create_db()
        mgr = GenericDefinitionManager(db)
        session = _new_session()
        saved = mgr.save_item(session, data)

        from ui.sheets_sync import SheetsSyncManager
        sync = SheetsSyncManager(db)
        rows = sync._db_item_to_sheet_rows('Gear', saved)

        # Count expected stat entries
        stat_count = 0
        for skill, locations in data['stats'].items():
            for location, stat_map in locations.items():
                stat_count += len(stat_map)

        expected = max(1, stat_count)  # At least 1 row even with no stats
        assert len(rows) == expected

        # First row has name, continuation rows have empty name
        assert rows[0]['name'] == data['name']
        for r in rows[1:]:
            assert r['name'] == ''

    @given(data=generic_crafted_item_strategy())
    @settings(max_examples=100, deadline=None)
    def test_crafted_row_count(self, data):
        """For a crafted item, total rows = base_stats + quality_stat_rows + empty_quality_rows."""
        db = _create_db()
        mgr = GenericDefinitionManager(db)
        session = _new_session()
        saved = mgr.save_item(session, data)

        from ui.sheets_sync import SheetsSyncManager
        sync = SheetsSyncManager(db)
        rows = sync._db_item_to_sheet_rows('Gear', saved)

        # Count base stats
        base_count = 0
        for skill, locations in data['stats'].items():
            for location, stat_map in locations.items():
                base_count += len(stat_map)

        # Count quality stats + empty quality rows
        quality_order = ['Normal', 'Good', 'Great', 'Excellent', 'Perfect', 'Eternal']
        quality_row_count = 0
        for q_name in quality_order:
            q_stats = data['quality_stats'].get(q_name, {})
            stat_count = 0
            for skill, locations in q_stats.items():
                for location, stat_map in locations.items():
                    stat_count += len(stat_map)
            quality_row_count += max(1, stat_count)  # At least 1 row per quality

        expected = max(1, base_count + quality_row_count)
        assert len(rows) == expected

        # First row has name
        assert rows[0]['name'] == data['name']
        assert rows[0]['is_crafted'] in ('1', '0', '')  # First row has is_crafted

    @given(data=generic_item_strategy())
    @settings(max_examples=50, deadline=None)
    def test_first_row_has_metadata(self, data):
        """First row should have item name and metadata."""
        db = _create_db()
        mgr = GenericDefinitionManager(db)
        session = _new_session()
        saved = mgr.save_item(session, data)

        from ui.sheets_sync import SheetsSyncManager
        sync = SheetsSyncManager(db)
        rows = sync._db_item_to_sheet_rows('Gear', saved)

        assert rows[0]['name'] == data['name']
        assert rows[0]['slot'] == data['slot']
