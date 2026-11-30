#!/usr/bin/env python3
"""
Property-based tests for gear set cleanup feature.

Properties tested:
- Property 1: Fingerprint determinism
- Property 2: Fingerprint uniqueness
- Property 3: Decoded fingerprint merges equivalent encodings
- Property 4: Grouping correctness
- Property 5: Group ordering by size
- Property 6: Cleanup retains only the most recently modified gear set
- Property 7: Session-scoped deletion
"""

import json
import uuid
import hashlib
import gzip
import base64
import zlib
import copy
import pytest
from hypothesis import given, settings, assume
import hypothesis.strategies as st

import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ui.database import DatabaseManager

# ============================================================================
# STRATEGIES
# ============================================================================

SLOT_NAMES = [
    'head', 'cape', 'back', 'chest', 'hands', 'legs', 'neck', 'feet',
    'primary', 'secondary', 'ring1', 'ring2',
    'tool0', 'tool1', 'tool2', 'tool3', 'tool4', 'tool5',
]

QUALITIES = ['common', 'uncommon', 'rare', 'epic', 'legendary', 'ethereal']

slot_item_strategy = st.one_of(
    st.none(),
    st.fixed_dictionaries({
        'itemId': st.uuids().map(str),
        'quality': st.sampled_from(QUALITIES),
    })
)

slots_json_strategy = st.fixed_dictionaries(
    {slot: slot_item_strategy for slot in SLOT_NAMES}
)

gear_set_name_strategy = st.text(
    alphabet=st.characters(whitelist_categories=('L', 'N', 'P', 'Z')),
    min_size=1, max_size=50
)

timestamp_strategy = st.from_regex(
    r'2025-0[1-9]-[0-2][0-9]T[0-2][0-9]:[0-5][0-9]:[0-5][0-9]\.[0-9]{3}Z',
    fullmatch=True
)


def make_export_string(slots_json):
    """Build a valid export string from slots_json."""
    items = []
    slot_type_map = {
        'head': ('head', 0), 'cape': ('cape', 0), 'back': ('back', 0),
        'chest': ('chest', 0), 'hands': ('hands', 0), 'legs': ('legs', 0),
        'neck': ('neck', 0), 'feet': ('feet', 0),
        'primary': ('primary', 0), 'secondary': ('secondary', 0),
        'ring1': ('ring', 0), 'ring2': ('ring', 1),
        'tool0': ('tool', 0), 'tool1': ('tool', 1), 'tool2': ('tool', 2),
        'tool3': ('tool', 3), 'tool4': ('tool', 4), 'tool5': ('tool', 5),
    }
    for slot_name, (slot_type, index) in slot_type_map.items():
        slot_data = slots_json.get(slot_name)
        if slot_data and isinstance(slot_data, dict):
            item_json = json.dumps({
                'id': slot_data['itemId'],
                'quality': slot_data['quality'],
                'tag': None
            })
        else:
            item_json = 'null'
        items.append({'type': slot_type, 'index': index, 'item': item_json, 'errors': []})

    gearset_json = json.dumps({'items': items})
    compressed = zlib.compress(gearset_json.encode('utf-8'), wbits=16 + zlib.MAX_WBITS)
    return base64.b64encode(compressed).decode('utf-8')


# ============================================================================
# HELPERS
# ============================================================================

def _get_db():
    """Create an in-memory DB with schema."""
    db = DatabaseManager(":memory:")
    return db


def _create_session(db, session_uuid=None):
    """Create a session in the DB."""
    if session_uuid is None:
        session_uuid = str(uuid.uuid4())
    db.create_session(session_uuid)
    return session_uuid


def _insert_gear_set(db, session_uuid, name, slots_json, export_string=None, updated_at=None):
    """Insert a gear set directly."""
    gs_id = str(uuid.uuid4())
    # Append UUID to name to avoid UNIQUE constraint on (session_uuid, name)
    unique_name = f"{name}_{gs_id[:8]}"
    conn = db._get_connection()
    from ui.database import _utc_now
    now = updated_at or _utc_now()
    conn.execute(
        """INSERT INTO gear_sets (id, session_uuid, name, slots_json, export_string, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (gs_id, session_uuid, unique_name, json.dumps(slots_json), export_string, now, now)
    )
    conn.commit()
    return gs_id


# Import the functions under test
from ui.app import (
    compute_gear_set_fingerprint,
    find_duplicate_groups,
    _fingerprint_from_slots,
    _decode_export_to_slots,
)


# ============================================================================
# PROPERTY 1: Fingerprint determinism
# ============================================================================

# Feature: cleanup-gearsets, Property 1: Fingerprint determinism
# For any gear set content, computing the fingerprint twice with different
# names/timestamps produces the same fingerprint value.

@given(
    slots=slots_json_strategy,
    name1=gear_set_name_strategy,
    name2=gear_set_name_strategy,
    ts1=timestamp_strategy,
    ts2=timestamp_strategy,
)
@settings(max_examples=100)
def test_fingerprint_determinism_with_export_string(slots, name1, name2, ts1, ts2):
    export = make_export_string(slots)
    gs1 = {'id': 'a', 'name': name1, 'slots_json': slots, 'export_string': export, 'updated_at': ts1}
    gs2 = {'id': 'b', 'name': name2, 'slots_json': slots, 'export_string': export, 'updated_at': ts2}
    assert compute_gear_set_fingerprint(gs1) == compute_gear_set_fingerprint(gs2)


@given(
    slots=slots_json_strategy,
    name1=gear_set_name_strategy,
    name2=gear_set_name_strategy,
)
@settings(max_examples=100)
def test_fingerprint_determinism_slots_only(slots, name1, name2):
    gs1 = {'id': 'a', 'name': name1, 'slots_json': slots, 'export_string': None}
    gs2 = {'id': 'b', 'name': name2, 'slots_json': slots, 'export_string': None}
    assert compute_gear_set_fingerprint(gs1) == compute_gear_set_fingerprint(gs2)


# ============================================================================
# PROPERTY 2: Fingerprint uniqueness
# ============================================================================

# Feature: cleanup-gearsets, Property 2: Fingerprint uniqueness
# For any two gear sets where at least one slot differs, fingerprints differ.

@given(
    slots1=slots_json_strategy,
    slots2=slots_json_strategy,
)
@settings(max_examples=100)
def test_fingerprint_uniqueness(slots1, slots2):
    # Ensure at least one slot differs
    assume(slots1 != slots2)
    
    gs1 = {'id': 'a', 'name': 'A', 'slots_json': slots1, 'export_string': None}
    gs2 = {'id': 'b', 'name': 'B', 'slots_json': slots2, 'export_string': None}
    fp1 = compute_gear_set_fingerprint(gs1)
    fp2 = compute_gear_set_fingerprint(gs2)
    assert fp1 != fp2


# ============================================================================
# PROPERTY 3: Decoded fingerprint merges equivalent encodings
# ============================================================================

# Feature: cleanup-gearsets, Property 3: Decoded fingerprint merges
# Same items with different raw export_strings land in same group.

@given(slots=slots_json_strategy)
@settings(max_examples=100)
def test_decoded_fingerprint_merges_encodings(slots):
    # Create two different export strings for the same content
    # by encoding with slightly different JSON key ordering
    export1 = make_export_string(slots)
    
    # Create a second encoding by re-encoding with different compression level
    items = []
    slot_type_map = {
        'head': ('head', 0), 'cape': ('cape', 0), 'back': ('back', 0),
        'chest': ('chest', 0), 'hands': ('hands', 0), 'legs': ('legs', 0),
        'neck': ('neck', 0), 'feet': ('feet', 0),
        'primary': ('primary', 0), 'secondary': ('secondary', 0),
        'ring1': ('ring', 0), 'ring2': ('ring', 1),
        'tool0': ('tool', 0), 'tool1': ('tool', 1), 'tool2': ('tool', 2),
        'tool3': ('tool', 3), 'tool4': ('tool', 4), 'tool5': ('tool', 5),
    }
    for slot_name, (slot_type, index) in slot_type_map.items():
        slot_data = slots.get(slot_name)
        if slot_data and isinstance(slot_data, dict):
            # Use different key order in JSON
            item_json = json.dumps({
                'tag': None,
                'id': slot_data['itemId'],
                'quality': slot_data['quality'],
            })
        else:
            item_json = 'null'
        items.append({'type': slot_type, 'index': index, 'item': item_json, 'errors': []})
    
    gearset_json = json.dumps({'items': items}, sort_keys=True)
    compressed = zlib.compress(gearset_json.encode('utf-8'), wbits=16 + zlib.MAX_WBITS)
    export2 = base64.b64encode(compressed).decode('utf-8')
    
    # If exports happen to be identical, skip (can't test merge)
    assume(export1 != export2)
    
    gear_sets = [
        {'id': '1', 'name': 'Set A', 'slots_json': slots, 'export_string': export1, 'updated_at': '2025-01-15T10:00:00.000Z'},
        {'id': '2', 'name': 'Set B', 'slots_json': slots, 'export_string': export2, 'updated_at': '2025-01-14T10:00:00.000Z'},
    ]
    
    groups = find_duplicate_groups(gear_sets)
    # They should be merged into one group
    assert len(groups) == 1
    assert len(groups[0]['gear_sets']) == 2


# ============================================================================
# PROPERTY 4: Grouping correctness
# ============================================================================

# Feature: cleanup-gearsets, Property 4: Grouping correctness
# All identical-fingerprint gear sets grouped together, no singleton groups.

@given(
    slots_a=slots_json_strategy,
    slots_b=slots_json_strategy,
    count_a=st.integers(min_value=1, max_value=5),
    count_b=st.integers(min_value=1, max_value=5),
)
@settings(max_examples=100)
def test_grouping_correctness(slots_a, slots_b, count_a, count_b):
    assume(slots_a != slots_b)
    
    gear_sets = []
    for i in range(count_a):
        export = make_export_string(slots_a)
        gear_sets.append({
            'id': f'a{i}', 'name': f'Set A{i}', 'slots_json': slots_a,
            'export_string': export, 'updated_at': f'2025-01-{15-i:02d}T10:00:00.000Z',
        })
    for i in range(count_b):
        export = make_export_string(slots_b)
        gear_sets.append({
            'id': f'b{i}', 'name': f'Set B{i}', 'slots_json': slots_b,
            'export_string': export, 'updated_at': f'2025-01-{15-i:02d}T10:00:00.000Z',
        })
    
    groups = find_duplicate_groups(gear_sets)
    
    # No singleton groups
    for g in groups:
        assert len(g['gear_sets']) >= 2
    
    # Groups with count >= 2 should appear
    expected_group_count = 0
    if count_a >= 2:
        expected_group_count += 1
    if count_b >= 2:
        expected_group_count += 1
    assert len(groups) == expected_group_count
    
    # Each group has correct count
    for g in groups:
        group_ids = {gs['id'] for gs in g['gear_sets']}
        a_ids = {f'a{i}' for i in range(count_a)}
        b_ids = {f'b{i}' for i in range(count_b)}
        # Group should be entirely A or entirely B
        assert group_ids <= a_ids or group_ids <= b_ids


# ============================================================================
# PROPERTY 5: Group ordering by size
# ============================================================================

# Feature: cleanup-gearsets, Property 5: Group ordering by size
# Groups sorted by size descending.

@given(
    slots_a=slots_json_strategy,
    slots_b=slots_json_strategy,
    slots_c=slots_json_strategy,
)
@settings(max_examples=100)
def test_group_ordering_by_size(slots_a, slots_b, slots_c):
    assume(slots_a != slots_b and slots_b != slots_c and slots_a != slots_c)
    
    gear_sets = []
    # Group A: 4 members
    for i in range(4):
        export = make_export_string(slots_a)
        gear_sets.append({
            'id': f'a{i}', 'name': f'A{i}', 'slots_json': slots_a,
            'export_string': export, 'updated_at': f'2025-01-{15-i:02d}T10:00:00.000Z',
        })
    # Group B: 2 members
    for i in range(2):
        export = make_export_string(slots_b)
        gear_sets.append({
            'id': f'b{i}', 'name': f'B{i}', 'slots_json': slots_b,
            'export_string': export, 'updated_at': f'2025-01-{15-i:02d}T10:00:00.000Z',
        })
    # Group C: 3 members
    for i in range(3):
        export = make_export_string(slots_c)
        gear_sets.append({
            'id': f'c{i}', 'name': f'C{i}', 'slots_json': slots_c,
            'export_string': export, 'updated_at': f'2025-01-{15-i:02d}T10:00:00.000Z',
        })
    
    groups = find_duplicate_groups(gear_sets)
    assert len(groups) == 3
    sizes = [len(g['gear_sets']) for g in groups]
    assert sizes == sorted(sizes, reverse=True)


# ============================================================================
# PROPERTY 6: Cleanup retains only the most recently modified gear set
# ============================================================================

# Feature: cleanup-gearsets, Property 6: Cleanup retains most recent
# After cleanup, only the gear set with latest updated_at survives per group.

@given(slots=slots_json_strategy)
@settings(max_examples=100)
def test_cleanup_retains_most_recent(slots):
    export = make_export_string(slots)
    
    gear_sets = [
        {'id': '1', 'name': 'Old', 'slots_json': slots, 'export_string': export, 'updated_at': '2025-01-10T10:00:00.000Z'},
        {'id': '2', 'name': 'Middle', 'slots_json': slots, 'export_string': export, 'updated_at': '2025-01-12T10:00:00.000Z'},
        {'id': '3', 'name': 'Newest', 'slots_json': slots, 'export_string': export, 'updated_at': '2025-01-15T10:00:00.000Z'},
    ]
    
    groups = find_duplicate_groups(gear_sets)
    assert len(groups) == 1
    
    group = groups[0]
    assert group['keep_id'] == '3'
    assert set(group['delete_ids']) == {'1', '2'}


# ============================================================================
# PROPERTY 7: Session-scoped deletion
# ============================================================================

# Feature: cleanup-gearsets, Property 7: Session-scoped deletion
# Cross-session IDs are not deleted, deleted_count matches actual session-owned deletions.

@given(
    slots=slots_json_strategy,
    name=gear_set_name_strategy,
)
@settings(max_examples=100)
def test_session_scoped_deletion(slots, name):
    db = _get_db()
    session_a = _create_session(db)
    session_b = _create_session(db)
    
    # Insert gear sets in both sessions
    gs_a1 = _insert_gear_set(db, session_a, name, slots)
    gs_a2 = _insert_gear_set(db, session_a, name + ' copy', slots)
    gs_b1 = _insert_gear_set(db, session_b, name, slots)
    
    # Try to delete gear sets from session A, including one from session B
    deleted = db.bulk_delete_gear_sets(session_a, [gs_a1, gs_a2, gs_b1])
    
    # Only session A's gear sets should be deleted
    assert deleted == 2
    
    # Session B's gear set should still exist
    remaining = db.get_gear_sets(session_b)
    assert len(remaining) == 1
    assert remaining[0]['id'] == gs_b1
