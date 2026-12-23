"""Fastest Craft — backend optimization core (.kiro/specs/fastest-craft/).

Phase 2 of the Fastest Craft feature: for each craftable item selected via the
goals-report pills, build its crafting tree and report the fewest total
steps/craft at every quality (Normal→Eternal) × material variant
(normal / all-fine), reusing the EXACT crafting-tree optimizer.

This module is intentionally self-contained (no FastAPI/DB imports at module
load) so it is cheap to unit-test. The FAC-gated HTTP route (Phase 0 helper
`_require_fastest_craft_goals`) and the `fastest_craft_results` storage
(Phase 3) wire into `run_fastest_craft` separately.

Key facts it relies on (proven in tests/test_crafting_tree_*_parity*.py):
  * a sub-node's gearset is ancestor-independent, so each subtree is reusable;
  * only the BASE/root node changes with target quality, so per item we do
    6 separate base-node solves per material variant (12 total), and the
    fewer-steps variant is chosen PER QUALITY (fine eases higher qualities).

Phase 2.1 (this commit): pill→item enumeration (pure, unit-tested) + the
orchestrator that drives build_crafting_tree + optimize_tree_exact per
(item, variant, quality). Phase 2.2 layers in reuse of stored goals-report
sub-results (so a shared subtree is solved once); Phase 3 adds persistence.
"""
from __future__ import annotations

import re
from typing import Dict, List, Optional, Set

QUALITIES = ["Normal", "Good", "Great", "Excellent", "Perfect", "Eternal"]
VARIANTS = ["normal", "fine"]

# ── crafted-category mapping ────────────────────────────────────────────────
# Mirrors ui/catalog.py::_get_crafted_by_keyword (the Column-1 "Crafted (by
# keyword)" section the pills derive from). Kept in sync by hand; the catalog's
# copies are method-locals so they can't be imported directly. If the catalog
# mapping changes, update here too (see tests/test_fastest_craft_enumerate.py,
# which pins parity against the catalog's live categories).
CRAFTED_KEYWORD_TO_CATEGORY = {
    'amulet': 'Amulets',
    'chisel': 'Chisels',
    'diving gear': 'Diving Gear',
    'advanced diving gear': 'Diving Gear',
    'expert diving gear': 'Diving Gear',
    'fishing tool': 'Fishing Tools',
    'fishing net': 'Fishing Tools',
    'fishing rod': 'Fishing Tools',
    'fishing spear': 'Fishing Tools',
    'hammer': 'Hammers',
    'hatchet': 'Hatchets',
    'hunting bow': 'Hunting Bows',
    'needle': 'Needles',
    'pan': 'Pans',
    'pickaxe': 'Pickaxes',
    'ring': 'Rings',
    'saw': 'Saws',
    'shield': 'Shields',
    'sickle': 'Sickles',
    'toolbox': 'Toolboxes',
    'weapon': 'Weapons',
    'wrench': 'Wrenches',
}

# Slot-based categories (apply regardless of keyword). "Pant Slots → legs",
# "Chest Slots → chest", gloves → hands (spec R3 uses the slot icon for these).
CRAFTED_SLOT_TO_CATEGORY = {
    'chest': 'Chests',
    'legs': 'Pants',
    'hands': 'Gloves',
}

MISC_CATEGORY = 'Misc. Crafted'


def _is_crafted_item(item) -> bool:
    """A crafted (quality-bearing) equipment Item has NORMAL + GOOD quality
    attributes — the same test ui/catalog.py uses to populate the Crafted
    section."""
    return bool(item is not None and hasattr(item, 'NORMAL') and hasattr(item, 'GOOD'))


def crafted_categories_for_item(item) -> Set[str]:
    """Classify a crafted Item into its pill category set.

    Byte-for-byte the same precedence as ui/catalog.py::_get_crafted_by_keyword:
      1. keyword exact-match, else whole-word match against the keyword map;
      2. slot-based (chest/legs/hands);
      3. crafted neck-slot with no keyword match → Amulets;
      4. nothing matched → Misc. Crafted.
    """
    keywords = getattr(item, 'keywords', []) or []
    slot = (getattr(item, 'slot', '') or '')
    matched: Set[str] = set()
    for keyword in keywords:
        kw_lower = str(keyword).lower()
        if kw_lower in CRAFTED_KEYWORD_TO_CATEGORY:
            matched.add(CRAFTED_KEYWORD_TO_CATEGORY[kw_lower])
        else:
            for cat_key, cat_name in CRAFTED_KEYWORD_TO_CATEGORY.items():
                if re.search(r'\b' + re.escape(cat_key) + r'\b', kw_lower):
                    matched.add(cat_name)
                    break
    if slot in CRAFTED_SLOT_TO_CATEGORY:
        matched.add(CRAFTED_SLOT_TO_CATEGORY[slot])
    if not matched and slot == 'neck':
        matched = {'Amulets'}
    if not matched:
        matched = {MISC_CATEGORY}
    return matched


def all_crafted_categories(recipes_by_name=None) -> Set[str]:
    """Every keyword/slot category label that at least one craftable gear or
    tool item maps to."""
    cats: Set[str] = set()
    for row in enumerate_craftable_items(None, recipes_by_name):
        if row['group'] in (GROUP_GEAR, GROUP_TOOLS):
            cats |= set(row['categories'])
    return cats


# ── grouped chip taxonomy (Gear / Tools / Consumables / Materials) ──────────
GROUP_GEAR = 'gear'
GROUP_TOOLS = 'tools'
GROUP_CONSUMABLES = 'cons'
GROUP_MATERIALS = 'mat'

TAXONOMY_GROUPS = [
    {'key': GROUP_GEAR, 'label': 'Gear', 'color': '#5B8BD9',
     'icon': '/assets/icons/keywords/proper_gear.svg'},
    {'key': GROUP_TOOLS, 'label': 'Tools', 'color': '#D9A55B',
     'icon': '/assets/icons/keywords/tool.svg'},
    {'key': GROUP_CONSUMABLES, 'label': 'Consumables', 'color': '#66bb6a',
     'icon': '/assets/icons/text/sprite_20_icons/tab_consumables.svg'},
    {'key': GROUP_MATERIALS, 'label': 'Materials', 'color': '#ff9800',
     'icon': '/assets/icons/text/sprite_20_icons/tab_materials.svg'},
]

NEUTRAL_CHIP_COLOR = 'var(--text-secondary)'

CRAFTED_CATEGORY_META = {
    'Amulets':       ('keywords/amulet.svg', '#b06fd6'),
    'Chisels':       ('keywords/chisel.svg', '#9aa4b2'),
    'Diving Gear':   ('keywords/diving_gear.svg', '#4fc3f7'),
    'Fishing Tools': ('keywords/fishing_tool.svg', '#4fc3f7'),
    'Hammers':       ('keywords/smithing_hammer.svg', '#D9A55B'),
    'Hatchets':      ('keywords/hatchet.svg', '#8b5e3c'),
    'Hunting Bows':  ('keywords/hunting_bow.svg', '#a0522d'),
    'Needles':       ('keywords/needle.svg', '#8bbf5b'),
    'Pans':          ('keywords/cooking_pan.svg', '#ff9800'),
    'Pickaxes':      ('keywords/pickaxe.svg', '#7a8b99'),
    'Rings':         ('keywords/ring.svg', '#e0457c'),
    'Saws':          ('keywords/saw.svg', '#a1887f'),
    'Shields':       ('keywords/shield.svg', '#5B8BD9'),
    'Sickles':       ('keywords/sickle.svg', '#66bb6a'),
    'Toolboxes':     ('keywords/toolbox.svg', '#D9A55B'),
    'Weapons':       ('keywords/weapon.svg', '#e8734f'),
    'Wrenches':      ('keywords/wrench.svg', '#7a8b99'),
    'Chests':        ('slots/chest.svg', '#5B8BD9'),
    'Pants':         ('slots/legs.svg', '#8bbf5b'),
    'Gloves':        ('slots/hands.svg', '#D9A55B'),
    MISC_CATEGORY:   ('attributes/double_rewards.svg', '#9aa4b2'),
}

CONSUMABLE_TRAVEL = 'Traveling'
CONSUMABLE_GLOBAL = 'Global'
CONSUMABLE_AQUATIC = 'Aquatic'
CONSUMABLE_MEMOSPHERE = 'Memosphere'
_CONSUMABLE_SPECIAL_META = {
    CONSUMABLE_TRAVEL: ('travel', 'Travel', 'text/sprite_20_icons/tools_maps.svg', '#00BCD4'),
    CONSUMABLE_GLOBAL: ('global', 'Global', 'text/sprite_20_icons/tools_global.svg', '#9aa4b2'),
    # Non-skill consumable affinities (own tabs) use their keyword icon — mirrors
    # the frontend SKILL_META. Without these the 'Aquatic' / 'Memosphere' chips
    # in Steps-per-Recipe rendered with no icon (skill-icon fallback misses them).
    CONSUMABLE_AQUATIC: ('aquatic', 'Aquatic', 'keywords/aquatic.svg', '#5BD1E6'),
    CONSUMABLE_MEMOSPHERE: ('memosphere', 'Memosphere', 'keywords/memosphere.svg', '#C9A0DC'),
}
_SKILL_COLORS = {
    'agility': '#F05FBE', 'carpentry': '#F18C62', 'cooking': '#F0AD5F',
    'crafting': '#E9487C', 'fishing': '#60DAEF', 'foraging': '#ABD3A1',
    'hunting': '#FEA255', 'mining': '#8CA4D4', 'smithing': '#E2A6A6',
    'tailoring': '#AAF2FE', 'trinketry': '#FEE0AC', 'woodcutting': '#5EF06B',
}

MATERIAL_GROUP_META = {
    'bar':          ('keywords/bar.svg', '#b0bec5'),
    'plank':        ('keywords/plank.svg', '#a1887f'),
    'gem':          ('keywords/gem.svg', '#e0457c'),
    'leather':      ('keywords/leather.svg', '#c9a06a'),
    'fabric':       ('keywords/fabric.svg', '#b06fd6'),
    'ingredient':   ('keywords/ingredient.svg', '#ff9800'),
    'hunting_trap': ('keywords/hunting_trap.svg', '#a0522d'),
    'hunting_net':  ('keywords/hunting_net.svg', '#8bbf5b'),
    'ectoplasm':    ('items/materials/ectoplasm.svg', '#7ad0a0'),
    'other':        ('attributes/double_rewards.svg', '#9aa4b2'),
}


def _slugify(label: str) -> str:
    return re.sub(r'[^a-z0-9]+', '_', str(label).lower()).strip('_')


def chip_id(group: str, label_or_slug: str) -> str:
    """Prefixed selection identity, e.g. 'gear:misc_crafted' / 'mat:bar'."""
    return f"{group}:{_slugify(label_or_slug)}"


def _icon_url(rel: Optional[str]) -> str:
    return f"/assets/icons/{rel}" if rel else ''


def _crafted_chip(group: str, label: str) -> Dict:
    icon, color = CRAFTED_CATEGORY_META.get(label, (None, NEUTRAL_CHIP_COLOR))
    return {'id': chip_id(group, label), 'label': label,
            'icon': _icon_url(icon), 'color': color}


def _consumable_chip(tab: str) -> Dict:
    special = _CONSUMABLE_SPECIAL_META.get(tab)
    if special:
        slug, label, icon, color = special
        return {'id': chip_id(GROUP_CONSUMABLES, slug), 'label': label,
                'icon': _icon_url(icon), 'color': color}
    skill = tab.lower()
    return {'id': chip_id(GROUP_CONSUMABLES, skill), 'label': tab,
            'icon': (_icon_url(f'text/skill_icons/{skill}.svg')
                     if skill in _SKILL_COLORS else ''),
            'color': _SKILL_COLORS.get(skill, NEUTRAL_CHIP_COLOR)}


def _material_chip(slug: str, label: str) -> Dict:
    icon, color = MATERIAL_GROUP_META.get(slug, (None, NEUTRAL_CHIP_COLOR))
    return {'id': chip_id(GROUP_MATERIALS, slug), 'label': label,
            'icon': _icon_url(icon), 'color': color}


def _classify_output(ref: str, obj) -> Optional[tuple]:
    """(group, [chip dicts]) for a craftable recipe output, or None when the
    output isn't in any Fastest Craft group.

    Gear/Tools: quality-bearing crafted Items split on slot == 'tools', chips
    from crafted_categories_for_item. Consumables: the owned-items consumable
    tabs (ui.catalog.consumable_skill_tabs). Materials: the goals-report
    target_items classifier."""
    if ref.startswith('Item.'):
        if not _is_crafted_item(obj):
            return None
        group = GROUP_TOOLS if getattr(obj, 'slot', '') == 'tools' else GROUP_GEAR
        return group, [_crafted_chip(group, c)
                       for c in sorted(crafted_categories_for_item(obj))]
    if ref.startswith('Consumable.'):
        if not hasattr(obj, '_stats'):
            return None
        from ui.catalog import consumable_skill_tabs
        return GROUP_CONSUMABLES, [_consumable_chip(t)
                                   for t in consumable_skill_tabs(obj)]
    if ref.startswith('Material.'):
        from util.stats_report.target_items import classify_item
        hit = classify_item(getattr(obj, 'name', ''), ref,
                            list(getattr(obj, 'keywords', None) or []))
        if not hit:
            return None
        slug, label = hit
        return GROUP_MATERIALS, [_material_chip(slug, label)]
    return None


_TRAILING_CHIP_RANK = {
    chip_id(GROUP_GEAR, MISC_CATEGORY): 1,
    chip_id(GROUP_TOOLS, MISC_CATEGORY): 1,
    chip_id(GROUP_CONSUMABLES, 'travel'): 1,
    chip_id(GROUP_CONSUMABLES, 'global'): 2,
    chip_id(GROUP_MATERIALS, 'other'): 1,
}


def _chip_sort_key(chip: Dict):
    """Alphabetical, with catch-all chips (Misc. Crafted, Travel, Global,
    Other) trailing."""
    return (_TRAILING_CHIP_RANK.get(chip['id'], 0), chip['label'].lower())


_TAXONOMY_CACHE: Optional[Dict] = None


def fastest_craft_taxonomy(recipes_by_name=None) -> Dict:
    """The grouped chip universe for the Fastest Craft sub-filter:
        {'groups': [{key, label, icon, color, chips: [{id, label, icon, color}]}]}
    in Gear, Tools, Consumables, Materials order. A chip is listed only when at
    least one craftable output maps to it, so e.g. Misc. Crafted appears under
    both Gear and Tools while Wrenches appears under Tools only.

    User-independent (derived from static game data), so the default-arg result
    is cached module-level — it is embedded in /api/feature-flags to avoid a
    second round-trip + the 'Loading craftable categories…' flash."""
    global _TAXONOMY_CACHE
    if recipes_by_name is None and _TAXONOMY_CACHE is not None:
        return _TAXONOMY_CACHE
    chips_by_group: Dict[str, Dict[str, Dict]] = {g['key']: {} for g in TAXONOMY_GROUPS}
    for row in enumerate_craftable_items(None, recipes_by_name):
        for chip in row['chips']:
            chips_by_group[row['group']].setdefault(chip['id'], chip)
    groups = []
    for g in TAXONOMY_GROUPS:
        chips = sorted(chips_by_group[g['key']].values(), key=_chip_sort_key)
        groups.append({**g, 'chips': chips})
    result = {'groups': groups}
    if recipes_by_name is None:
        _TAXONOMY_CACHE = result
    return result


def enumerate_craftable_items(selected_ids: Optional[Set[str]],
                              recipes_by_name=None) -> List[Dict]:
    """Return the craftable outputs (gear, tools, consumables, materials) in
    scope for the selected chips.

    Each result is
        {recipe_name, output_ref, output_name, group, chip_ids, categories, chips}
    where chip_ids are the prefixed selection ids the output belongs to and
    categories are the matching chip labels.

    selected_ids: set of prefixed chip ids ('gear:rings', 'tools:misc_crafted',
    'cons:cooking', 'mat:bar', ...); an output is included if any of its chip
    ids is selected. None (or empty) = include every craftable output.
    """
    if recipes_by_name is None:
        import util.walkscape_constants  # noqa: F401  (init order)
        from util.autogenerated.recipes import RECIPES_BY_NAME as recipes_by_name
    sel = set(selected_ids) if selected_ids else None
    out: List[Dict] = []
    seen_refs: Set[str] = set()
    for rname, recipe in recipes_by_name.items():
        ref = getattr(recipe, 'output_item', None)
        if not ref or ref in seen_refs:
            continue
        try:
            obj = recipe.get_output_item_object()
        except Exception:
            obj = None
        if obj is None:
            continue
        classified = _classify_output(ref, obj)
        if not classified:
            continue
        group, chips = classified
        ids = [c['id'] for c in chips]
        if sel is not None and not (set(ids) & sel):
            continue
        seen_refs.add(ref)
        out.append({
            'recipe_name': rname,
            'output_ref': ref,
            'output_name': getattr(obj, 'name', ref.split('.')[-1]),
            'group': group,
            'chip_ids': ids,
            'categories': [c['label'] for c in chips],
            'chips': chips,
        })
    out.sort(key=lambda r: r['output_name'])
    return out


def _recipe_output_index(recipes_by_name) -> Dict[str, object]:
    """ref -> recipe for every recipe output (first recipe wins on a dup ref)."""
    idx: Dict[str, object] = {}
    for recipe in recipes_by_name.values():
        ref = getattr(recipe, 'output_item', None)
        if ref and ref not in idx:
            idx[ref] = recipe
    return idx


def _craftable_name_to_ref(recipes_by_name) -> Dict[str, str]:
    """Output-object display name -> ref, over every recipe output. Bridges a
    recipe's input MaterialInstance (which exposes only `.name`) back to the ref
    of the recipe that produces it, so we can tell crafted inputs from raw
    gathered ones."""
    m: Dict[str, str] = {}
    for recipe in recipes_by_name.values():
        ref = getattr(recipe, 'output_item', None)
        if not ref:
            continue
        try:
            nm = getattr(recipe.get_output_item_object(), 'name', None)
        except Exception:
            nm = None
        if nm and nm not in m:
            m[nm] = ref
    return m


def _recipe_crafted_input_refs(recipe, name_to_ref) -> Set[str]:
    """Refs of a recipe's CRAFTABLE input materials (read from `recipe.materials`,
    a list of groups of (qty, MaterialInstance)). Raw gathered materials (logs,
    ores) produce no recipe output, so their name isn't in name_to_ref and they
    are excluded."""
    out: Set[str] = set()
    for group in (getattr(recipe, 'materials', None) or []):
        for entry in (group or []):
            mi = entry[1] if isinstance(entry, (tuple, list)) and len(entry) >= 2 else entry
            nm = getattr(mi, 'name', None)
            ref = name_to_ref.get(nm) if nm else None
            if ref:
                out.add(ref)
    return out


def intermediate_crafted_refs(output_refs, recipes_by_name=None) -> Set[str]:
    """The DIRECT crafted inputs of the given seed items (one level),
    EXCLUDING the seeds themselves — e.g. a toolbox's planks.

    These become their own output rows. We intentionally do NOT recurse: a
    plank's own inputs (logs, or Wood scrap via the "(Scrap)" route) are BASE
    materials the parent's crafting tree already handles — their fastest-to-
    obtain is the Fastest Target Items computation, reused as a subtree leaf —
    not separate recipe rows. This matches the user's model: 2 toolboxes + their
    2 planks = 26 visible cells, with no wood-scrap row.

    Only recipe outputs count as crafted inputs; raw gathered materials (logs,
    ores) and keyword inputs have no recipe and are excluded."""
    if recipes_by_name is None:
        import util.walkscape_constants  # noqa: F401  (init order)
        from util.autogenerated.recipes import RECIPES_BY_NAME as recipes_by_name
    out_idx = _recipe_output_index(recipes_by_name)
    name_to_ref = _craftable_name_to_ref(recipes_by_name)
    seeds = set(output_refs or ())
    result: Set[str] = set()
    for ref in seeds:
        recipe = out_idx.get(ref)
        if recipe is None:
            continue
        for iref in _recipe_crafted_input_refs(recipe, name_to_ref):
            if iref not in seeds:
                result.add(iref)
    return result


def _is_quality_bearing(output_ref) -> bool:
    """Only ``Item.*`` recipe outputs activate the solver's quality axis (the
    exact driver's apply_quality term is gated on item_id.startswith('Item.')).
    Materials and consumables are quality-inert, so all 6 qualities solve
    identically — we collapse them to a single Normal solve per variant."""
    return str(output_ref or '').startswith('Item.')


def _visible_cell_count(output_ref) -> int:
    """Number of RESULT cells (variant × quality) a solve produces for one
    output, matching what the user sees + the progress bar denominator:
      • quality-bearing Item: 6 normal qualities + 5 fine (fine@Normal is
        dropped — fine never beats normal at a Normal target) = 11.
      • material/consumable (quality-inert): one Normal solve per variant = 2."""
    if _is_quality_bearing(output_ref):
        return 2 * len(QUALITIES) - 1
    return len(VARIANTS)


def _visible_cell_count_variant(output_ref, variant) -> int:
    """Visible result cells for ONE variant of an output — the per-(item,variant)
    progress weight used when FC shards normal/fine across workers.
      • quality-bearing Item: normal = 6 (all qualities), fine = 5 (fine@Normal
        is only a seed, never counted).
      • material/consumable: 1 per variant."""
    if _is_quality_bearing(output_ref):
        return len(QUALITIES) if variant == 'normal' else len(QUALITIES) - 1
    return 1


def visible_cells_for(output_ref) -> set:
    """The set of (variant, quality) RESULT cells a complete solve stores for an
    output — the per-cell twin of _visible_cell_count. Used by the plan to tell
    a FULLY-solved ref from one stored at only SOME cells (e.g. a ring with
    Normal but no Great), so the missing cells get re-solved instead of the ref
    being treated as fresh on presence of any single row."""
    cells = set()
    if _is_quality_bearing(output_ref):
        for q in QUALITIES:
            cells.add(('normal', q))
        for q in QUALITIES[1:]:   # fine: Good..Eternal (fine@Normal is a seed, never a visible cell)
            cells.add(('fine', q))
    else:
        for v in VARIANTS:
            cells.add((v, QUALITIES[0]))
    return cells


# ── per-item solve (reuses the exact crafting-tree optimizer) ───────────────
def _force_auto(nodes) -> None:
    for n in nodes:
        if n.get('source_type') != 'bank':
            n.setdefault('gear_config', {})['mode'] = 'auto'


# ── leaf → canonical goals-report scope-key classifier (Phase 4 live) ───────
# A reused sub-result leaf is "subscribed" to the goals-report scope the detector
# actually emits for it. The ONLY sub-node materials that have a live goals-report
# scope are those that are GATHERED — i.e. dropped by some activity and
# classifiable by util.stats_report.target_items. Those map to the detector's
# ('target_items', group_slug, item_slug, 'NONE', 'NONE') key (gear-independent;
# location/service literal 'NONE'), byte-identical to what
# enumerate_applicable_sources / detect_stale_scopes produce. We key off the
# droppable universe (not the solved node's source_type) because the exact driver
# can leave a gather leaf tagged source_type='best' (observed on Volcanic rock),
# which an `== 'activity'` filter would silently miss. Crafted-only intermediates
# (Hardened kelp, Hydrilium) are NOT activity-dropped, so they are correctly absent
# from the index and contribute no key of their own — their staleness is inherited
# through their own gather children, which ARE in the index.
_TI_SCOPE_INDEX: Optional[Dict[str, tuple]] = None
_TI_FINE_SCOPE_INDEX: Optional[Dict[str, tuple]] = None


def _target_items_scope_index() -> Dict[str, tuple]:
    """ref -> (group_slug, item_slug) for every activity-droppable, classifiable
    material — the SAME universe enumerate_applicable_sources emits target_items
    scopes for. Cached. The base (non-fine) slug is kept (classify_drop_entry_all
    yields base before fine, so setdefault registers base first). The FINE slug
    per ref is captured in a parallel index (_TI_FINE_SCOPE_INDEX) so a
    fine-material gather can emit its own 'X (Fine)' target_items key."""
    global _TI_SCOPE_INDEX, _TI_FINE_SCOPE_INDEX
    if _TI_SCOPE_INDEX is not None:
        return _TI_SCOPE_INDEX
    idx: Dict[str, tuple] = {}
    fidx: Dict[str, tuple] = {}
    try:
        import util.walkscape_constants  # noqa: F401  (init order)
        from util.autogenerated.activities import ACTIVITIES_BY_NAME
        from util.stats_report.target_items import classify_drop_entry_all
    except Exception:
        _TI_SCOPE_INDEX = {}
        _TI_FINE_SCOPE_INDEX = {}
        return _TI_SCOPE_INDEX
    for activity in ACTIVITIES_BY_NAME.values():
        drops = list(getattr(activity, 'drop_table', None) or []) + \
                list(getattr(activity, 'secondary_drop_table', None) or [])
        for d in drops:
            try:
                for (group_slug, item_slug, _name, ref, _is_fine) in \
                        classify_drop_entry_all(d, include_fine=True):
                    if ref:
                        if _is_fine:
                            fidx.setdefault(ref, (group_slug, item_slug))
                        else:
                            idx.setdefault(ref, (group_slug, item_slug))
            except Exception:
                continue
    _TI_SCOPE_INDEX = idx
    _TI_FINE_SCOPE_INDEX = fidx
    return idx


def _target_items_fine_scope_index() -> Dict[str, tuple]:
    """ref -> (group_slug, fine_item_slug) for materials with a fine variant.
    Built alongside the base index; empty for refs with no fine drop."""
    if _TI_FINE_SCOPE_INDEX is None:
        _target_items_scope_index()
    return _TI_FINE_SCOPE_INDEX or {}


def _reset_ti_scope_index():
    """Test hook: drop the cached target_items scope index (base + fine)."""
    global _TI_SCOPE_INDEX, _TI_FINE_SCOPE_INDEX
    _TI_SCOPE_INDEX = None
    _TI_FINE_SCOPE_INDEX = None


def _is_gather_node(n) -> bool:
    """A gather (activity) leaf, whether its source is PINNED (source_type
    'activity') or AUTO-picked (source_type 'best' with underlying_source_type
    'activity'). The 'best' case was previously missed, so an auto-sourced
    gather leaf — the common case — never had its steps pinned or its stored
    target-items gearset transplanted, and rendered BLANK. Mirrors the craft
    predicate, which already reads (underlying_source_type or source_type)."""
    return (n.get('underlying_source_type') or n.get('source_type')) == 'activity'


_CHEST_EXPECTED_INDEX_CACHE = None


def _chest_expected_index(game_data=None):
    """Cached {ITEM_REF_UPPER: [(container_name_lower, expected_per_chest)]} over
    every container's drop table, where expected_per_chest = chance × avg_qty ×
    ROLLS_PER_CHEST (the NORMAL expected count of that item per opened chest). Lets
    a gather leaf be compared against a chest that also drops it without rescanning
    every drop table each call. Built once per process."""
    global _CHEST_EXPECTED_INDEX_CACHE
    if _CHEST_EXPECTED_INDEX_CACHE is not None:
        return _CHEST_EXPECTED_INDEX_CACHE
    out: Dict[str, list] = {}
    try:
        try:
            from util.autogenerated.containers import ROLLS_PER_CHEST as _RPC
        except Exception:
            _RPC = 1
        if game_data is None:
            from ui.crafting_tree import _load_game_data
            game_data = _load_game_data()
        for cid, c in (game_data.get('containers', {}) or {}).items():
            nm = getattr(c, 'name', None)
            if not nm:
                continue
            per_item: Dict[str, float] = {}
            for d in (c.get_all_drops() or []):
                r = str(d.item_ref).upper()
                ch = (d.chance_percent or 0.0) / 100.0
                aq = d.quantity.average if d.quantity else 1.0
                e = ch * aq * _RPC
                if e > 0:
                    per_item[r] = per_item.get(r, 0.0) + e
            for r, e in per_item.items():
                out.setdefault(r, []).append((nm.lower(), e, cid))
    except Exception:
        pass
    _CHEST_EXPECTED_INDEX_CACHE = out
    return out


def pin_gather_reuse(nodes, gather_reuse, use_fine: bool = False,
                     chest_reuse=None, game_data=None) -> int:
    """fc-preopt A — make FC's gather leaves SHOW the Fastest Target Items
    number instead of the crafting-tree's own gather formula (the two diverge:
    bamboo-logs-fine is 475 here but 397 in the target-items report). For each
    gather (activity) leaf, resolve its material + fine-ness to a target_items
    scope key and, if the caller supplied a solved steps/item for that key, pin
    it on the node via `_fc_pinned_steps_per_item` (honored by
    calculate_node_metrics). calculate_tree then rolls the pinned value into the
    parent craft totals, so FC and the target-items report agree by construction
    and FC never re-solves a gather the target-items run already solved.

    gather_reuse: {"<group>::<item_slug>": steps} — the native target-items
    results (JSON-string keys so it round-trips through the browser payload).
    use_fine: the tree's variant — fine trees gather the FINE material, so a
    fine scope key is preferred when one exists. Returns the number pinned."""
    if not gather_reuse:
        return 0
    idx = _target_items_scope_index()         # ref -> (group, base_item_slug)
    fidx = _target_items_fine_scope_index()   # ref -> (group, fine_item_slug)
    # Chest-vs-activity comparison: a gather leaf whose item ALSO drops from a
    # chest should be pinned to the CHEAPER of the activity (target-items) and
    # the chest (Best-Chest-Farming) steps/item — both already gear-optimized.
    # Only engages when a chest_reuse map is supplied; else behaves exactly as
    # before (activity only).
    _cdrops = _chest_expected_index(game_data) if chest_reuse else {}
    pinned = 0
    for n in nodes:
        if not _is_gather_node(n):
            continue
        ref = n.get('item_id')
        if not ref:
            continue
        key = None
        if use_fine:
            fk = fidx.get(ref)
            if fk and f"{fk[0]}::{fk[1]}" in gather_reuse:
                key = fk
        if key is None:
            bk = idx.get(ref)
            if bk:
                key = bk
        # Activity (target-items) steps/item for this gather leaf.
        act_s = None
        if key is not None:
            s = gather_reuse.get(f"{key[0]}::{key[1]}")
            try:
                act_s = float(s) if s is not None else None
            except (TypeError, ValueError):
                act_s = None
        # Chest steps/item: cheapest chest (in the reuse map) that drops this
        # item. Expected items per chest is the NORMAL drop count; the FINE
        # variant is a fixed 1/100 of it (chests ignore fine-material-finding),
        # so a fine leaf divides the saved steps/chest by expected × 0.01.
        chest_s = None
        _best_chest = None  # (container_id, reuse_entry) of the cheapest chest
        if chest_reuse and _cdrops:
            base_ref = ref[:-5] if ref.endswith('_FINE') else ref
            for _cname_l, _exp, _cid in _cdrops.get(base_ref.upper(), []):
                _me = chest_reuse.get(_cname_l)
                _spc = (_me or {}).get('steps_per_chest') if isinstance(_me, dict) else None
                if not _spc or _exp <= 0:
                    continue
                _exp_v = _exp * (0.01 if use_fine else 1.0)
                if _exp_v <= 0:
                    continue
                cs = float(_spc) / _exp_v
                if chest_s is None or cs < chest_s:
                    chest_s = cs
                    _best_chest = (_cid, _me)
        # When the chest route is the cheapest, RE-SOURCE the leaf to that chest
        # so its source, gear preview and steps/item all agree with the saved
        # Best-Chest-Farming result (previously only the NUMBER was pinned while
        # the node kept the activity source + gearset — the gear-mismatch bug).
        # calculate_node_metrics then computes steps from _reuse_steps_per_chest
        # and shows the chest's gearset/pet/consumable. Becoming source_type=chest
        # also makes the later gather-gearset transplant skip the node (it's no
        # longer a gather leaf), so the chest gear survives.
        if (chest_s is not None and chest_s > 0 and _best_chest is not None
                and (act_s is None or chest_s < act_s)):
            _cid, _me = _best_chest
            n['source_type'] = 'chest'
            n['underlying_source_type'] = 'chest'
            n['source_id'] = _cid
            n['underlying_source_id'] = _cid
            n['chest_source'] = 'best'
            n['parent_activity_id'] = None
            n['parent_recipe_id'] = None
            _gc = n.setdefault('gear_config', {})
            _gc['mode'] = 'auto'
            if _me.get('gearset_export'):
                _gc['optimized_export'] = _me['gearset_export']
            if _me.get('optimized_pet'):
                _gc['optimized_pet'] = _me['optimized_pet']
            if _me.get('optimized_consumable'):
                _gc['optimized_consumable'] = _me['optimized_consumable']
            n['_reuse_steps_per_chest'] = float(_me['steps_per_chest'])
            n.pop('_fc_pinned_steps_per_item', None)  # chest branch computes it
            pinned += 1
            continue
        # Activity wins (or no chest): pin the activity (target-items) number.
        _cands = [v for v in (act_s, chest_s) if v is not None and v > 0]
        if _cands:
            n['_fc_pinned_steps_per_item'] = min(_cands)
            pinned += 1
    return pinned


def gather_scope_keys_from_leaf_memo(leaf_memo, idx, fidx) -> Set[str]:
    """Canonical target_items scope keys for every gather leaf the run SOLVED.

    Each leaf_memo key is the tuple
    (ut, aid, item_ref, tgt, skill, loc, use_fine, is_fine_target, input).
    When the gather targeted the FINE variant (is_fine_target True) we emit the
    fine 'X (Fine)' scope key from `fidx`, so the Fastest Target Items section
    gets a 'Bamboo logs (Fine)' row — not just the base 'Bamboo logs'. Falls
    back to the base key when there's no fine entry for the ref."""
    keys: Set[str] = set()
    for _mk in (leaf_memo or {}):
        if not (isinstance(_mk, tuple) and len(_mk) > 2):
            continue
        _ref = _mk[2]
        if not _ref:
            continue
        _is_fine = bool(_mk[7]) if len(_mk) > 7 else False
        _hit = (fidx.get(_ref) if _is_fine else None) or idx.get(_ref)
        if _hit:
            keys.add(canonical_scope_key('target_items', _hit[0], _hit[1],
                                         'NONE', 'NONE'))
    return keys


def subtree_scope_keys_for_tree(nodes, root_id=None) -> List[str]:
    """Canonical goals-report scope keys for a solved tree's reused sub-results.

    Returns the sorted set of canonical ('target_items', group, item, 'NONE',
    'NONE') keys for every NON-root sub-node material that the goals report has a
    target_items scope for. These are exactly the keys the live stale detector
    (detect_stale_scopes) can flag, so fastest_craft_stale_items can OR them with
    the row's base-node key. Non-droppable (crafted-only) intermediates emit no
    key of their own; their staleness rides on their gather children."""
    if root_id is None:
        root = next((n for n in nodes if n.get('parent_id') in (None, '')), None)
        root_id = root.get('node_id') if root else None
    idx = _target_items_scope_index()
    keys: Set[str] = set()
    for n in nodes:
        if n.get('node_id') == root_id:
            continue
        ref = n.get('item_id')
        if not ref:
            continue
        hit = idx.get(ref)
        if hit:
            group_slug, item_slug = hit
            keys.add(canonical_scope_key('target_items', group_slug, item_slug,
                                         'NONE', 'NONE'))
    return sorted(keys)


def _capture_node_services(nodes):
    """{ref: {service_id, location_id, gear_export, pet, consumable}} for every
    solved node — the FULL per-node loadout the FC solve chose, captured over
    the WHOLE solved tree (so the root item's cell carries an entry for every
    descendant, keyed by item_ref). Lets the "Crafting tree" button re-apply
    each node's service, location, gear, pet AND consumable on open without
    re-solving. pet/consumable are stored because encode_gearset() cannot
    serialize them into base_gearset_export — without capturing them here the
    opened tree would show gear but no pets/consumables, and gather leaves (not
    a target_items row's gear) would show no gear at all."""
    out = {}
    for n in nodes or ():
        ref = n.get('item_id')
        if not ref:
            continue
        gc = n.get('gear_config') or {}
        svc = n.get('selected_service_id')
        loc = n.get('selected_location_id')
        exp = gc.get('optimized_export')
        pet = gc.get('optimized_pet')
        cons = gc.get('optimized_consumable')
        if svc is None and loc is None and not exp and not pet and not cons:
            continue
        # service_id + location_id are ALWAYS present (readers rely on both
        # keys); gear/pet/consumable are added only when the solve chose them.
        entry = {'service_id': svc, 'location_id': loc}
        if exp:
            entry['gear_export'] = exp
        if pet:
            entry['pet'] = pet
        if cons:
            entry['consumable'] = cons
        out[ref] = entry
    return out


def _tree_breakdown(nodes):
    """From a solved + calculated tree, return
    (root_self_steps, offsets, root_gearset_export, child_quantities).

    offsets maps each NON-root material ref ->
        {'needed': total units for ONE target, 'cum': cumulative steps per unit}
    which is exactly what the banked-materials deduction needs. root_self is the
    irreducible final-craft step cost (the banked floor)."""
    root = next((n for n in nodes if n.get('parent_id') in (None, '')), None)
    root_self = 0.0
    root_export = None
    child_q = {}
    root_id = root.get('node_id') if root else None
    if root is not None:
        m = root.get('metrics') or {}
        try:
            root_self = float(m.get('steps_per_item') or 0.0)
        except (TypeError, ValueError):
            root_self = 0.0
        root_export = (root.get('gear_config') or {}).get('optimized_export')
    try:
        from ui.crafting_tree_optimize import _cumulative_steps_per_item
        cum = _cumulative_steps_per_item(nodes)
    except Exception:
        cum = {}
    offsets = {}
    for n in nodes:
        if n.get('node_id') == root_id:
            continue
        ref = n.get('item_id')
        if not ref:
            continue
        try:
            needed = float(n.get('effective_quantity') or 0.0)
        except (TypeError, ValueError):
            needed = 0.0
        if needed <= 0:
            continue
        c = cum.get(n.get('node_id'))
        try:
            c = float(c) if c not in (None, float('inf')) else 0.0
        except (TypeError, ValueError):
            c = 0.0
        agg = offsets.setdefault(ref, {'needed': 0.0, 'cum': c})
        agg['needed'] += needed
        if c > agg['cum']:
            agg['cum'] = c
        if n.get('parent_id') == root_id:
            child_q[ref] = child_q.get(ref, 0.0) + needed
    return root_self, offsets, root_export, child_q


def compute_with_banked(total_steps, root_self, offsets, owned_counts):
    """Steps/craft after deducting owned/banked materials (R6).

    with_banked = max(root_self, total_steps - Σ min(owned[m], needed[m])·cum[m]).
    Owning materials lets you skip producing them, saving their cumulative
    per-unit steps; you can never go below the irreducible final-craft step."""
    if total_steps is None:
        return None
    saved = 0.0
    for ref, info in (offsets or {}).items():
        try:
            needed = float(info.get('needed', 0.0))
            cum = float(info.get('cum', 0.0))
        except (TypeError, ValueError):
            continue
        own = (owned_counts or {}).get(ref, 0)
        try:
            own = float(own)
        except (TypeError, ValueError):
            own = 0.0
        saved += min(own, needed) * cum
    return max(float(root_self or 0.0), float(total_steps) - saved)


def _fc_settings(quality: str, use_fine: bool, ui_config: dict = None,
                 fast: bool = False) -> dict:
    """Solve settings for one (variant, quality) cell. Buffer 0 / qty 1 makes
    summary.total_steps the clean per-one total."""
    # Pets / consumables: honor whatever the user SELECTED on the goals report
    # (threaded onto ui_config as optimize_pets / optimize_consumables /
    # use_pet_ability). optimize_tree_exact's _build_gear_pools builds the pools
    # from these flags + the character and reads every consumable sub-option
    # (include_fine_consumables, min-owned, hidden) straight from ui_config — so
    # FC now matches the standalone crafting-tree optimizer. Default off (both
    # absent) keeps a plain FC run fast + pet/consumable-free, exactly as before.
    _uc = ui_config or {}
    _opt_pets = bool(_uc.get('optimize_pets'))
    _opt_cons = bool(_uc.get('optimize_consumables'))
    gs = {'target_quality': quality, 'use_fine': use_fine,
          'skip_shops': True, 'skip_chests': True,
          'optimize_pets': _opt_pets, 'optimize_consumables': _opt_cons,
          'use_pet_ability': _uc.get('use_pet_ability', True),
          'target_quantity': 1, 'buffer_percentage': 0.0,
          # FC's headline is FROM-SCRATCH steps/craft (owned inventory ignored);
          # the owned-subtracted number is derived separately by
          # compute_with_banked(total_steps, ...). calculate_tree defaults
          # use_owned_quantities ON, so leaving it unset made summary.total_steps
          # ALREADY owned-reduced — then compute_with_banked subtracted AGAIN
          # (double count), and a fully-owned chain collapsed to 0 which
          # _record_cell masks as None -> blank cell (pine planks/toolboxes).
          # Force it OFF so total_steps is the true from-scratch cost.
          'use_owned_quantities': False,
          # Dummy pass: after the craft solve, fill any EMPTY equip slot with
          # the best owned global-stat item (item-find / XP / inventory, e.g. an
          # off-hand buckler). Craft-neutral, so steps never change; an empty
          # slot just throws the stat away. FC-only flag — the standalone
          # crafting tree (shared exact driver) is unaffected.
          '_fc_fill_empty_slots': True,
          'fast': bool(fast)}
    # fc-preopt A: carry the native target-items gather-steps map (set by
    # run_fastest_craft into ui_config) onto gs so _record_cell can pin gather
    # leaves. None/absent => no pinning (unchanged behavior).
    gs['_fc_gather_reuse'] = (ui_config or {}).get('_fc_gather_reuse')
    # Chest-leaf reuse: the saved best-chest-farming result per chest, so a chest
    # leaf (e.g. Miner's magnet from the Mining chest) pins to the SAME number
    # the chest report shows instead of re-solving (the browser worker can't read
    # the DB or import the chest optimizer). None/absent => fall back to the DB
    # pull / live solve, unchanged.
    gs['_fc_chest_reuse'] = (ui_config or {}).get('_fc_chest_reuse')
    # fc-preopt C: when solving the grid cells, also SKIP the gear B&B for any
    # gather leaf whose number will be pinned — its solve result is discarded,
    # so running it only wastes time and re-solves shared gathers once per shard.
    gs['_fc_skip_pinned_gather_solve'] = bool((ui_config or {}).get('_fc_skip_pinned_gather_solve'))
    # Phase 1 service frontier: default OFF (2026-10-17). It was producing
    # inflated FC steps vs the trusted frontier-off calculate_tree engine the
    # column-3 crafting tree uses (bamboo plank 63.1 with frontier ON vs 44.2
    # OFF at matched quantity). Kept behind the flag for a proper per-survivor
    # service-pick audit before re-enabling; opt in via
    # ui_config.fc_service_frontier = true.
    # fc_service_frontier default flipped ON 2026-10-19 (fc-preopt Phase 2). The
    # historical inflation (plank 63.1 ON vs 44.2 OFF) no longer reproduces:
    # ON==OFF verified at every (variant,quality) for bamboo/pine. Still
    # overridable via ui_config.fc_service_frontier=false. FAC-gated on testing.
    gs['fc_service_frontier'] = bool((ui_config or {}).get('fc_service_frontier', True))
    return gs


def _record_cell(nodes, gs, gd, session_data, with_details):
    """calculate_tree a solved tree and return (total_steps|None, detail|None)."""
    from ui.crafting_tree import calculate_tree
    # fc-preopt A: pin gather leaves to the native Fastest-Target-Items steps
    # BEFORE calculate_tree rolls the tree up, so FC's gather nodes AND the
    # parent craft totals reflect the SAME number the target-items report shows
    # (the two gather formulas otherwise diverge). Every FC solve path (full,
    # cross-item reuse, root-only re-solve) funnels through here, so this one
    # spot covers them all. Map + variant arrive via gs (threaded from
    # run_fastest_craft through _fc_settings); absent => no-op (byte-identical).
    _gr = (gs or {}).get('_fc_gather_reuse')
    if _gr:
        try:
            pin_gather_reuse(nodes, _gr, use_fine=bool((gs or {}).get('use_fine')),
                             chest_reuse=(gs or {}).get('_fc_chest_reuse'), game_data=gd)
        except Exception:
            pass
    # Chest-leaf reuse: pin chest leaves to the saved Best-Chest-Farming result,
    # the SAME safety-net the gather pin above provides. The exact driver pins
    # chest leaves during optimize, but the cross-item-reuse (_seeded_base) and
    # root-only re-solve paths do NOT re-optimize a transplanted/sealed subtree,
    # so a chest leaf that happens to sit in the solved tree alongside a reused
    # crafted intermediate (e.g. a Log splitter chest leaf when Hydrilium bar is
    # reused) never gets _reuse_steps_per_chest and calculate_tree recomputes a
    # divergent throughput number (the 133,257-vs-13,491 bug). Re-applying here —
    # the one spot EVERY FC solve path funnels through — pins it unconditionally.
    # Idempotent and a no-op when the node is already on its chest source; absent/
    # empty map => no-op (byte-identical to before).
    _cr = (gs or {}).get('_fc_chest_reuse')
    if _cr:
        try:
            from ui.crafting_tree import apply_chest_reuse_map
            apply_chest_reuse_map(nodes, _cr, game_data=gd, session_data=session_data)
        except Exception:
            pass
    # FC scoring reads only summary.total_steps, never the available-sources
    # dropdown menus, so skip the per-call source-menu refresh — the single
    # biggest per-cell cost (~0.26s/cell profiled). (fc-preopt Phase 1 / 4e)
    calc = calculate_tree(nodes, gs, gd, session_data, refresh_sources=False)
    total = (calc.get('summary') or {}).get('total_steps')
    try:
        total = float(total) if total not in (None, float('inf')) else None
    except (TypeError, ValueError):
        total = None
    # A real from-scratch craft ALWAYS costs > 0 steps. A 0/negative total is a
    # degenerate/failed calc (seen as stored total=0.0 with empty offsets on
    # some PINE cells) — store None so the headline filter + stale/reuse logic
    # treat the cell as unsolved instead of surfacing a bogus "0 steps".
    if total is not None and total <= 0:
        total = None
    detail = None
    if with_details:
        root_self, offsets, root_export, child_q = _tree_breakdown(nodes)
        detail = {
            'total_steps': total, 'root_self': root_self,
            'offsets': offsets, 'base_gearset_export': root_export,
            'child_quantities': child_q,
            'subtree_scope_keys': subtree_scope_keys_for_tree(nodes),
            'node_services': _capture_node_services(nodes),
            # THIS item's own craft slot alternatives (gear upgrades), captured
            # from the solved ROOT node so the FC preview popup can read them
            # straight from the item's stored cell (reused in any tree) instead
            # of recomputing. Computed by the exact driver when the cell solve
            # ran with compute_alternatives=True; None otherwise.
            'slot_alternatives': _capture_root_slot_alternatives(nodes),
        }
    return total, detail


def _capture_root_slot_alternatives(nodes):
    """{alternatives, locked_alternatives, hidden_alternatives} from the solved
    ROOT node's gear_config.slot_alternatives — THIS item's own craft gear
    upgrades. None when the solve did not compute them (reuse/seed paths pass
    compute_alternatives=False)."""
    root = next((n for n in (nodes or []) if n.get('parent_id') in (None, '')), None)
    if root is None:
        return None
    sa = (root.get('gear_config') or {}).get('slot_alternatives')
    if not isinstance(sa, dict):
        return None
    # Only keep a non-empty wrapper so a bare {} doesn't masquerade as computed.
    if not (sa.get('alternatives') or sa.get('locked_alternatives')
            or sa.get('hidden_alternatives')):
        return None
    return {'alternatives': sa.get('alternatives') or {},
            'locked_alternatives': sa.get('locked_alternatives') or {},
            'hidden_alternatives': sa.get('hidden_alternatives') or {}}


def _cell_degenerate(cell) -> bool:
    """True when a solved cell's total is missing/non-positive. A real craft
    never costs <= 0 steps, so this signals a failed/degenerate solve — e.g. a
    reuse/seed path that bailed under the browser node budget — that should be
    re-solved from scratch rather than stored/shown as a blank."""
    if not cell:
        return True
    t = cell[0]
    return t is None or not (isinstance(t, (int, float)) and t > 0)


def _solve_cell_full(output_ref, variant, quality, session_data, ui_config,
                     gd, log, with_details, compute_alternatives=True,
                     leaf_memo=None, fast=False, pin_root_source=None):
    """Build + fully exact-solve one (variant, quality) cell from scratch.

    pin_root_source (an available_sources entry): force the ROOT item onto that
    specific route BEFORE solving, so a per-route alternative is solved exactly
    like the winner but on the chosen recipe/gather route instead of Best(auto).
    Deeper nodes still auto-resolve. None = normal Best(auto) solve (unchanged)."""
    from ui.crafting_tree import build_crafting_tree
    from ui.crafting_tree_exact_driver import optimize_tree_exact
    nodes = build_crafting_tree(output_ref, gd, session_data)
    _force_auto(nodes)
    if pin_root_source is not None:
        from ui.crafting_tree import on_source_change
        root = next((n for n in nodes if n.get('parent_id') in (None, '')), None)
        if root is not None:
            nodes = on_source_change(nodes, root.get('node_id'), pin_root_source,
                                     gd, session_data, False)
    gs = _fc_settings(quality, variant == 'fine', ui_config, fast=fast)
    optimize_tree_exact('fastest-craft', nodes, gs, session_data,
                        ui_config or {}, log=log,
                        compute_alternatives=compute_alternatives,
                        leaf_memo=leaf_memo)
    return _record_cell(nodes, gs, gd, session_data, with_details)


def _assemble_result(out, details, with_details, output_ref=None) -> Dict:
    # Fine materials only raise QUALITY odds; at a NORMAL target they never beat
    # normal materials, so for a quality-bearing Item we drop the fine@Normal
    # cell (it would never win the headline and only adds a pointless row). This
    # does NOT apply to Material/Consumable outputs, where "fine" is a distinct
    # product (the fine material itself), not a quality aid.
    if output_ref and str(output_ref).startswith('Item.') and 'fine' in out:
        q0 = QUALITIES[0]  # 'Normal'
        if q0 in out['fine']:
            out['fine'][q0] = None
        if with_details and 'fine' in details and q0 in details['fine']:
            details['fine'][q0] = None
    headline = {}
    for q in QUALITIES:
        cands = [out[v][q] for v in VARIANTS if out[v].get(q) is not None]
        headline[q] = min(cands) if cands else None
    result = {'variants': out, 'headline': headline}
    if with_details:
        result['details'] = details
    return result


def _solve_item_all_qualities_full(output_ref: str, session_data: dict,
                                   ui_config: Optional[dict] = None,
                                   *, log=None, with_details=False,
                                   solve_progress=None) -> Dict:
    """Reference path: a full exact solve for every (variant, quality) cell.
    Same contract as solve_item_all_qualities; kept as the equivalence oracle."""
    if log is None:
        def log(*_a, **_k):
            pass
    from ui.crafting_tree import _load_game_data
    gd = _load_game_data()
    out: Dict[str, Dict[str, Optional[float]]] = {v: {} for v in VARIANTS}
    details: Dict[str, Dict[str, Optional[dict]]] = {v: {} for v in VARIANTS}
    is_item = _is_quality_bearing(output_ref)
    # Match solve_item_all_qualities' visible-cell shape: quality-inert outputs
    # collapse to a single Normal solve per variant.
    qualities = QUALITIES if is_item else [QUALITIES[0]]
    for variant in VARIANTS:
        for quality in qualities:
            # fine@Normal of a quality-bearing Item never wins (fine only raises
            # quality odds); skip so the oracle matches the reuse path exactly.
            if is_item and variant == 'fine' and quality == QUALITIES[0]:
                out[variant][quality] = None
                if with_details:
                    details[variant][quality] = None
                continue
            try:
                total, detail = _solve_cell_full(output_ref, variant, quality,
                                                 session_data, ui_config, gd,
                                                 log, with_details)
            except Exception as e:  # noqa: BLE001 — never crash the batch
                log(f"[fastest-craft] solve failed {output_ref} {variant}/{quality}: {e!r}")
                total, detail = None, None
            out[variant][quality] = total
            if with_details:
                details[variant][quality] = detail
            _tick(solve_progress)
    return _assemble_result(out, details, with_details, output_ref)


def _tick(solve_progress) -> None:
    if solve_progress is not None:
        try:
            solve_progress()
        except Exception:
            pass


# ── cross-item reuse: transplant a pre-solved crafted-input subtree ─────────
_SEED_ENGAGED: List[str] = []  # test observability: refs whose base solve was seeded


def _subtree_paths(nodes, root_id) -> Dict[str, tuple]:
    """node_id -> path tuple (item_ids from root_id down to the node, inclusive)
    for every node in root_id's subtree. Used to match a freshly-built subtree
    against a captured, already-solved one so gearsets can be transplanted."""
    by_parent: Dict[str, list] = {}
    for n in nodes:
        by_parent.setdefault(n.get('parent_id'), []).append(n)
    root = next((n for n in nodes if n.get('node_id') == root_id), None)
    out: Dict[str, tuple] = {}
    if root is None:
        return out
    stack = [(root, (root.get('item_id'),))]
    while stack:
        node, path = stack.pop()
        out[node.get('node_id')] = path
        for ch in by_parent.get(node.get('node_id'), []):
            stack.append((ch, path + (ch.get('item_id'),)))
    return out


def _capture_subtree_gear(nodes, root_id):
    """path tuple -> optimized_export for every node in root_id's subtree.
    Returns None if two nodes share a path (ambiguous siblings) — then the
    subtree can't be transplanted by path and cross-item reuse is skipped."""
    paths = _subtree_paths(nodes, root_id)
    by_id = {n.get('node_id'): n for n in nodes}
    gear: Dict[tuple, object] = {}
    for nid, p in paths.items():
        if p in gear:
            return None
        gear[p] = ((by_id[nid].get('gear_config') or {}).get('optimized_export'))
    return gear


def solve_item_all_qualities(output_ref: str, session_data: dict,
                             ui_config: Optional[dict] = None,
                             *, log=None, with_details=False,
                             solve_progress=None, child_memo=None,
                             capture_reuse=False, leaf_memo=None,
                             variants: Optional[list] = None,
                             qualities: Optional[dict] = None,
                             fast=False) -> Dict:
    """Solve one craftable item across both material variants and all 6
    qualities using the EXACT optimizer.

    Per variant the whole tree is solved ONCE (at Normal); every other quality
    re-solves only the root node, reusing the quality-invariant child solves
    (only the root activates the quality axis). Slot alternatives are skipped:
    nothing here reads them and they dominate solve time. Any cell whose reuse
    is not provably safe or fails falls back to a full solve, so results are
    identical to _solve_item_all_qualities_full. solve_progress fires once per
    (variant, quality) cell.

    Returns {variants: {variant: {quality: total_steps_per_craft|None}},
             headline: {quality: min across variants}}. When with_details, also
    returns {details: {variant: {quality: {total_steps, root_self, offsets,
    base_gearset_export, child_quantities, subtree_scope_keys}|None}}} for
    persistence + the banked calc.

    total_steps_per_craft is the FULL per-one tree total (gather + intermediates
    + final craft) from calculate_tree's summary with buffer disabled — NOT the
    root's local step cost."""
    if log is None:
        def log(*_a, **_k):
            pass
    if leaf_memo is None:
        leaf_memo = {}
    from ui.crafting_tree import build_crafting_tree, _load_game_data, descendant_ids
    from ui.crafting_tree_exact_driver import optimize_tree_exact, optimize_root_only
    gd = _load_game_data()
    out: Dict[str, Dict[str, Optional[float]]] = {v: {} for v in VARIANTS}
    details: Dict[str, Dict[str, Optional[dict]]] = {v: {} for v in VARIANTS}
    reuse_out: Dict[str, dict] = {}

    is_item = _is_quality_bearing(output_ref)
    # Quality-inert outputs (materials/consumables) collapse to the base solve:
    # all 6 qualities are identical for them, so only the base (Normal) cell is
    # solved per variant (user 2026-10-09: planks = 2 variants, no quality loop).
    tail_qualities = QUALITIES[1:] if is_item else []
    memo = child_memo or {}

    def _full(variant, quality):
        try:
            return _solve_cell_full(output_ref, variant, quality, session_data,
                                    ui_config, gd, log, with_details,
                                    compute_alternatives=False,
                                    leaf_memo=leaf_memo, fast=fast)
        except Exception as e:  # noqa: BLE001 — never crash the batch
            log(f"[fastest-craft] solve failed {output_ref} {variant}/{quality}: {e!r}")
            return None, None

    def _seeded_base(variant, use_fine, base_quality):
        """CROSS-ITEM reuse: solve the base cell by transplanting pre-solved
        crafted-child subtrees (from `memo`) and seeding their cumulative steps,
        so a child's branch-and-bound is NOT re-run. Returns (nodes, cum, cell)
        or None to signal a full-solve fallback. Safe by the kelp parity proof
        (a child's gearset is identical standalone vs in-tree) + the exact
        structural path match below; any mismatch/failure falls back, so the
        numbers can never regress."""
        if not memo:
            return None
        try:
            nodes = build_crafting_tree(output_ref, gd, session_data)
            _force_auto(nodes)
            root = next((n for n in nodes if n.get('parent_id') in (None, '')), None)
            if root is None:
                return None
            root_id = root.get('node_id')
            by_id = {n.get('node_id'): n for n in nodes}
            # Direct crafted children of the root we have a captured solve for.
            sealed_roots = [n for n in nodes
                            if n.get('parent_id') == root_id
                            and (n.get('item_id'), variant) in memo
                            and memo[(n.get('item_id'), variant)].get('gear') is not None]
            if not sealed_roots:
                return None
            scope_out: Set[str] = set()
            cum_seed: Dict[str, float] = {}
            for sr in sealed_roots:
                srid = sr.get('node_id')
                mem = memo[(sr.get('item_id'), variant)]
                # Structural identity: the fresh subtree's path set must equal
                # the captured one (differs if routes resolved differently) —
                # else fall back rather than risk wrong numbers.
                path_to_id: Dict[tuple, str] = {}
                for nid, p in _subtree_paths(nodes, srid).items():
                    if p in path_to_id:
                        return None                      # ambiguous siblings
                    path_to_id[p] = nid
                if set(path_to_id) != set(mem['gear']):
                    return None
                for p, nid in path_to_id.items():        # transplant gearsets
                    gc = by_id[nid].setdefault('gear_config', {})
                    exp = mem['gear'][p]
                    if exp is not None:
                        gc['optimized_export'] = exp
                    else:
                        gc.pop('optimized_export', None)
                scope_out |= descendant_ids(nodes, srid)
                scope_out.add(srid)
                cum_seed[srid] = mem['cum']
            scope_ids = {n.get('node_id') for n in nodes} - scope_out
            gs = _fc_settings(base_quality, use_fine, ui_config, fast=fast)
            diag = optimize_tree_exact('fastest-craft', nodes, gs, session_data,
                                       ui_config or {}, log=log, return_cum=True,
                                       compute_alternatives=False,
                                       scope_ids=scope_ids, cum_seed=cum_seed,
                                       leaf_memo=leaf_memo)
            cell = _record_cell(nodes, gs, gd, session_data, with_details)
            if cell[0] is None:
                return None
            _SEED_ENGAGED.append(output_ref)
            return nodes, diag.get('cum'), cell
        except Exception as e:  # noqa: BLE001 — any failure -> full-solve fallback
            log(f"[fastest-craft] seeded base solve failed {output_ref} {variant}: {e!r}")
            return None

    # Which material variants to solve. A variant-sharded run (run_fastest_craft
    # splits an item's normal/fine across workers) passes a subset; each variant
    # is an independent base solve, so solving one in isolation is exact. Default
    # = both. An unlisted variant stays an empty {} in out/details (emits nothing
    # on persist), so another shard owns it.
    _vlist = [v for v in VARIANTS if v in set(variants)] if variants else list(VARIANTS)

    # Quality sharding (run_fastest_craft splits an item's cells across workers
    # at (item, variant, QUALITY) granularity). `qualities` = {variant: set of
    # qualities this call should EMIT}. The base (Normal) is ALWAYS solved as the
    # seed for the tail re-solves, but only EMITTED when wanted — so a shard that
    # owns only 'Eternal' solves base+Eternal and emits just Eternal; another
    # shard emits Normal. None => emit every cell (unsharded; byte-identical to
    # before). The DB upserts per (item, variant, quality), so the union across
    # shards is the full result.
    def _want(_v, _q):
        if qualities is None:
            return True
        return _q in set(qualities.get(_v) or ())

    for variant in _vlist:
        use_fine = (variant == 'fine')
        base_quality = QUALITIES[0]
        nodes = None
        cum = None
        seeded = _seeded_base(variant, use_fine, base_quality)
        if seeded is not None:
            nodes, cum, cell = seeded
        else:
            try:
                nodes = build_crafting_tree(output_ref, gd, session_data)
                _force_auto(nodes)
                # A Best(auto) Item root picks its route under the target quality
                # (the quality axis only applies to Item.* roots), so its subtree
                # is not quality-invariant; such items solve every cell fully.
                built_root = next((n for n in nodes if n.get('parent_id') in (None, '')), None)
                reusable = (built_root is not None
                            and not (built_root.get('source_type') == 'best'
                                     and str(built_root.get('item_id') or '').startswith('Item.')))
                gs = _fc_settings(base_quality, use_fine, ui_config, fast=fast)
                diag = optimize_tree_exact('fastest-craft', nodes, gs, session_data,
                                           ui_config or {}, log=log, return_cum=True,
                                           compute_alternatives=False,
                                           leaf_memo=leaf_memo)
                cum = diag.get('cum') if reusable else None
                cell = _record_cell(nodes, gs, gd, session_data, with_details)
            except Exception as e:  # noqa: BLE001
                log(f"[fastest-craft] solve failed {output_ref} {variant}/{base_quality}: {e!r}")
                cell = (None, None)
                cum = None
        # Degenerate-cell guard: a reuse/seed path can yield a 0/None total
        # (browser node-budget bail) while a clean full solve is correct. Re-solve
        # full and drop the (bad) seed so tail qualities don't inherit it.
        if _cell_degenerate(cell):
            cell = _full(variant, base_quality)
            cum = None
        if _want(variant, base_quality):
            out[variant][base_quality] = cell[0]
            if with_details:
                details[variant][base_quality] = cell[1]
            # Tick only VISIBLE cells. The fine-variant base (Normal) solve of a
            # quality-bearing Item is only a seed for the fine Good..Eternal
            # re-solves (nulled in _assemble_result), so it is not counted.
            if (not is_item) or (variant != 'fine'):
                _tick(solve_progress)

        # Capture this solved subtree so a later PARENT can reuse it cross-item.
        if capture_reuse and cum is not None and nodes is not None:
            try:
                rid = next((n['node_id'] for n in nodes
                            if n.get('parent_id') in (None, '')), None)
                g = _capture_subtree_gear(nodes, rid) if rid else None
                if g is not None and rid in cum:
                    reuse_out[variant] = {'cum': cum[rid], 'gear': g}
            except Exception:
                pass

        # The tail re-solve (optimize_root_only) reuses the base cell's solved
        # gear and only re-optimizes the ROOT at the new quality. That is valid
        # only while the root resolves to the SAME service/location as the base:
        # a ring's location-conditional bonus (e.g. Fingersaw's +2% DR only at a
        # GDTE location like Halfling Campgrounds) is wrong if the base solved at
        # a different location (Vastalume underwater). When the tail quality's
        # best service/location differs from the base's, the carried gear is for
        # the wrong location, so full-solve that cell instead (the oracle).
        _base_root = next((n for n in nodes if n.get('parent_id') in (None, '')), None) if nodes else None
        _base_svc = (_base_root or {}).get('selected_service_id')
        _base_loc = (_base_root or {}).get('selected_location_id')
        for quality in tail_qualities:
            if not _want(variant, quality):
                continue
            cell = None
            if cum is not None:
                try:
                    gs = _fc_settings(quality, use_fine, ui_config, fast=fast)
                    if optimize_root_only('fastest-craft', nodes, gs, session_data,
                                          ui_config or {}, cum, log=log,
                                          compute_alternatives=False,
                                          leaf_memo=leaf_memo) is not None:
                        cell = _record_cell(nodes, gs, gd, session_data, with_details)
                        # Service/location changed vs the base -> the reused gear
                        # is for the wrong location; re-solve this cell fully.
                        _tr = next((n for n in nodes if n.get('parent_id') in (None, '')), None)
                        if (cell is not None and not _cell_degenerate(cell)
                                and ((_tr or {}).get('selected_service_id') != _base_svc
                                     or (_tr or {}).get('selected_location_id') != _base_loc)):
                            log(f"[fastest-craft] {output_ref} {variant}/{quality}: "
                                f"best service changed vs base "
                                f"({_base_svc}@{_base_loc} -> "
                                f"{(_tr or {}).get('selected_service_id')}@"
                                f"{(_tr or {}).get('selected_location_id')}); full re-solve")
                            cell = _full(variant, quality)
                except Exception as e:  # noqa: BLE001
                    log(f"[fastest-craft] root re-solve failed {output_ref} "
                        f"{variant}/{quality}, full solve instead: {e!r}")
                    cell = None
            if cell is None or _cell_degenerate(cell):
                cell = _full(variant, quality)
            out[variant][quality] = cell[0]
            if with_details:
                details[variant][quality] = cell[1]
            _tick(solve_progress)
    result = _assemble_result(out, details, with_details, output_ref)
    if capture_reuse:
        result['reuse'] = reuse_out
    return result


def _owned_equal(a, b):
    """Numeric-tolerant equality of two owned-count maps (JSON ints vs live)."""
    for k in set(a or {}) | set(b or {}):
        try:
            if float((a or {}).get(k, 0) or 0) != float((b or {}).get(k, 0) or 0):
                return False
        except (TypeError, ValueError):
            if (a or {}).get(k) != (b or {}).get(k):
                return False
    return True


def _base_scope_for_recipe(recipe_name, char_config) -> Optional[Dict]:
    """Derive the base/final-craft node's dominance scope for a crafted item's
    recipe: {skill, location, service, quality_mode}. Uses the SAME
    representative recipe location/service resolver the goals-report stale
    detector uses for chests_recipes, so the scope is well-formed. Captured ONCE
    at solve and stored; recompute reuses the stored scope verbatim so only the
    character's gear can move the bitmap (no false-positive badge storm).
    Returns None if the recipe or its service isn't resolvable/unlocked."""
    try:
        import util.walkscape_constants  # noqa: F401
        from util.autogenerated.recipes import RECIPES_BY_NAME
        from util.stats_report.applicable_sources import (
            representative_recipe_service_location, _resolve_accessibility)
        from util.stats_report.state_snapshot import from_char_config
        try:
            from util.autogenerated.services import SERVICES_BY_NAME
        except Exception:
            SERVICES_BY_NAME = {}
    except Exception:
        return None
    recipe = RECIPES_BY_NAME.get(recipe_name)
    if recipe is None:
        return None
    skill = getattr(recipe, 'skill', None)
    skill = (skill if isinstance(skill, str) else getattr(skill, 'name', '')).lower()
    if not skill:
        return None
    try:
        snap = from_char_config(char_config or {}, {})
        unlocked, locked = _resolve_accessibility(char_config or {})
        loc, svc = representative_recipe_service_location(
            recipe, snap, unlocked, locked, SERVICES_BY_NAME)
    except Exception:
        return None
    if loc is None:
        return None
    return {'skill': skill, 'location': loc, 'service': svc or 'NONE',
            'quality_mode': 'recipe_quality', 'source_name': recipe_name}


def _bitmap_conn(db):
    """Resolve a raw DB connection from either a connection or a DatabaseManager.

    The bitmap engines (compute_effective_owned_bitmap / reachable_scope_bitmap)
    reach the DB through helpers that call ``.cursor()`` — a raw connection has
    it, a DatabaseManager does not (it exposes ``_get_connection()``). The FC
    base-gear/service STORE path passes the manager, so these computed NULL and
    the stale signal never persisted. Return ``(conn, release)``; for a manager
    we borrow a pooled connection and ``release`` returns it (PG pooling — a
    leaked connection wedges the single-worker box), for a connection release is
    a no-op."""
    if db is not None and hasattr(db, '_get_connection') and not hasattr(db, 'cursor'):
        conn = db._get_connection()
        return conn, (lambda: db._release_connection(conn))
    return db, (lambda: None)


def base_service_bitmap(snapshot, scope, db, char_config=None) -> Optional[str]:
    """Hex reachable-service bitmap for the base recipe's service, or None.

    Same engine as the chests_recipes service check: a service unlock
    (reputation / level / gear-keyword / region) changes this and flags the
    row stale. Accessibility resolved from char_config, matched on the read
    side."""
    if not scope:
        return None
    try:
        from util.stats_report.applicable_sources import _resolve_accessibility
        _ur, _ll = _resolve_accessibility(char_config or {})
    except Exception:
        _ur, _ll = None, set()
    conn, _release = _bitmap_conn(db)
    try:
        from util.autogenerated.recipes import RECIPES_BY_NAME
        from util.stats_report.service_bitmap import reachable_scope_bitmap
        r = RECIPES_BY_NAME.get(scope.get('source_name'))
        rsvc = getattr(r, 'service', None) if r else None
        bm = reachable_scope_bitmap(snapshot, conn, rsvc, _ur, _ll)
        if isinstance(bm, (bytes, bytearray)):
            return bytes(bm).hex()
    except Exception:
        return None
    finally:
        _release()
    return None


def base_dominance_bitmap(snapshot, scope, db) -> Optional[str]:
    """Hex-encoded dominance bitmap for a base-node scope under a given
    character snapshot. The quality/variant-invariant crafting-gear pool for the
    recipe's (skill, location, service) at recipe_quality mode. Returns None on
    any failure (treated as 'no base signal', never flags)."""
    if not scope:
        return None
    conn, _release = _bitmap_conn(db)
    try:
        from util.stats_report.effective_bitmap import compute_effective_owned_bitmap
        bm = compute_effective_owned_bitmap(
            snapshot, scope.get('skill'), scope.get('location'),
            scope.get('service', 'NONE'), scope.get('quality_mode', 'recipe_quality'),
            db=conn, required_keywords=None)
        if isinstance(bm, (bytes, bytearray)):
            return bytes(bm).hex()
    except Exception:
        return None
    finally:
        _release()
    return None


def _route_meta(cand, gd):
    """(route_key, route_type, source_id, skill, label) for a route_candidates
    entry. route_key is the stable id stored per route (e.g.
    'recipe:Smelt into ectoplasm' / 'activity:Ectoplasm fishing')."""
    rtype = cand.get('type')
    sid = cand.get('source_id')
    route_key = f"{rtype}:{sid}"
    skill = None
    label = cand.get('label') or sid
    try:
        if rtype == 'recipe':
            from util.autogenerated.recipes import RECIPES_BY_NAME
            r = RECIPES_BY_NAME.get(sid)
            if r is not None:
                sk = getattr(r, 'skill', None)
                skill = sk if isinstance(sk, str) else getattr(sk, 'name', None)
                label = f"{getattr(r, 'name', sid)} ({skill} Lv.{getattr(r, 'level', '')})"
        elif rtype == 'activity':
            a = (gd.get('activities', {}) or {}).get(sid)
            if a is not None:
                sk = getattr(a, 'skill', None)
                skill = sk if isinstance(sk, str) else getattr(sk, 'name', None)
                label = getattr(a, 'name', sid)
    except Exception:
        pass
    return route_key, rtype, sid, (skill.lower() if isinstance(skill, str) else skill), label


def solve_item_routes(output_ref, session_data, ui_config=None, *, gd=None,
                      log=None, leaf_memo=None, fast=False):
    """Solve EVERY top-level route for one item — each producing recipe AND each
    gather route — across variants x qualities. Returns a list of route dicts
    {route_key, route_type, source_id, skill, label,
     details: {variant: {quality: cell_detail|None}}}.

    Empty list when the item has fewer than 2 real routes (nothing to choose),
    so single-route items store nothing and stay on the winner cell only. Each
    route is pinned at the ROOT and solved exactly like the winner; deeper nodes
    still auto-resolve."""
    if log is None:
        def log(*_a, **_k):
            pass
    from ui.crafting_tree import build_crafting_tree, route_candidates
    if gd is None:
        from ui.crafting_tree import _load_game_data
        gd = _load_game_data()
    try:
        nodes = build_crafting_tree(output_ref, gd, session_data)
        _force_auto(nodes)
    except Exception as e:  # noqa: BLE001
        log(f"[fc-routes] build failed {output_ref}: {e!r}")
        return []
    root = next((n for n in nodes if n.get('parent_id') in (None, '')), None)
    if root is None:
        return []
    cands = route_candidates(root.get('available_sources') or [],
                             skip_shops=True, skip_chests=True,
                             target_quality='Normal', item_ref=output_ref)
    # Only recipe + gather(activity) routes are user-chosen craft alternatives.
    cands = [c for c in cands if c.get('type') in ('recipe', 'activity')]
    if len(cands) < 2:
        return []
    is_item = _is_quality_bearing(output_ref)
    quals = list(QUALITIES) if is_item else [QUALITIES[0]]
    routes = []
    for cand in cands:
        rk, rtype, sid, skill, label = _route_meta(cand, gd)
        det = {v: {} for v in VARIANTS}
        for variant in VARIANTS:
            for q in quals:
                # fine@Normal of a quality-bearing Item never wins — skip (same
                # as the winner solve) so the stored cells line up 1:1.
                if is_item and variant == 'fine' and q == QUALITIES[0]:
                    det[variant][q] = None
                    continue
                try:
                    _total, cell = _solve_cell_full(
                        output_ref, variant, q, session_data, ui_config, gd, log,
                        True, compute_alternatives=True, leaf_memo=leaf_memo,
                        fast=fast, pin_root_source=cand)
                except Exception as e:  # noqa: BLE001 — never crash the batch
                    log(f"[fc-routes] solve failed {output_ref} {rk} {variant}/{q}: {e!r}")
                    cell = None
                det[variant][q] = cell
        routes.append({'route_key': rk, 'route_type': rtype, 'source_id': sid,
                       'skill': skill, 'label': label, 'details': det})
    return routes


def persist_fastest_craft(db, session_uuid, item_ref, details, owned_counts=None,
                          *, base_scope=None, base_bitmap=None, session_data=None,
                          base_svc_bitmap=None):
    """Write every (variant, quality) detail row for one item, computing the
    banked step count from the owned counts. Returns the number of rows written.

    The FINE variant deducts (and snapshots) FINE stock for its fine-capable
    materials — a fine tree consumes fine logs, so normal-log stock must not
    credit against it. When `session_data` is supplied the fine owned map is
    resolved per fine variant; otherwise it falls back to `owned_counts` (normal)
    for both variants (legacy behavior)."""
    owned_counts = owned_counts or {}
    try:
        from util.stats_report.optimization_versions import OPTIMIZATION_VERSIONS as _OV
        _fc_version = int(_OV.get('fastest_craft', 1))
    except Exception:
        _fc_version = 1
    # Intern this run's optimize-time character_level for the tool-slot
    # staleness check. session_data is the char_config; fall back to the stored
    # session when it is absent.
    _esid = None
    try:
        from util.stats_report.state_snapshot import from_char_config as _from_cc
        _cc = session_data
        if not _cc:
            _cc = (db.get_session(session_uuid) or {}).get('character_config') or {}
        _esid = db.get_or_create_extra_scopes_id(
            getattr(_from_cc(_cc, {}), 'character_level', None))
    except Exception:
        _esid = None
    written = 0
    for variant, qmap in (details or {}).items():
        for quality, d in (qmap or {}).items():
            if not d:
                continue
            offsets = d.get('offsets') or {}
            # Fine variant: resolve fine-aware owned for this cell's materials so
            # the banked math and the (i) tooltip both reflect fine stock.
            if variant == 'fine' and session_data is not None:
                oc = owned_counts_for_refs(list(offsets.keys()), session_data,
                                           use_fine=True)
            else:
                oc = owned_counts
            banked = compute_with_banked(d.get('total_steps'), d.get('root_self'),
                                         offsets, oc)
            needed_owned = {ref: oc.get(ref, 0) for ref in offsets}
            db.upsert_fastest_craft_result(
                session_uuid, item_ref, variant, quality,
                base_gearset_export=d.get('base_gearset_export'),
                total_steps=d.get('total_steps'), with_banked_steps=banked,
                root_self_steps=d.get('root_self'),
                child_quantities=d.get('child_quantities'),
                material_offsets=offsets, needed_owned_counts=needed_owned,
                subtree_scope_keys=d.get('subtree_scope_keys'),
                base_dominance_bitmap=base_bitmap, base_scope=base_scope,
                node_services=d.get('node_services'),
                slot_alternatives=d.get('slot_alternatives'),
                optimization_version=_fc_version, extra_scopes_id=_esid,
                base_service_bitmap=base_svc_bitmap)
            written += 1
    return written


def persist_fastest_craft_routes(db, session_uuid, item_ref, routes,
                                 owned_counts=None, *, session_data=None):
    """Write per-route rows for one item (fastest_craft_routes). Deletes the
    item's old routes first, writes each route's (variant, quality) cell with
    its banked step count, and marks the cheapest route is_selected per
    (variant, quality). Each recipe route stores its own base scope/bitmaps so a
    gear change for that route's skill can flag only that route stale (stage 3).
    Returns rows written."""
    if not routes:
        return 0
    owned_counts = owned_counts or {}
    _snap = None
    if session_data is not None:
        try:
            from util.stats_report.state_snapshot import from_char_config
            _snap = from_char_config(session_data or {}, {})
        except Exception:
            _snap = None
    _base_cache = {}

    def _base_signals(route):
        """(base_scope, base_dominance_bitmap, base_service_bitmap) for a recipe
        route; (None, None, None) for a gather route (no recipe base scope)."""
        if route['route_type'] != 'recipe':
            return (None, None, None)
        sid = route['source_id']
        if sid in _base_cache:
            return _base_cache[sid]
        bscope = (_base_scope_for_recipe(sid, session_data)
                  if session_data is not None else None)
        bbm = bsvc = None
        if bscope is not None and _snap is not None:
            try:
                bbm = base_dominance_bitmap(_snap, bscope, db)
                bsvc = base_service_bitmap(_snap, bscope, db)
            except Exception:
                bbm = bsvc = None
        _base_cache[sid] = (bscope, bbm, bsvc)
        return _base_cache[sid]

    db.delete_fastest_craft_routes(session_uuid, [item_ref])
    written = 0
    for variant in VARIANTS:
        # Every quality any route produced for this variant.
        quals = set()
        for r in routes:
            quals |= set((r['details'].get(variant) or {}).keys())
        for q in quals:
            # Cheapest route for this (variant, quality) is the selected one.
            totals = {}
            for r in routes:
                cell = (r['details'].get(variant) or {}).get(q)
                t = (cell or {}).get('total_steps')
                if isinstance(t, (int, float)) and t > 0:
                    totals[r['route_key']] = t
            best_rk = min(totals, key=totals.get) if totals else None
            for r in routes:
                cell = (r['details'].get(variant) or {}).get(q)
                if not cell:
                    continue
                offsets = cell.get('offsets') or {}
                if variant == 'fine' and session_data is not None:
                    oc = owned_counts_for_refs(list(offsets.keys()), session_data,
                                               use_fine=True)
                else:
                    oc = owned_counts
                banked = compute_with_banked(cell.get('total_steps'),
                                             cell.get('root_self'), offsets, oc)
                needed_owned = {ref: oc.get(ref, 0) for ref in offsets}
                bscope, bbm, bsvc = _base_signals(r)
                db.upsert_fastest_craft_route(
                    session_uuid, item_ref, variant, q, r['route_key'],
                    route_type=r['route_type'], source_id=r['source_id'],
                    skill=r['skill'], label=r['label'],
                    steps_per_craft=cell.get('total_steps'),
                    is_selected=(r['route_key'] == best_rk), is_stale=False,
                    base_gearset_export=cell.get('base_gearset_export'),
                    with_banked_steps=banked, root_self_steps=cell.get('root_self'),
                    child_quantities=cell.get('child_quantities'),
                    material_offsets=offsets, needed_owned_counts=needed_owned,
                    subtree_scope_keys=cell.get('subtree_scope_keys'),
                    base_dominance_bitmap=bbm, base_scope=bscope,
                    node_services=cell.get('node_services'),
                    slot_alternatives=cell.get('slot_alternatives'),
                    base_service_bitmap=bsvc)
                written += 1
    return written


def refresh_banked_if_stale(db, session_uuid, owned_counts, item_refs=None,
                            *, session_data=None):
    """Page-load recompute (R6): for each stored row whose owned-count snapshot
    (restricted to that item's materials) no longer matches the current owned
    counts, recompute the banked step count from the STORED material offsets
    (pure arithmetic, no re-solve) and update it. Returns the number of rows
    updated. Rows whose relevant owned counts are unchanged are left untouched.

    FINE rows use FINE-resolved owned counts (a fine tree consumes fine logs) so
    the banked math + the (i) tooltip agree. Needs `session_data` to resolve the
    fine map; without it, fine rows fall back to `owned_counts` (legacy)."""
    owned_counts = owned_counts or {}
    rows = db.get_fastest_craft_results(session_uuid, item_refs)
    updated = 0
    for row in rows:
        offsets = row.get('material_offsets') or {}
        if row.get('variant') == 'fine' and session_data is not None:
            oc = owned_counts_for_refs(list(offsets.keys()), session_data,
                                       use_fine=True)
        else:
            oc = owned_counts
        stored = row.get('needed_owned_counts') or {}
        cur = {ref: oc.get(ref, 0) for ref in offsets}
        if _owned_equal(cur, stored):
            continue
        banked = compute_with_banked(row.get('total_steps_per_craft'),
                                     row.get('root_self_steps'), offsets, oc)
        db.update_fastest_craft_banked(session_uuid, row['item_ref'], row['variant'],
                                       row['quality'], banked, cur)
        updated += 1
    return updated


def owned_counts_for_refs(refs, session_data, use_fine: bool = False) -> Dict:
    """Resolve owned stock per material ref from the session inventory, bridging
    the goals-report owned_quantities slug map (keyed by item-name slug) to the
    Material.*/Consumable.* refs the banked calc keys on. Reuses the crafting
    tree's authoritative resolver so Fastest Craft banked deductions match the
    'use banked materials' feature exactly. Returns {} when no inventory."""
    try:
        from ui.crafting_tree import _owned_quantity_for_ref
    except Exception:
        return {}
    out: Dict[str, int] = {}
    for ref in refs or ():
        if not ref:
            continue
        try:
            out[ref] = _owned_quantity_for_ref(ref, session_data, use_fine)
        except Exception:
            out[ref] = 0
    return out


def _refs_in_details(details) -> Set[str]:
    """Union of every material-offset ref across an item's (variant, quality)
    detail breakdown — the refs the banked calc can deduct owned stock for."""
    refs: Set[str] = set()
    for qmap in (details or {}).values():
        for d in (qmap or {}).values():
            if d:
                refs |= set((d.get('offsets') or {}).keys())
    return refs


def build_preview_tree(output_ref: str, session_data: dict,
                       ui_config: Optional[dict] = None, *,
                       quality: str = 'Normal', variant: str = 'normal',
                       log=None) -> Optional[Dict]:
    """Build a nested preview tree for one craftable item at a (quality, variant)
    using the EXACT optimizer, for the Phase 5 preview (R8 / task 5.7).

    Returns a recursive dict:
        {item_ref, name, icon, qty, steps_per_item, source_type, children:[...]}
    where qty is the per-one-target required units and steps_per_item is the
    node's local steps/output. None if the item can't be built."""
    if log is None:
        def log(*_a, **_k):
            pass
    from ui.crafting_tree import (build_crafting_tree, calculate_tree,
                                  _load_game_data)
    from ui.crafting_tree_exact_driver import optimize_tree_exact
    gd = _load_game_data()
    nodes = build_crafting_tree(output_ref, gd, session_data or {})
    _force_auto(nodes)
    _puc = ui_config or {}
    gs = {'target_quality': quality, 'use_fine': (variant == 'fine'),
          'skip_shops': True, 'skip_chests': True,
          # Honor the goals-report pet/consumable selection (threaded onto
          # ui_config) so the preview's gear matches the grid. Default off.
          'optimize_pets': bool(_puc.get('optimize_pets')),
          'optimize_consumables': bool(_puc.get('optimize_consumables')),
          'use_pet_ability': _puc.get('use_pet_ability', True),
          'target_quantity': 1,
          'buffer_percentage': 0.0,
          # From-scratch preview (owned ignored) so the breakdown matches the
          # grid's from-scratch total and shows the full material requirement
          # (e.g. "still needs fine pine planks") regardless of current stock.
          'use_owned_quantities': False}
    optimize_tree_exact('fastest-craft-preview', nodes, gs, session_data or {},
                        ui_config or {}, log=log)
    calculate_tree(nodes, gs, gd, session_data or {}, refresh_sources=False)
    return preview_dict_from_nodes(nodes)


def preview_dict_from_nodes(nodes) -> Optional[Dict]:
    """Nested preview dict for a calculated tree: {item_ref, name, icon, qty,
    steps_per_item, source_type, gearset_export, optimized_pet,
    optimized_consumable, children}. Shared by the Steps and XP per Recipe
    previews."""
    by_parent: Dict = {}
    root = None
    for n in nodes:
        pid = n.get('parent_id')
        if pid in (None, ''):
            root = n
        by_parent.setdefault(pid, []).append(n)
    if root is None:
        return None

    def _node(n):
        m = n.get('metrics') or {}
        try:
            spi = float(m.get('steps_per_item')) if m.get('steps_per_item') is not None else None
        except (TypeError, ValueError):
            spi = None
        try:
            qty = float(n.get('effective_quantity')) if n.get('effective_quantity') is not None else None
        except (TypeError, ValueError):
            qty = None
        gc = n.get('gear_config') or {}
        return {
            'item_ref': n.get('item_id'),
            'name': n.get('item_name'),
            'icon': n.get('icon_path'),
            'qty': qty,
            'steps_per_item': spi,
            'source_type': n.get('source_type'),
            # Per-node gear so the preview's "Gear ▸" toggle can show the same
            # mini gearset the report shows elsewhere. pet/consumable are kept
            # separately (the export string can't carry them).
            'gearset_export': gc.get('optimized_export'),
            'optimized_pet': gc.get('optimized_pet'),
            'optimized_consumable': gc.get('optimized_consumable'),
            'children': [_node(c) for c in by_parent.get(n.get('node_id'), [])],
        }
    return _node(root)


def preview_tree_from_stored(session_uuid: str, item_ref: str, variant: str,
                             quality: str, session_data: dict, db) -> Optional[Dict]:
    """Assemble the Preview mini-tree from a STORED fastest_craft_results row —
    NO re-optimization (the fast path for the per-row Preview button).

    The tree STRUCTURE comes from build_crafting_tree (catalog expansion, cheap);
    each node's steps/item + qty come from the stored material_offsets
    (cum / needed) and the root's root_self_steps. Same nested shape as
    build_preview_tree. Returns None when no stored row matches the
    (variant, quality) — the caller then falls back to the live optimizer.

    Numbers reflect the solve that produced the stored row; the structure is the
    catalog default route, so a node the solve did not touch simply has no
    steps/qty (rendered blank). Exact for default-route items (the common case)."""
    try:
        rows = db.get_fastest_craft_results(session_uuid, [item_ref]) or []
    except Exception:
        return None
    want_v = 'fine' if variant == 'fine' else 'normal'
    row = next((r for r in rows if r.get('item_ref') == item_ref
                and r.get('variant') == want_v and r.get('quality') == quality), None)
    if row is None:
        row = next((r for r in rows if r.get('item_ref') == item_ref
                    and r.get('variant') == want_v), None)
    if row is None:
        row = next((r for r in rows if r.get('item_ref') == item_ref), None)
    if row is None:
        return None
    offs = row.get('material_offsets') or {}

    def _num(x):
        try:
            v = float(x)
        except (TypeError, ValueError):
            return None
        return v if (v == v and v != float('inf')) else None

    root_self = _num(row.get('root_self_steps'))
    # A degenerate stored cell (total 0/None, usually paired with empty offsets)
    # has no usable per-node data — returning it would render blank steps/item on
    # the children. Signal a live rebuild instead (caller re-solves), which is
    # validated to produce correct per-node numbers.
    _tot = _num(row.get('total_steps_per_craft'))
    if _tot is None or _tot <= 0 or root_self is None or root_self <= 0:
        return None
    # Build the preview from the STORED solve itself (not build_crafting_tree's
    # DEFAULT route): each cell's child_quantities (ref-keyed) gives the children
    # the solve actually used, and the root's FLAT material_offsets give every
    # material's cum (per-item steps). This matches the solved route — e.g. a
    # normal pine plank made from WOOD SCRAP shows wood scrap, not the default
    # pine-logs route (which the solve didn't pick, so its node rendered blank).
    try:
        from ui.crafting_tree import _resolve_item_ref, _get_icon_path_for_ref
    except Exception:
        _resolve_item_ref = None
        _get_icon_path_for_ref = None

    def _nm(ref):
        try:
            o = _resolve_item_ref(ref) if _resolve_item_ref else None
            return getattr(o, 'name', None) or ref.split('.')[-1].replace('_', ' ').title()
        except Exception:
            return str(ref).split('.')[-1].replace('_', ' ').title()

    def _ic(ref):
        try:
            return _get_icon_path_for_ref(ref) if _get_icon_path_for_ref else None
        except Exception:
            return None

    _cellcache: Dict[str, Optional[dict]] = {item_ref: row}

    def _cell_for(ref):
        if ref in _cellcache:
            return _cellcache[ref]
        try:
            rs = db.get_fastest_craft_results(session_uuid, [ref]) or []
        except Exception:
            rs = []
        c = (next((r for r in rs if r.get('variant') == want_v
                   and r.get('quality') == 'Normal'), None)
             or next((r for r in rs if r.get('variant') == want_v), None)
             or (rs[0] if rs else None))
        _cellcache[ref] = c
        return c

    # Per-node loadout from the root cell's node_services (captured over the
    # whole solved tree, keyed by item_ref) so the preview's "Gear" toggle can
    # show each node's solved gear + pet + consumable. The root's gear is its
    # base_gearset_export; descendants' gear is node_services[ref].gear_export.
    _ns = row.get('node_services') or {}
    # GATHER leaves aren't in node_services (the craft solve pins their STEPS,
    # not their loadout), so fall back to the Fastest Target Items gearset +
    # pet/consumable for any ref that maps to a target-items scope key — the
    # same source the "Crafting tree" button's gather transplant uses.
    _use_fine = (want_v == 'fine')
    _gexp = {}
    _gload = {}
    try:
        _gexp = _gather_gearset_export_map(db, session_uuid)
        _gload = _gather_loadout_map(db, session_uuid)
    except Exception:
        _gexp, _gload = {}, {}

    def _emit(ref, qty, is_root, seen):
        steps = root_self if is_root else _num((offs.get(ref) or {}).get('cum'))
        children = []
        if ref not in seen:
            seen = seen | {ref}
            cell = row if is_root else _cell_for(ref)
            cq = (cell.get('child_quantities') if cell else None) or {}
            for cref, cneeded in cq.items():
                children.append(_emit(cref, _num(cneeded), False, seen))
        _ld = _ns.get(ref) or {}
        _gear = row.get('base_gearset_export') if is_root else _ld.get('gear_export')
        _pet = _ld.get('pet')
        _cons = _ld.get('consumable')
        if not _gear:
            # gather leaf -> target-items gearset + pet/consumable
            _k = _gather_scope_key(ref, _use_fine)
            if _k:
                _gear = _gexp.get(_k) or _gear
                _tl = _gload.get(_k) or {}
                _pet = _pet or _tl.get('pet')
                _cons = _cons or _tl.get('consumable')
        return {
            'item_ref': ref,
            'name': _nm(ref),
            'icon': _ic(ref),
            # WHOLE-CRAFT total for this material, from the stored flat
            # material_offsets[ref].needed (e.g. 182 iron ore, 91 coal, 98 maple
            # logs for a steel hatchet) — NOT the per-immediate-parent recipe
            # amount. Recipe yields mean the per-parent amounts don't simply
            # multiply to the total, so the offsets total is authoritative.
            # Falls back to the per-parent quantity when an offset is missing.
            'qty': 1.0 if is_root else (
                _num((offs.get(ref) or {}).get('needed'))
                if (offs.get(ref) or {}).get('needed') is not None else qty),
            'steps_per_item': steps,
            'source_type': None,
            'gearset_export': _gear,
            'optimized_pet': _pet,
            'optimized_consumable': _cons,
            'children': children,
        }
    return _emit(item_ref, 1.0, True, set())


def _preview_tree_from_stored_DEPRECATED(offs, root_self, _num):
    """Old default-route assembler, replaced by the solved-route recursion."""
    try:
        from ui.crafting_tree import build_crafting_tree, _load_game_data
        gd = _load_game_data()
        nodes = build_crafting_tree('', gd, {})
    except Exception:
        return None
    if not nodes:
        return None
    by_parent: Dict = {}
    root = None
    for n in nodes:
        pid = n.get('parent_id')
        if pid in (None, ''):
            root = n
        by_parent.setdefault(pid, []).append(n)
    if root is None:
        return None

    def _emit(n, is_root):
        ref = n.get('item_id')
        o = offs.get(ref) or {}
        return {
            'item_ref': ref,
            'name': n.get('item_name'),
            'icon': n.get('icon_path'),
            'qty': 1.0 if is_root else _num(o.get('needed')),
            'steps_per_item': root_self if is_root else _num(o.get('cum')),
            'source_type': n.get('source_type'),
            'children': [_emit(c, False) for c in by_parent.get(n.get('node_id'), [])],
        }
    return _emit(root, True)


def material_usage_tree(item_ref: str, session_data: dict,
                        db=None, session_uuid: str = None,
                        rows_by_ref: Optional[Dict[str, list]] = None,
                        owned_cache: Optional[dict] = None) -> Dict:
    """Nested recipe material breakdown for the "with owned materials" (i) popup,
    keyed by {variant: {quality: [nodes]}} so the tooltip can show the EXACT
    numbers for whichever (variant, quality) the row currently displays.

    Each node is {ref, name, needed, owned, enough, children}:
      • `needed` is the TOTAL units of that material the whole craft consumes
        (the stored cell's material_offsets[ref].needed — the grand total for one
        target, NOT the per-single-craft recipe amount), so the toolbox shows
        e.g. "10x Pine plank", then its full log total beneath it.
      • `owned` is the player's stock for the variant actually in use — the FINE
        stock for a fine-capable material in the FINE breakdown (so a fine row
        shows fine counts, not normal ones), normal stock otherwise.
      • `enough` is owned >= needed (lets the UI flag a shortfall and show the
        children that make up the deficit).

    Built from the SOLVED stored cells (variant/quality specific, solved route),
    so it matches the preview + headline exactly. Falls back to the catalog
    per-parent breakdown (normal/Normal only) when there are no stored rows."""
    # Fallback: catalog structure (per-parent amounts, normal owned). Used when
    # neither a pre-built row index nor the DB/stored cells are available (e.g.
    # unit tests, pre-solve).
    if rows_by_ref is None and (db is None or not session_uuid):
        legacy = _material_usage_tree_catalog(item_ref, session_data)
        return {'normal': {'Normal': legacy}} if legacy else {}
    # rows_by_ref (optional): the WHOLE session's stored cells grouped by
    # item_ref, fetched ONCE by the caller. When present we read from it instead
    # of a per-item DB query, so the solved breakdown can be built for EVERY row
    # with zero extra round-trips (that cost was the only reason the (i) tree was
    # capped to the first 120 rows, which silently degraded later rows to the
    # catalog fallback — normal-only, per-parent amounts, always-green).
    if rows_by_ref is not None:
        root_rows = list(rows_by_ref.get(item_ref) or [])
    else:
        try:
            root_rows = db.get_fastest_craft_results(session_uuid, [item_ref]) or []
        except Exception:
            root_rows = []
    if not root_rows:
        legacy = _material_usage_tree_catalog(item_ref, session_data)
        return {'normal': {'Normal': legacy}} if legacy else {}
    # Gather every material ref the item's cells reference (flat offsets union),
    # then fetch ALL their cells in one call so child recursion needs no extra
    # per-ref DB round-trips.
    mat_refs: Set[str] = set()
    for r in root_rows:
        for mref in (r.get('material_offsets') or {}).keys():
            if mref:
                mat_refs.add(mref)
    if rows_by_ref is not None:
        child_rows = [cr for mref in mat_refs for cr in (rows_by_ref.get(mref) or [])]
    else:
        try:
            child_rows = (db.get_fastest_craft_results(session_uuid, list(mat_refs))
                          if mat_refs else [])
        except Exception:
            child_rows = []
    # Index cells by (ref, variant, quality) and (ref, variant) for fallback.
    by_rvq: Dict[tuple, dict] = {}
    by_rv: Dict[tuple, dict] = {}
    for r in list(root_rows) + list(child_rows):
        ref = r.get('item_ref'); v = r.get('variant'); q = r.get('quality')
        by_rvq.setdefault((ref, v, q), r)
        by_rv.setdefault((ref, v), r)

    def _cell(ref, variant, quality):
        return (by_rvq.get((ref, variant, quality))
                or by_rvq.get((ref, variant, 'Normal'))
                or by_rv.get((ref, variant))
                or by_rv.get((ref, 'normal')))

    try:
        from ui.crafting_tree import _resolve_item_ref
    except Exception:
        _resolve_item_ref = None

    def _nm(ref, is_fine):
        base = None
        try:
            o = _resolve_item_ref(ref) if _resolve_item_ref else None
            base = getattr(o, 'name', None)
        except Exception:
            base = None
        base = base or str(ref).split('.')[-1].replace('_', ' ').title()
        return f"{base} (Fine)" if is_fine else base

    def _int(x):
        try:
            return int(round(float(x)))
        except (TypeError, ValueError):
            return 0

    # Which (variant, quality) combos the item actually has rows for.
    combos = {(r.get('variant'), r.get('quality')) for r in root_rows}
    out: Dict[str, Dict[str, List[Dict]]] = {}
    for variant, quality in combos:
        root = _cell(item_ref, variant, quality)
        if not root:
            continue
        offs = root.get('material_offsets') or {}
        _fine = (variant == 'fine')
        # Owned stock depends only on (ref, fine); when the caller shares an
        # owned_cache across every row we resolve each (ref, fine) once instead
        # of re-scanning the inventory per item/combo.
        if owned_cache is not None:
            owned = {}
            _missing = []
            for _mref in offs.keys():
                _ck = (_mref, _fine)
                if _ck in owned_cache:
                    owned[_mref] = owned_cache[_ck]
                else:
                    _missing.append(_mref)
            if _missing:
                _got = owned_counts_for_refs(_missing, session_data, use_fine=_fine) or {}
                for _mref in _missing:
                    _v = int(_got.get(_mref, 0) or 0)
                    owned_cache[(_mref, _fine)] = _v
                    owned[_mref] = _v
        else:
            owned = owned_counts_for_refs(list(offs.keys()), session_data,
                                          use_fine=_fine) or {}

        def _emit(ref, seen):
            agg = offs.get(ref) or {}
            needed = _int(agg.get('needed'))
            own = int(owned.get(ref, 0) or 0)
            # A fine-capable material shows its FINE name + fine stock in a fine
            # breakdown; a crafted intermediate (no fine variant) keeps normal.
            node = {
                'ref': ref,
                'name': _nm(ref, variant == 'fine' and _fine_variant_exists(ref)),
                'needed': needed,
                'owned': own,
                'enough': own >= needed if needed > 0 else True,
                'children': [],
            }
            if ref not in seen:
                seen = seen | {ref}
                cell = _cell(ref, variant, quality)
                cq = (cell.get('child_quantities') if cell else None) or {}
                for cref in cq.keys():
                    node['children'].append(_emit(cref, seen))
            return node

        cq0 = (root.get('child_quantities') or {})
        nodes = [_emit(cref, {item_ref}) for cref in cq0.keys()]
        if nodes:
            out.setdefault(variant, {})[quality] = nodes
    return out


def _fine_variant_exists(ref: str) -> bool:
    """True when `ref` is a Material.* with a resolvable _FINE variant."""
    try:
        from ui.crafting_tree import _rewrite_to_fine
        return _rewrite_to_fine(ref, True) != ref
    except Exception:
        return False


def _material_usage_tree_catalog(item_ref: str, session_data: dict) -> List[Dict]:
    """Nested recipe material breakdown for the "with owned materials" (i) popup.

    Returns the root item's crafted/gather inputs as a nested list
    [{ref, name, per_craft, owned, children:[...]}], recursing. `per_craft` is
    the per-PARENT recipe quantity (build_crafting_tree base_requirement_amount —
    e.g. toolbox needs 5 planks, a plank needs 2 logs); `owned` is the player's
    current stock for that material. Structure is catalog-only (owned-independent)
    so the (i) always appears, with or without owned stock."""
    try:
        from ui.crafting_tree import build_crafting_tree, _load_game_data
        gd = _load_game_data()
        nodes = build_crafting_tree(item_ref, gd, session_data or {})
    except Exception:
        return []
    if not nodes:
        return []
    by_parent: Dict = {}
    root = None
    for n in nodes:
        pid = n.get('parent_id')
        if pid in (None, ''):
            root = n
        by_parent.setdefault(pid, []).append(n)
    if root is None:
        return []
    refs = [n.get('item_id') for n in nodes if n.get('item_id')]
    try:
        owned = owned_counts_for_refs(refs, session_data) or {}
    except Exception:
        owned = {}

    def _q(x):
        try:
            return int(round(float(x)))
        except (TypeError, ValueError):
            return None

    def _emit(n):
        ref = n.get('item_id')
        return {
            'ref': ref,
            'name': n.get('item_name'),
            'per_craft': _q(n.get('base_requirement_amount')),
            'owned': int(owned.get(ref, 0) or 0),
            'children': [_emit(c) for c in by_parent.get(n.get('node_id'), [])],
        }
    return [_emit(c) for c in by_parent.get(root.get('node_id'), [])]


def _decode_export_to_item_slots(export_string):
    """Decode a gearset export to {slot: EquipmentItem} (gear slots only), for
    on-demand slot-alternative scoring. Returns {} on any failure."""
    import json as _json
    from util.gearset_utils import decode_gearset
    from util.autogenerated.equipment import Item as _Item
    out = {}
    if not export_string:
        return out
    try:
        dec = decode_gearset(export_string)
    except Exception:
        return out
    for e in (dec.get('items') or []):
        itm = e.get('item')
        if not itm or itm == 'null':
            continue
        st = e.get('type', '') or ''
        idx = e.get('index', 0) or 0
        slot = f'ring{idx + 1}' if st == 'ring' else (f'tool{idx}' if st == 'tool' else st)
        try:
            d = _json.loads(itm) if isinstance(itm, str) else itm
            obj = _Item.by_uuid(d.get('id'), quality=d.get('quality'))
            if obj is not None:
                out[slot] = obj
        except Exception:
            continue
    return out


def _compute_tree_aware_craft_alternatives(nodes, gs, gd, session_data, ui_config,
                                           quality, use_fine, db, session_uuid,
                                           want_v, log, per_slot_cap=4):
    """Populate each CRAFT node's slot_alternatives with TREE-AWARE upgrades so
    the crafting tree's "Non-owned/Locked/Hidden Upgrades" section fills after
    the "Crafting tree" button.

    The FC exact path only produces per-node LOCAL (steps_for_target) alts, which
    the summary aggregator drops for any node with children (they overstate
    savings). Here we take the local candidate list, then RE-SCORE each candidate
    by swapping it into the node's gear and re-running calculate_tree to read the
    node's true SUBTREE total-step change — the same `total_tree_steps_for_target`
    semantics the heuristic path emits, which the aggregator trusts. One
    calculate_tree per candidate (cheap arithmetic, no branch-and-bound); capped
    per slot. Caches the result to the FC cell. Requires a baseline calculate_tree
    to have run first (reads node.metrics.total_steps)."""
    from ui.crafting_tree import calculate_tree
    from ui.crafting_tree_exact_driver import (
        _build_character_from_config, _node_sorting_priority, _resolve_alt_location)
    from ui.optimize_worker import (compute_tree_node_slot_alternatives,
                                    build_hidden_items_set)
    from util.autogenerated.recipes import RECIPES_BY_NAME
    from util.autogenerated.equipment import Item as _Item
    from util.gearset_utils import encode_gearset
    character = _build_character_from_config(session_data, ui_config)
    try:
        hidden_items = build_hidden_items_set(ui_config) or set()
    except Exception:
        hidden_items = set()
    # Snapshot each node's baseline subtree total BEFORE any probe mutates it.
    base_total = {}
    for n in nodes:
        try:
            base_total[n.get('node_id')] = float((n.get('metrics') or {}).get('total_steps'))
        except (TypeError, ValueError):
            base_total[n.get('node_id')] = None

    def _recalc_node_total(n):
        calculate_tree(nodes, gs, gd, session_data, refresh_sources=False)
        try:
            return float((n.get('metrics') or {}).get('total_steps'))
        except (TypeError, ValueError):
            return None

    def _sa_is_tree_aware(_sa):
        if not isinstance(_sa, dict):
            return False
        for _grp in ('alternatives', 'locked_alternatives', 'hidden_alternatives'):
            for _lst in (_sa.get(_grp) or {}).values():
                for _alt in (_lst or []):
                    _pm = str((_alt or {}).get('primary_metric') or '')
                    if _pm.split('::', 1)[0] == 'total_tree_steps_for_target':
                        return True
        return False

    for n in nodes:
        gc = n.get('gear_config') or {}
        # Skip only when the node ALREADY has TREE-AWARE alts in the summary
        # field. We write to `tree_slot_alternatives` (NOT slot_alternatives),
        # so the full per-slot LOCAL list stays intact for the slot popups.
        if _sa_is_tree_aware(gc.get('tree_slot_alternatives')):
            continue
        if (n.get('underlying_source_type') or n.get('source_type')) != 'recipe':
            continue  # gather leaves get alts from the Target Items solve
        uid = n.get('underlying_source_id') or n.get('source_id')
        r = RECIPES_BY_NAME.get(uid)
        exp0 = gc.get('optimized_export')
        base = base_total.get(n.get('node_id'))
        if r is None or not exp0 or not base or base <= 0:
            continue
        gearset0 = _decode_export_to_item_slots(exp0)
        if not gearset0:
            continue
        _is_root = n.get('parent_id') in (None, '')
        tq = (quality if (_is_root and str(n.get('item_id') or '').startswith('Item.'))
              else 'Normal')
        sp = _node_sorting_priority(n, 'recipe', None, use_fine, quality)
        alt_loc = _resolve_alt_location(n.get('selected_location_id'), [None])
        try:
            _alts, _locked, _hidden = compute_tree_node_slot_alternatives(
                gearset0, character, 'recipe', recipe=r, service=None,
                location=alt_loc, sorting_priority=sp, target_quality=tq,
                consumable=gearset0.get('consumable'), hidden_items=hidden_items)
        except Exception as e:  # noqa: BLE001
            log(f"  [fc-build] alt enumerate failed {n.get('item_id')}: {e!r}", session_uuid)
            continue
        metric = 'total_tree_steps_for_target::' + str(tq)

        # Flatten every (group, slot, alt) candidate and keep only the most
        # promising by the worker's LOCAL delta (most-negative first). Each
        # re-score is a full calculate_tree on a large tree, so we bound the
        # count per node (node_budget) instead of re-scoring every slot — the
        # local ranking is a good proxy for which candidates are worth the
        # tree-aware check, and the result is cached to the FC cell afterward.
        def _local_delta(_a):
            try:
                return float(_a.get('delta'))
            except (TypeError, ValueError):
                return 0.0
        flat = []
        for _gname, _group in (('alternatives', _alts),
                               ('locked_alternatives', _locked),
                               ('hidden_alternatives', _hidden)):
            for slot, lst in (_group or {}).items():
                for alt in (lst or [])[:per_slot_cap]:
                    if alt.get('uuid'):
                        flat.append((_local_delta(alt), _gname, slot, alt))
        flat.sort(key=lambda t: t[0])  # most-negative local delta first
        node_budget = 16
        out = {'alternatives': {}, 'locked_alternatives': {},
               'hidden_alternatives': {}}
        scored = 0
        for _ld, _gname, slot, alt in flat:
            if scored >= node_budget:
                break
            _uuid = alt.get('uuid')
            _rar = alt.get('rarity') or alt.get('quality')
            try:
                cand = _Item.by_uuid(_uuid, quality=_rar)
            except Exception:
                cand = None
            if cand is None:
                continue
            trial = dict(gearset0)
            trial[slot] = cand
            try:
                gc['optimized_export'] = encode_gearset(trial)
            except Exception:
                continue
            new_total = _recalc_node_total(n)
            scored += 1
            if new_total is None:
                continue
            delta = new_total - base
            # Keep only genuine TREE-AWARE improvements. A candidate the LOCAL
            # scorer liked can be a net LOSS once downstream material cost is
            # counted (bug 1612aa0a); its tree-aware delta is then >= 0.
            # Dropping it keeps the section honest (only real non-owned/
            # locked/hidden upgrades show).
            if delta >= -1e-6:
                continue
            na = dict(alt)
            na['primary_metric'] = metric
            na['old_value'] = base
            na['new_value'] = new_total
            na['delta'] = delta
            na['delta_pct'] = (delta / base * 100.0) if base else 0.0
            out[_gname].setdefault(slot, []).append(na)
        new_alts = out['alternatives']
        new_locked = out['locked_alternatives']
        new_hidden = out['hidden_alternatives']
        gc['optimized_export'] = exp0  # restore the node's real gear
        if new_alts or new_locked or new_hidden:
            full = {'alternatives': new_alts, 'locked_alternatives': new_locked,
                    'hidden_alternatives': new_hidden}
            # Write to a SEPARATE field read only by the summary aggregator.
            # NOT slot_alternatives — that holds the full per-slot LOCAL list
            # the slot popups render, and clobbering it with this budget-
            # limited tree-aware subset made popups show "No better
            # alternatives". Do NOT persist to the DB either: build-tree is
            # transient by design, and writing this subset into the shared FC
            # cell corrupts the goals-report popups (which read that cell).
            n.setdefault('gear_config', {})['tree_slot_alternatives'] = full
    # Restore baseline metrics (the last probe left mutated metrics behind).
    try:
        calculate_tree(nodes, gs, gd, session_data, refresh_sources=False)
    except Exception:
        pass


def _repoint_craft_material_groups(nodes, db, session_uuid, want_v, quality, gd,
                                   session_data, log):
    """Re-point each craft node onto the recipe + input group whose inputs match
    its stored FC cell, so an opened/imported crafting tree's STRUCTURE matches
    the goals-report solve — not build_crafting_tree's default Best(auto) pick.

    Two cases, both handled here:
      • Different input groups of ONE recipe (e.g. "Smelt a gold bar" =
        Gold nugget OR Gold ore).
      • Different RECIPES that produce the SAME item, often different skills
        (e.g. Ectoplasm via Cook/fish, Smelt/rock, Cut/logs, Weave/scraps).
        These are single-group recipe sources with no material_group_index.

    _assemble_tree_from_stored pins that solve's GEAR but never its ROUTE, so the
    tree would render the default recipe's input with the saved recipe's steps —
    a mismatched, wrong total (e.g. the tree shows "Smelt into ectoplasm" from
    Ectoplasm rock while the goals report chose "Cook into ectoplasm" from
    Ectoplasm fish). Pick the recipe+group whose input item(s) are all present in
    the node's stored cell's material_offsets and switch to it via
    on_source_change, BEFORE gear is pinned. No-op when a node has fewer than two
    recipe routes, has no stored cell, or is already on the matching route.
    Mutates `nodes` in place."""
    from ui.crafting_tree import on_source_change, _load_game_data
    import re as _re
    if db is None or not session_uuid:
        return
    if gd is None:
        gd = _load_game_data()
    recipes = gd.get('recipes', {}) or {}

    def _norm(s):
        return _re.sub(r'[^a-z0-9]', '', str(s or '').lower())

    _cache: Dict[str, list] = {}

    def _rows(ref):
        if ref not in _cache:
            try:
                _cache[ref] = db.get_fastest_craft_results(session_uuid, [ref]) or []
            except Exception:
                _cache[ref] = []
        return _cache[ref]

    # Snapshot ids up front — on_source_change rebuilds the node list each call.
    craft_ids = [n.get('node_id') for n in nodes
                 if (n.get('underlying_source_type') or n.get('source_type')) in ('recipe', 'best')
                 and n.get('item_id')]
    for nid in craft_ids:
        node = next((n for n in nodes if n.get('node_id') == nid), None)
        if node is None:
            continue
        ref = node.get('item_id')
        # Candidate recipe routes: every concrete per-group entry
        # (material_group_index >= 0) AND every single-group recipe (no
        # material_group_index key). The "Best (auto)" entry (-1) is excluded.
        # Different skills can produce the same item, so single-group recipes
        # are real alternatives too — not just groups within one recipe.
        grp_srcs = [s for s in (node.get('available_sources') or [])
                    if s.get('type') == 'recipe'
                    and s.get('material_group_index') != -1]
        if len(grp_srcs) < 2:
            continue  # single route — nothing ambiguous to re-point
        rows = _rows(ref)
        row = (next((r for r in rows if r.get('variant') == want_v and r.get('quality') == quality), None)
               or next((r for r in rows if r.get('variant') == want_v and r.get('quality') == 'Normal'), None)
               or next((r for r in rows if r.get('variant') == want_v), None)
               or (rows[0] if rows else None))
        if not row:
            continue
        off_norm = {_norm(k.split('.')[-1]) for k in (row.get('material_offsets') or {}).keys()}
        if not off_norm:
            continue
        target = None
        for s in grp_srcs:
            rec = recipes.get(s.get('source_id'))
            gi = s.get('material_group_index')
            gi = gi if isinstance(gi, int) and gi >= 0 else 0  # single-group -> 0
            try:
                grp = rec.materials[gi]
            except Exception:
                continue
            names = []
            for entry in (grp or []):
                mat = entry[1] if isinstance(entry, (list, tuple)) and len(entry) > 1 else None
                nm = getattr(mat, 'name', None) or (mat.get('name') if isinstance(mat, dict) else None)
                if nm:
                    names.append(nm)
            if names and all(_norm(nm) in off_norm for nm in names):
                target = s
                break
        if target is None:
            continue
        _tgt_gi = target.get('material_group_index')
        _tgt_gi = _tgt_gi if isinstance(_tgt_gi, int) and _tgt_gi >= 0 else 0
        if (node.get('source_type') == 'recipe'
                and node.get('source_id') == target.get('source_id')
                and (node.get('selected_material_group_index') or 0) == _tgt_gi):
            continue  # already on the saved recipe + group
        try:
            nodes[:] = on_source_change(nodes, nid, target, gd, session_data, False)
            log(f"  [fc-build] re-pointed {ref} to saved recipe "
                f"{target.get('source_id')} group {_tgt_gi} ({target.get('label')})",
                session_uuid)
        except Exception as _e:  # noqa: BLE001 — re-point is best-effort
            log(f"  [fc-build] re-point {ref} failed: {_e!r}", session_uuid)


def fc_solved_tree(output_ref: str, session_data: dict,
                   ui_config: Optional[dict] = None, *,
                   quality: str = 'Normal', variant: str = 'normal', log=None,
                   gather_reuse: Optional[dict] = None,
                   chest_reuse: Optional[dict] = None,
                   db=None, session_uuid: Optional[str] = None,
                   attach_alternatives: bool = True):
    """Shared core of build_fastest_craft_tree: the FC-solved tree for one item
    (stored-cell assembly, else exact solve), with gathers pinned/transplanted
    and chest leaves reused. Returns (nodes, gs, gd). XP per Recipe builds on
    this same tree, so both features read one solved structure."""
    if log is None:
        def log(*_a, **_k):
            pass
    from ui.crafting_tree import (build_crafting_tree, calculate_tree,
                                  _load_game_data, _resolve_item_ref,
                                  apply_chest_reuse_map)
    from ui.crafting_tree_exact_driver import optimize_tree_exact
    gd = _load_game_data()
    nodes = build_crafting_tree(output_ref, gd, session_data or {})
    _force_auto(nodes)
    use_fine = (variant == 'fine')
    # Re-point each craft node's material group to the one the goals-report
    # solve actually used (read from its stored cell), BEFORE the gather-pull
    # eligibility check and the stored-cell assembly below. Without this a
    # multi-input recipe (e.g. Gold bar = nugget OR ore) opens on the fresh
    # build's default group while its pinned steps come from the saved group —
    # the nugget-vs-ore mismatch. Runs ahead of everything so the eligibility
    # check and assembly both see the corrected tree.
    if db is not None and session_uuid:
        try:
            _repoint_craft_material_groups(
                nodes, db, session_uuid, ('fine' if use_fine else 'normal'),
                quality, gd, session_data or {}, log)
        except Exception as _rpe:  # noqa: BLE001 — best-effort fidelity pass
            log(f"  [fc-build] route re-point failed: {_rpe!r}", session_uuid)
    _buc = ui_config or {}
    gs = {'target_quality': quality, 'use_fine': use_fine, 'target_quantity': 1,
          'buffer_percentage': 0.0,
          # When the stored-cell assembly bails and we re-solve (fallback), honor
          # the goals-report pet/consumable selection so the opened tree doesn't
          # silently drop pets/consumables. Default off (plain re-solve).
          'optimize_pets': bool(_buc.get('optimize_pets')),
          'optimize_consumables': bool(_buc.get('optimize_consumables')),
          'use_pet_ability': _buc.get('use_pet_ability', True),
          # Open the FC crafting tree FROM-SCRATCH (banked off): show the full
          # per-node quantities, not owned-reduced ones. calculate_tree defaults
          # use_owned_quantities TRUE, which silently reduced ×qty (e.g. pine
          # plank ×7 instead of ×20, pine logs ×0) even though the tree's
          # "Use banked materials" toggle was off. gs becomes the view's
          # global_settings too, so the toggle opens off to match. The user can
          # turn banked on in the tree to re-reduce.
          'use_owned_quantities': False,
          # Dummy pass: fill empty equip slots with free global-stat gear (see
          # _fc_settings). FC-only — the standalone crafting tree is unaffected.
          '_fc_fill_empty_slots': True}
    # Chest-leaf reuse: the exact-solve fallback (below) must honor the saved
    # Best-Chest-Farming result so a chest leaf (e.g. Miner's magnet) isn't
    # re-solved for throughput. The assembled fast path doesn't read gs, so the
    # post-assembly apply_chest_reuse_map call pins those nodes explicitly.
    if chest_reuse:
        gs['_fc_chest_reuse'] = chest_reuse
    # Decide gather-pull eligibility: need the stored gather steps (gather_reuse)
    # AND a stored gearset for EVERY gather leaf (so none renders blank).
    gather_exports = None
    gather_loadout = None
    if gather_reuse and db is not None and session_uuid:
        try:
            gather_exports = _gather_gearset_export_map(db, session_uuid)
            if not _all_gathers_have_stored_gearset(nodes, gather_exports, use_fine):
                gather_exports = None
            else:
                # Gather leaves' pet + consumable (the export string can't carry
                # them) so the opened tree shows them, not just the gear.
                gather_loadout = _gather_loadout_map(db, session_uuid)
        except Exception:
            gather_exports = None
            gather_loadout = None
    # FULL STORED-CELL ASSEMBLY (no re-solve): the goals-report solve already
    # picked every node's gearset / service / consumables / pets and stored
    # them, so pin each CRAFT node from its OWN stored FC cell and each GATHER
    # leaf from the target-items solve, then let calculate_tree roll up the
    # quantities + per-node steps from those pinned gearsets. The ONLY thing
    # recomputed is the gather amounts — there is NO branch-and-bound, which is
    # what made the button take ~40s. Engages only when EVERY craft node AND
    # gather leaf has stored data; otherwise falls back to the exact solve so a
    # node can never render blank or wrong.
    want_v = 'fine' if use_fine else 'normal'
    assembled = False
    try:
        assembled = _assemble_tree_from_stored(
            nodes, db, session_uuid, want_v, quality, gather_exports, use_fine, log,
            gather_loadout=gather_loadout)
    except Exception as _e:  # noqa: BLE001
        log(f"  [fc-build] stored-cell assembly failed ({_e!r}); solving instead",
            session_uuid)
        assembled = False
    if not assembled:
        # Fallback: the exact solve (slow path). Keep the gather-pull flags so
        # gathers still skip their own B&B when a target-items solve exists.
        if gather_exports is not None:
            gs['_fc_gather_reuse'] = gather_reuse
            gs['_fc_skip_pinned_gather_solve'] = True
        optimize_tree_exact('fastest-craft-save', nodes, gs, session_data or {},
                            ui_config or {}, log=log,
                            compute_alternatives=attach_alternatives)
    # fc-preopt A: pin gather leaves to the native target-items steps so the
    # opened crafting tree shows the SAME gather numbers as the FC grid + the
    # Fastest Target Items report (not the crafting-tree's own gather formula).
    if gather_reuse:
        try:
            pin_gather_reuse(nodes, gather_reuse, use_fine=use_fine,
                             chest_reuse=chest_reuse, game_data=gd)
        except Exception:
            pass
    # GATHER-PULL display: transplant each gather's stored target-items gearset
    # onto its node. The assembly path already did this; only the fallback
    # (solve) path's skipped gathers still need it.
    if gather_exports is not None and not assembled:
        try:
            _transplant_gather_gearsets(nodes, gather_exports, use_fine,
                                        loadout_map=gather_loadout)
        except Exception:
            pass
    if attach_alternatives:
        # Attach each node's STORED slot alternatives onto gear_config BEFORE the
        # view reads the tree, so the crafting tree's "Non-owned/Locked/Hidden
        # Upgrades" section populates on open (it aggregates every node's
        # gear_config.slot_alternatives). Craft nodes pull from their own FC cell;
        # gather leaves from the Target Items solve. Pure read — nodes with nothing
        # stored yet fill in as the user opens their slots (lazy compute + persist).
        try:
            _attach_stored_slot_alternatives(nodes, db, session_uuid, want_v, quality)
        except Exception as _att_e:  # noqa: BLE001 — never block the tree open
            log(f"  [fc-build] attach stored alternatives failed: {_att_e!r}", session_uuid)
    # Chest-leaf reuse (both paths): splice each chest leaf (e.g. Miner's
    # magnet) onto its concrete chest source and pin the saved gearset / pet /
    # consumable + steps-per-chest, so the opened tree copies the chest SOURCE
    # and gear verbatim — exactly like checking the chest on the goals report.
    # The assembled fast path never sets a chest node's source/gear, and even
    # the fallback re-solves it for throughput; this pins it after both.
    if chest_reuse:
        try:
            spoiler = bool((gs or {}).get('spoiler_protection', False))
            apply_chest_reuse_map(nodes, chest_reuse, gd, session_data or {},
                                  spoiler_protection=spoiler,
                                  log=(lambda m: log(m, session_uuid)))
        except Exception as _cr_e:  # noqa: BLE001 — never block the tree open
            log(f"  [fc-build] chest-reuse apply failed: {_cr_e!r}", session_uuid)
    return nodes, gs, gd


def build_fastest_craft_tree(output_ref: str, session_data: dict,
                             ui_config: Optional[dict] = None, *,
                             quality: str = 'Normal', variant: str = 'normal',
                             name: Optional[str] = None, log=None,
                             gather_reuse: Optional[dict] = None,
                             chest_reuse: Optional[dict] = None,
                             db=None, session_uuid: Optional[str] = None) -> Dict:
    """Build + exact-optimize the crafting tree for one item at a
    (quality, variant) and return it in the SAME shape the crafting-tree view
    saves/loads ({nodes, global_settings, summary}) WITHOUT persisting. Lets the
    "Crafting tree" button open the FC-solved tree (gearsets/locations/services
    intact) transiently, instead of re-optimizing from scratch (which produced a
    different gearset) or cluttering saved_crafting_trees on every click.
    Returns {tree_data, name, target_item_id}.

    GATHER-PULL (db + session_uuid + gather_reuse): the gathers were already
    solved as Fastest Target Items, so instead of re-running their expensive
    gear branch-and-bound we SKIP it (same fc-preopt flags the grid uses) and
    transplant each gather's STORED target-items gearset onto its node for
    display. Only engages when EVERY gather leaf has a stored gearset to show
    (else it falls back to solving gathers, so a gather can never render blank).
    Craft nodes still solve (cheap + deterministic; their route must be
    resolved, which needs the gear compare)."""
    if log is None:
        def log(*_a, **_k):
            pass
    from ui.crafting_tree import calculate_tree, _resolve_item_ref
    use_fine = (variant == 'fine')
    want_v = 'fine' if use_fine else 'normal'
    nodes, gs, gd = fc_solved_tree(output_ref, session_data, ui_config,
                                   quality=quality, variant=variant, log=log,
                                   gather_reuse=gather_reuse,
                                   chest_reuse=chest_reuse, db=db,
                                   session_uuid=session_uuid)
    calc = calculate_tree(nodes, gs, gd, session_data or {})
    # Fill the "Non-owned/Locked/Hidden Upgrades" section for craft nodes that
    # had no stored alts: compute TREE-AWARE upgrades (re-scored through
    # calculate_tree) so the aggregator keeps them. Needs the baseline calc
    # above; re-aggregates the summary after. Best-effort — never block.
    try:
        _compute_tree_aware_craft_alternatives(
            nodes, gs, gd, session_data or {}, ui_config or {}, quality, use_fine,
            db, session_uuid, want_v, log)
        calc = calculate_tree(nodes, gs, gd, session_data or {})
    except Exception as _ta_e:  # noqa: BLE001 — never block the tree open
        log(f"  [fc-build] tree-aware alternatives failed: {_ta_e!r}", session_uuid)
    summary = calc.get('summary') if isinstance(calc, dict) else None
    try:
        obj = _resolve_item_ref(output_ref)
        disp = getattr(obj, 'name', None)
    except Exception:
        disp = None
    disp = disp or output_ref.split('.')[-1].replace('_', ' ').title()
    label = name or f"{disp} — Fastest Craft ({quality}{'/Fine' if use_fine else ''})"
    return {'tree_data': {'nodes': nodes, 'global_settings': gs, 'summary': summary},
            'name': label, 'target_item_id': output_ref}


def recalc_fc_node(output_ref: str, node_ref: str, gearset_export: str,
                   session_data: dict, ui_config: Optional[dict] = None, *,
                   quality: str = 'Normal', variant: str = 'normal',
                   db=None, session_uuid: Optional[str] = None,
                   gather_reuse: Optional[dict] = None, log=None) -> Optional[Dict]:
    """Recompute ONE node's steps/item (and the root total) after the user swaps
    THAT node's gear in the preview — the craft-cell / gather-cell recalc behind
    the clickable preview gear slots.

    Rebuilds the item's assembled tree (every other node keeps its solved gear),
    forces node_ref's gear to `gearset_export`, drops any gather-steps pin so the
    swapped gear actually moves the number, then runs calculate_tree (cheap, NO
    re-optimize) and returns {node_ref, steps_per_item, root_total_steps,
    gearset_export}. None when node_ref isn't in the tree."""
    from ui.crafting_tree import calculate_tree, _load_game_data
    built = build_fastest_craft_tree(
        output_ref, session_data, ui_config, quality=quality, variant=variant,
        log=log, gather_reuse=gather_reuse, db=db, session_uuid=session_uuid)
    nodes = built['tree_data']['nodes']
    gs = dict(built['tree_data'].get('global_settings') or {})
    hit = False
    for n in nodes:
        if n.get('item_id') == node_ref:
            gc = n.setdefault('gear_config', {})
            gc['optimized_export'] = gearset_export
            gc['mode'] = 'manual'
            gc.pop('optimized_stats', None)        # force re-derive from export
            n.pop('_fc_pinned_steps_per_item', None)  # unpin so gear drives steps
            hit = True
    if not hit:
        return None
    # Recalc WITHOUT the gather-steps pin so the new gear changes the number
    # (the pin would otherwise hold the stored target-items value).
    gs.pop('_fc_gather_reuse', None)
    gs['_fc_skip_pinned_gather_solve'] = False
    gd = _load_game_data()
    calculate_tree(nodes, gs, gd, session_data or {}, refresh_sources=False)
    root = next((n for n in nodes if n.get('parent_id') in (None, '')), None)
    out = {
        'node_ref': node_ref,
        'gearset_export': gearset_export,
        'root_total_steps': ((root.get('metrics') or {}).get('total_steps')
                             if root else None),
    }
    for n in nodes:
        if n.get('item_id') == node_ref:
            out['steps_per_item'] = (n.get('metrics') or {}).get('steps_per_item')
            break
    return out


def fc_node_slot_alternatives(output_ref: str, node_ref: str, gearset: dict,
                              session_data: dict, ui_config: Optional[dict] = None,
                              *, quality: str = 'Normal', variant: str = 'normal',
                              slot: Optional[str] = None, db=None,
                              session_uuid: Optional[str] = None,
                              gather_reuse: Optional[dict] = None,
                              log=None) -> Optional[Dict]:
    """Rank item UPGRADES for one preview CRAFT node's gear slot(s) — the data
    behind the clickable preview gear slot popup's "better alternatives" list.

    `gearset` is the node's CURRENT gear as a {slot: Item/Consumable/Pet} dict
    (built by app._fc_gearset_dict_from_slots from the live preview slots).
    Mirrors the exact driver's recipe-branch alternatives pass: resolve the
    node's recipe + skill + location, build the character, then delegate to
    compute_tree_node_slot_alternatives (which locks the other slots and scores
    every non-owned candidate for each slot). Returns
    {alternatives, locked_alternatives, hidden_alternatives} (each {slot: [...]}),
    optionally narrowed to one `slot`. None when node_ref isn't in the tree; a
    wrapper of empty dicts for a non-craft (gather/bank) node.

    Alternatives are scored RELATIVE to the gearset passed in, so they reflect
    exactly what the user currently sees in the preview. Cheap: build_fastest_
    craft_tree reuses the stored-cell assembly (no B&B); only the single-slot
    candidate sweep runs."""
    if log is None:
        def log(*_a, **_k):
            pass
    _empty = {'alternatives': {}, 'locked_alternatives': {}, 'hidden_alternatives': {}}
    try:
        from ui.crafting_tree_exact_driver import (
            _build_character_from_config, _node_sorting_priority,
            _resolve_alt_location)
        from ui.optimize_worker import (compute_tree_node_slot_alternatives,
                                        build_hidden_items_set)
        from util.autogenerated.recipes import RECIPES_BY_NAME
    except Exception as e:  # noqa: BLE001
        log(f"[fc-alts] import failed: {e!r}", session_uuid)
        return _empty
    use_fine = (variant == 'fine')

    def _narrow(d):
        if not slot:
            return d
        return {'alternatives': {slot: (d.get('alternatives') or {}).get(slot, [])},
                'locked_alternatives': {slot: (d.get('locked_alternatives') or {}).get(slot, [])},
                'hidden_alternatives': {slot: (d.get('hidden_alternatives') or {}).get(slot, [])}}

    # FAST PATH — serve STORED alternatives straight from the DB with NO tree
    # build. Rebuilding the craft tree on every popup open is the "it optimizes
    # before the popup" slowness; a reopen or reload must never pay it. Only a
    # FIRST-time craft node with nothing stored yet falls through to the tree
    # build + live compute below (which then caches, so it's one-time).
    if db is not None and session_uuid:
        # Gather leaf -> the item's stored Fastest Target Items alternatives.
        try:
            gkey = _gather_scope_key(node_ref, use_fine)
            if gkey:
                got = _gather_alts_map(db, session_uuid).get(gkey)
                if got:
                    return _narrow(got)
        except Exception as e:  # noqa: BLE001
            log(f"[fc-alts] fast gather lookup failed {node_ref}: {e!r}", session_uuid)
        # Craft node -> this item's own stored FC-cell alternatives (any tree).
        try:
            rows = db.get_fastest_craft_results(session_uuid, [node_ref]) or []
            best = None
            for row in rows:
                sa = row.get('slot_alternatives')
                if not sa:
                    continue
                score = ((2 if row.get('variant') == variant else 0)
                         + (1 if row.get('quality') == quality else 0))
                if best is None or score > best[0]:
                    best = (score, sa)
            if best is not None:
                return _narrow(best[1])
        except Exception as e:  # noqa: BLE001
            log(f"[fc-alts] fast craft lookup failed {node_ref}: {e!r}", session_uuid)

    built = build_fastest_craft_tree(
        output_ref, session_data, ui_config, quality=quality, variant=variant,
        log=log, gather_reuse=gather_reuse, db=db, session_uuid=session_uuid)
    nodes = built['tree_data']['nodes']
    gs = dict(built['tree_data'].get('global_settings') or {})
    n = next((x for x in nodes if x.get('item_id') == node_ref), None)
    if n is None:
        return None
    ut = n.get('underlying_source_type') or n.get('source_type')
    # Gather (activity) leaf. The FAST PATH above already returned the STORED
    # Target Items alternatives when present. Reaching here means NOTHING was
    # stored yet (the user opened the gather node BEFORE its Target Items row
    # computed its alts), so COMPUTE them on demand the SAME way the Target
    # Items row does — the activity scorer — instead of showing nothing.
    if ut != 'recipe':
        if _is_gather_node(n):
            try:
                from ui.crafting_tree_exact_driver import (
                    _node_sorting_priority as _nsp, _resolve_alt_location as _ral)
                from util.autogenerated.activities import ACTIVITIES_BY_NAME
                aid = n.get('underlying_source_id') or n.get('source_id')
                act = ACTIVITIES_BY_NAME.get(aid)
                if act is not None:
                    character = _build_character_from_config(session_data or {}, ui_config)
                    try:
                        hidden_items = build_hidden_items_set(ui_config or {}) or set()
                    except Exception:
                        hidden_items = set()
                    _sp = _nsp(n, 'activity', None, use_fine,
                               gs.get('target_quality', quality))
                    _alt_loc = _ral(n.get('selected_location_id'),
                                    getattr(act, 'locations', None) or [None])
                    _a, _l, _h = compute_tree_node_slot_alternatives(
                        gearset, character, 'activity', activity=act,
                        location=_alt_loc, input_item=None, sorting_priority=_sp,
                        consumable=(gearset or {}).get('consumable'),
                        hidden_items=hidden_items,
                        use_fine_inputs=bool((ui_config or {}).get('use_fine_inputs', False)))
                    return _narrow({'alternatives': _a or {},
                                    'locked_alternatives': _l or {},
                                    'hidden_alternatives': _h or {}})
            except Exception as e:  # noqa: BLE001
                log(f"[fc-alts] gather compute failed for {node_ref}: {e!r}",
                    session_uuid)
        return _empty
    # CRAFT node: prefer THIS item's OWN stored craft alternatives (persisted
    # per FC cell by persist_fastest_craft). They're a property of the item's
    # craft gearset, so bamboo plank's upgrades are read from the bamboo plank
    # cell whether it's standalone or nested under a toolbox — no rebuild, no
    # recompute, instant after a reload. Falls through to a live compute only
    # when the cell has none stored (pre-feature rows, or a reuse-path cell
    # solved without alternatives).
    if db is not None and session_uuid:
        try:
            rows = db.get_fastest_craft_results(session_uuid, [node_ref]) or []
            best = None  # (score, slot_alternatives)
            for row in rows:
                sa = row.get('slot_alternatives')
                if not sa:
                    continue
                score = ((2 if row.get('variant') == variant else 0)
                         + (1 if row.get('quality') == quality else 0))
                if best is None or score > best[0]:
                    best = (score, sa)
            if best is not None:
                sa = best[1]
                alts = sa.get('alternatives') or {}
                locked = sa.get('locked_alternatives') or {}
                hidden = sa.get('hidden_alternatives') or {}
                if slot:
                    alts = {slot: alts.get(slot, [])}
                    locked = {slot: locked.get(slot, [])}
                    hidden = {slot: hidden.get(slot, [])}
                return {'alternatives': alts, 'locked_alternatives': locked,
                        'hidden_alternatives': hidden}
        except Exception as e:  # noqa: BLE001
            log(f"[fc-alts] stored craft alts lookup failed for {node_ref}: {e!r}",
                session_uuid)
    uid = n.get('underlying_source_id') or n.get('source_id')
    r = RECIPES_BY_NAME.get(uid)
    if r is None:
        log(f"[fc-alts] no recipe for node {node_ref} uid={uid!r}", session_uuid)
        return _empty
    try:
        character = _build_character_from_config(session_data or {}, ui_config)
    except Exception as e:  # noqa: BLE001
        log(f"[fc-alts] character build failed: {e!r}", session_uuid)
        return _empty
    use_fine = (variant == 'fine')
    # Per-node target quality mirrors the driver: the root Item is scored at the
    # opened quality; quality-inert materials/consumables at Normal.
    _is_root = n.get('parent_id') in (None, '')
    tq = (gs.get('target_quality', quality) if (_is_root and str(node_ref).startswith('Item.'))
          else 'Normal')
    sp = _node_sorting_priority(n, 'recipe', None, use_fine,
                                gs.get('target_quality', quality))
    try:
        hidden_items = build_hidden_items_set(ui_config or {}) or set()
    except Exception:
        hidden_items = set()
    alt_loc = _resolve_alt_location(n.get('selected_location_id'), [None])
    try:
        alts, locked, hidden = compute_tree_node_slot_alternatives(
            gearset, character, 'recipe', recipe=r, service=None,
            location=alt_loc, sorting_priority=sp, target_quality=tq,
            consumable=(gearset or {}).get('consumable'),
            hidden_items=hidden_items)
    except Exception as e:  # noqa: BLE001 — never break the popup
        log(f"[fc-alts] compute failed for {node_ref}: {e!r}", session_uuid)
        return _empty
    alts = alts or {}
    locked = locked or {}
    hidden = hidden or {}
    full = {'alternatives': alts, 'locked_alternatives': locked,
            'hidden_alternatives': hidden}
    # Lazy-cache the FULL (all-slot) map onto THIS item's own FC cell so later
    # opens — including after a reload, and anywhere this item appears in
    # another tree — read it straight from the row with no recompute. Writes to
    # the row best matching (variant, quality); best-effort, never blocks the
    # popup. (The grid solve skips alternatives for speed, so this is where the
    # item's craft alternatives first get persisted.)
    if db is not None and session_uuid and (alts or locked or hidden):
        try:
            rows = db.get_fastest_craft_results(session_uuid, [node_ref]) or []
            best = None  # (score, variant, quality)
            for row in rows:
                score = ((2 if row.get('variant') == variant else 0)
                         + (1 if row.get('quality') == quality else 0))
                if best is None or score > best[0]:
                    best = (score, row.get('variant'), row.get('quality'))
            if best is not None:
                db.update_fastest_craft_slot_alternatives(
                    session_uuid, node_ref, best[1], best[2], full)
        except Exception as e:  # noqa: BLE001 — caching is best-effort
            log(f"[fc-alts] cache write failed for {node_ref}: {e!r}", session_uuid)
    if slot:
        return {'alternatives': {slot: alts.get(slot, [])},
                'locked_alternatives': {slot: locked.get(slot, [])},
                'hidden_alternatives': {slot: hidden.get(slot, [])}}
    return full


def _assemble_tree_from_stored(nodes, db, session_uuid, want_v: str, quality: str,
                               gather_exports, use_fine: bool, log,
                               gather_loadout=None) -> bool:
    """Pin every CRAFT node's gear from its OWN stored FC cell and every GATHER
    leaf's gear from the stored target-items solve, so the opened crafting tree
    REUSES the goals-report gearsets / services / consumables / pets with NO
    re-optimization (calculate_tree then rolls up quantities + steps from the
    pinned gear).

    Returns True only when EVERY craft node has a stored gearset export AND, when
    the tree has gather leaves, every leaf has a stored target-items gearset. On
    any gap it returns False so the caller falls back to the exact solve — a
    node can therefore never render blank or with the wrong (re-solved) gear.

    Each craftable node pulls from the stored cell for ITS OWN item_ref (the
    root at the opened quality; quality-inert materials/consumables at Normal),
    whose base_gearset_export is exactly that item's crafting gearset (gear +
    consumables + pets) and whose node_services[item_ref] is the service +
    location the solve chose."""
    if db is None or not session_uuid:
        return False
    craft_nodes = [n for n in nodes
                   if (n.get('underlying_source_type') or n.get('source_type')) == 'recipe'
                   and n.get('item_id')]
    if not craft_nodes:
        return False
    has_gathers = any(_is_gather_node(n) and n.get('item_id')
                      for n in nodes)
    if has_gathers and (gather_exports is None
                        or not _all_gathers_have_stored_gearset(nodes, gather_exports, use_fine)):
        return False
    root_id = next((n.get('node_id') for n in nodes
                    if n.get('parent_id') in (None, '')), None)
    _rows_cache: Dict[str, list] = {}

    def _rows(ref):
        if ref not in _rows_cache:
            try:
                _rows_cache[ref] = db.get_fastest_craft_results(session_uuid, [ref]) or []
            except Exception:
                _rows_cache[ref] = []
        return _rows_cache[ref]

    # First pass: every craft node must resolve to a stored cell WITH a gearset
    # export. Bail (return False) on the first gap so we don't half-pin a tree.
    pins = []
    for n in craft_nodes:
        ref = n['item_id']
        rows = _rows(ref)
        row = None
        if n.get('node_id') == root_id:
            row = next((r for r in rows if r.get('variant') == want_v
                        and r.get('quality') == quality), None)
        row = (row
               or next((r for r in rows if r.get('variant') == want_v
                        and r.get('quality') == 'Normal'), None)
               or next((r for r in rows if r.get('variant') == want_v), None)
               or (rows[0] if rows else None))
        exp = row.get('base_gearset_export') if row else None
        if not exp:
            return False
        pins.append((n, row, exp))

    # Second pass: all present — pin gear + per-node LOADOUT (service, location,
    # pet, consumable) onto each node. The loadout map is the union of every
    # fetched cell's node_services; because node_services is captured over the
    # whole solved tree, the root item's cell alone carries an entry for every
    # descendant (keyed by item_ref), so gather leaves get their loadout too.
    loadout: Dict[str, dict] = {}
    for _n, row, _exp in pins:
        for k, v in (row.get('node_services') or {}).items():
            if k and v and k not in loadout:
                loadout[k] = v

    def _apply_loadout(node, ref):
        ld = loadout.get(ref) or {}
        gc = node.setdefault('gear_config', {})
        if ld.get('service_id') is not None:
            node['selected_service_id'] = ld['service_id']
        if ld.get('location_id') is not None:
            node['selected_location_id'] = ld['location_id']
        # encode_gearset() can't carry pet/consumable, so restore them onto the
        # overlay fields _get_gear_stats folds in (so the solve's pets +
        # consumables actually show + count on the opened node).
        if ld.get('pet'):
            gc['optimized_pet'] = ld['pet']
        if ld.get('consumable'):
            gc['optimized_consumable'] = ld['consumable']
        return ld

    for n, row, exp in pins:
        gc = n.setdefault('gear_config', {})
        gc['optimized_export'] = exp
        gc.setdefault('mode', 'auto')
        _apply_loadout(n, n['item_id'])
    # Gather leaves: gear from the captured per-node loadout (the gather's own
    # solved gear), falling back to the target-items gearset. Pets/consumables
    # come from the loadout too.
    if gather_exports is not None:
        try:
            _transplant_gather_gearsets(nodes, gather_exports, use_fine,
                                        loadout_map=gather_loadout)
        except Exception:
            pass
    for n in nodes:
        if not _is_gather_node(n) or not n.get('item_id'):
            continue
        ld = _apply_loadout(n, n['item_id'])
        gc = n.setdefault('gear_config', {})
        if ld.get('gear_export') and not gc.get('optimized_export'):
            gc['optimized_export'] = ld['gear_export']
            gc.setdefault('mode', 'auto')
    log(f"  [fc-build] assembled {len(pins)} craft node(s) + loadout from stored "
        f"cells; no re-solve", session_uuid)
    return True


def _gather_gearset_export_map(db, session_uuid: str) -> Dict[tuple, str]:
    """{(group_slug, item_slug): gearset_export} for every stored Fastest
    Target Items gearset — the solved gear each gather leaf can reuse for
    display. Keyed exactly as _target_items_scope_index values so a gather
    node's ref maps straight to its stored export."""
    out: Dict[tuple, str] = {}
    try:
        res = db.get_stats_report_results_latest_per_scope(session_uuid) or {}
    except Exception:
        return out
    for row in (res.get('target_items') or []):
        grp = row.get('skill_name')      # OVERLOADED: group_slug (see worker)
        item = row.get('chest_name')     # OVERLOADED: item_slug
        exp = row.get('gearset_export')
        if grp is not None and item is not None and exp:
            # An item with several producing activities (e.g. pine logs =
            # Cut pine trees OR Trellin dumpster diving) has ONE row per
            # activity under the SAME (grp, item) key. The rows arrive
            # best-first (query sorts target_items ascending by steps), so
            # keep the FIRST (best activity's) gearset — the one the gather
            # node itself selects. Last-write-wins here transplanted the
            # WORST activity's gear onto a node showing the best's steps.
            out.setdefault((grp, item), exp)
    return out


def _gather_scope_key(ref: str, use_fine: bool):
    """The target-items scope key (group_slug, item_slug) a gather leaf maps to,
    preferring the fine key in fine mode. None when the ref isn't a target item."""
    idx = _target_items_scope_index()
    if use_fine:
        fk = _target_items_fine_scope_index().get(ref)
        if fk:
            return fk
    return idx.get(ref)


def _all_gathers_have_stored_gearset(nodes, export_map, use_fine: bool) -> bool:
    """True only if EVERY gather (activity) leaf in the tree has a stored
    target-items gearset in export_map — the guard that keeps gather-pull from
    ever rendering a gather with no gear. False when there are no gathers."""
    gathers = [n for n in nodes if _is_gather_node(n) and n.get('item_id')]
    if not gathers:
        return False
    for n in gathers:
        key = _gather_scope_key(n.get('item_id'), use_fine)
        if not key or key not in export_map:
            return False
    return True


def _gather_alts_map(db, session_uuid: str) -> Dict[tuple, dict]:
    """{(group_slug, item_slug): {alternatives, locked_alternatives,
    hidden_alternatives}} from each stored Fastest Target Items row's
    metrics_json. These are the SAME slot upgrades the Target Items slot popup
    shows, so a FC gather leaf (e.g. bamboo logs under a toolbox) can display
    the EXACT SAME alternatives as its standalone Target Items row instead of
    recomputing (or showing none). Keyed like _gather_gearset_export_map."""
    import json as _json
    out: Dict[tuple, dict] = {}
    try:
        res = db.get_stats_report_results_latest_per_scope(session_uuid) or {}
    except Exception:
        return out
    for row in (res.get('target_items') or []):
        grp = row.get('skill_name')      # OVERLOADED: group_slug
        item = row.get('chest_name')     # OVERLOADED: item_slug
        if grp is None or item is None:
            continue
        mj = row.get('metrics_json')
        meta = mj if isinstance(mj, dict) else {}
        if mj and not meta:
            try:
                meta = _json.loads(mj)
            except Exception:
                meta = {}
        alts = meta.get('_slot_alternatives') or {}
        locked = meta.get('_slot_locked_alternatives') or {}
        hidden = meta.get('_slot_hidden_alternatives') or {}
        if alts or locked or hidden:
            # Best-first per (grp, item): keep the best activity's alts (see
            # _gather_gearset_export_map) — a multi-activity item must not show
            # the worst activity's upgrades.
            out.setdefault((grp, item), {'alternatives': alts,
                                         'locked_alternatives': locked,
                                         'hidden_alternatives': hidden})
    return out


def _attach_stored_slot_alternatives(nodes, db, session_uuid, variant: str, quality: str):
    """Set gear_config.slot_alternatives on each node from STORED data, so the
    crafting tree's upgrades section is populated the moment the tree opens.
    Craft nodes pull from their own FC cell (best (variant, quality) match);
    gather leaves from the Target Items solve. Pure read, best-effort; a node
    with nothing stored is simply left without alternatives (it fills in when
    the user opens that slot, which computes + persists)."""
    if db is None or not session_uuid or not nodes:
        return
    try:
        gmap = _gather_alts_map(db, session_uuid)
    except Exception:
        gmap = {}
    craft_refs = [n.get('item_id') for n in nodes
                  if (n.get('underlying_source_type') or n.get('source_type')) == 'recipe'
                  and n.get('item_id')]
    cell_alts: Dict[str, tuple] = {}  # ref -> (score, slot_alternatives)
    if craft_refs:
        try:
            for row in (db.get_fastest_craft_results(session_uuid, craft_refs) or []):
                sa = row.get('slot_alternatives')
                if not sa:
                    continue
                ref = row.get('item_ref')
                score = ((2 if row.get('variant') == variant else 0)
                         + (1 if row.get('quality') == quality else 0))
                prev = cell_alts.get(ref)
                if prev is None or score > prev[0]:
                    cell_alts[ref] = (score, sa)
        except Exception:
            pass
    for n in nodes:
        ut = n.get('underlying_source_type') or n.get('source_type')
        ref = n.get('item_id')
        if not ref:
            continue
        sa = None
        if ut == 'recipe':
            got = cell_alts.get(ref)
            sa = got[1] if got else None
        elif _is_gather_node(n):
            try:
                key = _gather_scope_key(ref, variant == 'fine')
                if key:
                    sa = gmap.get(key)
            except Exception:
                sa = None
        if sa:
            gc = n.setdefault('gear_config', {})
            gc['slot_alternatives'] = {
                'alternatives': sa.get('alternatives') or {},
                'locked_alternatives': sa.get('locked_alternatives') or {},
                'hidden_alternatives': sa.get('hidden_alternatives') or {},
            }


def _gather_loadout_map(db, session_uuid: str) -> Dict[tuple, dict]:
    """{(group_slug, item_slug): {'pet':.., 'consumable':..}} from each stored
    Fastest Target Items gearset's metrics_json — the pet + consumable the
    target-items solve picked for that gather. The gearset EXPORT string can't
    carry pet/consumable, so a gather leaf needs these to SHOW them (the FC
    craft solve pins the gather's steps but does not re-pick its pet/consumable,
    so node_services has none for it). Keyed like _gather_gearset_export_map."""
    import json as _json
    out: Dict[tuple, dict] = {}
    try:
        res = db.get_stats_report_results_latest_per_scope(session_uuid) or {}
    except Exception:
        return out
    for row in (res.get('target_items') or []):
        grp = row.get('skill_name')      # OVERLOADED: group_slug
        item = row.get('chest_name')     # OVERLOADED: item_slug
        if grp is None or item is None:
            continue
        mj = row.get('metrics_json')
        meta = mj if isinstance(mj, dict) else {}
        if mj and not meta:
            try:
                meta = _json.loads(mj)
            except Exception:
                meta = {}
        pet = meta.get('optimized_pet')
        cons = meta.get('optimized_consumable')
        if pet or cons:
            # Best-first per (grp, item): keep the best activity's pet +
            # consumable (see _gather_gearset_export_map).
            out.setdefault((grp, item), {'pet': pet, 'consumable': cons})
    return out


def _transplant_gather_gearsets(nodes, export_map, use_fine: bool,
                                loadout_map=None) -> int:
    """Set each gather (activity) leaf's optimized_export to its STORED
    target-items gearset — and its pet / consumable from loadout_map — so the
    opened tree shows the gear + pet + consumable the Fastest Target Items run
    picked (the skipped solve left them empty). Returns the count set."""
    loadout_map = loadout_map or {}
    done = 0
    for n in nodes:
        if not _is_gather_node(n) or not n.get('item_id'):
            continue
        key = _gather_scope_key(n.get('item_id'), use_fine)
        exp = export_map.get(key) if key else None
        ld = loadout_map.get(key) if key else None
        if exp or ld:
            gc = n.setdefault('gear_config', {})
            if exp:
                gc['optimized_export'] = exp
                gc.setdefault('mode', 'auto')
            if ld and ld.get('pet'):
                gc['optimized_pet'] = ld['pet']
            if ld and ld.get('consumable'):
                gc['optimized_consumable'] = ld['consumable']
            done += 1
    return done
    summary = calc.get('summary') if isinstance(calc, dict) else None
    try:
        obj = _resolve_item_ref(output_ref)
        disp = getattr(obj, 'name', None)
    except Exception:
        disp = None
    disp = disp or output_ref.split('.')[-1].replace('_', ' ').title()
    label = name or f"{disp} — Fastest Craft ({quality}{'/Fine' if use_fine else ''})"
    return {'tree_data': {'nodes': nodes, 'global_settings': gs, 'summary': summary},
            'name': label, 'target_item_id': output_ref}


def build_and_save_tree(db, session_uuid: str, output_ref: str, session_data: dict,
                        ui_config: Optional[dict] = None, *,
                        quality: str = 'Normal', variant: str = 'normal',
                        name: Optional[str] = None, gather_reuse: Optional[dict] = None,
                        log=None) -> Dict:
    """Build + optimize the crafting tree for one item at a (quality, variant)
    and persist it to saved_crafting_trees in the SAME shape the crafting-tree
    view saves/loads ({nodes, global_settings, summary}) so it opens natively
    (task 5.9). Returns {tree_id, name}.

    Forwards db / session_uuid / gather_reuse to build_fastest_craft_tree so
    Save produces the IDENTICAL tree the "Crafting tree" button opens (stored-
    cell assembly + pinned gathers). Without them the save re-solved with
    unpinned gathers, and the service frontier picked a different (wrong)
    station than the one the user saw."""
    built = build_fastest_craft_tree(output_ref, session_data, ui_config,
                                     quality=quality, variant=variant,
                                     name=name, log=log,
                                     db=db, session_uuid=session_uuid,
                                     gather_reuse=gather_reuse)
    tree_id = db.save_crafting_tree(session_uuid, built['name'], output_ref,
                                    built['tree_data'])
    return {'tree_id': tree_id, 'name': built['name']}


def group_results_for_ui(rows, name_cats=None, stale_refs=None, groups_by_ref=None,
                         owned_counts=None) -> Dict:
    """Shape stored fastest_craft_results rows into the Phase 5 UI payload.

    Groups rows by item_ref; attaches display name + pill categories
    (name_cats: ref -> (output_name, [categories])), a stale flag
    (stale_refs: set of stale item_refs), and the per-quality headline =
    min(total_steps / with_banked_steps) across the normal+fine variants. This
    is the exact object the goals-report Fastest Craft section binds to;
    keeping it pure makes the /api/fastest-craft/results contract unit-testable
    without a live request.

    owned_counts (ref -> count): when supplied, each item gets a `material_usage`
    map {variant: {materials:[{ref,name,per_craft,owned}], crafts_possible}}
    derived from the Normal-quality cell's stored material_offsets — the data the
    (i) tooltip renders (how much of each material one craft uses + how many
    crafts the current stock covers). Pure arithmetic; no solve."""
    name_cats = name_cats or {}
    stale_refs = set(stale_refs or ())
    groups_by_ref = groups_by_ref or {}
    owned_counts = owned_counts or {}
    items: Dict[str, Dict] = {}
    for r in rows:
        ref = r['item_ref']
        it = items.setdefault(ref, {'item_ref': ref, 'variants': {}})
        it['variants'].setdefault(r['variant'], {})[r['quality']] = {
            'total_steps': r.get('total_steps_per_craft'),
            'with_banked_steps': r.get('with_banked_steps'),
            'base_gearset_export': r.get('base_gearset_export'),
        }
        # Capture the Normal-quality cell's material offsets per variant for the
        # (i) tooltip's per-craft material usage (quality-inert enough for the
        # "how many of each material + how many crafts" view).
        if r.get('quality') == 'Normal':
            it.setdefault('_off', {})[r['variant']] = r.get('material_offsets') or {}
    for ref, it in items.items():
        nm, cats = name_cats.get(
            ref, (ref.split('.')[-1].replace('_', ' ').title(), []))
        it['output_name'] = nm
        it['categories'] = cats
        it['stale'] = ref in stale_refs
        # Master category key (gear/tools/cons/mat) for the grouped report
        # layout; falls back to None when not supplied (callers without the
        # enumeration map, e.g. some unit tests).
        it['group'] = groups_by_ref.get(ref)
        # Items activate the quality axis (6 qualities); materials/consumables
        # are quality-inert → the UI shows a variant dropdown, no quality one.
        it['quality_bearing'] = _is_quality_bearing(ref)
        headline: Dict[str, Dict] = {}
        for q in QUALITIES:
            tot = [v[q]['total_steps'] for v in it['variants'].values()
                   if v.get(q) and v[q].get('total_steps') is not None
                   and v[q]['total_steps'] > 0]
            bnk = [v[q]['with_banked_steps'] for v in it['variants'].values()
                   if v.get(q) and v[q].get('with_banked_steps') is not None
                   and v[q]['with_banked_steps'] > 0]
            headline[q] = {'total_steps': min(tot) if tot else None,
                           'with_banked_steps': min(bnk) if bnk else None}
        it['headline'] = headline
        # Per-variant material usage for the (i) tooltip.
        mu: Dict[str, Dict] = {}
        for variant, offs in (it.pop('_off', {}) or {}).items():
            mats = []
            crafts_possible = None
            for mref, agg in (offs or {}).items():
                try:
                    per = float((agg or {}).get('needed') or 0.0)
                except (TypeError, ValueError):
                    per = 0.0
                if per <= 0:
                    continue
                own = int(owned_counts.get(mref, 0) or 0)
                mats.append({
                    'ref': mref,
                    'name': mref.split('.')[-1].replace('_', ' ').title(),
                    'per_craft': round(per, 2),
                    'owned': own,
                })
                cp = int(own // per) if per > 0 else 0
                crafts_possible = cp if crafts_possible is None else min(crafts_possible, cp)
            if mats:
                mats.sort(key=lambda m: m['name'])
                mu[variant] = {'materials': mats,
                               'crafts_possible': crafts_possible if crafts_possible is not None else 0}
        if mu:
            it['material_usage'] = mu
    return items


# ── cross-run reuse plan (Start-time) ───────────────────────────────────────
# The browser solve runs with db=None (Pyodide) and the stale detector is NOT
# in the bundle, so fresh-vs-stale cannot be decided client-side. The server
# computes a PLAN at Start: which selected FC cells are fresh (reuse) vs todo
# (solve = stale OR missing), plus how many target-item rows are still missing,
# yielding a fixed, non-growing progress denominator. These two helpers are the
# PURE core (no DB) so they unit-test without a browser; the DB-bound inputs
# (stored rows, stale set via live_stale_items, target-items-missing count) are
# gathered by the /api/fastest-craft/plan endpoint and passed in.
def expanded_fastest_craft_refs(selected_ids: Optional[Set[str]], *,
                                max_items: Optional[int] = None,
                                expand_intermediates: bool = True) -> List[str]:
    """The ordered output_refs run_fastest_craft WOULD solve for a selection.

    Mirrors run_fastest_craft's own enumeration + auto-expand EXACTLY so the
    plan's fresh/todo partition lines up 1:1 with the solve order (crafted
    intermediates — e.g. planks — prepended, sorted, then the selected seeds in
    output_name order). Pure / catalog-only; no DB, no solve."""
    items = enumerate_craftable_items(selected_ids)
    if max_items is not None:
        items = items[:max_items]
    refs = [it['output_ref'] for it in items]
    if expand_intermediates:
        try:
            seeds = set(refs)
            extra = sorted(intermediate_crafted_refs(seeds) - seeds)
            refs = extra + refs
        except Exception:  # noqa: BLE001 — auto-expand is best-effort (matches run_)
            pass
    seen: Set[str] = set()
    ordered: List[str] = []
    for r in refs:
        if r and r not in seen:
            seen.add(r)
            ordered.append(r)
    return ordered


def plan_fastest_craft(expanded_refs, *, stored_refs, stale_refs,
                       target_items_missing: int = 0) -> Dict:
    """Partition the FC output refs that WOULD be solved into FRESH (reuse the
    stored fastest_craft_results row) vs TODO (solve), and compute the stable,
    non-growing progress denominator.

    An output is TODO when it is MISSING (no stored row) OR STALE; otherwise it
    is FRESH and reused for display. Order is preserved so crafted deps still
    precede their parents in the solve list.

    expanded_refs: ordered refs from expanded_fastest_craft_refs(...).
    stored_refs:   refs that have a stored row (present in fastest_craft_results).
    stale_refs:    refs whose stored row is STALE — from live_stale_items(...).
                   Per the product rule, staleness drives redo for FC CELLS ONLY;
                   target items are reused on presence alone (never stale-redone),
                   so their count arrives here already presence-subtracted.
    target_items_missing: count of target-item jobs still to generate
                   (presence-based, cross-run) — supplied by the caller.

    Returns {todo_refs, fresh_refs, fc_todo_cells, target_items_missing,
    denominator}. denominator = fc_todo_cells + target_items_missing — known at
    Start, only shrinks as work lands, never grows."""
    stored = set(stored_refs or ())
    stale = set(stale_refs or ())
    todo: List[str] = []
    fresh: List[str] = []
    for ref in (expanded_refs or []):
        if (ref not in stored) or (ref in stale):
            todo.append(ref)
        else:
            fresh.append(ref)
    fc_todo_cells = sum(_visible_cell_count(r) for r in todo)
    ti_missing = max(0, int(target_items_missing or 0))
    return {
        'todo_refs': todo,
        'fresh_refs': fresh,
        'fc_todo_cells': fc_todo_cells,
        'target_items_missing': ti_missing,
        'denominator': fc_todo_cells + ti_missing,
    }


_TI_NAME_INDEX: Optional[tuple] = None


def _target_items_name_index() -> tuple:
    """(name -> (group,item) base, name -> (group,item) fine) over every
    activity-droppable material, keyed by the material's DISPLAY NAME (what a
    recipe input MaterialInstance exposes). Mirrors _target_items_scope_index
    but name-keyed, so the all-routes recipe walk — which sees input names, not
    refs — can map a gathered input to its target_items scope. Cached."""
    global _TI_NAME_INDEX
    if _TI_NAME_INDEX is not None:
        return _TI_NAME_INDEX
    base: Dict[str, tuple] = {}
    fine: Dict[str, tuple] = {}
    try:
        import util.walkscape_constants  # noqa: F401
        from util.autogenerated.activities import ACTIVITIES_BY_NAME
        from util.stats_report.target_items import classify_drop_entry_all
    except Exception:
        _TI_NAME_INDEX = ({}, {})
        return _TI_NAME_INDEX
    for activity in ACTIVITIES_BY_NAME.values():
        drops = list(getattr(activity, 'drop_table', None) or []) + \
                list(getattr(activity, 'secondary_drop_table', None) or [])
        for d in drops:
            try:
                for (group_slug, item_slug, name, _ref, is_fine) in \
                        classify_drop_entry_all(d, include_fine=True):
                    if not name:
                        continue
                    (fine if is_fine else base).setdefault(
                        name, (group_slug, item_slug))
            except Exception:
                continue
    _TI_NAME_INDEX = (base, fine)
    return _TI_NAME_INDEX


def _reset_ti_name_index():
    """Test hook: drop the cached name index."""
    global _TI_NAME_INDEX
    _TI_NAME_INDEX = None


def route_gather_keys_by_ref(output_refs, recipes_by_name=None) -> Dict[str, Set[str]]:
    """Per-output version of all_route_gather_keys: the gather-key CLOSURE of
    EACH output ref on its own (its own recipe routes, transitively through
    crafted inputs). Returns {ref: set(keys)}.

    The gather→craft OVERLAP scheduler needs this: a craft cell can start the
    moment ITS gathers are solved (each FC craft solves its own full subtree
    independently, so it never waits on another craft CELL — only on the raw
    materials it pulls). The union over all refs equals all_route_gather_keys,
    which is asserted in tests, so the plan denominator is unaffected."""
    if recipes_by_name is None:
        import util.walkscape_constants  # noqa: F401
        from util.autogenerated.recipes import RECIPES_BY_NAME as recipes_by_name
    # Shared indices (built ONCE, reused for every root) — same construction as
    # all_route_gather_keys so the two agree key-for-key.
    recipes_for_output: Dict[str, list] = {}
    for recipe in recipes_by_name.values():
        oref = getattr(recipe, 'output_item', None)
        if oref:
            recipes_for_output.setdefault(oref, []).append(recipe)
    name_to_ref = _craftable_name_to_ref(recipes_by_name)
    base_names, fine_names = _target_items_name_index()

    def _closure(root: str) -> Set[str]:
        keys: Set[str] = set()
        visited: Set[str] = set()

        def _visit(ref: str):
            if not ref or ref in visited:
                return
            visited.add(ref)
            for recipe in recipes_for_output.get(ref, ()):  # every route
                for group in (getattr(recipe, 'materials', None) or []):
                    for entry in (group or []):
                        mi = entry[1] if isinstance(entry, (tuple, list)) and len(entry) >= 2 else entry
                        nm = getattr(mi, 'name', None)
                        if not nm:
                            continue
                        hit = base_names.get(nm)
                        if hit:
                            keys.add(canonical_scope_key('target_items', hit[0], hit[1], 'NONE', 'NONE'))
                        fhit = fine_names.get(nm + ' (Fine)') or fine_names.get(nm)
                        if fhit:
                            keys.add(canonical_scope_key('target_items', fhit[0], fhit[1], 'NONE', 'NONE'))
                        cref = name_to_ref.get(nm)   # crafted input -> recurse its routes
                        if cref:
                            _visit(cref)

        _visit(root)
        return keys

    return {r: _closure(r) for r in (output_refs or ()) if r}


def all_route_gather_keys(output_refs, recipes_by_name=None) -> Set[str]:
    """Canonical target_items scope keys for EVERY activity-droppable material
    reachable through ANY recipe route of the given craftable outputs.

    Walks all recipes producing each output (not just the default route
    build_crafting_tree picks), descending through crafted inputs, and emits the
    'target_items::<group>::<item>::NONE::NONE' key (base AND fine) for each
    gathered input. This is the pre-countable, solver-independent superset the
    exact driver trials — the set target-items generation should cover so the
    Start-time denominator equals what actually gets generated. Catalog-only
    (accessibility is applied later by build_target_items_jobs); pure + cached
    indices make it unit-testable without a browser."""
    if recipes_by_name is None:
        import util.walkscape_constants  # noqa: F401
        from util.autogenerated.recipes import RECIPES_BY_NAME as recipes_by_name
    # All recipes per output (ALL routes — first-wins indexing would drop
    # alternate-route recipes like plank-from-scrap).
    recipes_for_output: Dict[str, list] = {}
    for recipe in recipes_by_name.values():
        oref = getattr(recipe, 'output_item', None)
        if oref:
            recipes_for_output.setdefault(oref, []).append(recipe)
    name_to_ref = _craftable_name_to_ref(recipes_by_name)
    base_names, fine_names = _target_items_name_index()
    keys: Set[str] = set()
    visited: Set[str] = set()

    def _visit(ref: str):
        if not ref or ref in visited:
            return
        visited.add(ref)
        for recipe in recipes_for_output.get(ref, ()):  # every route
            for group in (getattr(recipe, 'materials', None) or []):
                for entry in (group or []):
                    mi = entry[1] if isinstance(entry, (tuple, list)) and len(entry) >= 2 else entry
                    nm = getattr(mi, 'name', None)
                    if not nm:
                        continue
                    hit = base_names.get(nm)
                    if hit:
                        keys.add(canonical_scope_key('target_items', hit[0], hit[1], 'NONE', 'NONE'))
                    # Recipe inputs expose the BASE material name ("Pine logs"),
                    # but the fine index is keyed by the fine DISPLAY name
                    # ("Pine logs (Fine)"). Looking up the bare base name always
                    # missed, so fine gather keys were NEVER emitted — the plan
                    # under-counted and (worse) the fine gather was never solved,
                    # so a fine craft fell back to the NORMAL gather number
                    # (fine pine/bamboo planks showed the normal steps). Look up
                    # the fine variant by its "<name> (Fine)" key.
                    fhit = fine_names.get(nm + ' (Fine)') or fine_names.get(nm)
                    if fhit:
                        keys.add(canonical_scope_key('target_items', fhit[0], fhit[1], 'NONE', 'NONE'))
                    cref = name_to_ref.get(nm)   # crafted input -> recurse its routes
                    if cref:
                        _visit(cref)

    for r in (output_refs or ()):
        _visit(r)
    return keys


_CHEST_DROP_INDEX: Optional[Dict[str, set]] = None


def _chest_drop_index() -> Dict[str, set]:
    """item-name (lower) -> set of chest display names that drop it. Cached."""
    global _CHEST_DROP_INDEX
    if _CHEST_DROP_INDEX is not None:
        return _CHEST_DROP_INDEX
    idx: Dict[str, set] = {}
    try:
        from ui.crafting_tree import _load_game_data
        gd = _load_game_data()
        for cont in (gd.get('containers', {}) or {}).values():
            cname = getattr(cont, 'name', None)
            if not cname:
                continue
            for d in (cont.get_all_drops() or []):
                inm = getattr(d, 'item_name', None)
                if inm:
                    idx.setdefault(inm.lower(), set()).add(cname)
    except Exception:
        pass
    _CHEST_DROP_INDEX = idx
    return idx


def all_route_chest_names(output_refs, recipes_by_name=None) -> Set[str]:
    """Display names of the chests whose Best-Chest-Farming result the FC run
    needs: for every material reachable through ANY recipe route of the outputs
    that is NOT craftable and NOT a gatherable activity drop (a chest-only leaf,
    e.g. Miner's magnet from the Mining chest), the container(s) that drop it.

    Mirrors all_route_gather_keys so the FC plan can queue + reuse chests the
    SAME way it does target-item gathers. Catalog-only + cached; the chests are
    solved (with the session's gear/pet/consumable) by generate_missing_chest_rows.
    """
    if recipes_by_name is None:
        import util.walkscape_constants  # noqa: F401
        from util.autogenerated.recipes import RECIPES_BY_NAME as recipes_by_name
    recipes_for_output: Dict[str, list] = {}
    for recipe in recipes_by_name.values():
        oref = getattr(recipe, 'output_item', None)
        if oref:
            recipes_for_output.setdefault(oref, []).append(recipe)
    name_to_ref = _craftable_name_to_ref(recipes_by_name)
    base_names, fine_names = _target_items_name_index()
    chest_idx = _chest_drop_index()
    names: Set[str] = set()
    visited: Set[str] = set()

    def _visit(ref: str):
        if not ref or ref in visited:
            return
        visited.add(ref)
        for recipe in recipes_for_output.get(ref, ()):
            for group in (getattr(recipe, 'materials', None) or []):
                for entry in (group or []):
                    mi = entry[1] if isinstance(entry, (tuple, list)) and len(entry) >= 2 else entry
                    nm = getattr(mi, 'name', None)
                    if not nm:
                        continue
                    if nm in base_names or (nm + ' (Fine)') in fine_names or nm in fine_names:
                        continue  # gatherable -> target-items flow handles it
                    cref = name_to_ref.get(nm)
                    if cref:
                        _visit(cref)  # craftable -> recurse its routes
                        continue
                    for cn in chest_idx.get(nm.lower(), ()):  # chest-only leaf
                        names.add(cn)

    for r in (output_refs or ()):
        _visit(r)
    return names


def target_items_missing_count(candidate_keys, present_pairs, job_pairs) -> int:
    """Pure count of target-item JOBS still to generate for the plan denominator.

    candidate_keys: canonical 'target_items::group::item::NONE::NONE' strings
      (from all_route_gather_keys) — the materials in scope for the selection.
    present_pairs: iterable of (group_lower, item_slug) already stored for the
      SESSION (cross-run presence; reuse-on-presence, never stale-redone).
    job_pairs: iterable of (group_lower, item_slug) — ONE entry per concrete
      target_items job the generator would build (per activity, base+fine), from
      build_target_items_jobs. Counting these (restricted to candidate & missing)
      yields the exact per-source number the user expects ('bamboo logs ×2,
      wood scrap ×7, +fine').

    missing (group,item) = candidate - present; the result counts job_pairs whose
    (group,item) is missing — so bar == what generation actually writes."""
    candidate = set()
    for k in (candidate_keys or ()):
        parts = str(k).split('::')
        if len(parts) >= 3 and parts[0] == 'target_items' and parts[1] and parts[2]:
            candidate.add((parts[1].lower(), parts[2]))
    present = {((g or '').lower(), i) for (g, i) in (present_pairs or ())}
    missing = candidate - present
    return sum(1 for (g, i) in (job_pairs or ())
               if ((g or '').lower(), i) in missing)


def fc_enum_units(selected_ids: Optional[Set[str]] = None,
                  only_refs: Optional[Set[str]] = None,
                  expand_intermediates: bool = True) -> List[Dict]:
    """The (item, variant) work units for the quality-worker scheduler — the
    SAME set run_fastest_craft solves, so the parallel base/quality pipeline and
    the serial path cover identical cells.

    Mirrors run_fastest_craft's enumeration EXACTLY: enumerate craftables,
    auto-expand crafted intermediates (deps first), then restrict to only_refs
    (the /plan TODO set). For each surviving item it emits one unit per variant
    ('normal','fine').

    Each unit: {ref, name, recipe_name, variant, is_item, base_quality,
    tail_qualities, visible}. The scheduler runs ONE fc-base per unit (Normal),
    then one fc-quality per entry in tail_qualities on other workers:
      • quality-bearing Item: tails = Good..Eternal (5). Normal is a visible
        cell for the NORMAL variant and a seed-only base for FINE (engine's
        emit_base decides).
      • material/consumable (quality-inert): no tails; the Normal base is the
        single visible cell per variant.
    `visible` is _visible_cell_count_variant (6/5/1), for the progress bar."""
    items = enumerate_craftable_items(selected_ids)
    if expand_intermediates:
        try:
            seed_refs = {it['output_ref'] for it in items}
            extra_refs = intermediate_crafted_refs(seed_refs) - seed_refs
            if extra_refs:
                by_ref = {it['output_ref']: it
                          for it in enumerate_craftable_items(None)}
                items = [by_ref[r] for r in sorted(extra_refs) if r in by_ref] + items
        except Exception:  # noqa: BLE001 — auto-expand best-effort (matches run_)
            pass
    if only_refs is not None:
        _todo = set(only_refs)
        items = [it for it in items if it.get('output_ref') in _todo]
    # Per-ref gather-key closure so the OVERLAP scheduler can release each craft
    # cell the moment ITS own gathers are solved (best-effort; [] => the craft
    # just isn't gather-gated and runs once bases are reached, as before).
    try:
        _gk_by_ref = route_gather_keys_by_ref(
            [it.get('output_ref') for it in items if it.get('output_ref')])
    except Exception:  # noqa: BLE001 — gating is advisory; never block enum
        _gk_by_ref = {}
    units: List[Dict] = []
    for it in items:
        ref = it.get('output_ref')
        if not ref:
            continue
        is_item = _is_quality_bearing(ref)
        tail = list(QUALITIES[1:]) if is_item else []
        for v in VARIANTS:
            units.append({
                'ref': ref,
                'name': it.get('output_name'),
                'recipe_name': it.get('recipe_name'),
                'variant': v,
                'is_item': is_item,
                'base_quality': QUALITIES[0],
                'tail_qualities': tail,
                'visible': _visible_cell_count_variant(ref, v),
                'gather_keys': sorted(_gk_by_ref.get(ref, ())),
            })
    return units


def solve_item_variant_base(output_ref: str, session_data: dict,
                            ui_config: Optional[dict] = None, *,
                            variant: str = 'normal', with_details: bool = True,
                            fast: bool = False, log=None) -> Dict:
    """Solve the BASE (Normal quality) of one (item, variant) ONCE and return the
    solved tree + cumulative steps so the per-quality re-solves can run on OTHER
    workers without re-doing the shared base. The split is CPU-neutral: exactly
    the work solve_item_all_qualities does for this variant's base, no more.

    Returns {total, detail, nodes, cum, reusable, emit_base}:
      • nodes/cum: feed to solve_item_variant_quality for each higher quality.
      • reusable: False when the root is a quality-dependent Best(auto) route
        (then every quality must full-solve; cum is None).
      • emit_base: whether the Normal cell is a VISIBLE result (True for normal
        variant / materials; False for a quality-bearing item's fine base, which
        is only a seed)."""
    if log is None:
        def log(*_a, **_k):
            pass
    from ui.crafting_tree import build_crafting_tree, _load_game_data
    from ui.crafting_tree_exact_driver import optimize_tree_exact
    gd = _load_game_data()
    use_fine = (variant == 'fine')
    base_quality = QUALITIES[0]
    is_item = _is_quality_bearing(output_ref)
    leaf_memo: Dict[tuple, object] = {}
    nodes = None
    cum = None
    try:
        nodes = build_crafting_tree(output_ref, gd, session_data)
        _force_auto(nodes)
        built_root = next((n for n in nodes if n.get('parent_id') in (None, '')), None)
        reusable = (built_root is not None
                    and not (built_root.get('source_type') == 'best'
                             and str(built_root.get('item_id') or '').startswith('Item.')))
        gs = _fc_settings(base_quality, use_fine, ui_config, fast=fast)
        diag = optimize_tree_exact('fastest-craft', nodes, gs, session_data,
                                   ui_config or {}, log=log, return_cum=True,
                                   compute_alternatives=False, leaf_memo=leaf_memo)
        cum = diag.get('cum') if reusable else None
        cell = _record_cell(nodes, gs, gd, session_data, with_details)
    except Exception as e:  # noqa: BLE001
        log(f"[fastest-craft] base solve failed {output_ref} {variant}: {e!r}")
        cell = (None, None)
        cum = None
    if _cell_degenerate(cell):
        cell = _solve_cell_full(output_ref, variant, base_quality, session_data,
                                ui_config, gd, log, with_details,
                                compute_alternatives=False, leaf_memo=leaf_memo,
                                fast=fast)
        cum = None  # a seed/degenerate base can't seed the tails safely
    # Quality-bearing item's fine base (Normal) is a SEED only — never a visible
    # cell (fine never beats normal at a Normal target); normal + materials emit.
    emit_base = (not is_item) or (variant != 'fine')
    # Gather scope keys this base solve evaluated (incl. losing route-trial
    # candidates) — the scheduler forwards them to /local-result so the Fastest
    # Target Items rows cover every material the solve touched (parity with
    # run_fastest_craft's item_sink).
    try:
        _gk = sorted(gather_scope_keys_from_leaf_memo(
            leaf_memo, _target_items_scope_index(), _target_items_fine_scope_index()))
    except Exception:
        _gk = []
    return {
        'total': cell[0] if emit_base else None,
        'detail': cell[1] if emit_base else None,
        'nodes': nodes, 'cum': cum,
        'reusable': bool(reusable and cum is not None),
        'emit_base': emit_base,
        'gather_scope_keys': _gk,
    }


def solve_item_variant_quality(output_ref: str, nodes, cum, session_data: dict,
                               ui_config: Optional[dict] = None, *,
                               variant: str = 'normal', quality: str = 'Good',
                               with_details: bool = True, fast: bool = False,
                               log=None) -> Dict:
    """Re-solve ONE higher quality of an (item, variant) from the base's nodes +
    cum (from solve_item_variant_base) — a cheap root-only re-solve that reuses
    the quality-invariant child solves. Falls back to a full solve if the seed is
    missing/unusable. nodes is mutated (root gear), so a parallel worker must pass
    its OWN copy (the JSON round-trip across the worker boundary gives that)."""
    if log is None:
        def log(*_a, **_k):
            pass
    from ui.crafting_tree import _load_game_data
    from ui.crafting_tree_exact_driver import optimize_root_only
    gd = _load_game_data()
    use_fine = (variant == 'fine')
    leaf_memo: Dict[tuple, object] = {}
    cell = None
    if cum is not None and nodes:
        try:
            gs = _fc_settings(quality, use_fine, ui_config, fast=fast)
            if optimize_root_only('fastest-craft', nodes, gs, session_data,
                                  ui_config or {}, cum, log=log,
                                  compute_alternatives=False,
                                  leaf_memo=leaf_memo) is not None:
                cell = _record_cell(nodes, gs, gd, session_data, with_details)
        except Exception as e:  # noqa: BLE001
            log(f"[fastest-craft] quality re-solve failed {output_ref} "
                f"{variant}/{quality}: {e!r}")
            cell = None
    if cell is None or _cell_degenerate(cell):
        cell = _solve_cell_full(output_ref, variant, quality, session_data,
                                ui_config, gd, log, with_details,
                                compute_alternatives=False, leaf_memo=leaf_memo,
                                fast=fast)
    return {'total': cell[0], 'detail': cell[1]}


def run_fastest_craft(session_uuid: str, selected_ids: Optional[Set[str]],
                      session_data: dict, ui_config: Optional[dict] = None,
                      *, max_items: Optional[int] = None, progress=None,
                      with_details: bool = False, db=None,
                      owned_counts: Optional[dict] = None, log=None,
                      expand_intermediates: bool = True,
                      item_sink=None, only_refs: Optional[Set[str]] = None,
                      fast: bool = False,
                      shard_index: Optional[int] = None,
                      shard_count: Optional[int] = None,
                      gather_reuse: Optional[dict] = None) -> Dict:
    """Orchestrator (Phases 2.1/2.2 + 3 persistence): enumerate the in-scope
    craftable items and solve each across variants × qualities.

    selected_ids: prefixed chip ids (see enumerate_craftable_items); None or
    empty = every craftable output.

    progress(done, total): optional UI progress callback (Phase 2.2). A per-run
    memo dedups identical output refs. When `db` is provided, each item's results
    are persisted to `fastest_craft_results` with the banked step count computed
    from `owned_counts` (Phase 3). `with_details` (implied by db) includes the
    per-(variant, quality) detail breakdown in the return.

    Returns {'items': [{...variants, headline[, details]}], 'count': N}.
    """
    if log is None:
        def log(*_a, **_k):
            pass
    # fc-preopt A: thread the native target-items gather-steps map onto a COPY
    # of ui_config so _fc_settings carries it onto every cell's gs and
    # _record_cell pins gather leaves to the target-items number. A copy avoids
    # mutating the caller's/session ui_config. None => no pinning.
    if gather_reuse:
        ui_config = {**(ui_config or {}), '_fc_gather_reuse': gather_reuse,
                     '_fc_skip_pinned_gather_solve': True}
    want_details = with_details or (db is not None)
    items = enumerate_craftable_items(selected_ids)
    if max_items is not None:
        items = items[:max_items]
    # Auto-expand (user 2026-10-09): a selected craftable also surfaces its
    # intermediate CRAFTED inputs (e.g. a toolbox's planks) as their own output
    # rows. Applied AFTER max_items so the cap limits SELECTED seeds; a seed's
    # crafted inputs are always included. Dependencies are placed FIRST so a
    # parent solve can reuse an already-solved child; dedup is handled by `memo`.
    if expand_intermediates:
        try:
            seed_refs = {it['output_ref'] for it in items}
            extra_refs = intermediate_crafted_refs(seed_refs) - seed_refs
            if extra_refs:
                by_ref = {it['output_ref']: it
                          for it in enumerate_craftable_items(None)}
                extra_items = [by_ref[r] for r in sorted(extra_refs) if r in by_ref]
                items = extra_items + items
        except Exception as e:  # noqa: BLE001 — auto-expand is best-effort
            log(f"[fastest-craft] auto-expand failed: {e!r}")
    # Cross-run reuse (Phase 6): the /plan endpoint decided which cells are FRESH
    # (reused from storage) vs TODO (STALE or MISSING). When the caller passes
    # only_refs, solve ONLY those — the fresh cells are rendered from their
    # stored rows by the browser, never re-solved. Applied AFTER auto-expand so a
    # fresh plank is dropped from the solve set (its parent still computes it
    # inside its own tree when needed). total then counts only the TODO cells.
    if only_refs is not None:
        _todo = set(only_refs)
        items = [it for it in items if it.get('output_ref') in _todo]
    # Parallel sharding (fc-preopt Step 5): when the browser fans FC across N
    # web workers, each worker runs this with (shard_index, shard_count) and
    # keeps only its round-robin slice. The shard UNIT is (item, variant), not
    # the whole item: an item's normal and fine materials are INDEPENDENT base
    # solves (no shared work), so splitting them doubles the parallel units with
    # zero reuse lost — a toolbox-only run that used ~4 cores now uses ~8. Each
    # (item, variant, quality) cell is still solved identically, and the DB
    # upserts per (item, variant, quality), so the union across shards is the
    # same as a serial run. owned_variants[ref] = the variants THIS shard owns.
    # The shard UNIT is now (item, variant, QUALITY) — the finest cell. An item's
    # 12 cells (6 normal + 5 fine + the fine Normal seed which is never visible)
    # are INDEPENDENT enough to spread across workers: each quality re-solve is
    # its own job, so a toolbox-only run that used ~4 cores (one busy worker per
    # (item, variant)) now fans every quality across the pool (~all cores). Base
    # (Normal) is re-solved per shard that touches an (item, variant) as the seed
    # for its tails — cheap vs the idle cores it fills. Each cell is still solved
    # identically and the DB upserts per (item, variant, quality), so the union
    # across shards equals a serial run. owned_cells[ref] = {variant: {qualities}}.
    def _cells_for(ref, variant):
        if _is_quality_bearing(ref):
            # quality item: all 6 for normal; Good..Eternal for fine (the fine
            # Normal is a seed only, never a visible cell).
            return list(QUALITIES) if variant == 'normal' else list(QUALITIES[1:])
        return [QUALITIES[0]]  # material/consumable: Normal only

    owned_cells: Dict[str, Dict[str, set]] = {}
    if shard_count and shard_count > 1 and shard_index is not None:
        units = [(it, v, q) for it in items for v in VARIANTS
                 for q in _cells_for(it['output_ref'], v)]
        mine = [u for i, u in enumerate(units) if i % shard_count == int(shard_index)]
        for it, v, q in mine:
            owned_cells.setdefault(it['output_ref'], {}).setdefault(v, set()).add(q)
        items = [it for it in items if it['output_ref'] in owned_cells]
    else:
        for it in items:
            owned_cells[it['output_ref']] = {v: set(_cells_for(it['output_ref'], v))
                                             for v in VARIANTS}
    # Progress denominator = Σ cells THIS shard owns.
    total = sum(len(qs) for refmap in owned_cells.values() for qs in refmap.values())
    done = [0]

    def _emit():
        if progress:
            try:
                progress(done[0], total)
            except Exception:
                pass
    _emit()
    results = []
    memo: Dict[str, Dict] = {}  # output_ref -> solved (dedup within a run)
    reuse_memo: Dict[tuple, dict] = {}  # (ref, variant) -> {cum, gear} cross-item reuse
    # Run-scoped gather-leaf solve cache: a gather activity (e.g. "Cut pine
    # trees", "Firewood making") is solved ONCE per run and reused across every
    # item/variant/route-trial that gathers the same material, instead of
    # re-running its [MITM-ONLY] branch-and-bound each time (bug 3f845fc3: pine
    # solved 6x, firewood 2x for a 4-item run). Pure cache — results are
    # byte-identical to a fresh solve, proven by the oracle-equivalence tests.
    leaf_memo: Dict[tuple, object] = {}
    for idx, it in enumerate(items, 1):
        ref = it['output_ref']
        solved = memo.get(ref)
        # Snapshot the gather-leaf memo so we can attribute THIS item's gathers
        # (incl. its losing route-trial candidates + fine variants) for an
        # incremental per-item persist (item_sink). A cross-item cache hit adds
        # no new leaf_memo entry, so the earlier item that solved it owns it.
        _lm_before = (set(leaf_memo) if (item_sink is not None and leaf_memo is not None)
                      else None)
        if solved is None:
            def _tick():
                done[0] += 1
                _emit()
            solved = solve_item_all_qualities(ref, session_data, ui_config,
                                              log=log, with_details=want_details,
                                              solve_progress=_tick,
                                              child_memo=reuse_memo,
                                              capture_reuse=True,
                                              leaf_memo=leaf_memo, fast=fast,
                                              variants=sorted(owned_cells.get(ref, {}).keys()),
                                              qualities=({v: set(qs) for v, qs in owned_cells.get(ref, {}).items()}
                                                         if (shard_count and shard_count > 1) else None))
            memo[ref] = solved
            # Feed this item's solved subtree into the reuse memo so a later
            # PARENT that consumes it (deps are enumerated first) reuses it
            # instead of re-running its branch-and-bound.
            for _v, _r in (solved.get('reuse') or {}).items():
                reuse_memo[(ref, _v)] = _r
            if db is not None and solved.get('details'):
                try:
                    oc = owned_counts
                    if oc is None:
                        oc = owned_counts_for_refs(
                            _refs_in_details(solved['details']), session_data)
                    # Base-node dominance capture (Phase 4 gap): one bitmap per
                    # item (quality/variant-invariant crafting-gear pool) with
                    # its exact scope stored for a stable recompute.
                    _bscope = _base_scope_for_recipe(it.get('recipe_name'), session_data)
                    _bbm = None
                    _bsvc = None
                    if _bscope is not None:
                        try:
                            from util.stats_report.state_snapshot import from_char_config
                            _bsnap = from_char_config(session_data or {}, ui_config or {})
                            _bbm = base_dominance_bitmap(_bsnap, _bscope, db)
                            _bsvc = base_service_bitmap(_bsnap, _bscope, db, session_data)
                        except Exception:
                            _bbm = None
                    persist_fastest_craft(db, session_uuid, ref,
                                          solved['details'], oc,
                                          base_scope=_bscope, base_bitmap=_bbm,
                                          session_data=session_data,
                                          base_svc_bitmap=_bsvc)
                    # Stage 2: store every route this item can be made by (recipes
                    # + gather) so the report can offer a route dropdown. Only the
                    # shard that owns this item's (normal, Normal) base cell writes
                    # them — exactly once; unsharded always owns it. No-op (empty)
                    # for single-route items, so 99% of items are untouched.
                    if 'Normal' in (owned_cells.get(ref, {}).get('normal') or set()):
                        try:
                            _routes = solve_item_routes(
                                ref, session_data, ui_config, log=log,
                                leaf_memo=leaf_memo, fast=fast)
                            if _routes:
                                persist_fastest_craft_routes(
                                    db, session_uuid, ref, _routes, oc,
                                    session_data=session_data)
                        except Exception as _re:  # noqa: BLE001 — best-effort
                            log(f"[fastest-craft] route persist failed {ref}: {_re!r}")
                except Exception as e:  # noqa: BLE001 — persistence is best-effort
                    log(f"[fastest-craft] persist failed {ref}: {e!r}")
        else:
            # Deduped (identical ref already solved this run): count its visible
            # cells as done so the per-solve bar stays accurate. Count only the
            # variants THIS shard owns (variant-sharded total).
            done[0] += sum(len(qs) for qs in owned_cells.get(ref, {}).values())
            _emit()
        results.append({**it, **{k: v for k, v in solved.items() if k != 'reuse'}})
        # Incremental per-item persist (local path): hand this item + the fine-
        # aware gather keys it evaluated to the sink NOW, so a cancel keeps the
        # finished items and their Fastest Target Items rows (best-effort).
        if item_sink is not None:
            try:
                _entry = results[-1]
                _delta = {}
                if _lm_before is not None and leaf_memo is not None:
                    _delta = {k: leaf_memo[k] for k in (set(leaf_memo) - _lm_before)}
                _ikeys = sorted(gather_scope_keys_from_leaf_memo(
                    _delta, _target_items_scope_index(),
                    _target_items_fine_scope_index()))
                item_sink({'item': {k: v for k, v in _entry.items() if k != 'reuse'},
                           'gather_scope_keys': _ikeys})
            except Exception as e:  # noqa: BLE001 — never fail the run on sink
                log(f"[fastest-craft] item_sink failed {ref}: {e!r}")
    _emit()
    # Every gather leaf the run SOLVED is recorded in leaf_memo — including the
    # losing route-trial candidates the optimizer evaluated and rejected (e.g.
    # the wood-scrap plank route that lost to logs). Map each to its canonical
    # target_items scope key so the caller can generate a Fastest Target Items
    # row for ALL evaluated materials, not just the ones in the chosen trees.
    gather_keys = set()
    try:
        gather_keys = gather_scope_keys_from_leaf_memo(
            leaf_memo, _target_items_scope_index(), _target_items_fine_scope_index())
    except Exception as e:  # noqa: BLE001 — best-effort, never fail the run
        log(f"[fastest-craft] gather_scope_keys collection failed: {e!r}")
    return {'items': results, 'count': len(results),
            'gather_scope_keys': sorted(gather_keys)}


# ── Phase 4: stale-detection subscription (R7) ──────────────────────────────
def item_base_scope_key(item_ref: str) -> str:
    """Scope key for a Fastest Craft row's BASE (final-craft) node — distinct
    from the reused goals-report sub-result scope keys so the base solve can go
    stale independently of its subtree."""
    return f"fastest_craft::{item_ref}"


def row_scope_keys(row: Dict) -> list:
    """Every scope key a stored row depends on: its reused subtree scope keys
    (goals-report target/chest/chests_recipes scopes) plus its own base-node
    scope key. The row is stale iff ANY of these is stale."""
    keys = list(row.get('subtree_scope_keys') or [])
    keys.append(item_base_scope_key(row.get('item_ref')))
    return keys


def fastest_craft_stale_items(rows, is_scope_stale) -> Set[str]:
    """Return the set of item_refs whose Fastest Craft result is stale.

    `is_scope_stale(scope_key) -> bool` is supplied by the caller and backed by
    the existing goals-report scope-keyed stale detector
    (util/stats_report/stale_detector). Staleness is a pure OR over each row's
    scope keys (R7-A gear/item domination inherited transitively through the
    reused sub-result scopes; R7-B service changes inherited through the
    chests_recipes scope keys — both already modeled by the detector, so no new
    service logic is needed here). Decoupling via the predicate keeps this unit
    testable without the detector and lets the integration point map stored keys
    to the detector's live (category, subcategory, source, location, service)
    scopes.
    """
    stale: Set[str] = set()
    for row in rows or []:
        ref = row.get('item_ref')
        if ref in stale:
            continue
        for k in row_scope_keys(row):
            try:
                if is_scope_stale(k):
                    stale.add(ref)
                    break
            except Exception:
                continue
    return stale


# ── Phase 4 (cont.): live-detector adapter ──────────────────────────────────
def canonical_scope_key(category, subcategory, source_name, location, service) -> str:
    """Canonical string form of a goals-report scope tuple
    (category, subcategory, source_name, location, service). This is the SINGLE
    format shared by (a) the stored leaf subtree_scope_keys and (b) the set
    derived from the live stale detector, so fastest_craft_stale_items can OR
    them directly."""
    return "::".join('' if x is None else str(x)
                     for x in (category, subcategory, source_name, location, service))


def detector_stale_scope_keys(stale_scopes) -> Set[str]:
    """Convert util.stats_report.stale_detector.detect_stale_scopes() output
    (an iterable of StaleScope dataclasses) into the canonical scope-key set."""
    out: Set[str] = set()
    for ss in stale_scopes or []:
        out.add(canonical_scope_key(
            getattr(ss, 'category', ''), getattr(ss, 'subcategory', ''),
            getattr(ss, 'source_name', ''), getattr(ss, 'location', ''),
            getattr(ss, 'service', '')))
    return out


def stale_predicate_from_keys(stale_key_set):
    """Build the is_scope_stale(scope_key)->bool predicate consumed by
    fastest_craft_stale_items from a set of canonical stale scope keys (e.g.
    detector_stale_scope_keys(detect_stale_scopes(...)))."""
    s = set(stale_key_set or ())
    return lambda k: k in s


def live_stale_items(db, session_uuid, curr_snapshot, *, char_config=None,
                     item_refs=None, prev_snapshot=None):
    """End-to-end Phase 4 integration: compute which stored Fastest Craft items
    are stale by running the live goals-report stale detector against the
    current character snapshot and OR-ing the resulting stale scope keys over
    each row's scope keys.

    `curr_snapshot` is a util.stats_report.state_snapshot.CharacterStateSnapshot;
    `prev_snapshot` may be None (the detector's per-row + version-bump +
    newly-unlocked checks run regardless of prev, per its docstring). Returns a
    set of stale item_refs. Best-effort: any detector failure yields an empty
    stale set (nothing flagged) rather than raising.

    FC staleness is derived INSIDE the shared detector now: detect_stale_scopes
    with include_fastest_craft=True reads fastest_craft_results and emits
    category='fastest_craft' entries using the exact same machinery as every
    other category (reused-leaf inheritance, base-gear dominance bitmap,
    version bump). We pass the DB CONNECTION (db._get_connection()) because the
    detector operates on a connection (db.cursor()); passing the manager made it
    raise and silently return empty. The only FC-specific signal kept here is
    the corrupt-total self-heal (no stats_report twin)."""
    stale: Set[str] = set()
    try:
        from util.stats_report.stale_detector import detect_stale_scopes
        conn = db._get_connection()
        scopes = detect_stale_scopes(prev_snapshot, curr_snapshot, conn,
                                     session_uuid=session_uuid, char_config=char_config,
                                     include_fastest_craft=True)
        for s in scopes or []:
            if getattr(s, 'category', None) == 'fastest_craft':
                _ref = getattr(s, 'source_name', None)
                if _ref:
                    stale.add(_ref)
    except Exception:
        stale = set()
    if item_refs:
        _want = set(item_refs)
        stale = {r for r in stale if r in _want}
    rows = db.get_fastest_craft_results(session_uuid, item_refs)
    # Self-healing migration: flag any row whose stored from-scratch total is
    # CORRUPT so the next run re-solves it. A real one-craft tree costs
    # total_steps >= root_self_steps (root's own steps + its children's); a
    # stored total that is missing, <= 0, or below root_self is a degenerate
    # calc — e.g. rows written before use_owned_quantities was forced OFF in
    # _fc_settings, where summary.total_steps was owned-reduced (and fully-owned
    # chains collapsed to 0 -> stored None). Pure arithmetic over rows already
    # fetched; no re-solve here, just the redo signal.
    for row in rows:
        ref = row.get('item_ref')
        if ref in stale:
            continue
        tot = row.get('total_steps_per_craft')
        rself = row.get('root_self_steps')
        try:
            tot_f = float(tot) if tot is not None else None
        except (TypeError, ValueError):
            tot_f = None
        try:
            rself_f = float(rself) if rself is not None else None
        except (TypeError, ValueError):
            rself_f = None
        if tot_f is None or tot_f <= 0 or (
                rself_f is not None and rself_f > 0 and tot_f < rself_f - 1e-6):
            stale.add(ref)
    # (Reused-leaf inheritance, base/final-craft gear dominance, and version-bump
    # now all live in detect_stale_scopes' FC pass above — the single funnel.)
    return stale


def live_stale_routes(db, session_uuid, curr_snapshot, *, char_config=None,
                      item_refs=None, prev_snapshot=None):
    """Flag per-route Fastest Craft rows (fastest_craft_routes) stale under the
    current snapshot, using the SAME checks as live_stale_items but PER ROUTE:
    a gear / service / scope change for a route's own skill marks ONLY that
    route is_stale (e.g. new Cooking gear flags the Cook route, not the selected
    Smelt route). Sets is_stale in the DB. Returns the count of routes flagged.

    Best-effort: a detector failure degrades to the base-signal checks; any
    failure yields 0 flagged rather than raising."""
    try:
        from util.stats_report.stale_detector import detect_stale_scopes
        scopes = detect_stale_scopes(prev_snapshot, curr_snapshot, db,
                                     session_uuid=session_uuid, char_config=char_config)
        key_set = detector_stale_scope_keys(scopes)
    except Exception:
        key_set = set()
    is_scope_stale = stale_predicate_from_keys(key_set)
    try:
        rows = db.get_fastest_craft_routes(session_uuid, item_refs)
    except Exception:
        return 0

    def _route_is_stale(row):
        # 1) reused sub-scope / gather change (same OR as fastest_craft_stale_items)
        for k in row_scope_keys(row):
            try:
                if is_scope_stale(k):
                    return True
            except Exception:
                continue
        # 2) base-node gear change: recompute this route's base dominance bitmap
        scope = row.get('base_scope')
        if scope:
            stored_bm = row.get('base_dominance_bitmap')
            if stored_bm is not None:
                try:
                    cur_bm = base_dominance_bitmap(curr_snapshot, scope, db)
                except Exception:
                    cur_bm = None
                if cur_bm is not None and cur_bm != stored_bm:
                    return True
            # 3) service-unlock change for this route's base recipe
            stored_sb = row.get('base_service_bitmap')
            if stored_sb is not None:
                try:
                    cur_sb = base_service_bitmap(curr_snapshot, scope, db)
                except Exception:
                    cur_sb = None
                if cur_sb is not None and cur_sb != stored_sb:
                    return True
        return False

    from collections import defaultdict
    stale_by_cell = defaultdict(list)
    for row in rows:
        if row.get('is_stale'):
            continue  # already flagged — leave it
        try:
            if _route_is_stale(row):
                cell = (row.get('item_ref'), row.get('variant'), row.get('quality'))
                stale_by_cell[cell].append(row.get('route_key'))
        except Exception:
            continue
    n = 0
    for (ref, variant, quality), rks in stale_by_cell.items():
        try:
            n += db.mark_fastest_craft_routes_stale(session_uuid, ref, variant, quality, rks)
        except Exception:
            continue
    return n
