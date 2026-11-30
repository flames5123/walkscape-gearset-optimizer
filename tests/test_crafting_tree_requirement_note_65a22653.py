#!/usr/bin/env python3
"""Regression test for the crafting-tree 'Does not meet requirements' note
(report 65a22653 follow-up).

A crafting-tree node's activity/recipe can require a tool of a minimum tier
(e.g. "Cut ectoplasm trees" needs a hatchet that itself requires Woodcutting
50+) or a minimum character skill level. `_check_node_requirement_status`
surfaces a human-readable note when the character can't actually perform the
node with their level or owned/equipped tools — shown on the node card and
used by the heuristic route resolver to skip infeasible routes (Option A).
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import util.walkscape_constants  # noqa: F401,E402  (bootstraps circular imports)
from ui.crafting_tree import _check_node_requirement_status  # noqa: E402


def _activity_node():
    # "Cut ectoplasm trees" (Woodcutting 55) requires a hatchet whose own
    # requirement is Woodcutting 50+ (keyword_level_requirements).
    return {
        "source_type": "activity",
        "source_id": "Cut ectoplasm trees",
        "item_id": "Material.ECTOPLASM_LOGS",
    }


def test_warns_when_owned_hatchet_below_required_tier():
    # Tarsilium hatchet requires WC40 — below the WC50 the activity needs.
    node = _activity_node()
    sd = {"skills": {"Woodcutting": 57}, "owned_items": ["tarsilium_hatchet"]}
    msg = _check_node_requirement_status(node, sd, None)
    assert msg is not None, "expected a requirement warning for a sub-tier hatchet"
    assert "hatchet" in msg.lower()
    assert "50" in msg  # the required level


def test_ok_when_owned_hatchet_meets_required_tier():
    # Farganite hatchet requires WC50 — qualifies.
    node = _activity_node()
    sd = {"skills": {"Woodcutting": 57}, "owned_items": ["farganite_hatchet"]}
    msg = _check_node_requirement_status(node, sd, None)
    assert msg is None, f"expected no warning with a qualifying hatchet, got: {msg!r}"


def test_warns_when_skill_level_too_low():
    # Owns a qualifying hatchet but Woodcutting below the activity's level req.
    node = _activity_node()
    sd = {"skills": {"Woodcutting": 30}, "owned_items": ["farganite_hatchet"]}
    msg = _check_node_requirement_status(node, sd, None)
    assert msg is not None and "Woodcutting level" in msg


def test_bank_node_never_warns():
    node = {"source_type": "bank", "source_id": None, "item_id": "Material.ECTOPLASM_LOGS"}
    assert _check_node_requirement_status(node, {"skills": {}, "owned_items": []}, None) is None


def test_no_character_data_is_safe():
    # Missing session data must not raise and must not false-positive.
    assert _check_node_requirement_status(_activity_node(), None, None) in (None,)


if __name__ == "__main__":
    test_warns_when_owned_hatchet_below_required_tier()
    test_ok_when_owned_hatchet_meets_required_tier()
    test_warns_when_skill_level_too_low()
    test_bank_node_never_warns()
    test_no_character_data_is_safe()
    print("all tests passed")
