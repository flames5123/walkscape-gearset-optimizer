"""Exact starting gearsets for the column-3 optimizer (FAC: exact_seed).

When the column-3 sort list has a 100% entry that the goals report can
solve exactly, run that exact solve once (no DB, nothing stored) and hand
the gearset to the normal greedy + local search as its starting point.
"""

from util.walkscape_constants import Sorting

_XP_SORTS = (Sorting.XP_PER_STEP, Sorting.TOTAL_XP_PER_STEP,
             Sorting.PRIMARY_XP, Sorting.TOTAL_XP)
_RECIPE_CHEST_SORTS = (Sorting.STEPS_PER_CHEST_RECIPE, Sorting.MATERIALS_PER_CHEST)
_CURRENCY_TARGETS = ('cat:sea_shells', 'cat:if:adventurers_guild_tokens')
_NO_SEED_TARGETS = ('raw_rewards', 'fine_item', 'primary_chest', 'collectible',
                    'cat:if:skill_chest')


def _weight(entry):
    return getattr(entry, 'weight', 100)


def pick_seed_entry(entries):
    """Return (entry, is_first) for the first 100% entry, or (None, False)."""
    for i, e in enumerate(entries or []):
        if _weight(e) >= 100:
            return e, i == 0
    return None, False


def activity_seed_plan(entry):
    """Map a sort entry to an exact solve: (kind, target) or None.

    kind: 'xp' | 'coins' | 'coins_no_chests' | 'currency' | 'finding' |
          'fine' | 'rate'."""
    if entry is None:
        return None
    sort = getattr(entry, 'sort', entry)
    if sort in _XP_SORTS:
        return ('xp', None)
    if sort is not Sorting.STEPS_PER_REWARD_ROLL:
        return None
    t = getattr(entry, 'target', None)
    if not t or not isinstance(t, str) or t in _NO_SEED_TARGETS:
        return None
    if t == 'cat:coins':
        return ('coins', None)
    if t == 'cat:coins_no_chests':
        return ('coins_no_chests', None)
    if t in _CURRENCY_TARGETS:
        return ('currency', t)
    if t.startswith('cat:if:'):
        if t.endswith('_fine'):
            return None
        return ('finding', t)
    if t.startswith('cat:'):
        return None
    if '(Fine)' in t:
        return ('fine', t)
    return ('rate', t)


def recipe_chest_name(entry, recipe):
    """Chest the recipe sort entry targets, or None when it is not a chest."""
    if entry is None or getattr(entry, 'sort', None) not in _RECIPE_CHEST_SORTS:
        return None
    t = getattr(entry, 'target', None)
    if not t or not isinstance(t, str):
        return None
    chests = []
    for d in (getattr(recipe, 'drop_table', None) or []):
        if not isinstance(d, dict):
            continue
        name = d.get('item_name', '') or ''
        ref = d.get('item_ref', '') or ''
        if ref.startswith('Container.') or 'chest' in name.lower():
            chests.append(name)
    if t == 'cat:chests':
        return chests[0] if chests else None
    return t if t in chests else None


class _FilteredCharacter:
    """Character view whose .items hides ignored items (for the exact pool)."""

    def __init__(self, character, ignored):
        self._c = character
        self._ignored = ignored

    @property
    def items(self):
        return {it: q for it, q in self._c.items.items() if it not in self._ignored}

    def __getattr__(self, name):
        return getattr(self._c, name)


def build_pool(character, ignored=None, locked=None):
    """ExactPoolCache with hidden items removed and locked gear slots pinned.
    Locked rings and tools are pinned inside the solve (see pinned())."""
    from util.exact_gearset_optimizer import ExactPoolCache
    ignored = set(ignored or ())
    src = _FilteredCharacter(character, ignored) if ignored else character
    pc = ExactPoolCache(src)
    pc.character = character  # optimize() checks identity
    for slot, item in (locked or {}).items():
        if item is None or slot in ('pet', 'consumable'):
            continue
        if slot in ('ring1', 'ring2') or slot.startswith('tool'):
            continue
        pc.by_slot[slot] = [item]
    rings = [locked.get('ring1'), locked.get('ring2')] if locked else []
    if all(r is not None for r in rings) and rings:
        pc.by_slot['ring'] = rings
    return pc


class pinned:
    """Pin locked rings/tools inside every exact solve run in this block."""

    def __init__(self, locked):
        self.locked = {s: i for s, i in (locked or {}).items()
                       if i is not None and (s in ('ring1', 'ring2') or s.startswith('tool'))}

    def __enter__(self):
        from util.exact_gearset_optimizer import ExactGearsetOptimizer
        self._prev = getattr(ExactGearsetOptimizer, 'PINNED', None)
        ExactGearsetOptimizer.PINNED = self.locked or None
        return self

    def __exit__(self, *exc):
        from util.exact_gearset_optimizer import ExactGearsetOptimizer
        ExactGearsetOptimizer.PINNED = self._prev
        return False


def apply_locks(gearset, locked, n_tools=None):
    """Put locked items in their slots. A pinned solve returns the locked ring
    in ring1 and only the free tools in tool0.., so move those into the free
    slots first. Returns (gearset, changed)."""
    if not gearset or not locked:
        return gearset, False
    gs = dict(gearset)
    r1, r2 = locked.get('ring1'), locked.get('ring2')
    if r2 is not None and r1 is None and gs.get('ring1') is r2:
        gs['ring1'], gs['ring2'] = gs.get('ring2'), r2
    tool_locks = {s for s, i in locked.items() if s.startswith('tool') and i is not None}
    if tool_locks:
        n = n_tools or len([s for s in gs if s.startswith('tool')])
        free_tools = [gs.get(f'tool{i}') for i in range(n) if gs.get(f'tool{i}') is not None]
        free_slots = [f'tool{i}' for i in range(n) if f'tool{i}' not in tool_locks]
        for i in range(n):
            gs[f'tool{i}'] = None
        for slot, item in zip(free_slots, free_tools):
            gs[slot] = item
    changed = False
    for slot, item in locked.items():
        if gs.get(slot) is item:
            continue
        # Drop the same item from any other slot so it is not worn twice.
        for s, v in list(gs.items()):
            if s != slot and v is item:
                gs[s] = None
        gs[slot] = item
        changed = True
    return gs, changed


def solve_activity_seed(plan, activity, character, location=None, pets=None,
                        consumables=None, input_item=None, pool=None):
    """Run the goals report's exact solve for one activity. None on failure."""
    kind, target = plan
    kw = dict(skill=getattr(activity, 'primary_skill', None), location=location,
              pets=pets, consumables=consumables, input_item=input_item,
              pool_cache=pool)
    try:
        if kind == 'xp':
            from util.exact_activity_xp_optimizer import exact_xp_optimize
            return exact_xp_optimize(activity, character, **kw)
        if kind in ('coins', 'coins_no_chests'):
            from util.exact_coins_optimizer import exact_coins_optimize
            return exact_coins_optimize(activity, character,
                                        include_chests=(kind == 'coins'), **kw)
        import util.exact_target_rate_optimizer as tr
        fn = {'currency': tr.exact_currency_optimize,
              'finding': tr.exact_finding_rate_optimize,
              'fine': tr.exact_fine_rate_optimize,
              'rate': tr.exact_target_rate_optimize}[kind]
        return fn(activity, character, target, **kw)
    except Exception as e:
        print(f"[exact-seed] activity solve failed: {type(e).__name__}: {e}", flush=True)
        return None


def solve_recipe_seed(recipe, service, character, chest_name, location,
                      ignored=None, locked=None):
    """Goals report's exact recipe-chest solve with this run's pool."""
    import ui.stats_report_worker as srw
    pool = build_pool(character, ignored, locked)
    saved_pool = dict(srw._EXACT_POOL_CACHE)
    saved_front = dict(srw._RECIPE_FRONTIER_CACHE)
    try:
        srw._EXACT_POOL_CACHE[id(character)] = (character, pool)
        srw._RECIPE_FRONTIER_CACHE.clear()
        with pinned(locked):
            return srw._exact_recipe_chest_solve(recipe, service, character,
                                                 chest_name, location)
    except Exception as e:
        print(f"[exact-seed] recipe solve failed: {type(e).__name__}: {e}", flush=True)
        return None
    finally:
        srw._EXACT_POOL_CACHE.clear()
        srw._EXACT_POOL_CACHE.update(saved_pool)
        srw._RECIPE_FRONTIER_CACHE.clear()
        srw._RECIPE_FRONTIER_CACHE.update(saved_front)
