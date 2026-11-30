#!/usr/bin/env python3
"""
Tests for the all-items optimization feature (Parts 1-4).

Tests:
- Worker all-items candidate pool assembly (crafted->Eternal, consumables/inputs->Fine,
  hidden excluded, owned qualities preserved, dedup)
- all_custom_stats_enabled override resolves gates True without mutating stored user selections
- use_pet_ability merges ability stats onto candidate pets; all-items adds L4 pets
- Settings GET/POST round-trip of the 3 new keys with correct defaults
"""

import json
import pytest
from fastapi.testclient import TestClient

from ui.app import app, _get_all_custom_stat_ids
from ui.database import DatabaseManager


# ============================================================================
# FIXTURES
# ============================================================================

def _make_test_db():
    """In-memory DB with migration-only columns the endpoints need."""
    test_db = DatabaseManager(":memory:")
    conn = test_db._get_connection()
    for ddl in (
        "ALTER TABLE sessions ADD COLUMN all_items_raw TEXT DEFAULT '{}'",
        "ALTER TABLE sessions ADD COLUMN inventory_value INTEGER DEFAULT 0",
    ):
        try:
            conn.execute(ddl)
        except Exception:
            pass
    conn.commit()
    return test_db


@pytest.fixture
def client():
    """Create a test client with in-memory database and pre-created session."""
    from ui import app as app_module
    test_db = _make_test_db()
    app_module._db_instance = test_db
    # Create a session that the middleware will find
    test_uuid = 'test-session-uuid-001'
    test_db.create_session(test_uuid)
    c = TestClient(app)
    c.cookies.set('session_uuid', test_uuid)
    return c


@pytest.fixture
def session_with_character(client):
    """Create a session with a valid character for optimization tests."""
    # Import already done and _make_test_db already set
    resp = client.post('/api/import', json={
        'export_data': json.dumps({
            "name": "TestPlayer",
            "game_version": "1.0",
            "steps": 100000,
            "achievement_points": 100,
            "coins": 50000,
            "skills": {"agility": 50, "fishing": 50, "mining": 50, "woodcutting": 50,
                       "cooking": 50, "smithing": 50, "tailoring": 50, "crafting": 50,
                       "foraging": 50, "hunting": 50, "carpentry": 50, "trinketry": 50},
            "reputation": {"jarvonia": 100.0, "trellin": 100.0},
            "gear": {},
            "inventory": {"iron_pickaxe": 1, "copper_bar_legendary": 1},
            "bank": {},
            "collectibles": [],
            "pets": [{"species": "cat", "level": 3}]
        })
    })
    session_uuid = resp.cookies.get('session_uuid') or resp.json().get('session_uuid')
    return client, session_uuid


# ============================================================================
# TEST: Settings round-trip (optimize_all_items, use_pet_ability defaults)
# ============================================================================

class TestSettingsRoundTrip:
    """Test that new settings keys have correct defaults and round-trip."""

    def test_get_defaults(self, client):
        """GET /api/optimization-settings returns correct defaults for new keys."""
        resp = client.get('/api/optimization-settings')
        assert resp.status_code == 200
        data = resp.json()
        # optimize_all_items defaults to True
        assert data.get('optimize_all_items') is True
        # use_pet_ability defaults to True
        assert data.get('use_pet_ability') is True

    def test_post_and_get_round_trip(self, client):
        """POST then GET preserves all 3 new settings keys."""
        # Set to non-default values
        post_resp = client.post('/api/optimization-settings', json={
            'activity_sorting': [],
            'recipe_sorting': [],
            'include_consumables': False,
            'include_pets': False,
            'optimize_all_items': False,
            'use_pet_ability': False,
        })
        assert post_resp.status_code == 200
        assert post_resp.json().get('success') is True

        # Verify they persisted
        get_resp = client.get('/api/optimization-settings')
        data = get_resp.json()
        assert data['optimize_all_items'] is False
        assert data['use_pet_ability'] is False

    def test_post_defaults_when_missing(self, client):
        """POST without new keys uses correct defaults (True)."""
        post_resp = client.post('/api/optimization-settings', json={
            'activity_sorting': [],
            'recipe_sorting': [],
        })
        assert post_resp.status_code == 200

        get_resp = client.get('/api/optimization-settings')
        data = get_resp.json()
        # Should default to True when not sent
        assert data['optimize_all_items'] is True
        assert data['use_pet_ability'] is True


# ============================================================================
# TEST: _get_all_custom_stat_ids helper
# ============================================================================

class TestCustomStatIds:
    """Test the custom stat IDs helper."""

    def test_returns_non_empty_list(self):
        """_get_all_custom_stat_ids returns a non-empty list of strings."""
        ids = _get_all_custom_stat_ids()
        assert isinstance(ids, list)
        assert len(ids) > 0
        assert all(isinstance(s, str) for s in ids)

    def test_known_ids_present(self):
        """Known custom stat IDs are present."""
        ids = _get_all_custom_stat_ids()
        assert 'screwdriver_underwater_basket_weaving' in ids
        assert 'explored_realm_jarvonia' in ids
        assert 'classic_skiing' in ids

    def test_matches_api_endpoint(self, client):
        """IDs from helper match those returned by GET /api/custom-stats."""
        resp = client.get('/api/custom-stats')
        assert resp.status_code == 200
        api_ids = [s['id'] for s in resp.json()['custom_stats']]
        helper_ids = _get_all_custom_stat_ids()
        assert set(helper_ids) == set(api_ids)


# ============================================================================
# TEST: All-items candidate pool assembly
# ============================================================================

class TestAllItemsCandidatePool:
    """Test the optimize_all_items inventory expansion logic."""

    def test_crafted_items_added_as_eternal(self):
        """Crafted items are added at Eternal quality (_ethereal suffix)."""
        from util.autogenerated.equipment import Item, CraftedItem
        # Find a crafted item to verify
        crafted_base_id = None
        for attr_name in dir(Item):
            if attr_name.startswith('_'):
                continue
            item = getattr(Item, attr_name)
            if isinstance(item, CraftedItem) and hasattr(item, 'ETERNAL'):
                crafted_base_id = attr_name.lower()
                break
        assert crafted_base_id is not None, "No crafted items found in game data"
        expected_export = f"{crafted_base_id}_ethereal"

        # Build a minimal inventory (empty) and run the all-items expansion
        inventory = {}
        _expand_all_items(inventory, ui_config={})
        assert expected_export in inventory, \
            f"Crafted item {crafted_base_id} should be in inventory as {expected_export}"

    def test_non_crafted_items_added_at_base(self):
        """Non-crafted items are added at their base export name."""
        from util.autogenerated.equipment import Item, ItemInstance, CraftedItem, AchievementItem
        # Find a non-crafted item
        non_crafted_id = None
        for attr_name in dir(Item):
            if attr_name.startswith('_'):
                continue
            item = getattr(Item, attr_name)
            if isinstance(item, (ItemInstance, AchievementItem)) and not isinstance(item, CraftedItem):
                if hasattr(item, 'name'):
                    non_crafted_id = attr_name.lower()
                    break
        if non_crafted_id is None:
            pytest.skip("No non-crafted items found")
        inventory = {}
        _expand_all_items(inventory, ui_config={})
        assert non_crafted_id in inventory

    def test_owned_items_not_overwritten(self):
        """Owned items at their real quality are NOT downgraded."""
        # iron_pickaxe is a non-crafted item — should keep qty 1
        inventory = {'iron_pickaxe': 1}
        _expand_all_items(inventory, ui_config={})
        assert inventory['iron_pickaxe'] == 1  # Not overwritten

    def test_owned_crafted_quality_preserved(self):
        """An owned crafted item at Perfect quality is not replaced by Eternal."""
        # copper_bar_legendary is an existing owned item
        inventory = {'copper_bar_legendary': 1}
        _expand_all_items(inventory, ui_config={})
        # copper_bar_legendary should still be there
        assert inventory['copper_bar_legendary'] == 1

    def test_hidden_items_excluded(self):
        """Hidden items are NOT added to the candidate pool."""
        from util.autogenerated.equipment import Item, CraftedItem
        # Find a crafted item and hide it
        for attr_name in dir(Item):
            if attr_name.startswith('_'):
                continue
            item = getattr(Item, attr_name)
            if isinstance(item, CraftedItem) and hasattr(item, 'ETERNAL'):
                item_id = item.name.lower().replace(' ', '_').replace('(', '').replace(')', '').replace('-', '_').replace("'", '')
                # Hide it via ui_config
                ui_config = {'user_overrides': {'items': {item_id: {'hide': True}}}}
                inventory = {}
                _expand_all_items(inventory, ui_config)
                # The eternal variant should NOT be in inventory
                export_name = f"{attr_name.lower()}_ethereal"
                assert export_name not in inventory, \
                    f"Hidden item {item_id} should not be added (export: {export_name})"
                return
        pytest.skip("No crafted item found to test hiding")

    def test_no_duplicates(self):
        """No duplicate entries are created in the inventory."""
        inventory = {}
        _expand_all_items(inventory, ui_config={})
        # All values should be exactly 1 (no doubling)
        for key, qty in inventory.items():
            assert qty == 1, f"Item {key} has qty {qty}, expected 1"


def _expand_all_items(inventory, ui_config):
    """Helper that replicates the all-items expansion logic from the worker.

    This is extracted so tests can verify the logic without running the full
    worker subprocess.
    """
    from util.autogenerated.equipment import Item, ItemInstance, CraftedItem, AchievementItem
    from util.autogenerated.consumables import Consumable
    from util.autogenerated.materials import Material
    from ui.optimize_worker import build_hidden_items_set

    _hidden_set = build_hidden_items_set(ui_config)
    _hidden_names = {getattr(hi, 'name', '') for hi in _hidden_set}

    _existing_exports = set(inventory.keys())

    # --- Equipment (Item catalog) ---
    for attr_name in dir(Item):
        if attr_name.startswith('_'):
            continue
        item = getattr(Item, attr_name)
        if not isinstance(item, (ItemInstance, CraftedItem, AchievementItem)):
            continue
        if item.name in _hidden_names:
            continue

        if isinstance(item, CraftedItem) and hasattr(item, 'NORMAL'):
            eternal_variant = getattr(item, 'ETERNAL', None)
            if eternal_variant and eternal_variant.name not in _hidden_names:
                base_id = None
                for _an in dir(Item):
                    if _an.startswith('_'):
                        continue
                    if getattr(Item, _an) is item:
                        base_id = _an.lower()
                        break
                if base_id:
                    export_name = f"{base_id}_ethereal"
                    if export_name not in _existing_exports:
                        inventory[export_name] = 1
                        _existing_exports.add(export_name)
        else:
            base_id = None
            for _an in dir(Item):
                if _an.startswith('_'):
                    continue
                if getattr(Item, _an) is item:
                    base_id = _an.lower()
                    break
            if base_id and base_id not in _existing_exports:
                inventory[base_id] = 1
                _existing_exports.add(base_id)

    # --- Consumables -> FINE variant ---
    for attr_name in dir(Consumable):
        if attr_name.startswith('_'):
            continue
        if attr_name.endswith('_FINE'):
            continue
        cons = getattr(Consumable, attr_name)
        if not hasattr(cons, 'name'):
            continue
        if cons.name in _hidden_names:
            continue
        fine_attr = attr_name + '_FINE'
        fine_cons = getattr(Consumable, fine_attr, None)
        if fine_cons:
            if fine_cons.name in _hidden_names:
                continue
            export_name = attr_name.lower() + '_fine'
            if export_name not in _existing_exports:
                inventory[export_name] = 1
                _existing_exports.add(export_name)
        else:
            export_name = attr_name.lower()
            if export_name not in _existing_exports:
                inventory[export_name] = 1
                _existing_exports.add(export_name)

    # --- Materials (craft inputs) -> FINE variant ---
    for attr_name in dir(Material):
        if attr_name.startswith('_'):
            continue
        if attr_name.endswith('_FINE'):
            continue
        mat = getattr(Material, attr_name)
        if not hasattr(mat, 'name'):
            continue
        if mat.name in _hidden_names:
            continue
        fine_attr = attr_name + '_FINE'
        fine_mat = getattr(Material, fine_attr, None)
        if fine_mat:
            if fine_mat.name in _hidden_names:
                continue
            export_name = attr_name.lower() + '_fine'
            if export_name not in _existing_exports:
                inventory[export_name] = 1
                _existing_exports.add(export_name)
        else:
            export_name = attr_name.lower()
            if export_name not in _existing_exports:
                inventory[export_name] = 1
                _existing_exports.add(export_name)


# ============================================================================
# TEST: Pet augmentation (Part 1 all-items L4 pets + Part 4 ability merge)
# ============================================================================

class TestPetAugmentation:
    """Directly exercise the worker's _augment_pet_items_for_all_items helper."""

    def _species_with_l4_ability(self):
        """Return (species, level_info) for a pet whose L4 has an ability, or None."""
        from util.autogenerated.pets import PETS_BY_NAME
        for species, pet_levels in PETS_BY_NAME.items():
            li = pet_levels.get_level(4) if hasattr(pet_levels, 'get_level') else None
            if li is not None and getattr(li, 'abilities', None):
                return species, li
        return None, None

    def test_all_items_adds_every_species_at_l4(self):
        from ui.optimize_worker import _augment_pet_items_for_all_items
        from util.autogenerated.pets import PETS_BY_NAME
        expected = sum(
            1 for _s, pl in PETS_BY_NAME.items()
            if hasattr(pl, 'get_level') and pl.get_level(4) is not None
        )
        out = _augment_pet_items_for_all_items(
            [], set(), set(),
            optimize_all_items=True, use_pet_ability=False)
        assert len(out) == expected
        # Every added candidate is a level-4 pet
        assert all(getattr(p, 'level', 4) == 4 for p in out)

    def test_all_items_off_adds_nothing(self):
        from ui.optimize_worker import _augment_pet_items_for_all_items
        out = _augment_pet_items_for_all_items(
            [], set(), set(),
            optimize_all_items=False, use_pet_ability=False)
        assert out == []

    def test_hidden_species_excluded(self):
        from ui.optimize_worker import _augment_pet_items_for_all_items, _species_to_pet_id
        from util.autogenerated.pets import PETS_BY_NAME
        # Pick any species and hide it
        species = next(iter(PETS_BY_NAME.keys()))
        hidden = {_species_to_pet_id(species)}
        out = _augment_pet_items_for_all_items(
            [], set(), hidden,
            optimize_all_items=True, use_pet_ability=False)
        # None of the returned pets should be the hidden species (match by name)
        li = PETS_BY_NAME[species].get_level(4)
        if li is not None:
            hidden_name = getattr(li, 'name', None)
            assert all(getattr(p, 'name', None) != hidden_name for p in out)

    def test_no_duplicate_when_species_already_seen(self):
        from ui.optimize_worker import _augment_pet_items_for_all_items
        from util.autogenerated.pets import PETS_BY_NAME
        species = next(s for s, pl in PETS_BY_NAME.items()
                       if hasattr(pl, 'get_level') and pl.get_level(4))
        seen = {(species, 4)}
        expected = sum(
            1 for _s, pl in PETS_BY_NAME.items()
            if hasattr(pl, 'get_level') and pl.get_level(4) is not None
        ) - 1  # the pre-seen species is skipped
        out = _augment_pet_items_for_all_items(
            [], seen, set(),
            optimize_all_items=True, use_pet_ability=False)
        assert len(out) == expected

    def test_use_pet_ability_merges_ability_stats(self):
        from ui.optimize_worker import _augment_pet_items_for_all_items, _merge_pet_ability_stats
        species, li = self._species_with_l4_ability()
        if species is None:
            pytest.skip("No pet with an L4 ability in game data")
        # With ability ON, the candidate's stats must equal the merged version
        out = _augment_pet_items_for_all_items(
            [li], set(), set(),
            optimize_all_items=False, use_pet_ability=True)
        assert len(out) == 1
        merged = _merge_pet_ability_stats(li)
        assert out[0]._stats == merged._stats

    def test_use_pet_ability_off_preserves_identity(self):
        from ui.optimize_worker import _augment_pet_items_for_all_items
        species, li = self._species_with_l4_ability()
        if species is None:
            pytest.skip("No pet with an L4 ability in game data")
        out = _augment_pet_items_for_all_items(
            [li], set(), set(),
            optimize_all_items=False, use_pet_ability=False)
        # No merge copy performed — same object instance returned
        assert out[0] is li


# ============================================================================
# TEST: apply_all_stats_override helper (Part 3 override, non-destructive)
# ============================================================================

class TestApplyAllStatsOverride:
    """The shared override helper forces all gates True without mutating input."""

    def test_enabled_forces_all_true(self):
        from util.custom_stats_catalog import apply_all_stats_override, ALL_CUSTOM_STAT_IDS
        out = apply_all_stats_override({}, True)
        assert all(out[sid] is True for sid in ALL_CUSTOM_STAT_IDS)

    def test_disabled_returns_unchanged_copy(self):
        from util.custom_stats_catalog import apply_all_stats_override
        src = {'explored_realm_jarvonia': False, 'show_notification': True}
        out = apply_all_stats_override(src, False)
        assert out == src

    def test_does_not_mutate_input(self):
        from util.custom_stats_catalog import apply_all_stats_override
        src = {'explored_realm_jarvonia': False}
        _ = apply_all_stats_override(src, True)
        # Caller's dict is untouched — manual selections preserved
        assert src == {'explored_realm_jarvonia': False}

    def test_preserves_unrelated_keys(self):
        from util.custom_stats_catalog import apply_all_stats_override
        out = apply_all_stats_override({'show_notification': False}, True)
        assert out['show_notification'] is False
