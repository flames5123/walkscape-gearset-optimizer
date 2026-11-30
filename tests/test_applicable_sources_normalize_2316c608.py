"""Regression tests for the "(!) badge never clears for a collectible" bug
(prod report 2316c608, 2026-06-22).

Bug: after running "fastest new items for collectible", the stale (!) badge
refused to disappear even after resetting and rerunning the category.

Root cause: the new_items ownership comparison normalized item names with TWO
different transforms.

  * stats_report_worker (write side) used ``_normalize_item_id`` — lowercases,
    drops apostrophes (' and U+2019), maps space / hyphen / slash to '_', and
    collapses repeated underscores.
  * applicable_sources / state_snapshot (read / enumerate side) used a weaker
    inline transform: ``.lower().replace(' ', '_').replace("'", '')`` — which
    kept hyphens, slashes, unicode apostrophes and double underscores.

For the collectible ``'99-year-old wine'`` the worker produced
``'99_year_old_wine'`` (matched the owned collectible -> built NO job -> wrote
NO result row) while the enumerator produced ``'99-year-old_wine'`` (no match
-> treated unowned -> emitted the activity's new_items/collectibles scope as
applicable). The scope was therefore applicable with no result row, so
``detect_stale_scopes`` flagged it REASON_NEWLY_UNLOCKED on every check and the
(!) never cleared.

Fix: both sides now route through the single canonical
``util.stats_report.normalize.normalize_item_id``. These tests pin the two
normalizers together and assert the specific stuck collectible clears.
"""
import types

import util.walkscape_constants  # noqa: F401
from util.stats_report import applicable_sources as A
from util.stats_report.normalize import normalize_item_id
from util.stats_report.state_snapshot import CharacterStateSnapshot
from ui.stats_report_worker import _normalize_item_id


def _drop(name, ref):
    return types.SimpleNamespace(item_name=name, item_ref=ref)


# -- 1. worker and shared normalizer are the SAME implementation --------------

def test_worker_normalizer_delegates_to_canonical():
    """The worker's _normalize_item_id must produce identical output to the
    shared canonical normalizer for every shape that previously diverged."""
    samples = [
        "99-year-old wine",          # hyphens (the report's collectible)
        "Adventurer's enamel pin",   # ascii apostrophe
        "Adventurer\u2019s pin",     # unicode apostrophe
        "Letter from A. A.",         # periods + spaces
        "north/south compass",       # slash
        "double  space  name",       # repeated spaces -> repeated underscores
        "Old copper ring",
    ]
    for s in samples:
        assert _normalize_item_id(s) == normalize_item_id(s), s


def test_canonical_normalizer_handles_hyphen():
    """The exact transform that was wrong before: hyphens become underscores."""
    assert normalize_item_id("99-year-old wine") == "99_year_old_wine"


# -- 2. state_snapshot builds the owned set with the canonical normalizer -----

def test_from_char_config_normalizes_hyphenated_collectible():
    snap = CharacterStateSnapshot.from_char_config(
        {"collectibles": ["99-year-old wine"]}, {}
    )
    assert "99_year_old_wine" in snap.owned_collectibles
    # The old weak transform would have stored '99-year-old_wine'.
    assert "99-year-old_wine" not in snap.owned_collectibles


# -- 3. the enumerator no longer surfaces an owned hyphenated collectible -----

def test_owned_hyphenated_collectible_not_surfaced():
    """The crux of report 2316c608: an owned collectible whose name contains a
    hyphen must NOT surface as a new 'collectibles' kind."""
    state = types.SimpleNamespace(
        owned_items=frozenset(),
        hidden_items=frozenset(),
        owned_pets=frozenset(),
        owned_collectibles=frozenset({"99_year_old_wine"}),
    )
    drops = [_drop("99-year-old wine", "Collectible.99_YEAR_OLD_WINE")]
    assert A._kinds_with_unowned_drops(drops, state) == set()


def test_unowned_hyphenated_collectible_still_surfaces():
    """A hyphenated collectible the user does NOT own must still surface."""
    state = types.SimpleNamespace(
        owned_items=frozenset(),
        hidden_items=frozenset(),
        owned_pets=frozenset(),
        owned_collectibles=frozenset({"some_other_thing"}),
    )
    drops = [_drop("99-year-old wine", "Collectible.99_YEAR_OLD_WINE")]
    assert A._kinds_with_unowned_drops(drops, state) == {"collectibles"}


# -- 4. end-to-end: owned set built from char_config matches the drop ---------

def test_end_to_end_owned_collectible_clears_via_from_char_config():
    """Build the owned set the way production does (from char_config) and
    confirm the hyphenated collectible's drop is suppressed -- i.e. the scope
    will not ghost as newly_unlocked."""
    snap = CharacterStateSnapshot.from_char_config(
        {"collectibles": ["99-year-old wine"]}, {}
    )
    drops = [_drop("99-year-old wine", "Collectible.99_YEAR_OLD_WINE")]
    assert A._kinds_with_unowned_drops(drops, snap) == set()
