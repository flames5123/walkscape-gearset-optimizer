#!/usr/bin/env python3
"""Unit tests for the API-sourced rare-name wiring in ingest_pets_from_api
(bug 799e0a55 follow-up). The pets API now publishes rareId/rareName per pet,
replacing the earlier wiki scrape. These fields are used verbatim as our
rare_export_name / rare_name, emitted for new pets and backfilled onto
existing ones.
"""
from util.scrapers.ingest_pets_from_api import (
    rare_fields,
    rare_map_from_api,
    backfill_rare_names,
    build_pet_code,
)

# API pet shape (subset): rareId is the export slug, rareName the display name.
API_PETS = [
    {"name": "Pet Rock", "rareId": "pet_rock_rock_pet", "rareName": "Pet Rock Rock Pet",
     "egg": {"name": "Pet rock egg"}, "levels": [{"level": 1, "xp": 1000, "attributes": []}]},
    {"name": "Golden Frog", "rareId": "silver_frog", "rareName": "Silver Frog",
     "egg": {"name": "Golden frog egg"}, "levels": [{"level": 1, "xp": 1000, "attributes": []}]},
    # A pet with no rare variant has an empty/absent rareId.
    {"name": "Mystery", "rareId": "", "rareName": "",
     "egg": {"name": "Mystery egg"}, "levels": [{"level": 1, "xp": 1000, "attributes": []}]},
]


def test_rare_fields_reads_api():
    assert rare_fields(API_PETS[0]) == ("pet_rock_rock_pet", "Pet Rock Rock Pet")
    assert rare_fields(API_PETS[1]) == ("silver_frog", "Silver Frog")
    assert rare_fields(API_PETS[2]) == (None, None)  # no rareId -> not rare
    # Missing rareName falls back to a title-cased rareId.
    assert rare_fields({"rareId": "terminal_mite"}) == ("terminal_mite", "Terminal Mite")


def test_rare_map_from_api_skips_non_rare():
    m = rare_map_from_api(API_PETS)
    assert m == {
        "Pet Rock": ("pet_rock_rock_pet", "Pet Rock Rock Pet"),
        "Golden Frog": ("silver_frog", "Silver Frog"),
    }
    assert "Mystery" not in m  # empty rareId excluded


# A pets.py-shaped block WITHOUT rare fields (pre-sync state).
_STRIPPED = """class Pet:
    GOLDEN_FROG = PetLevels(
        name='Golden Frog',
        egg_name='Golden frog egg',
        species='golden_frog',
        levels={
            1: PetInfo(name='Golden Frog', level=1),
        }
    )

class Egg:
    pass

PETS_BY_RARE_EXPORT_NAME = {
    'regal_tiger': Pet.TIGER,
}
"""


def test_backfill_inserts_from_api_map():
    out, changed = backfill_rare_names(_STRIPPED, rare_map_from_api(API_PETS))
    assert changed == ["Golden Frog"]  # only pet present in the stripped file
    assert "rare_name='Silver Frog'," in out
    assert "rare_export_name='silver_frog'," in out
    assert out.index("rare_name=") < out.index("species='golden_frog'")
    assert "'silver_frog': Pet.GOLDEN_FROG," in out


def test_backfill_is_idempotent():
    once, _ = backfill_rare_names(_STRIPPED, rare_map_from_api(API_PETS))
    twice, changed = backfill_rare_names(once, rare_map_from_api(API_PETS))
    assert changed == []
    assert twice == once


def test_build_pet_code_emits_rare_from_pet_data():
    code = build_pet_code(API_PETS[0], {})
    assert "rare_name='Pet Rock Rock Pet'," in code
    assert "rare_export_name='pet_rock_rock_pet'," in code
    # No rare lines when the API gives no rareId.
    code2 = build_pet_code(API_PETS[2], {})
    assert "rare_name=" not in code2
