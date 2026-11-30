#!/usr/bin/env python3
"""Char-export v2: per-pet looks / variation / explicit rare flag.

The 2026-11-20 game update added `looks` (keyword or UUID), `variation`
(int) and an explicit `rare` bool to each pet in the character export.
These must be captured on the normalized pet dict, and the explicit flag
must take precedence over the legacy name/export-name rare heuristic.
"""
import json
from util.character_export_util import Character


def _char(pets):
    return Character(json.dumps({"name": "T", "skills": {}, "pets": pets}))


def test_looks_variation_rare_captured():
    # Example payload from the v2 update.
    pets = [
        {"name": "Humpity Dumpity", "species": "camel", "level": 1, "xp": 22470,
         "stage": "juvenile", "looks": "dark", "variation": 2, "rare": False},
        {"name": "Chomett", "species": "reindeer", "level": 3, "xp": 0,
         "stage": "adult", "looks": "36f1246a-1725-49df-b422-e44d20359051",
         "variation": 1, "rare": False},
        {"name": "Raja Meow Meow", "species": "regal_tiger", "level": 2,
         "xp": 12641, "stage": "juvenile",
         "looks": "a365551c-45fc-4f50-ab50-74954519af3c", "variation": 0,
         "rare": True},
    ]
    by = {p["name"]: p for p in _char(pets).pets}

    camel = by["Humpity Dumpity"]
    assert camel["looks"] == "dark"
    assert camel["variation"] == 2
    assert camel["rare"] is False
    assert camel["variant"] == "normal"

    # UUID look id preserved verbatim.
    rein = by["Chomett"]
    assert rein["looks"] == "36f1246a-1725-49df-b422-e44d20359051"
    assert rein["variation"] == 1
    assert rein["rare"] is False

    tiger = by["Raja Meow Meow"]
    assert tiger["looks"] == "a365551c-45fc-4f50-ab50-74954519af3c"
    assert tiger["variation"] == 0
    assert tiger["rare"] is True
    assert tiger["variant"] == "rare"


def test_explicit_rare_overrides_heuristic():
    # Explicit rare=True wins even when the name is NOT the rare display name.
    p = _char([{"name": "Normalish", "species": "camel", "level": 1, "xp": 0,
                "stage": "adult", "rare": True}]).pets[0]
    assert p["rare"] is True and p["variant"] == "rare"

    # Explicit rare=False suppresses the heuristic even when the name matches
    # the rare display name ("Two-Hump Camel").
    p2 = _char([{"name": "Two-Hump Camel", "species": "camel", "level": 1,
                 "xp": 0, "stage": "adult", "rare": False}]).pets[0]
    assert p2["rare"] is False and p2["variant"] == "normal"


def test_old_export_without_fields_falls_back_to_heuristic():
    # No explicit rare field; name matches the rare display name -> heuristic
    # still marks it rare, and looks/variation default to None.
    p = _char([{"name": "Two-Hump Camel", "species": "camel", "level": 1,
                "xp": 0, "stage": "adult"}]).pets[0]
    assert p["rare"] is True and p["variant"] == "rare"
    assert p["looks"] is None
    assert p["variation"] is None
