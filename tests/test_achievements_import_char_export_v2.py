#!/usr/bin/env python3
"""Char-export v2: achievements array import + imported-status helper.

The 2026-11-20 update added an `achievements` array to the character export
(per-achievement id/difficulty/progress/finished/claimed/unlocked_at). The
Character parses and stores it; build_imported_achievement_status maps it to
the per-id status the /api/achievements/progress endpoint surfaces so the
achievements page can mark finished achievements complete authoritatively.
"""
import json
from util.character_export_util import (
    Character,
    build_imported_achievement_status,
)


def test_character_parses_achievements_array():
    export = {"name": "T", "skills": {}, "achievements": [
        {"id": "hells_kitchen", "difficulty": "normal", "progress": 1.0,
         "finished": True, "claimed": True,
         "unlocked_at": "2025-06-11T06:24:00.000Z"},
        {"id": "wow.", "difficulty": "hard", "progress": 0.82,
         "finished": False, "claimed": False},
    ]}
    c = Character(json.dumps(export))
    assert len(c.achievements) == 2
    assert c.achievements[0]["id"] == "hells_kitchen"
    assert c.achievements[1]["finished"] is False


def test_character_without_achievements_defaults_empty():
    c = Character(json.dumps({"name": "T", "skills": {}}))
    assert c.achievements == []


def test_build_imported_status_maps_fields():
    arr = [
        {"id": "hells_kitchen", "difficulty": "normal", "progress": 1.0,
         "finished": True, "claimed": True,
         "unlocked_at": "2025-06-11T06:24:00.000Z"},
        {"id": "wow.", "difficulty": "hard", "progress": 0.82,
         "finished": False, "claimed": False},
        {"difficulty": "easy", "finished": True},  # no id -> skipped
        "not-a-dict",                               # skipped
    ]
    m = build_imported_achievement_status(arr)
    assert set(m.keys()) == {"hells_kitchen", "wow."}

    hk = m["hells_kitchen"]
    assert hk["finished"] is True
    assert hk["claimed"] is True
    assert hk["progress"] == 1.0
    assert hk["unlocked_at"] == "2025-06-11T06:24:00.000Z"

    wow = m["wow."]
    assert wow["finished"] is False
    assert wow["claimed"] is False
    assert wow["progress"] == 0.82
    assert wow["unlocked_at"] is None


def test_build_imported_status_handles_none_and_empty():
    assert build_imported_achievement_status(None) == {}
    assert build_imported_achievement_status([]) == {}
