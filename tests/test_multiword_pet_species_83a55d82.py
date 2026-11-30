"""Regression test for bug 83a55d82: multi-word pet species (Golden Frog,
Pet Rock) were silently dropped from the optimizer pet pool and the slot
popups.

Root cause: ``PETS_BY_NAME`` is keyed by DISPLAY NAME (title-case with spaces,
e.g. ``'Golden Frog'``), but call sites resolved a snake_case species id with a
bare ``str.capitalize()`` (``'golden_frog'`` -> ``'Golden_frog'``), which only
matches single-word species. The Golden Frog and Pet Rock therefore never
entered the pet candidate pool, were never scored during optimization, never
showed in the "only show items with applicable stats" pet popup, and their
abilities never surfaced — even though equipping them (a different, gear/export
code path) produced correct stats.

Fix: resolve species through ``util.pet_lookup.resolve_pet_levels`` everywhere.
"""

from util.pet_lookup import resolve_pet_levels, pet_display_name


def test_pet_display_name_normalizes_multiword_species():
    assert pet_display_name('golden_frog') == 'Golden Frog'
    assert pet_display_name('Golden_frog') == 'Golden Frog'   # legacy capitalize() output
    assert pet_display_name('pet_rock') == 'Pet Rock'
    assert pet_display_name('camel') == 'Camel'
    assert pet_display_name('Golden Frog') == 'Golden Frog'   # idempotent on a display name


def test_resolve_pet_levels_handles_multiword_and_singleword():
    # Multi-word species — the ones the capitalize() bug dropped.
    for species in ('golden_frog', 'Golden_frog', 'Golden Frog', 'pet_rock', 'Pet_rock', 'Pet Rock'):
        pl = resolve_pet_levels(species)
        assert pl is not None, f"{species!r} failed to resolve"
    assert resolve_pet_levels('golden_frog').name == 'Golden Frog'
    assert resolve_pet_levels('pet_rock').name == 'Pet Rock'
    # Single-word species must still resolve (no regression).
    assert resolve_pet_levels('camel').name == 'Camel'
    assert resolve_pet_levels('gecko').name == 'Gecko'
    # Junk / empty resolves to None rather than raising.
    assert resolve_pet_levels('') is None
    assert resolve_pet_levels(None) is None
    assert resolve_pet_levels('not_a_pet') is None


def test_owned_pet_pool_includes_multiword_species():
    """The optimizer's owned-pet pool builder must include Golden Frog and
    Pet Rock when the character owns them at a real level."""
    from ui.optimize_worker import _build_pet_items_from_character_config

    character_config = {
        'pets': [
            {'species': 'camel', 'level': 3},
            {'species': 'golden_frog', 'level': 4},
            {'species': 'pet_rock', 'level': 1},
            {'species': 'gecko', 'level': 4},
        ]
    }
    pets = _build_pet_items_from_character_config(character_config, {})
    names = {getattr(p, 'name', None) for p in pets}
    assert 'Golden Frog' in names, f"Golden Frog missing from pet pool: {names}"
    assert 'Pet Rock' in names, f"Pet Rock missing from pet pool: {names}"
    # Sanity: single-word pets still present.
    assert 'Camel' in names and 'Gecko' in names
