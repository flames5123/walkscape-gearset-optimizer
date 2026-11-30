#!/usr/bin/env python3
"""
Property-based tests for generic definition database CRUD, sharing, and cloning.

Properties tested:
- Property 8: Save/load round-trip for generic definitions
- Property 9: Update without duplication
- Property 10: Public definitions appear in community list anonymously
- Property 11: Clone isolation

Validates: Requirements 5.2, 5.4, 5.6, 6.2, 6.3, 6.4
"""

import json
import uuid
import pytest
from hypothesis import given, settings
import hypothesis.strategies as st

import sys
import os

# Ensure project root is on the path so we can import ui modules
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ui.database import DatabaseManager
from ui.generic_definitions import GenericDefinitionManager

# ============================================================================
# MIGRATION SQL (applied to in-memory DB for each test)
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
CREATE INDEX IF NOT EXISTS idx_generic_activities_session ON generic_activities(session_uuid);
CREATE INDEX IF NOT EXISTS idx_generic_activities_public ON generic_activities(is_public);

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
CREATE INDEX IF NOT EXISTS idx_generic_recipes_session ON generic_recipes(session_uuid);
CREATE INDEX IF NOT EXISTS idx_generic_recipes_public ON generic_recipes(is_public);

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
CREATE INDEX IF NOT EXISTS idx_generic_services_session ON generic_services(session_uuid);
CREATE INDEX IF NOT EXISTS idx_generic_services_public ON generic_services(is_public);
"""

# ============================================================================
# FIXTURES
# ============================================================================


def _create_db():
    """Create a fresh in-memory DatabaseManager with generic definition tables."""
    db = DatabaseManager(db_path=":memory:")
    conn = db._persistent_conn
    conn.executescript(MIGRATION_SQL)
    conn.commit()
    return db


def _new_session():
    """Generate a random session UUID string."""
    return str(uuid.uuid4())


# ============================================================================
# STRATEGIES
# ============================================================================

SKILL_NAMES = [
    'agility', 'fishing', 'woodcutting', 'mining', 'foraging',
    'smithing', 'cooking', 'carpentry', 'crafting', 'tailoring',
    'hunting', 'traveling',
]

LOCATION_NAMES = [
    'kallaheim', 'port_skildar', 'salsfirth', 'granfiddich',
    'vastalume', 'everhaven', 'blackspell_harbour', 'witched_woods',
    'mangrove_forest', 'farsand_coast',
]

STAT_TYPES = [
    'work_efficiency', 'double_action', 'double_rewards',
    'quality_outcome', 'no_material_consumed',
    'steps_add', 'steps_percent', 'bonus_xp_percent',
]

# Safe text strategy for names (printable ASCII, no control chars)
_name_strategy = st.text(
    min_size=1, max_size=50,
    alphabet=st.characters(
        whitelist_categories=('L', 'N', 'Zs'),
        min_codepoint=32, max_codepoint=126,
    ),
)


def activity_data_strategy():
    """Generate random valid activity data for saving."""
    return st.fixed_dictionaries({
        'name': _name_strategy,
        'skill': st.sampled_from(SKILL_NAMES),
        'location': st.sampled_from(LOCATION_NAMES),
        'base_steps': st.integers(min_value=10, max_value=10000),
        'base_xp': st.floats(min_value=0.0, max_value=5000.0,
                              allow_nan=False, allow_infinity=False),
        'max_efficiency': st.floats(min_value=0.01, max_value=1.0,
                                     allow_nan=False, allow_infinity=False),
        'required_level': st.integers(min_value=1, max_value=99),
    })


def recipe_data_strategy():
    """Generate random valid recipe data for saving."""
    return st.fixed_dictionaries({
        'name': _name_strategy,
        'skill': st.sampled_from(SKILL_NAMES),
        'base_steps': st.integers(min_value=10, max_value=10000),
        'base_xp': st.floats(min_value=0.0, max_value=5000.0,
                              allow_nan=False, allow_infinity=False),
        'max_efficiency': st.floats(min_value=0.01, max_value=1.0,
                                     allow_nan=False, allow_infinity=False),
        'required_level': st.integers(min_value=1, max_value=99),
        'service_id': st.one_of(st.none(), st.text(
            min_size=1, max_size=30,
            alphabet=st.characters(whitelist_categories=('L', 'N'),
                                   min_codepoint=48, max_codepoint=122),
        )),
    })


def service_data_strategy():
    """Generate random valid service data for saving."""
    return st.fixed_dictionaries({
        'name': _name_strategy,
        'skill': st.sampled_from(SKILL_NAMES),
        'location': st.sampled_from(LOCATION_NAMES),
        'stats': st.dictionaries(
            keys=st.sampled_from(STAT_TYPES),
            values=st.floats(min_value=-50.0, max_value=50.0,
                             allow_nan=False, allow_infinity=False),
            min_size=0, max_size=5,
        ),
    })


# Combined strategy that picks one of the three definition types
def any_definition_strategy():
    """Generate a random definition type + data tuple."""
    return st.one_of(
        activity_data_strategy().map(lambda d: ('activity', d)),
        recipe_data_strategy().map(lambda d: ('recipe', d)),
        service_data_strategy().map(lambda d: ('service', d)),
    )


# ============================================================================
# HELPERS
# ============================================================================

def _save_definition(db, session_uuid, def_type, data, is_public=True):
    """Save a definition to the DB and return the saved dict."""
    if def_type == 'activity':
        return db.save_generic_activity(
            session_uuid=session_uuid,
            name=data['name'],
            skill=data['skill'],
            location=data['location'],
            base_steps=data['base_steps'],
            base_xp=data['base_xp'],
            max_efficiency=data['max_efficiency'],
            required_level=data['required_level'],
            is_public=is_public,
        )
    elif def_type == 'recipe':
        return db.save_generic_recipe(
            session_uuid=session_uuid,
            name=data['name'],
            skill=data['skill'],
            base_steps=data['base_steps'],
            base_xp=data['base_xp'],
            max_efficiency=data['max_efficiency'],
            required_level=data['required_level'],
            service_id=data.get('service_id'),
            is_public=is_public,
        )
    elif def_type == 'service':
        return db.save_generic_service(
            session_uuid=session_uuid,
            name=data['name'],
            skill=data['skill'],
            location=data['location'],
            stats_json=json.dumps(data['stats']),
            is_public=is_public,
        )
    raise ValueError(f"Unknown def_type: {def_type}")


def _load_by_session(db, session_uuid, def_type):
    """Load all definitions of a type for a session."""
    if def_type == 'activity':
        return db.get_generic_activities_by_session(session_uuid)
    elif def_type == 'recipe':
        return db.get_generic_recipes_by_session(session_uuid)
    elif def_type == 'service':
        return db.get_generic_services_by_session(session_uuid)
    raise ValueError(f"Unknown def_type: {def_type}")


def _load_public(db, def_type):
    """Load all public definitions of a type."""
    if def_type == 'activity':
        return db.get_public_generic_activities()
    elif def_type == 'recipe':
        return db.get_public_generic_recipes()
    elif def_type == 'service':
        return db.get_public_generic_services()
    raise ValueError(f"Unknown def_type: {def_type}")


def _count_records(db, def_type, def_id):
    """Count how many records exist with a given id in the table."""
    table_map = {
        'activity': 'generic_activities',
        'recipe': 'generic_recipes',
        'service': 'generic_services',
    }
    conn = db._persistent_conn
    cursor = conn.cursor()
    cursor.execute(f"SELECT COUNT(*) FROM {table_map[def_type]} WHERE id = ?", (def_id,))
    return cursor.fetchone()[0]


# ============================================================================
# PROPERTY 8: Save/load round-trip for generic definitions
# ============================================================================

class TestSaveLoadRoundTrip:
    """**Validates: Requirements 5.2, 5.4**"""

    @given(data=activity_data_strategy())
    @settings(max_examples=200)
    def test_activity_save_load_round_trip(self, data):
        """Save a random activity, load it back, verify all fields match.

        **Validates: Requirements 5.2, 5.4**
        """
        db = _create_db()
        session = _new_session()

        saved = _save_definition(db, session, 'activity', data)
        loaded_list = _load_by_session(db, session, 'activity')

        assert len(loaded_list) == 1
        loaded = loaded_list[0]

        assert loaded['id'] == saved['id']
        assert loaded['name'] == data['name']
        assert loaded['skill'] == data['skill']
        assert loaded['location'] == data['location']
        assert loaded['base_steps'] == data['base_steps']
        assert loaded['base_xp'] == pytest.approx(data['base_xp'], rel=1e-6)
        assert loaded['max_efficiency'] == pytest.approx(data['max_efficiency'], rel=1e-6)
        assert loaded['required_level'] == data['required_level']
        assert loaded['is_public'] is True

    @given(data=recipe_data_strategy())
    @settings(max_examples=200)
    def test_recipe_save_load_round_trip(self, data):
        """Save a random recipe, load it back, verify all fields match.

        **Validates: Requirements 5.2, 5.4**
        """
        db = _create_db()
        session = _new_session()

        saved = _save_definition(db, session, 'recipe', data)
        loaded_list = _load_by_session(db, session, 'recipe')

        assert len(loaded_list) == 1
        loaded = loaded_list[0]

        assert loaded['id'] == saved['id']
        assert loaded['name'] == data['name']
        assert loaded['skill'] == data['skill']
        assert loaded['base_steps'] == data['base_steps']
        assert loaded['base_xp'] == pytest.approx(data['base_xp'], rel=1e-6)
        assert loaded['max_efficiency'] == pytest.approx(data['max_efficiency'], rel=1e-6)
        assert loaded['required_level'] == data['required_level']
        assert loaded['service_id'] == data.get('service_id')
        assert loaded['is_public'] is True

    @given(data=service_data_strategy())
    @settings(max_examples=200)
    def test_service_save_load_round_trip(self, data):
        """Save a random service, load it back, verify all fields match.

        **Validates: Requirements 5.2, 5.4**
        """
        db = _create_db()
        session = _new_session()

        saved = _save_definition(db, session, 'service', data)
        loaded_list = _load_by_session(db, session, 'service')

        assert len(loaded_list) == 1
        loaded = loaded_list[0]

        assert loaded['id'] == saved['id']
        assert loaded['name'] == data['name']
        assert loaded['skill'] == data['skill']
        assert loaded['location'] == data['location']
        assert loaded['is_public'] is True

        # Stats round-trip through JSON serialization
        for stat_name, stat_value in data['stats'].items():
            assert stat_name in loaded['stats']
            assert loaded['stats'][stat_name] == pytest.approx(stat_value, rel=1e-6)


# ============================================================================
# PROPERTY 9: Update without duplication
# ============================================================================

class TestUpdateWithoutDuplication:
    """**Validates: Requirements 5.6**"""

    @given(data=activity_data_strategy(), new_name=_name_strategy)
    @settings(max_examples=200)
    def test_activity_update_no_duplicate(self, data, new_name):
        """Save an activity, update its name, verify exactly one record exists.

        **Validates: Requirements 5.6**
        """
        db = _create_db()
        session = _new_session()

        saved = _save_definition(db, session, 'activity', data)
        def_id = saved['id']

        db.update_generic_activity(session, def_id, name=new_name)

        assert _count_records(db, 'activity', def_id) == 1

        loaded_list = _load_by_session(db, session, 'activity')
        assert len(loaded_list) == 1
        assert loaded_list[0]['name'] == new_name

    @given(data=recipe_data_strategy(),
           new_steps=st.integers(min_value=10, max_value=10000))
    @settings(max_examples=200)
    def test_recipe_update_no_duplicate(self, data, new_steps):
        """Save a recipe, update base_steps, verify exactly one record exists.

        **Validates: Requirements 5.6**
        """
        db = _create_db()
        session = _new_session()

        saved = _save_definition(db, session, 'recipe', data)
        def_id = saved['id']

        db.update_generic_recipe(session, def_id, base_steps=new_steps)

        assert _count_records(db, 'recipe', def_id) == 1

        loaded_list = _load_by_session(db, session, 'recipe')
        assert len(loaded_list) == 1
        assert loaded_list[0]['base_steps'] == new_steps

    @given(data=service_data_strategy(), new_name=_name_strategy)
    @settings(max_examples=200)
    def test_service_update_no_duplicate(self, data, new_name):
        """Save a service, update its name, verify exactly one record exists.

        **Validates: Requirements 5.6**
        """
        db = _create_db()
        session = _new_session()

        saved = _save_definition(db, session, 'service', data)
        def_id = saved['id']

        db.update_generic_service(session, def_id, name=new_name)

        assert _count_records(db, 'service', def_id) == 1

        loaded_list = _load_by_session(db, session, 'service')
        assert len(loaded_list) == 1
        assert loaded_list[0]['name'] == new_name


# ============================================================================
# PROPERTY 10: Public definitions appear in community list anonymously
# ============================================================================

class TestPublicVisibility:
    """**Validates: Requirements 6.2, 6.3**"""

    @given(data=activity_data_strategy())
    @settings(max_examples=200)
    def test_public_activity_in_community_no_session_uuid(self, data):
        """Save a public activity, verify it appears in community list without session_uuid.

        **Validates: Requirements 6.2, 6.3**
        """
        db = _create_db()
        session = _new_session()

        saved = _save_definition(db, session, 'activity', data, is_public=True)
        community = _load_public(db, 'activity')

        matching = [d for d in community if d['id'] == saved['id']]
        assert len(matching) == 1

        entry = matching[0]
        assert 'session_uuid' not in entry
        assert entry['name'] == data['name']
        assert entry['skill'] == data['skill']

    @given(data=recipe_data_strategy())
    @settings(max_examples=200)
    def test_public_recipe_in_community_no_session_uuid(self, data):
        """Save a public recipe, verify it appears in community list without session_uuid.

        **Validates: Requirements 6.2, 6.3**
        """
        db = _create_db()
        session = _new_session()

        saved = _save_definition(db, session, 'recipe', data, is_public=True)
        community = _load_public(db, 'recipe')

        matching = [d for d in community if d['id'] == saved['id']]
        assert len(matching) == 1

        entry = matching[0]
        assert 'session_uuid' not in entry
        assert entry['name'] == data['name']

    @given(data=service_data_strategy())
    @settings(max_examples=200)
    def test_public_service_in_community_no_session_uuid(self, data):
        """Save a public service, verify it appears in community list without session_uuid.

        **Validates: Requirements 6.2, 6.3**
        """
        db = _create_db()
        session = _new_session()

        saved = _save_definition(db, session, 'service', data, is_public=True)
        community = _load_public(db, 'service')

        matching = [d for d in community if d['id'] == saved['id']]
        assert len(matching) == 1

        entry = matching[0]
        assert 'session_uuid' not in entry
        assert entry['name'] == data['name']

    @given(data=activity_data_strategy())
    @settings(max_examples=200)
    def test_private_activity_not_in_community(self, data):
        """Save a private activity, verify it does NOT appear in community list.

        **Validates: Requirements 6.2, 6.3**
        """
        db = _create_db()
        session = _new_session()

        saved = _save_definition(db, session, 'activity', data, is_public=False)
        community = _load_public(db, 'activity')

        matching = [d for d in community if d['id'] == saved['id']]
        assert len(matching) == 0


# ============================================================================
# PROPERTY 11: Clone isolation
# ============================================================================

class TestCloneIsolation:
    """**Validates: Requirements 6.4**"""

    @given(data=activity_data_strategy(), new_name=_name_strategy,
           new_steps=st.integers(min_value=10, max_value=10000))
    @settings(max_examples=200)
    def test_activity_clone_isolation(self, data, new_name, new_steps):
        """Clone an activity, modify the clone, verify original is unchanged.

        **Validates: Requirements 6.4**
        """
        db = _create_db()
        mgr = GenericDefinitionManager(db)
        owner_session = _new_session()
        cloner_session = _new_session()

        original = _save_definition(db, owner_session, 'activity', data, is_public=True)
        clone = mgr.clone_community_definition(cloner_session, 'activity', original['id'])

        assert clone is not None
        assert clone['id'] != original['id']
        assert clone['session_uuid'] == cloner_session

        # Modify the clone
        db.update_generic_activity(cloner_session, clone['id'],
                                   name=new_name, base_steps=new_steps)

        # Verify original is unchanged
        reloaded = db.get_generic_definition('activity', original['id'])
        assert reloaded['name'] == data['name']
        assert reloaded['base_steps'] == data['base_steps']
        assert reloaded['skill'] == data['skill']
        assert reloaded['location'] == data['location']
        assert reloaded['max_efficiency'] == pytest.approx(data['max_efficiency'], rel=1e-6)
        assert reloaded['required_level'] == data['required_level']

    @given(data=recipe_data_strategy(), new_name=_name_strategy,
           new_steps=st.integers(min_value=10, max_value=10000))
    @settings(max_examples=200)
    def test_recipe_clone_isolation(self, data, new_name, new_steps):
        """Clone a recipe, modify the clone, verify original is unchanged.

        **Validates: Requirements 6.4**
        """
        db = _create_db()
        mgr = GenericDefinitionManager(db)
        owner_session = _new_session()
        cloner_session = _new_session()

        original = _save_definition(db, owner_session, 'recipe', data, is_public=True)
        clone = mgr.clone_community_definition(cloner_session, 'recipe', original['id'])

        assert clone is not None
        assert clone['id'] != original['id']

        # Modify the clone
        db.update_generic_recipe(cloner_session, clone['id'],
                                 name=new_name, base_steps=new_steps)

        # Verify original is unchanged
        reloaded = db.get_generic_definition('recipe', original['id'])
        assert reloaded['name'] == data['name']
        assert reloaded['base_steps'] == data['base_steps']
        assert reloaded['skill'] == data['skill']
        assert reloaded['max_efficiency'] == pytest.approx(data['max_efficiency'], rel=1e-6)

    @given(data=service_data_strategy(), new_name=_name_strategy)
    @settings(max_examples=200)
    def test_service_clone_isolation(self, data, new_name):
        """Clone a service, modify the clone, verify original is unchanged.

        **Validates: Requirements 6.4**
        """
        db = _create_db()
        mgr = GenericDefinitionManager(db)
        owner_session = _new_session()
        cloner_session = _new_session()

        original = _save_definition(db, owner_session, 'service', data, is_public=True)
        clone = mgr.clone_community_definition(cloner_session, 'service', original['id'])

        assert clone is not None
        assert clone['id'] != original['id']

        # Modify the clone
        db.update_generic_service(cloner_session, clone['id'], name=new_name)

        # Verify original is unchanged
        reloaded = db.get_generic_definition('service', original['id'])
        assert reloaded['name'] == data['name']
        assert reloaded['skill'] == data['skill']
        assert reloaded['location'] == data['location']

        # Verify stats unchanged
        for stat_name, stat_value in data['stats'].items():
            assert stat_name in reloaded['stats']
            assert reloaded['stats'][stat_name] == pytest.approx(stat_value, rel=1e-6)
