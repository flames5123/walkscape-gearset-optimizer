"""
Dumb stat-dominance post-pass for gearset optimizers.

Runs once after local-search refinement finishes. For each slot, looks for an
owned candidate item that is STRICTLY BETTER than the currently-equipped item
on a fixed whitelist of "always relevant" stats, while also preserving
every other stat the current item had (FMF, QO, find_*, inventory_space,
custom stats, etc.).

Why this exists
---------------
If the user doesn't configure a secondary optimization target (e.g. chests,
item-finding) that happens to be the differentiator between two items, the
normal optimizer can legitimately pick the weaker one because the
differentiator isn't in its objective. Real-world example (bug db0613d9):
user has both golden and clay skydisc; optimizer picks clay skydisc because
chest_finding wasn't a configured objective, even though golden skydisc has
strictly-better stats across the board.

This pass is DELIBERATELY dumb — it looks only at raw item stats, not
metrics or simulated performance. Two rules must both hold for a swap:

  (a) "Not worse" on EVERY stat the current item has, across ALL stat
      keys — including stats excluded from the "trigger" whitelist like
      fine_material_finding, quality_outcome, find_collectibles, etc.
      Sign-aware: `steps_add` and `steps_percent` are LOWER-is-better
      (they add to step count). Everything else is higher-is-better.

  (b) "Strictly better" on at least one stat from the trigger whitelist
      (tier 1 ∪ tier 2, plus NMC for crafting). FMF, QO, find_*, etc.
      never trigger a swap by themselves — per user spec "no FMF".

Whitelist and priority
----------------------
TIER 1 (core throughput — top priority for tiebreaker):
    work_efficiency, double_action, double_rewards

TIER 2 (the stats the user named explicitly):
    bonus_xp_percent, bonus_xp_add, steps_add, steps_percent,
    chest_finding, item_finding (+ any ItemFindingCategory.* variants),
    no_materials_consumed  (crafting only — pass `include_nmc=True`)

TIER 3 (tiebreaker-only for "strict better" trigger; STILL blocks if
dropped):
    inventory_space

Sign semantics
--------------
LOWER_IS_BETTER_STATS = {steps_add, steps_percent}

  Example: steps_add=0 (current) vs steps_add=+2 (candidate) → candidate
  WORSE (adds 2 more steps per action). Do not swap.
  Example: steps_add=0 (current) vs steps_add=-3 (candidate) → candidate
  BETTER (3 fewer steps per action). Swap if nothing else is lost.

Rules in full
-------------
A candidate K replaces current C iff ALL of:
    1. K.slot matches C.slot (or fits the same gearset key)
    2. K is unlocked for the character
    3. K.keywords ⊇ C.keywords   (preserves set-piece contributions and
       activity keyword requirements — "frisbee" etc.)
    4. For every stat S across the UNION of K's and C's stats:
         if S in LOWER_IS_BETTER_STATS: K[S] ≤ C[S]
         else:                          K[S] ≥ C[S]
       No stat anywhere is allowed to get worse — this is the "EVERYTHING
       is better, not a single stat can be different" rule.
    5. At least one stat in tier 1 ∪ tier 2 is strictly better
       (or, for an EMPTY current slot, at least one tier-3 stat).
    6. Any "specific item name" requirement the current item satisfies is
       also satisfied by K (handled via required_item_names set).

Lexicographic tiebreaker for picking among multiple dominating candidates:
    WE → DA → DR → XP% → XPBonus → Steps+ (lower-is-better) → Steps%
    (lower-is-better) → Chest% → IF (item_finding) → ItemFindingCategory.*
    → NMC → inventory_space → name → uuid (final deterministic fallbacks).

Per-swap logging (when verbose=True, default) prints:
    [slot] BeforeName  ->  AfterName
      triggered by: stat: before -> after, ...
      other stat changes: stat*: before -> after, ...  (* = lower-is-better)

so the engineer can verify exactly why each swap fired.
"""

from typing import Optional, Tuple

# ============================================================================
# Stat priority
# ============================================================================

# Tier 1: core throughput stats that always matter
TIER_1_STATS = (
    'work_efficiency',
    'double_action',
    'double_rewards',
)

# Tier 2: user-listed stats (non-FMF, non-QO)
TIER_2_STATS_COMMON = (
    'bonus_xp_percent',
    'bonus_xp_add',
    'steps_add',
    'steps_percent',
    'chest_finding',
    'item_finding',
)

# Tier 3: tiebreaker-only
TIER_3_STATS = (
    'inventory_space',
)

# ItemFindingCategory.* stats are treated as "item_finding" (same tier-2 bucket)
_IF_CATEGORY_PREFIX = 'ItemFindingCategory.'

# Stats where LOWER values are BETTER (they add to the step count per action).
# Everything else in WalkScape is higher-is-better.
#   steps_add:      added flat to steps/action. positive = more steps = worse.
#   steps_percent:  multiplied (1 + steps_percent) into steps/action. >0 = more
#                   steps = worse; <0 (e.g. -0.05) = 5% fewer steps = better.
LOWER_IS_BETTER_STATS = {
    'steps_add',
    'steps_percent',
}

# Keywords that are purely cosmetic / categorization and NEVER provide a
# functional bonus, a set-piece threshold, or an activity requirement. Losing
# one of these must NOT block an otherwise strict stat upgrade.
#
# Bug ff0483f0 (ring domination): 'Fingerpick' carries keywords
# ['Ring', 'Mining']; a strictly-better plain ring like 'Gold ruby ring' only
# has ['Ring']. The keyword-containment rule (`cur_keywords ⊆ cand_keywords`)
# then refused EVERY ring upgrade because the candidate "dropped" the cosmetic
# 'Mining' skill tag — even though that tag confers nothing. The same class of
# bug affected achievement-reward rings ('Shiny ring', 'Fine pearl ring')
# whose 'Achievement reward' tag blocked upgrades.
#
# These are skill-category tags + cosmetic tags. Genuinely functional keywords
# (set-piece names, 'Light source', 'Magnetic', activity requirements like
# 'Pickaxe'/'Frisbee') are NOT here and are still enforced via the containment
# rule (required_keywords + active set-piece counts).
COSMETIC_KEYWORDS = {
    'ring',
    'achievement reward',
    # Skill-category tags (WalkScape's 12 skills) — these categorize a piece of
    # gear by theme, they are not functional keyword requirements.
    'agility', 'carpentry', 'cooking', 'crafting', 'fishing', 'foraging',
    'hunting', 'mining', 'smithing', 'tailoring', 'trinketry', 'woodcutting',
    # Broader skill-group / role category tags (also cosmetic themeing).
    'gathering', 'utility',
}


def _is_worse(cand_v: float, cur_v: float, stat: str) -> bool:
    """Return True if candidate's value for `stat` is worse than current's,
    respecting sign semantics (lower-is-better for steps_add/steps_percent)."""
    if stat in LOWER_IS_BETTER_STATS:
        return cand_v > cur_v
    return cand_v < cur_v


def _is_strictly_better(cand_v: float, cur_v: float, stat: str) -> bool:
    """Return True if candidate's value for `stat` is strictly better than
    current's, respecting sign semantics."""
    if stat in LOWER_IS_BETTER_STATS:
        return cand_v < cur_v
    return cand_v > cur_v


def _get_compare_stat_keys(include_nmc: bool, item_stats_union: set) -> Tuple[tuple, tuple, tuple]:
    """
    Return (tier1, tier2, tier3) stat-key tuples for this pass.

    tier2 is extended with any ItemFindingCategory.* keys that appear on
    either the current item or any candidate, plus optionally
    no_materials_consumed (for crafting).
    """
    tier1 = TIER_1_STATS
    tier2 = list(TIER_2_STATS_COMMON)
    # Add any ItemFindingCategory.* keys present on the items being compared
    for k in sorted(item_stats_union):
        if k.startswith(_IF_CATEGORY_PREFIX):
            tier2.append(k)
    if include_nmc:
        tier2.append('no_materials_consumed')
    return tier1, tuple(tier2), TIER_3_STATS


# ============================================================================
# Item stat extraction
# ============================================================================

def _get_item_stats(item, skill: str, location, character, set_piece_counts: Optional[dict]) -> dict:
    """
    Get an item's stats for a (skill, location) pair, using the provided
    set_piece_counts so gated set bonuses are applied consistently across
    the current item and candidate comparison.

    Returns {} if the item has no get_stats_for_skill method (e.g., non-gear
    placeholders) or the stats would be unavailable.
    """
    if item is None:
        return {}
    if not hasattr(item, 'get_stats_for_skill'):
        return {}
    try:
        return item.get_stats_for_skill(
            skill,
            location=location,
            character=character,
            set_piece_counts=set_piece_counts,
        ) or {}
    except Exception:
        return {}


def _item_name_lower(item) -> str:
    if item is None:
        return ''
    n = getattr(item, 'name', '') or ''
    return n.lower()


def _is_unlocked(item, character) -> bool:
    """Check unlock status the same way the main optimizer does."""
    if item is None:
        return True
    if hasattr(item, 'is_unlocked'):
        try:
            if not item.is_unlocked(character, ignore_gear_requirements=True):
                return False
        except TypeError:
            # Some implementations don't accept the kwarg
            try:
                if not item.is_unlocked(character):
                    return False
            except Exception:
                return True
        except Exception:
            return True
    # Generic items with requirements list
    if hasattr(item, 'requirements') and isinstance(item.requirements, list):
        for req in item.requirements:
            if isinstance(req, dict) and req.get('type') == 'skill':
                req_skill = (req.get('skill') or '').lower()
                req_level = int(req.get('level', 0))
                if req_skill and req_level > 0:
                    get_level = getattr(character, 'get_skill_level', None)
                    char_level = get_level(req_skill) if get_level else 0
                    if char_level < req_level:
                        return False
    return True


# ============================================================================
# Set-piece preservation
# ============================================================================

def _compute_set_piece_counts(gearset: dict) -> dict:
    """
    Count unique items per (lowercase) keyword across the entire gearset.
    Matches the logic in util.gearset_utils._calculate_set_piece_counts_from_items.
    """
    sets: dict = {}
    seen_per_set: dict = {}
    for item in gearset.values():
        if item is None:
            continue
        if not hasattr(item, 'keywords') or not item.keywords:
            continue
        uuid = getattr(item, 'uuid', None)
        if uuid is None:
            # Fall back to id() for items without uuid (consumables etc.)
            uuid = id(item)
        for kw in item.keywords:
            kw_lower = str(kw).lower()
            if kw_lower not in seen_per_set:
                seen_per_set[kw_lower] = set()
            seen_per_set[kw_lower].add(uuid)
    for kw, uuids in seen_per_set.items():
        sets[kw] = len(uuids)
    return sets


# ============================================================================
# Dominance check
# ============================================================================

def _dominates(cand_stats: dict, cur_stats: dict, tier1: tuple, tier2: tuple,
               tier3: tuple, allow_tier3_strict: bool,
               irrelevant_stats: Optional[set] = None,
               _whitelist_set: Optional[frozenset] = None,
               _tier3_set: Optional[frozenset] = None) -> Tuple[bool, list, list]:
    """
    Return (is_dominant, strict_better_keys, tier3_strict_keys) where:
        is_dominant: True if cand strictly dominates cur.
        strict_better_keys: list of tier-1/tier-2 stats where cand is
            strictly better than cur (for logging).
        tier3_strict_keys: list of tier-3 stats where cand is strictly
            better (only populated when allow_tier3_strict=True; for
            logging of empty-slot fills).

    Dominance rules (per user spec "EVERYTHING must be better, not a
    single stat can be different"):

        1. "Not worse" on EVERY stat the current item has, AND every stat
           the candidate has — across ALL stat keys (FMF, QO, find_*,
           ItemFindingCategory.*, etc.), NOT just the tier-1/tier-2
           whitelist. This is the core "no trade-offs" rule. Uses
           sign-aware comparison: for `steps_add` and `steps_percent`,
           LOWER is better; for everything else, higher is better.

           EXCEPTION: stats listed in `irrelevant_stats` are ignored in
           BOTH the "not worse" and the "strictly better" checks. The
           travel optimizer uses this to mark stats like
           fine_material_finding as fully ignored — losing FMF should
           not block a chest_finding upgrade on travel routes (bug
           0c92a9e8: 2x Silver sun stone ring (FMF=2) won over 2x Gold
           sun stone ring (chest_finding=5) because every gold candidate
           dropped the silver's FMF).

        2. "Strictly better" on at least one stat from the whitelist
           (tier1 ∪ tier2 — including any `ItemFindingCategory.*` keys
           seen on either item; NMC for crafting). FMF, QO, find_*
           cannot TRIGGER a swap by themselves — they just can't be
           dropped (unless listed as irrelevant).

        3. EXCEPTION for empty current slot: tier-3 (inventory_space)
           strict-better also qualifies as a swap trigger so we can fill
           empty slots with a +inventory_space item.

    Returns False if any stat anywhere is worse (excluding irrelevant
    stats), or if no whitelist stat (or tier-3 when allowed) is strictly
    better.
    """
    whitelist = _whitelist_set if _whitelist_set is not None else (frozenset(tier1) | frozenset(tier2))
    t3_set = _tier3_set if _tier3_set is not None else frozenset(tier3)
    lower_is_better = LOWER_IS_BETTER_STATS

    strict_better_whitelist: list = []
    tier3_strict: list = []

    # "Not worse" check: iterate the UNION of stats on both items (the
    # current item's, then the candidate's extras). Any stat the current
    # item has that the candidate drops counts as "worse". Any stat the
    # candidate has that was missing on current counts as "candidate adds
    # something" (not worse, possibly strictly better if the stat is a
    # dominance trigger).
    for k, raw_cur in cur_stats.items():
        # Stats marked as irrelevant for this skill are skipped entirely:
        # losing them doesn't block a swap, and gaining them doesn't trigger
        # one. Travel routes pass FMF/find_collectibles here so chest_finding
        # upgrades aren't blocked by an existing item that happened to have
        # FMF on it (bug 0c92a9e8).
        if irrelevant_stats and k in irrelevant_stats:
            continue
        cur_v = raw_cur or 0.0
        cand_v = cand_stats.get(k, 0.0) or 0.0
        if cur_v == cand_v:
            continue
        if (cand_v > cur_v) if k in lower_is_better else (cand_v < cur_v):
            return False, [], []  # candidate dropped or lowered a stat
        # Candidate is strictly better on this stat. Record whether it's
        # a trigger stat (tier 1/2 whitelist) or a tier-3/other-category
        # improvement.
        if k in whitelist:
            strict_better_whitelist.append(k)
        elif k in t3_set:
            tier3_strict.append(k)
        # Other stats (FMF, QO, find_*) that are better on candidate
        # don't count as swap triggers by themselves (per user spec "no
        # FMF") — they're just a nice bonus.

    for k, raw_cand in cand_stats.items():
        if k in cur_stats:
            continue
        if irrelevant_stats and k in irrelevant_stats:
            continue
        cand_v = raw_cand or 0.0
        if cand_v == 0.0:
            continue
        if (cand_v > 0.0) if k in lower_is_better else (cand_v < 0.0):
            return False, [], []
        if k in whitelist:
            strict_better_whitelist.append(k)
        elif k in t3_set:
            tier3_strict.append(k)

    if strict_better_whitelist:
        return True, strict_better_whitelist, tier3_strict
    if allow_tier3_strict and tier3_strict:
        return True, strict_better_whitelist, tier3_strict
    return False, [], []


def _tiebreak_key(stats: dict, item, tier1: tuple, tier2: tuple, tier3: tuple) -> tuple:
    """
    Lexicographic comparison key: higher tier-1 stats first, then tier-2,
    then tier-3, then deterministic (name, uuid) so ties are stable.
    Returns a tuple suitable for `max(..., key=_tiebreak_key)`.

    Sign-aware: for LOWER_IS_BETTER_STATS (steps_add, steps_percent) we
    negate the value so `max()` picks the candidate with the lowest
    (best) value.
    """
    def _orient(stat: str, value: float) -> float:
        return -value if stat in LOWER_IS_BETTER_STATS else value

    vals = []
    for k in tier1:
        vals.append(_orient(k, stats.get(k, 0.0) or 0.0))
    for k in tier2:
        vals.append(_orient(k, stats.get(k, 0.0) or 0.0))
    for k in tier3:
        vals.append(_orient(k, stats.get(k, 0.0) or 0.0))
    # Final deterministic breakers
    name = _item_name_lower(item)
    uuid = str(getattr(item, 'uuid', '') or '')
    return tuple(vals) + (name, uuid)


# ============================================================================
# Public entry point
# ============================================================================

def _copy_key(item):
    """Identifies copies of an item, or None without a uuid. The qualities of a
    crafted item share a uuid, so the name is part of it."""
    uuid = getattr(item, 'uuid', None)
    return (uuid, getattr(item, 'name', None)) if uuid else None


class DumbUpgradeCache:
    """Reusable per-character inventory, keyword, unlock, and fixed-stat cache
    for repeated calls to apply_dumb_stat_upgrade on the same character (e.g.
    across jobs in a goals report). Never caches set-gated or custom-resolved
    item stats across calls, since those can depend on the gearset."""

    def __init__(self, character):
        self.character = character
        self.owned_qty = {}  # _copy_key -> copies owned
        self.items_by_raw_slot = {}
        items_iter = getattr(character, 'items', None)
        if items_iter is not None:
            for inv_item, qty in items_iter.items():
                if qty is None or qty <= 0:
                    continue
                key = _copy_key(inv_item)
                if key:
                    self.owned_qty[key] = self.owned_qty.get(key, 0) + qty
                inv_slot = getattr(inv_item, 'slot', None)
                if inv_slot is not None:
                    self.items_by_raw_slot.setdefault(inv_slot, []).append(inv_item)
        self.unlocked = {}
        self.slot_pools = {}
        self.kw_cache = {}
        self.tool_kw_cache = {}
        self.fixed_stats_by_ctx = {}  # (skill, loc_key) -> (location, {id(item): stats})

    def fixed_stats(self, skill, location):
        """{id(item): stats} for items whose stats don't depend on the gearset."""
        loc_key = location if (location is None or isinstance(location, str)) else id(location)
        entry = self.fixed_stats_by_ctx.get((skill, loc_key))
        if entry is not None and (entry[0] is location or entry[0] == location):
            return entry[1]
        stats = {}
        self.fixed_stats_by_ctx[(skill, loc_key)] = (location, stats)
        return stats

    def keywords(self, item):
        if item is None:
            return frozenset()
        iid = id(item)
        hit = self.kw_cache.get(iid)
        if hit is None:
            kws = getattr(item, 'keywords', None) or ()
            hit = frozenset(str(k).lower() for k in kws)
            self.kw_cache[iid] = hit
        return hit

    def tool_conflict_info(self, item):
        iid = id(item)
        hit = self.tool_kw_cache.get(iid)
        if hit is None:
            from util.walkscape_constants import EXCLUDED_TOOL_KEYWORDS, BANNED_KEYWORD_GROUPS
            banned = self.keywords(item) - EXCLUDED_TOOL_KEYWORDS
            gmask = 0
            for gi, grp in enumerate(BANNED_KEYWORD_GROUPS):
                if banned & grp:
                    gmask |= (1 << gi)
            hit = (getattr(item, 'uuid', None), banned, gmask)
            self.tool_kw_cache[iid] = hit
        return hit

    def unlocked_pool(self, slot_name):
        """The character's unlocked items that fit slot_name."""
        items_by_raw_slot = self.items_by_raw_slot
        if slot_name in ('ring1', 'ring2'):
            pool_key = 'ring'
            raw_slots = ('ring', 'ring1', 'ring2')
        elif slot_name in ('tool1', 'tool2', 'tool3', 'tool4', 'tool5', 'tools'):
            pool_key = ('tool', slot_name) if slot_name in items_by_raw_slot else 'tools'
            raw_slots = ('tool', 'tools', slot_name) if slot_name not in ('tool', 'tools') else ('tool', 'tools')
        else:
            pool_key = slot_name
            raw_slots = (slot_name,)
        pool = self.slot_pools.get(pool_key)
        if pool is not None:
            return pool
        pool = []
        unlocked = self.unlocked
        for rs in raw_slots:
            raw_items = items_by_raw_slot.get(rs)
            if not raw_items:
                continue
            for it in raw_items:
                iid = id(it)
                ok = unlocked.get(iid)
                if ok is None:
                    ok = unlocked[iid] = _is_unlocked(it, self.character)
                if ok:
                    pool.append(it)
        self.slot_pools[pool_key] = pool
        return pool


def apply_dumb_stat_upgrade(
    gearset: dict,
    character,
    skill: str,
    location=None,
    *,
    include_nmc: bool = False,
    required_keywords: Optional[set] = None,
    required_item_names: Optional[set] = None,
    locked_slots: Optional[set] = None,
    skip_empty_slot_fill: bool = False,
    irrelevant_stats: Optional[set] = None,
    pet_candidates: Optional[list] = None,
    allow_occupied_tier3_swap: bool = False,
    verbose: bool = True,
    pass_cache: Optional[DumbUpgradeCache] = None,
) -> dict:
    """
    Run a single-pass "dumb" stat-dominance upgrade over the gearset.

    Args:
        gearset: dict {slot_name: item or None} — the finalized gearset from
            the optimizer. NOT mutated; a new dict is returned.
        character: Character object with .items inventory and unlock state.
        skill: Skill string (e.g. "agility", "hunting", "carpentry").
        location: LocationInfo / string / None — used when computing item stats.
        include_nmc: Pass True for crafting; adds no_materials_consumed to the
            dominance check.
        required_keywords: Keywords the gearset must still provide (e.g.
            activity requirements like "frisbee"). If the current item
            uniquely supplies such a keyword, the candidate must also
            supply it — this is covered automatically by the
            "candidate keywords ⊇ current keywords" rule for the swapped
            slot, but extra requirements are honored by ensuring removal
            doesn't drop below these required keywords.
        required_item_names: Lowercase item names that the activity/service
            explicitly requires by name. If the current item's name is in
            this set, the swap is blocked (unless the candidate has the
            same name, which would mean swapping a duplicate — skipped).
        locked_slots: Slots the user has pinned; never swap these.
        skip_empty_slot_fill: When True, never swap an item into a currently
            empty slot. Used by the travel optimizer where the greedy phase
            has already considered (and rejected) every candidate against an
            "empty" baseline using the actual primary metric — a candidate
            with secondary stats only (e.g. chest_finding) shouldn't be
            re-introduced by the dumb pass since it doesn't strictly
            improve travel steps. Bug b1e44232: long GDTE route had ring1
            correctly Stepring, ring2 left empty, then dumb pass swapped
            empty -> Gold sun stone ring (Eternal) "triggered by
            chest_finding 0 -> 0.06" — a useless ring on a non-light route.
        irrelevant_stats: Optional set of stat keys that are fully ignored
            in dominance comparisons — they neither block a swap (when
            dropped) nor trigger one (when gained). Travel callers pass
            {fine_material_finding, find_collectibles} so chest_finding
            upgrades aren't blocked by FMF the current item happened to
            have. Bug 0c92a9e8: 2x Silver sun stone ring (FMF=2) won
            over 2x Gold sun stone ring (chest_finding=5) because every
            gold candidate dropped the silver's FMF, blocking the swap.
        pet_candidates: Optional list of owned PetInfo objects (the pet
            pool the optimizer used). When provided and the gearset's
            'pet' slot is EMPTY, the pass fills it with a never-worse pet
            (same dominance rule as gear empty-fills, inventory_space
            allowed to trigger). A currently-occupied pet slot is never
            touched. Sourced separately because pets are not in
            character.items.
        allow_occupied_tier3_swap: When True, a tier-3 (inventory_space)
            strict improvement can trigger a swap on an OCCUPIED slot, not
            just fill an empty one — but only after the never-worse check
            passes on every other stat, so the swap is always a strict Pareto
            improvement. Goals-report callers (activity / recipe / stats
            worker) opt in so a strictly-dominant inventory/FMF ring (e.g. the
            Collection ring) displaces an otherwise-equal owned ring
            (bug feaa0b46). Travel leaves this False so inventory_space stays
            last-ditch on routes (bugs b1e44232 / 0c92a9e8).
        verbose: Print swap decisions.

    Returns:
        A new gearset dict with any upgrades applied.
    """
    if not gearset:
        return gearset

    required_keywords = {k.lower() for k in (required_keywords or set())}
    required_item_names = {n.lower() for n in (required_item_names or set())}
    locked_slots = set(locked_slots or set())
    irrelevant_stats = set(irrelevant_stats or set())

    result = dict(gearset)

    # Snapshot set_piece counts of the incoming gearset. We use these when
    # computing stats for both current item and candidates so the comparison
    # is apples-to-apples. The keyword-containment rule below ensures any
    # candidate whose keywords ⊇ current's keywords only INCREASES the
    # real set-piece bonuses post-swap, never decreases them, so comparing
    # under the pre-swap counts is safe (conservative).
    set_piece_counts = _compute_set_piece_counts(result)

    swaps = []

    from util.gearset_utils import item_stats_are_static, has_set_piece_gate

    cache = (pass_cache if pass_cache is not None and pass_cache.character is character
             else DumbUpgradeCache(character))
    owned_qty = cache.owned_qty
    _fixed_stats_cache = cache.fixed_stats(skill, location)
    _get_kws = cache.keywords
    _get_tool_conflict_info = cache.tool_conflict_info
    _unlocked_pool_for_slot = cache.unlocked_pool

    # Stats that can read set_piece_counts are cached apart and dropped
    # whenever a swap changes the set pieces.
    _set_stats_cache = {}

    def _cached_item_stats(item):
        if item is None:
            return {}
        iid = id(item)
        hit = _fixed_stats_cache.get(iid)
        if hit is not None:
            return hit
        hit = _set_stats_cache.get(iid)
        if hit is not None:
            return hit
        st = _get_item_stats(item, skill, location, character, set_piece_counts)
        if item_stats_are_static(item) and not has_set_piece_gate(item):
            _fixed_stats_cache[iid] = st
        else:
            _set_stats_cache[iid] = st
        return st

    # Iterate slots in a stable order for deterministic output.
    for slot in sorted(result.keys()):
        if slot in locked_slots:
            continue
        current_item = result.get(slot)

        # Skip filling empty slots when the caller requested it (travel
        # optimizer). Greedy has already considered every candidate against
        # an "empty" baseline using the actual primary metric; if it left
        # this slot empty, no candidate strictly improves the metric and
        # the dumb pass should not second-guess that.
        if skip_empty_slot_fill and current_item is None:
            continue

        # Skip the consumable slot — consumables don't follow standard stat
        # semantics (they're not "gear" in the swapping sense). The regular
        # optimizer handles consumable selection directly.
        if slot == 'consumable':
            continue

        # Pet slot: the exact optimizer scores pets on the metric only, so a
        # metric-neutral pet (e.g. Reindeer's global +inventory_space on a
        # crafting recipe) ties on the metric — the optimizer may leave the
        # slot EMPTY or pick an arbitrary metric-neutral pet (e.g. Camel +1
        # inventory) over a strictly-better one (Reindeer +3). Handle BOTH:
        #   • empty slot  -> fill with the best never-worse pet from the pool.
        #   • occupied slot -> UPGRADE to a never-worse pet that is strictly
        #     better on a trigger stat (inventory_space counts, tier-3).
        # The never-worse dominance rule keeps this safe: a candidate that
        # LOWERS any stat for this skill (e.g. dropping a Camel's desert
        # work_efficiency, or a Tortoise's agility WE penalty) is rejected, so
        # an occupied pet is only ever replaced by a genuine free upgrade.
        # Pets carry no keywords and their level effects are fully captured by
        # get_stats_for_skill, so the comparison at the current level is exact.
        # (Bug: reindeer +3 inventory not filled for crafting, and camel +1
        # chosen over reindeer +3; Thread 2026-07-29.)
        if slot == 'pet':
            if (skip_empty_slot_fill and current_item is None) or not pet_candidates:
                continue
            _cur_pet_stats = (_cached_item_stats(current_item)
                              if current_item is not None else {})
            _cur_pet_name = _item_name_lower(current_item) if current_item is not None else ''
            _pet_cache = {}
            _pet_union = set(_cur_pet_stats.keys())
            for _pet in pet_candidates:
                _ps = _cached_item_stats(_pet)
                _pet_cache[id(_pet)] = _ps
                _pet_union.update(_ps.keys())
            if not _pet_union:
                continue
            _pt1, _pt2, _pt3 = _get_compare_stat_keys(include_nmc, _pet_union)
            _pwl = frozenset(_pt1) | frozenset(_pt2)
            _pt3s = frozenset(_pt3)
            _pet_dom = []
            for _pet in pet_candidates:
                # Never compare the pet already in-slot against itself.
                if current_item is not None and (
                        _pet is current_item
                        or (_cur_pet_name and _item_name_lower(_pet) == _cur_pet_name)):
                    continue
                _ps = _pet_cache[id(_pet)]
                if not _ps:
                    continue
                # allow_tier3_strict=True so a higher-inventory pet can trigger
                # the fill/upgrade even against an occupied slot.
                _isd, _sk, _t3 = _dominates(
                    _ps, _cur_pet_stats, _pt1, _pt2, _pt3, True,
                    irrelevant_stats=irrelevant_stats,
                    _whitelist_set=_pwl, _tier3_set=_pt3s)
                if _isd:
                    _pet_dom.append((_pet, _ps, _sk, _t3))
            if not _pet_dom:
                continue
            _pw = max(_pet_dom,
                      key=lambda t: _tiebreak_key(t[1], t[0], _pt1, _pt2, _pt3))
            result[slot] = _pw[0]
            swaps.append((slot, current_item, _pw[0], _cur_pet_stats, _pw[1], _pw[2], _pw[3]))
            continue

        # Block swapping a current item that matches a specific-item-name
        # requirement (unless we'd keep the same name, which is a duplicate
        # and thus skipped anyway)
        if current_item is not None:
            cur_name = _item_name_lower(current_item)
            if cur_name in required_item_names:
                continue

        slot_pool = _unlocked_pool_for_slot(slot)
        if not slot_pool:
            continue
        # Don't consider the current item itself, or a different instance
        # with the same UUID — that's the same underlying item (wasted work,
        # but also avoids "upgrading" to a duplicate).
        current_uuid = getattr(current_item, 'uuid', None) if current_item is not None else None
        if current_item is None:
            candidates = slot_pool
        elif current_uuid is not None:
            candidates = [it for it in slot_pool
                          if it is not current_item and getattr(it, 'uuid', None) != current_uuid]
        else:
            candidates = [it for it in slot_pool if it is not current_item]
        if not candidates:
            continue

        # Compute current item's stats once
        cur_stats = _cached_item_stats(current_item)
        # Special handling: if current_item is None, we still check the rule
        # but there's no keyword containment to enforce (nothing to preserve).
        cur_keywords = _get_kws(current_item)
        req_func_kws = cur_keywords - COSMETIC_KEYWORDS

        is_tool_slot = slot.startswith('tool')
        other_tool_uuids = None
        other_tool_banned_kws = None
        other_tool_banned_groups = 0
        if is_tool_slot:
            other_tool_uuids = set()
            other_tool_banned_kws = set()
            for other_slot, other_item in result.items():
                if other_slot == slot or other_item is None or not other_slot.startswith('tool'):
                    continue
                ou, ob, og = _get_tool_conflict_info(other_item)
                if ou:
                    other_tool_uuids.add(ou)
                if ob:
                    other_tool_banned_kws.update(ob)
                other_tool_banned_groups |= og

        is_ring_slot = slot in ('ring1', 'ring2')
        other_ring_key = None
        if is_ring_slot:
            other_ring_slot = 'ring2' if slot == 'ring1' else 'ring1'
            other_ring = result.get(other_ring_slot)
            if other_ring is not None:
                other_ring_key = _copy_key(other_ring)

        log_rings = verbose and is_ring_slot
        # Per-candidate rejection reasons, for diagnostic logging. Keyed by a
        # human-readable candidate name so a surviving pick (e.g. a
        # stat-dominated Fingerpick that should have been upgraded) can be
        # explained from the logs.
        rejections = [] if log_rings else None

        eligible = []
        # Build the union of stat keys across current + candidates so we can
        # determine which ItemFindingCategory.* keys to include in the
        # dominance check.
        stats_union = set(cur_stats.keys())
        for cand in candidates:
            # Keyword containment: a candidate must still supply every keyword
            # the current item supplies, EXCEPT purely cosmetic / categorization
            # tags (COSMETIC_KEYWORDS: 'Ring', 'Achievement reward', skill tags
            # like 'Mining'). Dropping a cosmetic tag confers no loss and must
            # NOT block a strict stat upgrade (bug ff0483f0: Fingerpick's
            # ['Ring','Mining'] keywords blocked every plain-ring upgrade because
            # the candidate lacked the cosmetic 'Mining' tag). Functional
            # keywords — set-piece names, 'Light source', 'Magnetic', activity
            # requirements like 'Frisbee'/'Pickaxe' — are still enforced so we
            # never silently drop a real bonus or requirement.
            if req_func_kws:
                cand_kws = _get_kws(cand)
                if not req_func_kws.issubset(cand_kws):
                    if log_rings:
                        dropped = req_func_kws - cand_kws
                        cand_name = _item_name_lower(cand) or getattr(cand, 'name', '?')
                        rejections.append((cand_name, f"missing functional keyword(s): {sorted(dropped)}"))
                    continue

            # Tool-slot uniqueness: reject candidates that would duplicate
            # an item already equipped in another tool slot (same UUID) or
            # clash on a non-categorization keyword like "Sickle", "Pickaxe",
            # "Hatchet", or a banned-group fishing-tool variant. The main
            # optimizer validates this during greedy/local-search, but the
            # dumb pass walks slots independently and could otherwise swap
            # in a second Hydrilium sickle on tool3 when tool1 already has
            # one (bug 51edce1a).
            if is_tool_slot:
                cu, cb, cg = _get_tool_conflict_info(cand)
                if ((cu and cu in other_tool_uuids)
                        or (cb and not cb.isdisjoint(other_tool_banned_kws))
                        or (cg & other_tool_banned_groups)):
                    continue

            # Ring-slot ownership: reject ring candidates that would require
            # more copies than the player owns (bug 3437535e: user owns 1
            # Simple ring, dumb pass put it in ring1 AND ring2).
            if is_ring_slot:
                key = _copy_key(cand)
                if key:
                    total_after = 2 if key == other_ring_key else 1
                    if total_after > owned_qty.get(key, 0):
                        if log_rings:
                            cand_name = _item_name_lower(cand) or getattr(cand, 'name', '?')
                            rejections.append((cand_name, "not enough copies owned for both ring slots"))
                        continue

            cs = _cached_item_stats(cand)
            eligible.append((cand, cs))
            if cs:
                stats_union.update(cs.keys())

        if not eligible:
            if log_rings:
                _cur_name = current_item.name if current_item is not None else '(empty)'
                print(f"  [dumb-pass][{slot}] current={_cur_name} stats={ {k: round(v, 4) for k, v in cur_stats.items()} } "
                      f"candidates={len(candidates)} dominating=0")
                for _rn, _rr in rejections:
                    print(f"    ✗ {_rn}: {_rr}")
            continue

        tier1, tier2, tier3 = _get_compare_stat_keys(include_nmc, stats_union)
        whitelist_set = frozenset(tier1) | frozenset(tier2)
        tier3_set = frozenset(tier3)

        # Allow tier3 (inventory_space) to contribute "strictly greater" when
        # the current slot is empty (fill it) OR — for callers that opt in via
        # allow_occupied_tier3_swap — when the slot is occupied but the
        # candidate is never-worse on EVERY other stat. Because _dominates only
        # returns True after the never-worse check passes on all stats, a
        # tier3-triggered swap on an occupied slot is always a strict Pareto
        # improvement (more inventory_space, nothing lost) — the same reasoning
        # the pet branch above uses unconditionally.
        #
        # Bug feaa0b46: for a collectible target the Collection ring
        # (find_collectibles + chest_finding equal to an owned Gold jade ring,
        # PLUS fine_material_finding + inventory_space) could not displace the
        # occupied Gold jade ring because its only edges (FMF, inventory_space)
        # are non-trigger stats — so the goals report kept a strictly-dominated
        # ring. Travel keeps the old empty-only behavior (it never opts in), so
        # inventory_space stays "last-ditch" on routes (bugs b1e44232/0c92a9e8).
        allow_tier3_strict = (current_item is None) or allow_occupied_tier3_swap

        dominating = []  # list of (candidate, cand_stats, strict_keys, t3_strict_keys)
        for cand, cs in eligible:
            is_dom, strict_keys, t3_strict = _dominates(
                cs, cur_stats, tier1, tier2, tier3, allow_tier3_strict,
                irrelevant_stats=irrelevant_stats,
                _whitelist_set=whitelist_set, _tier3_set=tier3_set,
            )
            if not is_dom:
                if log_rings:
                    cand_name = _item_name_lower(cand) or getattr(cand, 'name', '?')
                    rejections.append((cand_name, "does not strictly dominate current"))
                continue

            dominating.append((cand, cs, strict_keys, t3_strict))

        # Diagnostic logging for ring slots (where the Fingerpick-vs-Gold-ruby
        # domination bug lives). Prints the current item, every candidate that
        # was considered, and why each was rejected — so a surviving pick can
        # be explained directly from the worker log.
        if log_rings:
            _cur_name = current_item.name if current_item is not None else '(empty)'
            print(f"  [dumb-pass][{slot}] current={_cur_name} stats={ {k: round(v, 4) for k, v in cur_stats.items()} } "
                  f"candidates={len(candidates)} dominating={len(dominating)}")
            for _dc, _dcs, _dsk, _ in dominating:
                print(f"    ✓ dominates: {getattr(_dc, 'name', '?')} (better on {_dsk}) stats={ {k: round(v, 4) for k, v in _dcs.items()} }")
            for _rn, _rr in rejections:
                print(f"    ✗ {_rn}: {_rr}")

        if not dominating:
            continue

        # Pick the lexicographically best candidate
        winner = max(
            dominating,
            key=lambda tup: _tiebreak_key(tup[1], tup[0], tier1, tier2, tier3),
        )
        winner_cand, winner_stats, winner_strict, winner_t3_strict = winner

        result[slot] = winner_cand
        swaps.append((slot, current_item, winner_cand, cur_stats, winner_stats,
                      winner_strict, winner_t3_strict))

        # Refresh set_piece_counts since keywords may have changed. This
        # lets a later slot's comparison see up-to-date counts. (We stay
        # conservative via the keyword-containment rule either way, but
        # fresh counts make the picked winners' advertised stats accurate
        # for any follow-up logging.)
        new_set_piece_counts = _compute_set_piece_counts(result)
        if new_set_piece_counts != set_piece_counts:
            set_piece_counts = new_set_piece_counts
            _set_stats_cache.clear()

    if verbose and swaps:
        print(f"\n{'='*70}")
        print(f"DUMB STAT-DOMINANCE UPGRADE PASS — {len(swaps)} swap(s)")
        print(f"{'='*70}")
        for slot, before, after, cur_stats, cand_stats, strict_keys, t3_strict in swaps:
            b = before.name if before is not None else '(empty)'
            a = after.name if after is not None else '(empty)'
            print(f"  [{slot}] {b}  ->  {a}")
            # Show the stats that triggered the swap and any changed stats
            # across the whole item, so the engineer can verify correctness.
            triggers = strict_keys + t3_strict
            if triggers:
                parts = []
                for k in triggers:
                    cv = cur_stats.get(k, 0.0) or 0.0
                    nv = cand_stats.get(k, 0.0) or 0.0
                    parts.append(f"{k}: {cv:g} -> {nv:g}")
                print(f"    triggered by: {', '.join(parts)}")
            # List every other stat that differs, for auditability. Marks
            # lower-is-better stats with an asterisk so it's clear why
            # "higher" can be a regression.
            diff_parts = []
            for k in sorted(set(cur_stats.keys()) | set(cand_stats.keys())):
                if k in triggers:
                    continue
                cv = cur_stats.get(k, 0.0) or 0.0
                nv = cand_stats.get(k, 0.0) or 0.0
                if cv == nv:
                    continue
                marker = '*' if k in LOWER_IS_BETTER_STATS else ''
                diff_parts.append(f"{k}{marker}: {cv:g} -> {nv:g}")
            if diff_parts:
                print(f"    other stat changes: {', '.join(diff_parts)}")

    return result
