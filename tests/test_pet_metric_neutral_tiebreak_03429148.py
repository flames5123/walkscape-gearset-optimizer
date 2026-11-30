"""Regression tests for bug 03429148 — pet selection on a metric-neutral tie.

User report: "something is odd with the pet selection when there isn't a good
obvious decision. It often picks Camel (presumably for the inventory boost)
whereas I'd expect Pixie for the chest find to be ranked higher."

Root cause: the greedy pet selector in ``get_greedy_initial_solution`` keeps the
FIRST pet it enumerates whenever candidates tie on the optimized metric
(``Sorting.is_better`` returns False on an exact tie). When the optimization
target is unaffected by the pet slot (e.g. minimizing steps/fine-item, which
neither Camel's +inventory_space nor Pixie's +chest_finding/+find_collectibles
changes), the tie was broken purely by enumeration order — so Camel won.

Fix: on an exact metric tie, break it with ``metric_neutral_utility``, which
scores a pet by its genuinely useful stats (work_efficiency, chest_finding,
find_*, double_*, bonus_xp, step reductions, …) while ignoring
``inventory_space`` (classified TIER_3 "tiebreaker-only" by
util/dumb_upgrade_pass.py — it never affects any metric).

These tests exercise the helper directly with the Camel-vs-Pixie stat blocks
from the real catalog (owned at level 3 in the reporter's snapshot), in a
non-desert location (witched_woods) where Camel's desert-scoped WE/steps do
not apply — so Camel contributes only +inventory_space.
"""

from util.optimization_utils import metric_neutral_utility


# Base gearset stats common to both candidates (the non-pet slots are identical
# when the greedy loop swaps only the pet). The absolute-score comparison is
# valid because this shared base cancels out.
_BASE = {
    'work_efficiency': 40.0,
    'fine_material_finding': 12.0,
    'steps_add': 0.0,
}


def _with(pet_stats):
    merged = dict(_BASE)
    for k, v in pet_stats.items():
        merged[k] = merged.get(k, 0.0) + v
    return merged


# Camel L3 (non-desert): only its global +inventory_space applies.
CAMEL_L3_APPLICABLE = {'inventory_space': 3.0}

# Pixie L3: global work_efficiency +3, chest_finding +3, find_collectibles +20.
PIXIE_L3 = {'work_efficiency': 3.0, 'chest_finding': 3.0, 'find_collectibles': 20.0}


def test_pixie_outscores_camel_on_metric_neutral_tie():
    """The core report: Pixie (chest_finding/find_collectibles/WE) must rank
    strictly above Camel (inventory_space only)."""
    camel = metric_neutral_utility(_with(CAMEL_L3_APPLICABLE))
    pixie = metric_neutral_utility(_with(PIXIE_L3))
    assert pixie > camel


def test_inventory_space_is_ignored():
    """+inventory_space contributes ZERO usefulness — a pet whose only edge is
    inventory_space ties an empty pet slot, never beating a useful pet."""
    empty = metric_neutral_utility(dict(_BASE))
    camel = metric_neutral_utility(_with(CAMEL_L3_APPLICABLE))
    assert camel == empty


def test_chest_finding_beats_inventory_space_head_to_head():
    """Directly encodes the user's statement: chest finding is more useful than
    inventory+."""
    inv = metric_neutral_utility({'inventory_space': 5.0})
    chest = metric_neutral_utility({'chest_finding': 1.0})
    assert chest > inv
    assert inv == 0.0


def test_step_reductions_count_as_positive_utility():
    """steps_add / steps_percent are lower-is-better, so a step *reduction*
    must increase usefulness (not decrease it)."""
    none = metric_neutral_utility({})
    reduces = metric_neutral_utility({'steps_add': -1.0})
    adds = metric_neutral_utility({'steps_add': 1.0})
    assert reduces > none > adds


def test_non_numeric_and_empty_inputs_are_safe():
    assert metric_neutral_utility(None) == 0.0
    assert metric_neutral_utility({}) == 0.0
    assert metric_neutral_utility({'chest_finding': 3.0, 'note': 'x'}) == 3.0


# ---------------------------------------------------------------------------
# Local-search stat-tiebreak key ordering (the ACTUAL fix site).
#
# The greedy selector picked Pixie correctly, but local_search_refine's
# stat-value tiebreak then swapped Pixie -> Camel: _effective_stat_count
# counted Camel's +inventory_space as a bonus while treating Pixie's
# chest_finding/find_collectibles as "metric-captured" (0 bonus). The fix
# ranks candidates by a (metric_neutral_utility, inventory_bonus) tuple so
# useful latent stats dominate and inventory_space only breaks a utility tie.
# ---------------------------------------------------------------------------

def _tiebreak_key(total_stats, inventory_bonus):
    """Mirror of the tuple key used in local_search_refine's stat tiebreak."""
    return (metric_neutral_utility(total_stats), inventory_bonus)


def test_tiebreak_key_prefers_find_stats_over_inventory():
    """Pixie gearset (find stats, inventory_bonus 0) must outrank a Camel
    gearset (inventory_space only, inventory_bonus 1) — reproducing the
    Pixie->Camel swap the local-search tiebreak used to make."""
    pixie_key = _tiebreak_key(_with(PIXIE_L3), 0)
    camel_key = _tiebreak_key(_with(CAMEL_L3_APPLICABLE), 1)
    assert pixie_key > camel_key


def test_tiebreak_key_uses_inventory_only_to_break_utility_ties():
    """When two candidates tie on useful utility, the inventory bonus still
    breaks the tie (preserves the old 'grab +inventory_space when nothing
    else differs' behavior)."""
    base_stats = dict(_BASE)
    with_inv = _tiebreak_key(base_stats, 1)
    without_inv = _tiebreak_key(base_stats, 0)
    assert with_inv > without_inv
