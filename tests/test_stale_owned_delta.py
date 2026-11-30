"""Regression tests for _restrict_to_owned_delta in the stale detector.

Bug (2026-06-16, jwbail): changing Apprentice Vest quality (Perfect<->Eternal)
flagged the Smithing-chest recipe stale and listed "Treasure Hunter Jacket" as
added/removed — even though the user only touched the vest. The jacket merely
entered/left the maximal gear pool as a dominance cascade of the vest change.

Fix: intersect the maximal-pool diff with the user's actual owned-set delta
("ran with" vs "current"): added ∩ (curr-prev), removed ∩ (prev-curr). Cascade
items aren't in the owned delta, so they drop, while both sides of the real
quality swap survive. Falls back to the full diff when there's no prior
snapshot or the owned set didn't change (non-item state change).
"""
import types
import util.walkscape_constants  # noqa: F401
from util.stats_report import stale_detector as sd
import util.stats_report.precompute.build_item_ids as bid

# id map: (slug, quality) -> id
ID_MAP = {
    ('apprentice_vest', 'eternal'): 1,
    ('apprentice_vest', 'perfect'): 2,
    ('treasure_hunter_jacket', 'normal'): 3,
    ('some_other_chest', 'normal'): 4,
    ('newly_unlocked_item', 'normal'): 5,
}


def _snap(*pairs, skills_xp=None):
    # skills_xp lets a test express a skill-up (differing xp prev->curr), which
    # _restrict_to_owned_delta treats as a real "newly-usable owned item" signal
    # in the owned-set-unchanged branch. Defaults to {} (no skill change).
    return types.SimpleNamespace(owned_items=frozenset(pairs),
                                 skills_xp=dict(skills_xp or {}))


def _patch(monkeypatch):
    monkeypatch.setattr(bid, 'get_item_id_map', lambda db=None: ID_MAP)


def test_downgrade_drops_cascade_keeps_swap(monkeypatch):
    """Eternal->Perfect: jacket (added cascade) dropped; Perfect added + Eternal
    removed both kept."""
    _patch(monkeypatch)
    prev = _snap(('apprentice_vest', 'eternal'), ('treasure_hunter_jacket', 'normal'))
    curr = _snap(('apprentice_vest', 'perfect'), ('treasure_hunter_jacket', 'normal'))
    added = frozenset({2, 3})   # Perfect + Jacket entered the pool
    removed = frozenset({1})    # Eternal left the pool
    a, r = sd._restrict_to_owned_delta(added, removed, prev, curr, db=None)
    assert a == frozenset({2}), "only the newly-owned Perfect should show as added"
    assert r == frozenset({1}), "only the un-owned Eternal should show as removed"


def test_upgrade_drops_cascade_keeps_swap(monkeypatch):
    """Perfect->Eternal: jacket (removed cascade) dropped; Eternal added +
    Perfect removed both kept."""
    _patch(monkeypatch)
    prev = _snap(('apprentice_vest', 'perfect'), ('treasure_hunter_jacket', 'normal'))
    curr = _snap(('apprentice_vest', 'eternal'), ('treasure_hunter_jacket', 'normal'))
    added = frozenset({1})       # Eternal entered the pool
    removed = frozenset({2, 3})  # Perfect + Jacket left the pool
    a, r = sd._restrict_to_owned_delta(added, removed, prev, curr, db=None)
    assert a == frozenset({1})
    assert r == frozenset({2})


def test_unown_drops_added_cascade(monkeypatch):
    """Selling item A may let C re-enter the pool; only the un-owned A is shown."""
    _patch(monkeypatch)
    prev = _snap(('apprentice_vest', 'eternal'), ('some_other_chest', 'normal'))
    curr = _snap(('some_other_chest', 'normal'))           # sold the vest
    added = frozenset({4})   # some_other_chest re-entered (cascade) — already owned
    removed = frozenset({1})  # vest un-owned
    a, r = sd._restrict_to_owned_delta(added, removed, prev, curr, db=None)
    assert a == frozenset(), "C re-entering is a cascade, not an owned addition"
    assert r == frozenset({1})


def test_no_prev_snapshot_passes_through(monkeypatch):
    _patch(monkeypatch)
    curr = _snap(('apprentice_vest', 'eternal'))
    added = frozenset({1, 3})
    removed = frozenset({2})
    a, r = sd._restrict_to_owned_delta(added, removed, None, curr, db=None)
    assert a == frozenset({1, 3}) and r == frozenset({2})


def test_owned_unchanged_passes_through(monkeypatch):
    """Owned set identical but a SKILL-UP grew the pool (a skill level unlocked
    an already-owned item): the growth must pass through. _restrict_to_owned_delta
    treats a skills_xp change as a genuine "newly-usable owned item" signal, so it
    does NOT suppress the diff in this case."""
    _patch(monkeypatch)
    prev = _snap(('apprentice_vest', 'eternal'), ('newly_unlocked_item', 'normal'),
                 skills_xp={'mining': 1_000})
    curr = _snap(('apprentice_vest', 'eternal'), ('newly_unlocked_item', 'normal'),
                 skills_xp={'mining': 500_000})  # leveled up since last run
    added = frozenset({5})   # newly_unlocked_item entered the pool after the skill-up
    removed = frozenset()
    a, r = sd._restrict_to_owned_delta(added, removed, prev, curr, db=None)
    assert a == frozenset({5}), "pool growth from a skill-up must pass through"
    assert r == frozenset()


def test_owned_unchanged_non_skill_change_suppressed(monkeypatch):
    """Owned set identical AND no skill-up (e.g. a custom-stat toggle shifted the
    maximal pool): the cascade is suppressed to empty. The metric_inputs_hash and
    newly_unlocked signals re-flag any row a custom stat actually affects, so
    surfacing the raw pool shift here would only produce bogus added/removed lists
    (report 2026-07-31: toggling "Repaired the Bank" flagged 368 rows)."""
    _patch(monkeypatch)
    prev = _snap(('apprentice_vest', 'eternal'), skills_xp={'mining': 500_000})
    curr = _snap(('apprentice_vest', 'eternal'), skills_xp={'mining': 500_000})
    a, r = sd._restrict_to_owned_delta(frozenset({5}), frozenset(), prev, curr, db=None)
    assert a == frozenset() and r == frozenset()
