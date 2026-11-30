#!/usr/bin/env python3
"""
Property-based tests for MovementActivitiesSection.

Property 15: Ring of Homesickness toggle visibility matches inventory.

The Ring of Homesickness toggle SHALL be visible if and only if the
character's inventory or bank contains at least one Ring of Homesickness item.

This test exercises the pure Python-equivalent logic of the backend
`has_ring_of_homesickness` detection in GET /api/travel-config.

Validates: Requirements 7.7
"""

import pytest
from hypothesis import given, settings, assume
import hypothesis.strategies as st

# ============================================================================
# Pure-Python mirror of the ring detection logic in app.py
# (Mirrors the has_ring_of_homesickness detection in get_travel_config)
# ============================================================================

RING_KEYWORDS = ["ring_of_homesickness", "ring of homesickness"]


def detect_ring_of_homesickness(character_config: dict) -> bool:
    """
    Mirror of the ring detection logic in GET /api/travel-config.

    Returns True if the character has at least one Ring of Homesickness
    in their inventory (items with has=True).

    Args:
        character_config: Character config dict with 'items' key.

    Returns:
        True if ring is in inventory, False otherwise.
    """
    if not character_config:
        return False

    items = character_config.get("items", {})
    for item_key, item_data in items.items():
        key_lower = item_key.lower()
        if any(kw in key_lower for kw in RING_KEYWORDS):
            if isinstance(item_data, dict) and item_data.get("has"):
                return True
    return False


# ============================================================================
# Strategies
# ============================================================================

# Strategy for item keys that are NOT the ring
non_ring_item_key_strategy = st.text(
    alphabet=st.characters(whitelist_categories=("Ll", "Lu", "Nd"), whitelist_characters="_"),
    min_size=1,
    max_size=30,
).filter(lambda k: not any(kw in k.lower() for kw in RING_KEYWORDS))

# Strategy for item data
item_data_strategy = st.fixed_dictionaries({
    "has": st.booleans(),
})

# Strategy for a character config with NO ring
no_ring_character_strategy = st.fixed_dictionaries({
    "items": st.dictionaries(
        keys=non_ring_item_key_strategy,
        values=item_data_strategy,
        max_size=20,
    )
})

# Strategy for a character config WITH the ring (has=True)
ring_present_character_strategy = st.fixed_dictionaries({
    "items": st.dictionaries(
        keys=non_ring_item_key_strategy,
        values=item_data_strategy,
        max_size=20,
    )
}).map(lambda config: {
    **config,
    "items": {
        **config["items"],
        "ring_of_homesickness": {"has": True},
    }
})

# Strategy for a character config with ring but has=False
ring_not_owned_character_strategy = st.fixed_dictionaries({
    "items": st.dictionaries(
        keys=non_ring_item_key_strategy,
        values=item_data_strategy,
        max_size=20,
    )
}).map(lambda config: {
    **config,
    "items": {
        **config["items"],
        "ring_of_homesickness": {"has": False},
    }
})


# ============================================================================
# Property 15: Ring of Homesickness toggle visibility matches inventory
# ============================================================================

class TestRingOfHomesicknessVisibility:
    """
    Property 15: Ring of Homesickness toggle visibility matches inventory.

    The toggle SHALL be visible if and only if the character's inventory
    contains at least one Ring of Homesickness item with has=True.
    """

    # -------------------------------------------------------------------------
    # Unit tests — specific examples
    # -------------------------------------------------------------------------

    def test_no_character_config_hides_toggle(self):
        """No character config → ring not detected → toggle hidden."""
        assert detect_ring_of_homesickness(None) is False
        assert detect_ring_of_homesickness({}) is False

    def test_empty_items_hides_toggle(self):
        """Empty items dict → ring not detected → toggle hidden."""
        assert detect_ring_of_homesickness({"items": {}}) is False

    def test_ring_with_has_true_shows_toggle(self):
        """Ring of Homesickness with has=True → toggle visible."""
        config = {"items": {"ring_of_homesickness": {"has": True}}}
        assert detect_ring_of_homesickness(config) is True

    def test_ring_with_has_false_hides_toggle(self):
        """Ring of Homesickness with has=False → toggle hidden (not owned)."""
        config = {"items": {"ring_of_homesickness": {"has": False}}}
        assert detect_ring_of_homesickness(config) is False

    def test_ring_display_name_variant_shows_toggle(self):
        """'ring of homesickness' (with spaces) also detected."""
        config = {"items": {"ring of homesickness": {"has": True}}}
        assert detect_ring_of_homesickness(config) is True

    def test_ring_mixed_case_shows_toggle(self):
        """Case-insensitive detection: 'Ring_Of_Homesickness' → detected."""
        config = {"items": {"Ring_Of_Homesickness": {"has": True}}}
        assert detect_ring_of_homesickness(config) is True

    def test_other_items_do_not_trigger_toggle(self):
        """Items unrelated to the ring do not trigger the toggle."""
        config = {
            "items": {
                "travelers_kit": {"has": True},
                "trusty_tent": {"has": True},
                "map_of_trellin": {"has": True},
            }
        }
        assert detect_ring_of_homesickness(config) is False

    def test_ring_among_other_items_shows_toggle(self):
        """Ring present among other items → toggle visible."""
        config = {
            "items": {
                "travelers_kit": {"has": True},
                "ring_of_homesickness": {"has": True},
                "trusty_tent": {"has": False},
            }
        }
        assert detect_ring_of_homesickness(config) is True

    def test_ring_not_owned_among_other_items_hides_toggle(self):
        """Ring present but has=False → toggle hidden."""
        config = {
            "items": {
                "travelers_kit": {"has": True},
                "ring_of_homesickness": {"has": False},
            }
        }
        assert detect_ring_of_homesickness(config) is False

    # -------------------------------------------------------------------------
    # Property tests
    # -------------------------------------------------------------------------

    @given(no_ring_character_strategy)
    @settings(max_examples=200)
    def test_no_ring_in_items_always_hides_toggle(self, character_config):
        """
        Property 15a: For any character config with no ring item,
        the toggle is always hidden.
        """
        result = detect_ring_of_homesickness(character_config)
        assert result is False, (
            f"Expected False (no ring in items), got True for config: {character_config}"
        )

    @given(ring_present_character_strategy)
    @settings(max_examples=200)
    def test_ring_owned_always_shows_toggle(self, character_config):
        """
        Property 15b: For any character config where ring_of_homesickness
        has has=True, the toggle is always visible.
        """
        result = detect_ring_of_homesickness(character_config)
        assert result is True, (
            f"Expected True (ring owned), got False for config: {character_config}"
        )

    @given(ring_not_owned_character_strategy)
    @settings(max_examples=200)
    def test_ring_not_owned_always_hides_toggle(self, character_config):
        """
        Property 15c: For any character config where ring_of_homesickness
        has has=False, the toggle is always hidden.
        """
        result = detect_ring_of_homesickness(character_config)
        assert result is False, (
            f"Expected False (ring not owned), got True for config: {character_config}"
        )

    @given(st.dictionaries(
        keys=st.text(min_size=1, max_size=30),
        values=st.fixed_dictionaries({"has": st.booleans()}),
        max_size=20,
    ))
    @settings(max_examples=300)
    def test_toggle_visibility_iff_ring_owned(self, items):
        """
        Property 15 (core): The toggle is visible if and only if
        at least one item key matches the ring keyword AND has=True.

        This is the formal statement of Property 15.
        """
        character_config = {"items": items}
        result = detect_ring_of_homesickness(character_config)

        # Compute expected: any ring key with has=True
        expected = any(
            any(kw in k.lower() for kw in RING_KEYWORDS) and v.get("has") is True
            for k, v in items.items()
        )

        assert result == expected, (
            f"Toggle visibility mismatch: got {result}, expected {expected}. "
            f"Items: {items}"
        )

    @given(st.booleans())
    def test_toggle_visibility_is_boolean(self, has_ring):
        """detect_ring_of_homesickness always returns a bool."""
        config = {"items": {"ring_of_homesickness": {"has": has_ring}}}
        result = detect_ring_of_homesickness(config)
        assert isinstance(result, bool)
        assert result == has_ring

    @given(st.integers(min_value=0, max_value=5))
    def test_multiple_ring_copies_still_shows_toggle(self, extra_count):
        """Having multiple ring entries (e.g. ring_of_homesickness_2) still shows toggle."""
        items = {"ring_of_homesickness": {"has": True}}
        for i in range(extra_count):
            items[f"ring_of_homesickness_{i}"] = {"has": False}
        config = {"items": items}
        assert detect_ring_of_homesickness(config) is True
