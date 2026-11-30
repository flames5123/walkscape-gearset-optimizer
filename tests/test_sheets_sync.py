#!/usr/bin/env python3
"""
Tests for Google Sheets sync module.

Property 14: Sheet sync only overwrites sheet-sourced data.
Plus unit tests for fetch parsing, upsert logic, and publish formatting.
"""

import json
import uuid
import pytest
from unittest.mock import patch, MagicMock

from ui.database import DatabaseManager
from ui.sheets_sync import SheetsSyncManager, SHEET_SESSION_UUID


# ============================================================================
# FIXTURES
# ============================================================================

@pytest.fixture
def db():
    """Create an in-memory database with all tables."""
    database = DatabaseManager(":memory:")
    # Run the generic definitions migration manually
    conn = database._get_connection()
    cursor = conn.cursor()

    cursor.execute("""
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
        )
    """)
    cursor.execute("""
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
        )
    """)
    cursor.execute("""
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
        )
    """)
    cursor.execute("""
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
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS generic_keywords (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            banned INTEGER NOT NULL DEFAULT 1,
            icon TEXT DEFAULT NULL,
            contributed_by TEXT DEFAULT NULL,
            source TEXT DEFAULT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
    """)
    conn.commit()

    # Create the sheet sync session
    database.create_session(SHEET_SESSION_UUID)

    return database


@pytest.fixture
def sync_mgr(db):
    """Create a SheetsSyncManager with mocked network access."""
    return SheetsSyncManager(db, sheet_id='test-sheet-id', webhook_url=None)


# ============================================================================
# PROPERTY 14: Sheet sync only overwrites sheet-sourced data
# ============================================================================

class TestProperty14SheetSyncConflictResolution:
    """Property 14: Sheet sync only overwrites sheet-sourced data.

    For any generic definition that exists in the database with source=NULL
    (user-created) and a Google Sheet entry with the same name but different
    parameters, after sync the user-created definition must remain unchanged.
    Only definitions with source='sheet' should be updated by the sync process.
    """

    def test_user_activity_not_overwritten_by_sheet(self, db, sync_mgr):
        """User-created activity with same name as sheet entry stays unchanged."""
        user_uuid = str(uuid.uuid4())
        db.create_session(user_uuid)

        # Create user-owned activity (source=NULL)
        user_def = db.save_generic_activity(
            session_uuid=user_uuid,
            name='Test Activity',
            skill='agility',
            location='kallaheim',
            base_steps=500,
            base_xp=100,
            max_efficiency=0.60,
            required_level=10,
            is_public=True,
            source=None,
        )

        # Simulate sheet data with same name but different params
        sheet_rows = [{
            'name': 'Test Activity',
            'skill': 'mining',
            'location': 'port_skildar',
            'base_steps': '999',
            'base_xp': '200',
            'max_efficiency': '0.80',
            'required_level': '50',
            'icon': '📋',
        }]

        # Run upsert
        sync_mgr._upsert_activities(sheet_rows)

        # Verify user's definition is unchanged
        user_defs = db.get_generic_activities_by_session(user_uuid)
        assert len(user_defs) == 1
        assert user_defs[0]['name'] == 'Test Activity'
        assert user_defs[0]['skill'] == 'agility'  # NOT 'mining'
        assert user_defs[0]['base_steps'] == 500  # NOT 999
        assert user_defs[0]['location'] == 'kallaheim'  # NOT 'port_skildar'
        assert user_defs[0]['source'] is None  # Still user-created

        # Sheet version should also exist (under SHEET_SESSION_UUID)
        sheet_defs = db.get_generic_activities_by_session(SHEET_SESSION_UUID)
        assert len(sheet_defs) == 1
        assert sheet_defs[0]['name'] == 'Test Activity'
        assert sheet_defs[0]['skill'] == 'mining'
        assert sheet_defs[0]['base_steps'] == 999

    def test_user_recipe_not_overwritten_by_sheet(self, db, sync_mgr):
        """User-created recipe with same name as sheet entry stays unchanged."""
        user_uuid = str(uuid.uuid4())
        db.create_session(user_uuid)

        user_def = db.save_generic_recipe(
            session_uuid=user_uuid,
            name='Test Recipe',
            skill='smithing',
            base_steps=300,
            base_xp=150,
            max_efficiency=0.55,
            required_level=20,
            is_public=True,
            source=None,
        )

        sheet_rows = [{
            'name': 'Test Recipe',
            'skill': 'cooking',
            'base_steps': '800',
            'base_xp': '400',
            'max_efficiency': '0.70',
            'required_level': '60',
            'service': '',
            'icon': '📋',
        }]

        sync_mgr._upsert_recipes(sheet_rows)

        user_defs = db.get_generic_recipes_by_session(user_uuid)
        assert len(user_defs) == 1
        assert user_defs[0]['skill'] == 'smithing'  # NOT 'cooking'
        assert user_defs[0]['base_steps'] == 300  # NOT 800

    def test_user_service_not_overwritten_by_sheet(self, db, sync_mgr):
        """User-created service with same name as sheet entry stays unchanged."""
        user_uuid = str(uuid.uuid4())
        db.create_session(user_uuid)

        user_def = db.save_generic_service(
            session_uuid=user_uuid,
            name='Test Service',
            skill='smithing',
            location='kallaheim',
            stats_json='{"work_efficiency": 5.0}',
            is_public=True,
            source=None,
        )

        sheet_rows = [{
            'name': 'Test Service',
            'skill': 'cooking',
            'location': 'port_skildar',
            'stats_json': '{"work_efficiency": 20.0}',
            'icon': '📋',
        }]

        sync_mgr._upsert_services(sheet_rows)

        user_defs = db.get_generic_services_by_session(user_uuid)
        assert len(user_defs) == 1
        assert user_defs[0]['skill'] == 'smithing'  # NOT 'cooking'
        assert user_defs[0]['stats']['work_efficiency'] == 5.0  # NOT 20.0

    def test_sheet_sourced_activity_is_updated(self, db, sync_mgr):
        """Sheet-sourced definitions ARE updated when sheet data changes."""
        # Create initial sheet-sourced definition
        db.save_generic_activity(
            session_uuid=SHEET_SESSION_UUID,
            name='Sheet Activity',
            skill='agility',
            location='kallaheim',
            base_steps=200,
            base_xp=50,
            max_efficiency=0.50,
            source='sheet',
        )

        # Sheet now has updated values
        sheet_rows = [{
            'name': 'Sheet Activity',
            'skill': 'agility',
            'location': 'kallaheim',
            'base_steps': '300',
            'base_xp': '75',
            'max_efficiency': '0.60',
            'required_level': '1',
            'icon': '📋',
        }]

        sync_mgr._upsert_activities(sheet_rows)

        defs = db.get_generic_activities_by_session(SHEET_SESSION_UUID)
        assert len(defs) == 1
        assert defs[0]['base_steps'] == 300  # Updated
        assert defs[0]['base_xp'] == 75.0  # Updated
        assert defs[0]['max_efficiency'] == 0.60  # Updated


# ============================================================================
# UNIT TESTS: Upsert Logic
# ============================================================================

class TestUpsertLogic:
    """Test the upsert behavior for each definition type."""

    def test_upsert_creates_new_activity(self, db, sync_mgr):
        """New activity from sheet is created with source='sheet'."""
        rows = [{
            'name': 'New Activity',
            'skill': 'hunting',
            'location': 'kallaheim',
            'base_steps': '250',
            'base_xp': '100',
            'max_efficiency': '0.60',
            'required_level': '1',
            'icon': '🎯',
        }]

        count = sync_mgr._upsert_activities(rows)
        assert count == 1

        defs = db.get_generic_activities_by_session(SHEET_SESSION_UUID)
        assert len(defs) == 1
        assert defs[0]['name'] == 'New Activity'
        assert defs[0]['skill'] == 'hunting'
        assert defs[0]['base_steps'] == 250

    def test_upsert_skips_invalid_rows(self, db, sync_mgr):
        """Rows with missing or invalid data are skipped."""
        rows = [
            {'name': '', 'skill': 'hunting', 'base_steps': '100',
             'base_xp': '0', 'max_efficiency': '0.5', 'required_level': '1',
             'location': 'x', 'icon': ''},
            {'name': 'No Skill', 'skill': '', 'base_steps': '100',
             'base_xp': '0', 'max_efficiency': '0.5', 'required_level': '1',
             'location': 'x', 'icon': ''},
            {'name': 'Bad Steps', 'skill': 'hunting', 'base_steps': 'abc',
             'base_xp': '0', 'max_efficiency': '0.5', 'required_level': '1',
             'location': 'x', 'icon': ''},
        ]

        count = sync_mgr._upsert_activities(rows)
        assert count == 0

    def test_upsert_removes_stale_sheet_entries(self, db, sync_mgr):
        """Sheet entries no longer in the sheet are removed."""
        # Create two sheet-sourced activities
        db.save_generic_activity(
            session_uuid=SHEET_SESSION_UUID, name='Keep Me',
            skill='agility', location='kallaheim', base_steps=100,
            base_xp=50, max_efficiency=0.5, source='sheet',
        )
        db.save_generic_activity(
            session_uuid=SHEET_SESSION_UUID, name='Remove Me',
            skill='agility', location='kallaheim', base_steps=100,
            base_xp=50, max_efficiency=0.5, source='sheet',
        )

        # Sheet now only has 'Keep Me'
        rows = [{
            'name': 'Keep Me',
            'skill': 'agility',
            'location': 'kallaheim',
            'base_steps': '100',
            'base_xp': '50',
            'max_efficiency': '0.5',
            'required_level': '1',
            'icon': '',
        }]

        sync_mgr._upsert_activities(rows)

        defs = db.get_generic_activities_by_session(SHEET_SESSION_UUID)
        names = [d['name'] for d in defs]
        assert 'Keep Me' in names
        assert 'Remove Me' not in names

    def test_upsert_recipe_with_service(self, db, sync_mgr):
        """Recipe from sheet has service_id set to None (service is local-only)."""
        rows = [{
            'name': 'Iron Bar',
            'skill': 'smithing',
            'base_steps': '200',
            'base_xp': '80',
            'max_efficiency': '0.55',
            'required_level': '10',
            'icon': '🔨',
        }]

        count = sync_mgr._upsert_recipes(rows)
        assert count == 1

        defs = db.get_generic_recipes_by_session(SHEET_SESSION_UUID)
        assert defs[0]['service_id'] is None  # Service is local-only

    def test_upsert_service_with_stats_json(self, db, sync_mgr):
        """Service with stats_json is correctly parsed and stored."""
        rows = [{
            'name': 'Custom Forge',
            'skill': 'smithing',
            'location': 'kallaheim',
            'stats_json': '{"work_efficiency": 5.0, "double_rewards": 3.0}',
            'icon': '🔥',
        }]

        count = sync_mgr._upsert_services(rows)
        assert count == 1

        defs = db.get_generic_services_by_session(SHEET_SESSION_UUID)
        assert defs[0]['stats']['work_efficiency'] == 5.0
        assert defs[0]['stats']['double_rewards'] == 3.0


# ============================================================================
# UNIT TESTS: Publish Logic
# ============================================================================

class TestPublishLogic:
    """Test the publish (DB → sheet) formatting."""

    def test_db_row_to_sheet_row_activity(self, sync_mgr):
        """Activity DB row converts to correct sheet format."""
        db_row = {
            'name': 'Test', 'skill': 'agility', 'location': 'kallaheim',
            'base_steps': 250, 'base_xp': 100, 'max_efficiency': 0.60,
            'required_level': 1, 'icon': '⚡',
        }
        sheet_row = sync_mgr._db_row_to_sheet_row('Activities', db_row)
        assert sheet_row['name'] == 'Test'
        assert sheet_row['base_steps'] == 250
        assert sheet_row['location'] == 'kallaheim'

    def test_db_row_to_sheet_row_recipe(self, sync_mgr):
        """Recipe DB row converts to correct sheet format (no service column)."""
        db_row = {
            'name': 'Iron Bar', 'skill': 'smithing', 'base_steps': 200,
            'base_xp': 80, 'max_efficiency': 0.55, 'required_level': 10,
            'service_id': 'basic_forge', 'icon': '🔨',
        }
        sheet_row = sync_mgr._db_row_to_sheet_row('Recipes', db_row)
        assert 'service' not in sheet_row  # Service is local-only
        assert sheet_row['name'] == 'Iron Bar'
        assert sheet_row['base_steps'] == 200

    def test_db_row_to_sheet_row_service(self, sync_mgr):
        """Service DB row converts to correct sheet format."""
        db_row = {
            'name': 'Forge', 'skill': 'smithing', 'location': 'kallaheim',
            'stats_json': '{"work_efficiency": 5.0}', 'icon': '🔥',
        }
        sheet_row = sync_mgr._db_row_to_sheet_row('Services', db_row)
        assert sheet_row['stats_json'] == '{"work_efficiency": 5.0}'

    def test_publishable_only_includes_user_created_public(self, db, sync_mgr):
        """Only user-created (source=NULL) public definitions are publishable."""
        user_uuid = str(uuid.uuid4())
        db.create_session(user_uuid)

        # Public user-created → should be published
        db.save_generic_activity(
            session_uuid=user_uuid, name='Public User',
            skill='agility', location='kallaheim', base_steps=100,
            base_xp=50, max_efficiency=0.5, is_public=True, source=None,
        )
        # Private user-created → should NOT be published
        db.save_generic_activity(
            session_uuid=user_uuid, name='Private User',
            skill='agility', location='kallaheim', base_steps=100,
            base_xp=50, max_efficiency=0.5, is_public=False, source=None,
        )
        # Public sheet-sourced → should NOT be published (already from sheet)
        db.save_generic_activity(
            session_uuid=SHEET_SESSION_UUID, name='Sheet Entry',
            skill='agility', location='kallaheim', base_steps=100,
            base_xp=50, max_efficiency=0.5, is_public=True, source='sheet',
        )

        publishable = sync_mgr._get_publishable('Activities')
        names = [r['name'] for r in publishable]
        assert 'Public User' in names
        assert 'Private User' not in names
        assert 'Sheet Entry' not in names


# ============================================================================
# UNIT TESTS: Full Sync (mocked network)
# ============================================================================

class TestFullSync:
    """Test the full sync cycle with mocked network calls."""

    def test_sync_with_empty_sheet(self, db, sync_mgr):
        """Sync completes successfully when sheet tabs are empty."""
        with patch.object(sync_mgr, 'fetch_tab', return_value=[]):
            report = sync_mgr.sync()

        assert report['timestamp'] is not None
        assert report['fetched'] == {
            'Activities': 0, 'Recipes': 0, 'Services': 0, 'Gear': 0,
            'Consumables': 0, 'Collectibles': 0, 'Pets': 0, 'Inputs': 0, 'Keywords': 0,
        }
        assert report['upserted'] == {
            'Activities': 0, 'Recipes': 0, 'Services': 0, 'Gear': 0,
            'Consumables': 0, 'Collectibles': 0, 'Pets': 0, 'Inputs': 0, 'Keywords': 0,
        }
        assert len(report['errors']) == 0

    def test_sync_handles_fetch_error_gracefully(self, db, sync_mgr):
        """Sync continues with other tabs if one tab fails to fetch."""
        def mock_fetch(tab_name):
            if tab_name == 'Activities':
                raise Exception("Network error")
            return []

        with patch.object(sync_mgr, 'fetch_tab', side_effect=mock_fetch):
            report = sync_mgr.sync()

        # Activities should have an error, others should be fine
        assert len(report['errors']) == 1
        assert 'Activities' in report['errors'][0]
        assert report['fetched'].get('Recipes') == 0
        assert report['fetched'].get('Services') == 0

    def test_sync_fetches_and_upserts(self, db, sync_mgr):
        """Full sync fetches from sheet and upserts into DB."""
        def mock_fetch(tab_name):
            if tab_name == 'Activities':
                return [{
                    'name': 'Sheet Activity',
                    'skill': 'hunting',
                    'location': 'kallaheim',
                    'base_steps': '300',
                    'base_xp': '100',
                    'max_efficiency': '0.60',
                    'required_level': '1',
                    'icon': '🎯',
                }]
            return []

        with patch.object(sync_mgr, 'fetch_tab', side_effect=mock_fetch):
            report = sync_mgr.sync()

        assert report['fetched']['Activities'] == 1
        assert report['upserted']['Activities'] == 1

        # Verify it's in the DB
        defs = db.get_generic_activities_by_session(SHEET_SESSION_UUID)
        assert len(defs) == 1
        assert defs[0]['name'] == 'Sheet Activity'
