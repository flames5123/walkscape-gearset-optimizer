/**
 * StatsReportPage
 *
 * Full-page panel for bulk optimization stats reports.
 * Follows the TravelConfigPage pattern (standalone ES6 module, not extending Component).
 *
 * Nav icon states: idle | running | unread
 * URL hash: #stats-report
 */

import api from './api.js';
import store from './state.js';

import { formatFixed } from './utils/number-format.js';
import { decodeGearsetSlots, renderMiniGearPreview, activityIdFromName } from './utils/gearset-decode.js';
import { SettingsPanel, Toggle } from './components/settings-panel.js';
import { createStandardOptimizerChips, createIncludeUnavailableChip } from './components/optimizer-chips.js';
import { getPetIconPath } from './utils/pet-utils.js';
import { wireInfoIcons } from './info-popover.js';
import { CONSUMABLE_OPTIONS_INFO_ICON_HTML } from './utils/consumable-options-info.js';
import { maybeShowLocalSpeedWarning } from './local-speed-warning.js';
import { wireDropAnchor } from './drop-item-popover.js';
import { resolveItemIcon } from './utils/resolve-item-icon.js';
import { buildServiceStatsPopoverHtml, serviceHasStats } from './utils/service-stats-popover.js';
import { resetLocalGoalsReport, terminateLocalComputeWorkers } from './local-compute.js';
import { buildGoalsReportConfig, applyGoalsReportConfig } from './utils/goals-report-selection.js';
import { chestSubcategory, targetItemScope, rowMatchesResetScope } from './utils/goals-report-subcat-reset.js';
import { injectGoalsReportAddToTracker } from './components/goals-report-add-to-tracker.js';
import { installXpPerRecipe } from './components/xp-per-recipe-section.js';
import { copyAndLaunchGearset } from './utils/gearset-link.js';

// ============================================================================
// CONSTANTS
// ============================================================================

const CATEGORIES = [
    { key: 'xp', label: 'Best XP/Step Activity per Skill', hasSkillFilter: true },
    { key: 'new_items', label: 'Fastest New Item Activities', hasSkillFilter: false, hasKindFilter: true },
    { key: 'chests', label: 'Best Chest Farming for Activities', hasSkillFilter: false },
    { key: 'chests_recipes', label: 'Best Chest Farming for Recipes', hasSkillFilter: false },
    { key: 'coins', label: 'Best Coin Farming Activities', hasSkillFilter: true },
    { key: 'target_items', label: 'Fastest Target Item Activities', hasSkillFilter: false },
    { key: 'fastest_craft', label: 'Steps per Recipe', hasSkillFilter: false, featureGate: 'fastest_craft_goals' },
    // Solved server-side (see components/xp-per-recipe-section.js); chips are
    // the artisan skills only.
    { key: 'xp_per_recipe', label: 'XP per Recipe', hasSkillFilter: true, skillGroups: ['Artisan'], featureGate: 'xp_per_recipe_goals' },
];

const isCategoryVisible = (cat) => !cat.featureGate || !!window._featureFlags?.[cat.featureGate];

const CATEGORY_METRIC_LABELS = {
    xp: 'XP/step',
    new_items: 'steps/item',
    chests: 'Steps/chest',
    chests_recipes: 'Steps/chest',
    coins: 'Coins/1k steps',
    target_items: 'steps/item',
};

// Single-completion activities (can only ever be done once) and the custom
// stat id that flags their completion. When a result row's activity is in
// this map, an "Already done" button renders on the row (mirrors the
// new-item hide button) that sets the custom stat and drops the activity
// from the report. Mirrors SINGLE_COMPLETION_ACTIVITIES in
// util/scrapers/scrape_activities.py. Currently just "Repair the bank".
const SINGLE_COMPLETION_ACTIVITY_STAT = {
    'Repair the bank': 'repair_the_bank',
};

// Skill icon/color map keyed by lowercase skill id
const SKILL_META = {
    agility: { icon: '/assets/icons/text/skill_icons/agility.svg', color: 'var(--skill-agility-color, #F05FBE)' },
    carpentry: { icon: '/assets/icons/text/skill_icons/carpentry.svg', color: 'var(--skill-carpentry-color, #F18C62)' },
    cooking: { icon: '/assets/icons/text/skill_icons/cooking.svg', color: 'var(--skill-cooking-color, #F0AD5F)' },
    crafting: { icon: '/assets/icons/text/skill_icons/crafting.svg', color: 'var(--skill-crafting-color, #E9487C)' },
    fishing: { icon: '/assets/icons/text/skill_icons/fishing.svg', color: 'var(--skill-fishing-color, #60DAEF)' },
    foraging: { icon: '/assets/icons/text/skill_icons/foraging.svg', color: 'var(--skill-foraging-color, #ABD3A1)' },
    hunting: { icon: '/assets/icons/text/skill_icons/hunting.svg', color: 'var(--skill-hunting-color, #FEA255)' },
    mining: { icon: '/assets/icons/text/skill_icons/mining.svg', color: 'var(--skill-mining-color, #8CA4D4)' },
    smithing: { icon: '/assets/icons/text/skill_icons/smithing.svg', color: 'var(--skill-smithing-color, #E2A6A6)' },
    tailoring: { icon: '/assets/icons/text/skill_icons/tailoring.svg', color: 'var(--skill-tailoring-color, #AAF2FE)' },
    trinketry: { icon: '/assets/icons/text/skill_icons/trinketry.svg', color: 'var(--skill-trinketry-color, #FEE0AC)' },
    woodcutting: { icon: '/assets/icons/text/skill_icons/woodcutting.svg', color: 'var(--skill-woodcutting-color, #5EF06B)' },
    // Non-skill consumable affinities (own tabs): use their keyword icon.
    aquatic: { icon: '/assets/icons/keywords/aquatic.svg', color: '#5BD1E6' },
    memosphere: { icon: '/assets/icons/keywords/memosphere.svg', color: '#C9A0DC' },
};

// Populated dynamically from /api/skills — correct categories from the server
let SKILL_GROUPS = [
    { label: 'Gathering', skills: [] },
    { label: 'Artisan', skills: [] },
    { label: 'Utility', skills: [] },
];

// Lookup: skill display name (e.g. "Mining") → category ("Gathering" / "Artisan" / "Utility").
// Populated by loadSkillGroups() from /api/skills. Defaulted with the
// canonical mapping so first paint works before the API resolves.
let SKILL_TO_CATEGORY = {
    Agility: 'Utility',
    Fishing: 'Gathering', Foraging: 'Gathering', Hunting: 'Gathering',
    Mining: 'Gathering', Woodcutting: 'Gathering',
    Carpentry: 'Artisan', Cooking: 'Artisan', Crafting: 'Artisan',
    Smithing: 'Artisan', Tailoring: 'Artisan', Trinketry: 'Artisan',
};

const CATEGORY_ICONS = {
    Gathering: '/assets/icons/text/skill_types/gathering.svg',
    Artisan:   '/assets/icons/text/skill_types/artisan.svg',
    Utility:   '/assets/icons/text/skill_types/utility.svg',
};

// All chest names the chest-farming chips can render. Used as the
// "default = all selected" set when localStorage doesn't have a saved
// selection yet. _renderChestList builds the chip list from the same
// underlying mapping — keep these in sync if a chest is added.
const ALL_CHEST_NAMES = [
    'Agility chest', 'Fishing chest', 'Foraging chest', 'Hunting chest',
    'Mining chest', 'Woodcutting chest',
    'Carpentry chest', 'Cooking chest', 'Crafting chest',
    'Smithing chest', 'Tailoring chest', 'Trinketry chest',
    'Coral chest', 'Rusty chest', 'Sunken chest',
    'Gem pouch', 'Coin pouch',
];

// Category colors — same hex values as the column-1 skill-group palette
// (--skillgroup-gathering-color etc.) so the stats report's category
// borders match the visual identity of the rest of the app.
const CATEGORY_COLORS = {
    Gathering: '#67E7AA',
    Artisan:   '#F9C176',
    Utility:   '#BB83DC',
};

const CATEGORY_ORDER = ['Gathering', 'Artisan', 'Utility'];

const COLLAPSE_STATE_KEY = 'stats_report_collapse_state_v1';
// One-time reset flag: clears stored Steps-per-Recipe expand/collapse keys once
// so the new collapsed-by-default (preview + tree gear) takes effect.
const FC_COLLAPSE_RESET_KEY = 'stats_report_fc_collapse_reset_v1';
// Persist the user's skill selection (the chips under XP / Coin Farming)
// across reloads. Keyed by category so XP and Coin Farming can be tuned
// independently if the user wants. Empty array = explicit "no skills"
// (no jobs queued for that category) — distinct from "default" which is
// "all skills selected" and is used when no localStorage key exists yet.
const SELECTED_SKILLS_KEY = 'stats_report_selected_skills_v1';
// Persist the user's chest selection (chips under Best Chest Farming +
// Best Chest Farming for Recipes). Same semantic as skills: missing key
// means "default = all selected", explicit empty array means "user
// deselected everything". Persisted as an array of chest display names
// e.g. ["Mining chest","Coral chest"].
const SELECTED_CHESTS_KEY = 'stats_report_selected_chests_v1';
// Categories whose WTO sub-filter is skill chips / chest chips. Selections are
// kept per-category (see _selectedSkillsByCat / _selectedChestsByCat) so e.g.
// "Trinketry chest" can be off for activities but on for recipes.
const SKILL_CHIP_CATEGORIES = ['xp', 'coins', 'xp_per_recipe'];
const CHEST_CHIP_CATEGORIES = ['chests', 'chests_recipes'];
// Persist the run-config toggles (push notify, include pets, include
// consumables). Single localStorage key holding a small JSON object so
// we can add more flags later without burning a key per flag.
const RUN_CONFIG_KEY = 'stats_report_run_config_v1';

// 2026-05-22 (T17 follow-up): WTO sub-filter for "Fastest New Item Activities".
// The category emits one (activity, kind) job per kind so the user can scope
// the run to just gear / tools / eggs / collectibles. Mirrors the
// chests/skills WTO sub-filter pattern (default-all-selected, persisted to
// its own localStorage key, filter passed through to the worker).
const SELECTED_KINDS_KEY = 'stats_report_selected_kinds_v1';
const ALL_KINDS = ['gear', 'tools', 'eggs', 'collectibles'];
// 2026-05-22: kind icons sourced from keywords/* (all 20-native) so
// they render full-native at 20px per the icon-divisor rule (no 32px
// on 20-native). The CSS override `.stats-report-kind-chip img` sizes
// them to 20px (the global skill-chip rule is 32px which we don't want
// to apply here — would violate the divisor rule for 20-native icons).
const KIND_META = {
    gear:         { label: 'Gear',         color: '#5B8BD9', icon: '/assets/icons/keywords/proper_gear.svg' },
    tools:        { label: 'Tools',        color: '#D9A55B', icon: '/assets/icons/keywords/tool.svg' },
    eggs:         { label: 'Eggs',         color: '#F68187', icon: '/assets/icons/keywords/pet_egg.svg' },
    collectibles: { label: 'Collectibles', color: '#5BD988', icon: '/assets/icons/keywords/collectible.svg' },
};

// 2026-08-11 (jwbail): WTO sub-filter for "Fastest Target Item Activities".
// One chip per target-category (mirrors the new_items kind chips). Order +
// v2 keyword-based target groups. Slugs match util/stats_report/target_items.py
// classify_item output. Labels displayed as group headers.
const SELECTED_TARGET_GROUPS_KEY = 'stats_report_selected_target_groups_v2';
const INCLUDE_FINE_KEY = 'stats_report_target_items_include_fine';
// Dynamic groups discovered from results; these are the FIXED groups that always
// appear. Material keyword groups are added dynamically from result data.
const FIXED_TARGET_GROUPS = [
    'adventurers_guild_tokens', 'sea_shells',
    'bird_nest', 'ectoplasm',
    'activity_drops_gear', 'activity_drops_tools', 'eggs',
];
// NOTE: the group slugs here MUST mirror the backend's authoritative
// build_target_groups() (util/stats_report/target_items.py), which derives
// material groups dynamically by classifying real drops. Entries with no
// droppable item (e.g. the old beverage/fishing_bait/food/bar chips) are dead
// selection chips — never listed by the backend — so keep this in sync when
// the classifier/keywords change (2026-08-14: removed 4 dead chips, added
// the real 'nugget' group).
const TARGET_GROUP_META = {
    adventurers_guild_tokens: { label: "Adventurers' Guild Tokens", color: '#d4a017', icon: "/assets/icons/items/adventurers'_guild_token.svg", kind: 'currency' },
    sea_shells:               { label: 'Sea Shells',            color: '#5ec4a0', icon: "/assets/icons/items/materials/sea_shell.svg", kind: 'currency' },
    ectoplasm:                { label: 'Ectoplasm',             color: '#7ad0a0', icon: '/assets/icons/items/materials/ectoplasm.svg', kind: 'finding' },
    bird_nest:                { label: 'Bird Nest',             color: '#c9a06a', icon: '/assets/icons/items/containers/bird_nest.svg', kind: 'finding' },
    gem:                      { label: 'Gem',                   color: '#e0457c', icon: '/assets/icons/keywords/gem.svg', kind: 'material' },
    log:                      { label: 'Log',                   color: '#8b5e3c', icon: '/assets/icons/keywords/log.svg', kind: 'material' },
    ore:                      { label: 'Ore',                   color: '#7a8b99', icon: '/assets/icons/keywords/ore.svg', kind: 'material' },
    fish:                     { label: 'Fish',                  color: '#4fc3f7', icon: '/assets/icons/keywords/fish.svg', kind: 'material' },
    plant:                    { label: 'Plant',                 color: '#66bb6a', icon: '/assets/icons/keywords/plant.svg', kind: 'material' },
    fibrous_plant:            { label: 'Fibrous Plant',         color: '#8bbf5b', icon: '/assets/icons/keywords/fibrous_plant.svg', kind: 'material' },
    crustacean:               { label: 'Crustacean',            color: '#e8734f', icon: '/assets/icons/keywords/crustacean.svg', kind: 'material' },
    hunting_product:          { label: 'Hunting Product',       color: '#a0522d', icon: '/assets/icons/text/sprite_20_icons/materials_hunting_products.png', kind: 'material' },
    hide:                     { label: 'Hide',                  color: '#c9a06a', icon: '/assets/icons/keywords/hide.svg', kind: 'material' },
    ingredient:               { label: 'Ingredient',            color: '#ff9800', icon: '/assets/icons/keywords/ingredient.svg', kind: 'material' },
    cooked_fish:              { label: 'Cooked Fish',           color: '#ff8a65', icon: '/assets/icons/keywords/cooked_fish.svg', kind: 'material' },
    alcohol:                  { label: 'Alcohol',               color: '#7b1fa2', icon: '/assets/icons/keywords/alcohol.svg', kind: 'material' },
    nugget:                   { label: 'Nugget',                color: '#b0bec5', icon: '/assets/icons/items/materials/silver_nugget.svg', kind: 'material' },
    plank:                    { label: 'Plank',                 color: '#a1887f', icon: '/assets/icons/keywords/plank.svg', kind: 'material' },
    trinket:                  { label: 'Trinket',               color: '#b06fd6', icon: '/assets/icons/keywords/trinket.svg', kind: 'material' },
    activity_drops_gear:      { label: 'Activity Drops: Gear',  color: '#5B8BD9', icon: '/assets/icons/keywords/proper_gear.svg', kind: 'activity_drop' },
    activity_drops_tools:     { label: 'Activity Drops: Tools', color: '#c98a3c', icon: '/assets/icons/keywords/tool.svg', kind: 'activity_drop' },
    eggs:                     { label: 'Eggs',                  color: '#e8b84b', icon: '/assets/icons/keywords/pet_egg.svg', kind: 'activity_drop' },
    other:                    { label: 'Other',                 color: '#9aa4b2', icon: '/assets/icons/attributes/double_rewards.svg', kind: 'other' },
};
// Legacy compat: keep ALL_TARGET_CATEGORIES pointing at the slug list.
// Ordered per the requested layout: currency first (AGT, Sea Shells), then
// finding groups alphabetically (Bird Nest, Ectoplasm), then
// material keyword groups alphabetically by label, then 'Other' last. Used by
// both the selection chips and (mirrored) the report group order.
const ALL_TARGET_CATEGORIES = (() => {
    const byKind = { currency: [], finding: [], material: [], activity_drop: [], other: [] };
    for (const [slug, meta] of Object.entries(TARGET_GROUP_META)) {
        (byKind[meta.kind] || byKind.material).push(slug);
    }
    const byLabel = (a, b) =>
        String(TARGET_GROUP_META[a].label).localeCompare(String(TARGET_GROUP_META[b].label));
    byKind.finding.sort(byLabel);
    byKind.material.sort(byLabel);
    byKind.activity_drop.sort(byLabel);
    // currency keeps insertion order (AGT, Sea Shells); activity-drop groups
    // after materials; other is last.
    return [...byKind.currency, ...byKind.finding, ...byKind.material, ...byKind.activity_drop, ...byKind.other];
})();
const TARGET_CATEGORY_META = TARGET_GROUP_META;
// Legacy key name (unused, renamed to v2)
const SELECTED_TARGET_CATEGORIES_KEY = SELECTED_TARGET_GROUPS_KEY;
// 2026-11-14 (jwbail): per-item target selection ({slug: [itemSlug,...]}).
const SELECTED_TARGET_ITEMS_KEY = 'stats_report_selected_target_items_v1';
// Per-category details-panel open state ({slug: true}).
const TARGET_ITEMS_OPEN_KEY = 'stats_report_target_items_open_v1';

// Fastest Craft WTO sub-filter: grouped chips (Gear / Tools / Consumables /
// Materials) fetched from /api/fastest-craft/categories. Each chip carries a
// prefixed selection id ('gear:misc_crafted', 'tools:misc_crafted', 'mat:bar')
// plus its own icon + color. DESELECTIONS are persisted so chips added later
// default to selected.
const FASTEST_CRAFT_DESELECTED_KEY = 'stats_report_fastest_craft_deselected_v2';
// Per-item quality selection for Steps-per-Recipe rows (ref -> quality label).
// Persisted like the collapse/expanded state so a reload keeps each row's
// chosen quality.
const FASTEST_CRAFT_QUALITY_KEY = 'stats_report_fastest_craft_quality_v1';
// Per-item Normal/Fine input-variant selection for Steps-per-Recipe
// Material/Consumable rows (ref -> 'normal'|'fine'), persisted the same way.
const FASTEST_CRAFT_VARIANT_KEY = 'stats_report_fastest_craft_variant_v1';
// Quality dropdown colors — kept byte-identical to the crafting-tree target-
// quality selector (ui/static/js/components/crafting-tree-settings.js) so the
// Fastest Craft per-row quality dropdown looks exactly the same.
const FC_QUALITY_BG = {
    'Normal': 'var(--rarity-common)', 'Good': 'var(--rarity-uncommon)',
    'Great': 'var(--rarity-rare)', 'Excellent': 'var(--rarity-epic)',
    'Perfect': 'var(--rarity-legendary)', 'Eternal': 'var(--rarity-ethereal)',
};
const FC_QUALITY_BORDER = {
    'Normal': 'var(--rarity-common-border)', 'Good': 'var(--rarity-uncommon-border)',
    'Great': 'var(--rarity-rare-border)', 'Excellent': 'var(--rarity-epic-border)',
    'Perfect': 'var(--rarity-legendary-border)', 'Eternal': 'var(--rarity-ethereal-border)',
};
// Quality tier -> rarity token for the item-icon outline (drop-shadow filter).
// The outline reflects the row's currently-shown quality; a "fine" variant
// row outlines in the fine color instead (see _fcIconOutline).
const FC_QUALITY_RARITY = {
    'Normal': 'common', 'Good': 'uncommon', 'Great': 'rare',
    'Excellent': 'epic', 'Perfect': 'legendary', 'Eternal': 'ethereal',
};
// Explicit left-bar color per item (lowercased name) for items whose icon
// samples to the wrong color — flowers read their stem/leaf, bowstrings read
// their wood. Checked before any icon sampling. See _resolveItemBarColor.
const BAR_COLOR_OVERRIDES = {
    "widow's kiss": '#DB3FFD',
    'thistle': '#DB3FFD',
    'snowdrop': '#C8CFDC',
    'moondaisy': '#C8CFDC',
    'fireflies in a jar': '#C8D45D',
    'loverose': '#B4202A',
    'simple bowstring': '#C8CFDC',
    'strong bowstring': '#C8CFDC',
};
const fastestCraftChipIconHtml = (chip, size) => (chip && chip.icon
    ? `<img src="${escapeHtml(chip.icon)}" alt="" onerror="this.style.display='none'" style="width:${size}px;height:${size}px;margin-top:1px;margin-bottom:1px">`
    : `<span aria-hidden="true" style="display:inline-block;width:10px;height:10px;border-radius:50%;background:${(chip && chip.color) || 'var(--text-secondary)'};margin:10px 4px"></span>`);
const escapeHtml = (s) => String(s == null ? '' : s)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;').replace(/'/g, '&#39;');

// Misc-chest color overrides — aligned with the icon-derived palette
// the user picked for the misc chest chips. Skill chests use SKILL_META
// for their primary skill's color (Fishing chest = Fishing color, etc).
// This map is only consulted for the three misc chests; everything else
// falls back to skill color via SKILL_META.
const MISC_CHEST_COLORS = {
    'Coral chest':  '#92E8C0',
    'Rusty chest':  '#b7410e',
    'Sunken chest': '#5ec47a',
    // Pouches (activity-drop containers, not skill/faction chests):
    //   Gem pouch  → bright wrentmarine blue
    //   Coin pouch → the gold of coins (matches --coins-color)
    'Gem pouch':    '#3FA9F5',
    'Coin pouch':   '#fec880',
};

// Resolve a chest name → display color. Skill chests (e.g. "Mining chest",
// "Foraging chest") are named with the skill prefix, so we strip ' chest'
// and look up the skill in SKILL_META. Falls back to text-secondary.
function chestColorFor(chestName) {
    if (!chestName) return 'var(--text-secondary)';
    if (MISC_CHEST_COLORS[chestName]) return MISC_CHEST_COLORS[chestName];
    const skillGuess = chestName.replace(/\s+chest$/i, '').toLowerCase();
    return SKILL_META[skillGuess]?.color || 'var(--text-secondary)';
}

// Level → XP threshold table. LEVEL_XP[i] is the total XP required to be
// at level (i+1). Mirrors components/calculator-section.js so steps-to-next
// math always agrees with the calculator.
const LEVEL_XP = [
    0, 83, 174, 276, 388, 512, 650, 801, 969,
    1154, 1358, 1584, 1833, 2107, 2411, 2746, 3115, 3523, 3973,
    4470, 5018, 5624, 6291, 7028, 7842, 8740, 9730, 10824, 12031,
    13363, 14833, 16456, 18247, 20224, 22406, 24815, 27473, 30408, 33648,
    37224, 41171, 45529, 50339, 55649, 61512, 67983, 75127, 83014, 91721,
    101333, 111945, 123660, 136594, 150872, 166636, 184040, 203254, 224466, 247886,
    273742, 302288, 333804, 368599, 407015, 449428, 496254, 547953, 605032, 668051,
    737627, 814445, 899257, 992895, 1096278, 1210421, 1336443, 1475581, 1629200, 1798808,
    1986068, 2192818, 2421087, 2673114, 2951373, 3258594, 3597792, 3972294, 4385776, 4842295,
    5346332, 5902831, 6517253, 7195629, 7944614, 8771558, 9684577, 10692629, 11805606, 13034431,
];

function levelFromXp(xp) {
    for (let i = LEVEL_XP.length - 1; i >= 0; i--) {
        if (xp >= LEVEL_XP[i]) return i + 1;
    }
    return 1;
}

/**
 * Compute "steps to next level" using the user's spec from Q2:
 *   actions_needed = ceil(xp_to_next / xp_per_action)
 *   steps = max(displayed_steps_per_action,
 *               actions_needed × expected_steps_per_action)
 *
 * Returns null when we can't compute (no metrics, max level, etc).
 */
function stepsToNextLevel(skillName, metrics, characterSkills) {
    if (!skillName || !metrics) return null;
    const xpPerAction = Number(metrics.primary_xp_per_action);
    const displayedSteps = Number(metrics.displayed_steps_per_action);
    const expectedSteps = Number(metrics.expected_steps_per_action);
    if (!Number.isFinite(xpPerAction) || xpPerAction <= 0) return null;
    if (!Number.isFinite(displayedSteps) || displayedSteps <= 0) return null;
    if (!Number.isFinite(expectedSteps) || expectedSteps <= 0) return null;

    const skills = characterSkills || {};
    const lowerKey = String(skillName).toLowerCase();
    const currentXp = Number(skills[lowerKey] ?? skills[skillName] ?? 0);
    const currentLevel = levelFromXp(currentXp);
    // LEVEL_XP[currentLevel] is the XP threshold for the NEXT level (since
    // LEVEL_XP[i] is XP for level i+1, and currentLevel maps to LEVEL_XP
    // index currentLevel-1).
    const nextThreshold = LEVEL_XP[currentLevel];
    if (nextThreshold == null) return 0; // already max level
    const xpToNext = Math.max(0, nextThreshold - currentXp);
    if (xpToNext === 0) return 0;
    const actionsNeeded = Math.ceil(xpToNext / xpPerAction);
    return Math.max(Math.ceil(displayedSteps), actionsNeeded * Math.ceil(expectedSteps));
}

async function loadSkillGroups() {
    try {
        const data = await $.get('/api/skills');
        const byCategory = data.by_category || {};
        SKILL_GROUPS = ['Gathering', 'Artisan', 'Utility'].map(label => ({
            label,
            skills: (byCategory[label] || []).map(s => ({
                name: s.display_name,
                id: s.id,
                icon: SKILL_META[s.id]?.icon || `/assets/icons/text/skill_icons/${s.id}.svg`,
                color: SKILL_META[s.id]?.color || 'var(--text-secondary)',
            })),
        }));
        // Build skill→category lookup so result rendering can group by
        // Gathering/Artisan/Utility without re-walking SKILL_GROUPS.
        const newMap = {};
        for (const group of SKILL_GROUPS) {
            for (const s of group.skills) newMap[s.name] = group.label;
        }
        if (Object.keys(newMap).length > 0) SKILL_TO_CATEGORY = newMap;
    } catch (e) {
        console.warn('[StatsReportPage] Failed to load skills from API:', e);
    }
}
const STALL_TIMEOUT_MS = 60000;
const MAX_POLL_FAILURES = 3;
const POLL_INTERVAL_MS = 3000;
// Re-fetch the (potentially multi-MB) results payload + rebuild the results
// DOM at most this often during a run. The progress bar still advances every
// poll tick from the tiny /status response; only the heavier result rows are
// throttled. Without this the full results were re-fetched and every gear/item
// <img> recreated on every 3s tick (hundreds of MB + icons reloading ~every 2s).
const RESULTS_RENDER_MIN_INTERVAL_MS = 8000;

// 2026-06-30 (jwbail): if the progress bar sits on "Finishing…"
// (completed>=total from the client's local progress) for longer than this
// without the run flipping to complete server-side, the "Finishing…" watchdog
// fires a one-shot recovery (re-POST /local-complete + forced poll, then an
// escape-hatch toast). Pairs with the server-side lazy-finalize safety net in
// /api/stats-report/status. Bug report def8e0d5.
const FINISHING_WATCHDOG_MS = 12000;

// 2026-08-12 (jwbail): literal build tag baked into THIS module. Logged on
// every Optimize/Start click (see _startRun) so the debug log proves exactly
// which stats-report-page.js the browser actually executed — independent of
// server state. If a run's log shows an old/absent tag, the tab is running a
// stale in-memory module; if it shows this tag, the fix IS loaded. Bump this
// string whenever this file changes materially.
const STATS_REPORT_JS_BUILD = 'goals-build-2026-12-03-fc-expand-persist';

// ============================================================================
// STATS REPORT PAGE CLASS
// ============================================================================

/**
 * 2026-05-28 (jwbail): Resolve a recipe display name (e.g.
 * "Cut a birch plank") to its recipe id (e.g. "birch_plank") by
 * searching window.recipeSelector.recipesData. Recipe ids in
 * /api/recipes are derived from the auto-generated module attr names
 * (e.g. BIRCH_PLANK.lower()), which are NOT a slug of the display
 * name — so we can't reuse activityIdFromName for recipes.
 *
 * recipesData shape: { skill: [{ id, name, ... }], ... }
 *
 * Returns null when the dropdown hasn't loaded yet or no exact-name
 * match is found. Caller should fall back gracefully.
 */
function _findRecipeIdByName(name) {
    if (!name) return null;
    const data = window.recipeSelector && window.recipeSelector.recipesData;
    if (!data) return null;
    const target = String(name).trim().toLowerCase();
    // recipesData may be an object grouped by skill OR a flat
    // { recipes: [...] } envelope — handle both shapes.
    const buckets = (data.recipes && Array.isArray(data.recipes))
        ? [data.recipes]
        : Object.values(data).filter(Array.isArray);
    for (const bucket of buckets) {
        for (const r of bucket) {
            if (r && r.name && String(r.name).toLowerCase() === target) {
                return r.id || null;
            }
        }
    }
    return null;
}

export class StatsReportPage {
    constructor(elementSelector) {
        this._$el = $(elementSelector);
        this._runId = null;
        this._isRunning = false;
        this._localRunActive = false;
        // 2026-06-30 (jwbail): "Finishing…" watchdog state. _finishingSince is
        // when we first entered the completed>=total ("Finishing…") state
        // contiguously; _finishingRecoveryFired is a one-shot guard so we don't
        // spam re-finalize POSTs. Both reset whenever the bar leaves Finishing
        // (new run / fresh progress / completion). See bug report def8e0d5.
        this._finishingSince = null;
        this._finishingRecoveryFired = false;
        this._isPageOpen = false;
        this._activitiesCacheReady = false;   // set true once the open-time activities-cache render lands (gates revealReportItem)
        this._pollInterval = null;
        this._elapsedInterval = null;
        this._results = {};
        this._selectedCategories = new Set(['xp', 'new_items', 'chests', 'chests_recipes', 'coins']);
        // 2026-05-21: hydrate categories from localStorage if a prior
        // run config was saved. Default = all selected (above). User
        // toggles persist via _saveRunConfig() in the change handler.
        try {
            const _cfgEarly = JSON.parse(localStorage.getItem(RUN_CONFIG_KEY) || '{}');
            if (_cfgEarly && Array.isArray(_cfgEarly.selectedCategories)) {
                this._selectedCategories = new Set(_cfgEarly.selectedCategories);
            }
        } catch (_) { /* keep default */ }
        // Skill chip selection per the 2026-05-20 polish: defaults to ALL
        // skills selected (was: empty=means-all). User can deselect any
        // chip; an empty selection now means "no skills" (no jobs created
        // for that category). Persisted to localStorage.
        //
        // Initialized empty here because SKILL_GROUPS isn't loaded yet at
        // construction time. _hydrateSelectedSkills() runs after
        // loadSkillGroups() resolves and either loads the saved list from
        // localStorage or defaults to all skills.
        // 2026-06-16 (jwbail): selections are now PER CATEGORY. Skill chips
        // appear under both "xp" and "coins"; chest chips under both "chests"
        // (activities) and "chests_recipes". Previously a single shared Set
        // backed all of them, so a chest/skill toggled in one category bled
        // into the other and they collapsed together on reload. Each category
        // now owns its own Set (lazily defaulted to "all selected"), persisted
        // as a {categoryKey: [names]} map.
        this._selectedSkillsByCat = {};   // {xp:Set, coins:Set}
        this._selectedChestsByCat = {};   // {chests:Set, chests_recipes:Set}
        this._selectedSkillsHydrated = false;
        this._selectedChestsHydrated = false;
        // 2026-05-22 (T17 follow-up): WTO kind filter for new_items.
        // Default = all 4 kinds selected (matches chest/skill defaults).
        this._selectedKinds = new Set();
        this._selectedKindsHydrated = false;
        // 2026-08-11 (jwbail): WTO sub-filter selection for target_items.
        this._selectedTargetCategories = new Set();
        this._selectedTargetCategoriesHydrated = false;
        // 2026-11-14 (jwbail): per-item selection inside each target category.
        // Roster (items per category) is fetched once from the backend; the
        // selection is a map slug -> Set(itemSlug). _selectedTargetCategories
        // is kept as a DERIVED view (slug has >=1 selected item) so existing
        // readers (run body, persistence) keep working unchanged.
        this._targetItemsRoster = null;        // [{slug,label,kind,items:[{slug,name}]}]
        this._rosterBySlug = {};               // slug -> group
        this._targetItemsRosterLoaded = false;
        this._targetItemsRosterLoading = false;
        this._selectedTargetItems = {};        // slug -> Set(itemSlug)
        this._selectedTargetItemsHydrated = false;
        // Fastest Craft WTO sub-filter. The grouped chip taxonomy arrives async
        // from /api/fastest-craft/categories; the selected set (prefixed chip
        // ids) is derived from it minus the persisted deselections.
        this._fastestCraftGroups = [];
        this._fastestCraftCategories = [];
        this._fastestCraftChipByLabel = {};
        this._fastestCraftCategoriesLoaded = false;
        this._fastestCraftCategoriesLoading = false;
        this._fastestCraftDeselected = new Set();
        try {
            const raw = localStorage.getItem(FASTEST_CRAFT_DESELECTED_KEY);
            const arr = raw ? JSON.parse(raw) : null;
            if (Array.isArray(arr)) this._fastestCraftDeselected = new Set(arr);
        } catch (_) { /* non-fatal */ }
        this._selectedFastestCraftCategories = new Set();
        this._fastestCraftItems = [];
        this._fastestCraftRunning = null;
        this._fastestCraftPollTimer = null;
        // Per-row Normal/Fine input-variant pick for Material/Consumable rows
        // (ref -> 'normal'|'fine'); unset = default to whichever variant owns
        // the headline at the row's quality. Persisted so a reload keeps it.
        this._fcRowVariant = this._loadFcRowVariant();
        // Per-item quality pick for Steps-per-Recipe rows (ref -> quality),
        // persisted to localStorage so a reload keeps each row's choice.
        this._fcRowQuality = this._loadFcRowQuality();
        // "Hold until Steps-per-Recipe done" unified render: when a run includes
        // fastest_craft, suppress incremental results painting until FC finishes
        // so the whole report appears at once (set in _startRun, cleared when FC
        // completes / run fails / cancel / reset).
        this._fcHoldActive = false;
        // 2026-08-12 (jwbail): v2 "Include fine variants" toggle for target_items.
        this._includeFine = false;
        try {
            this._includeFine = localStorage.getItem(INCLUDE_FINE_KEY) === '1';
        } catch (_) { /* non-fatal */ }
        this._pollFailures = 0;
        this._lastProgressAt = null;
        this._startedAt = null;
        this._fcSolveStartedAt = null;  // solve-one Find's own elapsed baseline
        this._totalJobs = 0;
        this._completedJobs = 0;
        // Peak done/total the LOCAL run reached (includes server-solved chests
        // + FC cells). The completion poll overwrites _totalJobs/_completedJobs
        // with the server's chest-blind counts, so the final summary reads
        // these peaks instead (fixes "24/24" when progress showed "X/35").
        this._peakLocalDone = 0;
        this._peakLocalTotal = 0;
        this._lastRenderedCompleted = 0;   // gates the heavy results re-fetch/render in _pollProgress
        this._lastResultsRenderAt = 0;     // throttle marker for the heavy results render
        this._navIconState = 'idle'; // 'idle' | 'running' | 'unread'
        this._staleDismissed = false;

        // Live per-scope progress from the local (Pyodide) goals-report
        // worker. The browser computes scopes sequentially and only
        // batch-POSTs every 8 to the backend, so the /status poll alone
        // jumps 0 -> 8 -> 10. The worker also emits a per-scope progress
        // event (done = i + 1); listen for it so the bar advances
        // 1/10, 2/10, ... live without needing a backend round-trip per
        // scope. Monotonic max so the batch-lagged poll (which catches up
        // a whole batch at once) can never drag the bar backwards.
        this._onLocalProgress = (e) => {
            const d = (e && e.detail) || {};
            // A local progress event means a browser (Pyodide) run is driving
            // the bar. Mark it active so _pollProgress lets these live events
            // own the total instead of fighting the lagging server count
            // (the old 671/669 flip).
            this._localRunActive = true;
            if (typeof d.total === 'number' && d.total > 0) {
                // Monotonic: the local runner accumulates its total PER CATEGORY
                // PASS (light activities pass = 441, then the chests_recipes pass
                // adds 249 -> 690), starting from 0, so a raw assignment made the
                // bar jump 690 (upfront estimate) -> 441 (activities pass only)
                // -> 690 (recipe pass added). The true total within a run only
                // grows, so never let the displayed total shrink. (2026-07-30)
                this._totalJobs = Math.max(this._totalJobs || 0, d.total);
                this._peakLocalTotal = Math.max(this._peakLocalTotal || 0, d.total);
            }
            if (typeof d.done === 'number') {
                this._completedJobs = Math.max(this._completedJobs || 0, d.done);
                this._peakLocalDone = Math.max(this._peakLocalDone || 0, d.done);
                this._lastProgressAt = Date.now();
            }
            this._updateProgressBar();
        };
        window.addEventListener('statsReportLocalProgress', this._onLocalProgress);

        // Keep the "Run locally" checkbox in sync with Settings >
        // Optimization > Run locally (same setting, two surfaces). Fires
        // when the setting is toggled elsewhere (runLocalOptimizationChanged)
        // or first loaded from the server (optimizationSettingsLoaded,
        // dispatched by settings-modal loadOptimizationSettings) — both read
        // the authoritative window.settingsModal.runLocalOptimization value,
        // which also resolves the page-load render race (the checkbox renders
        // before settingsModal finishes its async config fetch).
        this._syncRunLocalCheckbox = () => {
            const enabled = !!(window.settingsModal && window.settingsModal.runLocalOptimization);
            const $cb = this._$el && this._$el.find && this._$el.find('#stats-report-run-local-checkbox');
            if ($cb && $cb.length) $cb.prop('checked', enabled);
            // Reflect the shared run-local state in the report options panel too.
            if (this._reportPanel) this._reportPanel.syncState();
        };
        window.addEventListener('runLocalOptimizationChanged', this._syncRunLocalCheckbox);
        window.addEventListener('optimizationSettingsLoaded', this._syncRunLocalCheckbox);

        // When a LOCAL (Pyodide) run settles, make sure the UI catches up.
        // A transient server outage mid-run (e.g. a deploy 502) can trip the
        // MAX_POLL_FAILURES guard and stop /status polling, leaving the page
        // stuck "running" (Optimize disabled) even though the worker kept
        // computing locally and its retried POSTs eventually completed the run
        // server-side. On this event, if we still think we're running, resume
        // polling so the next tick sees status=complete and re-enables the UI
        // — no manual reload needed.
        this._onLocalRunFinished = () => {
            this._localRunActive = false;
            // 2026-07-11 (bug 30add94e): the browser has now posted ALL its
            // scopes and finalized the run. A local run's server-side stale
            // precount can undercount how many scopes the browser actually
            // runs, so the /local-scope self-finalize can flip the run to
            // 'complete' EARLY (at completed>=total) — a poll that caught that
            // early flip rendered a PARTIAL report and then stopped polling,
            // leaving the finished FULL report unshown until the user manually
            // navigated back or re-pressed Optimize (the user-reported "it
            // notified me it finished but the report won't show"). Now that the
            // full result set is persisted, force an immediate status+results
            // reconcile so the COMPLETE report paints on its own. Re-arm the
            // "Finishing…" watchdog fields too, so a genuinely slow finalize is
            // not permanently abandoned by its one-shot recovery guard.
            this._finishingSince = null;
            this._finishingRecoveryFired = false;
            if (!this._pollInterval && (this._isRunning || this._isPageOpen)) {
                this._startPolling();
            }
            // _pollProgress self-guards on this._pollInterval, so on a closed,
            // already-settled page this is a no-op and the on-return
            // _loadInitialStatus path renders instead. When the page is open it
            // fetches the full persisted results and renders immediately rather
            // than waiting for the next poll tick.
            try { this._pollProgress(); } catch (_) {}
        };
        window.addEventListener('statsReportLocalRunFinished', this._onLocalRunFinished);

        // 2026-06-15 (jwbail): when the user picks "Continue in browser" or
        // "Finish on server" from the resume popup, enter the SAME running UI
        // that a fresh Optimize All (or a reload landing on a running run)
        // shows — progress section visible, nav spinner, /status polling.
        // continue-local-run-popup.js dispatches goalsReportResumeStarted
        // BEFORE kicking the local resume / server handoff. Without this the
        // work resumed but the page showed no running state, so it "looked
        // like nothing was continuing" and the user had to click Optimize All
        // manually (which DID set up the UI). Mirrors _loadInitialStatus's
        // running branch.
        this._onResumeStarted = (e) => {
            const d = (e && e.detail) || {};
            if (d.run_id) this._runId = d.run_id;
            if (typeof d.completed === 'number') {
                this._completedJobs = Math.max(this._completedJobs || 0, d.completed);
            }
            this._isRunning = true;
            this._lastProgressAt = Date.now();
            try { this._showProgressSection(); } catch (_) {}
            if (!this._pollInterval) { try { this._startPolling(); } catch (_) {} }
            try { this._updateNavIconState('running'); } catch (_) {}
        };
        window.addEventListener('goalsReportResumeStarted', this._onResumeStarted);

        // 2026-07-06 (jwbail) bug d8f4ea98: on mobile, leaving the browser and
        // coming back can freeze/evict the tab mid-load, dropping the in-flight
        // "Loading your last run…" fetch and leaving a blank report that only a
        // manual refresh recovered. When the page becomes visible again (or is
        // restored from the bfcache via pageshow), re-run the initial-status
        // load — but only when this page is open, not mid-run, and either has
        // no rendered results or the last load explicitly failed. That makes
        // the last run reappear automatically (no refresh) without re-fetching
        // on every incidental tab switch.
        this._initialLoadFailed = false;
        this._initialLoadRetryScheduled = false;
        this._recoverInitialLoadIfNeeded = () => {
            if (!this._isPageOpen) return;
            if (this._isRunning) return;
            const hasResults = this._results && Object.keys(this._results).length > 0;
            if (hasResults && !this._initialLoadFailed) return;
            this._showInitialLoading();
            this._loadInitialStatus();
        };
        this._onVisibilityRecover = () => {
            if (document.visibilityState === 'visible') this._recoverInitialLoadIfNeeded();
        };
        document.addEventListener('visibilitychange', this._onVisibilityRecover);
        this._onPageShow = () => this._recoverInitialLoadIfNeeded();
        window.addEventListener('pageshow', this._onPageShow);

        // Run-config toggles — push notification on complete, include pets,
        // include consumables. Hydrated from localStorage so the user's
        // previous choices persist across reloads. The previous version of
        // this code only kept _notifyOnComplete in memory, which is why
        // unchecking it appeared to "do nothing" after a refresh.
        const cfg = this._loadRunConfig();
        this._notifyOnComplete = cfg.notifyOnComplete !== undefined
            ? !!cfg.notifyOnComplete : true;
        this._includePets = !!cfg.includePets;
        this._includeConsumables = !!cfg.includeConsumables;
        // "Use Fine Inputs" (R2): report-local hunting input-slot toggle. Default
        // off; hydrated from the goals-report run config (NOT the global optimizer
        // gear modal, which is a different surface).
        this._useFineInputs = !!cfg.useFineInputs;
        // 2026-08-31 (jwbail): "Always use active applicable pet ability" — the
        // goals-report-local mirror of the settings-modal child toggle. When the
        // run/session config has no saved value, default from the GLOBAL setting
        // (window.isUsePetAbilityEnabled -> localStorage 'usePetAbility', default
        // true) so first-use matches the user's global preference. Only meaningful
        // when Include pets is on (the checkbox slides in beside it).
        this._usePetAbility = (typeof cfg.usePetAbility === 'boolean')
            ? cfg.usePetAbility
            : (typeof window.isUsePetAbilityEnabled === 'function'
                ? !!window.isUsePetAbilityEnabled() : true);
        // 2026-05-23 testing flag: skip local-search refinement, greedy only.
        this._fast = !!cfg.fast;
        // 2026-09-18 (jwbail): report-LOCAL consumable sub-options (mirror of
        // Column 3's, but independent of the global settingsModal). Sent in the
        // run body so the server/local worker filter to THIS report's choices
        // (the /api/stats-report/run endpoint lets a body value take precedence
        // over ui_config). include_fine defaults ON.
        this._includeFineConsumables = cfg.includeFineConsumables !== undefined
            ? !!cfg.includeFineConsumables : true;
        this._consumableMinOwnedEnabled = !!cfg.consumableMinOwnedEnabled;
        this._consumableMinOwned = Number.isFinite(cfg.consumableMinOwned) ? cfg.consumableMinOwned : 5;
        this._consumableMinOwnedOperator = (cfg.consumableMinOwnedOperator === 'lte') ? 'lte' : 'lt';
        this._consumableUseHidden = !!cfg.consumableUseHidden;
        // Collapse (caret) state for the report options panel's expandable chips.
        this._panelConsumablesCollapsed = !!cfg.consumablesCollapsed;
        this._panelPetsCollapsed = !!cfg.petsCollapsed;

        // 2026-10-01 (jwbail): report-local "Include unavailable" dimension flags.
        // Parent + By Inputs default ON (preserves today's behavior — input-gated
        // activities are shown with a "Requires X" warning); By Level / By Location
        // / By Gear/Tools default OFF. Parent panel defaults EXPANDED (collapsed=false).
        // The run uses effective[dim] = includeUnavailable && by<Dim>.
        this._includeUnavailable = cfg.includeUnavailable !== undefined ? !!cfg.includeUnavailable : true;
        this._unavailByLevel = !!cfg.unavailByLevel;
        this._unavailByLocation = !!cfg.unavailByLocation;
        this._unavailByGear = !!cfg.unavailByGear;
        this._unavailByInputs = cfg.unavailByInputs !== undefined ? !!cfg.unavailByInputs : true;
        this._unavailByOther = !!cfg.unavailByOther;
        this._panelUnavailCollapsed = !!cfg.unavailCollapsed;

        // Activity catalog cache (name → activity record from /api/activities).
        // Populated by _loadActivitiesCache() on first onNavigatedTo. Used to
        // resolve activity icon paths and primary location per result row.
        this._activitiesByName = null;
        this._activitiesByNamePromise = null;

        // Per-section/category/skill collapse state. Persists across page
        // reloads so the user's layout choices survive a refresh. Schema:
        //   { 'section:xp': true, 'category:xp:Gathering': false, 'skill:xp:Mining': true }
        // Defaults (when key absent):
        //   - section: only 'xp' is open by default; others collapsed
        //   - category: open by default
        //   - skill: open by default
        this._collapseState = this._loadCollapseState();

        // Per-(section, secondaryKey) "show more" expanded state — keyed
        // by `${section}::${secondaryKey}` (skill name or chest name).
        // Empty Set = all skills show only top-1 result.
        this._showMoreExpanded = new Set();

        // Per-row local edits from the in-place gear-slot picker
        // (2026-05-21). Map<resultId, {
        //     slots: { slot: { itemId, quality, is_fine, ... } },
        //     metricValue: number,
        //     metricsJson: { ... full breakdown },
        // }>.
        // When a row is in this map the metric pill renders with a
        // trailing asterisk + popover so the user knows the value
        // reflects their manual swap, not the optimizer's pick.
        this._alteredRows = new Map();

        // Per-row cache of slot alternatives — populated lazily by the
        // first slot click for a given row, reused for subsequent
        // clicks. Map<resultId, {
        //     alternatives: { slot: [{name, uuid, quality, improvement, ...}] },
        //     lockedAlternatives: { slot: [...] },
        //     gearsetKey: string  // identity of the gearset the cache
        //                            was computed against; on a slot
        //                            edit we invalidate so the next
        //                            click recomputes against the
        //                            new baseline.
        // }>.
        this._alternativesCache = new Map();

        // Start background polling for nav icon state (even when page is closed)
        this._startBackgroundPoll();

        // 2026-06-02 (jwbail): restore the green completion badge if a
        // prior session marked the report unread. Defer one tick so the
        // nav button HTML is in the DOM by the time we toggle visibility.
        setTimeout(() => this._hydrateUnreadFromStorage(), 0);

        // 2026-06-02 (jwbail): hydrate running-state from the server on
        // construction. Without this, a page reload (F5 / fresh tab)
        // while an optimization is running shows an idle nav icon
        // until the user actually opens the goals report — at that
        // point onNavigatedTo's _loadInitialStatus poll picks up the
        // 'running' status and flips the icon. The background poll
        // (every 10 s) ALSO doesn't help because it short-circuits
        // when both _isRunning is false AND _navIconState !== 'running'
        // (those are the only paths that trigger it). Doing a one-shot
        // status poll here gives the user a live spinner on the nav
        // header from the moment the page mounts. Deferred via
        // setTimeout(0) so it doesn't block construction; if the
        // /status call fails (e.g. no session yet), it's a silent
        // no-op — the existing flows still work.
        setTimeout(() => this._hydrateRunningStateFromServer(), 0);
    }

    _loadCollapseState() {
        try {
            const raw = localStorage.getItem(COLLAPSE_STATE_KEY);
            if (!raw) return {};
            return JSON.parse(raw) || {};
        } catch (_) {
            return {};
        }
    }

    _saveCollapseState() {
        try {
            localStorage.setItem(COLLAPSE_STATE_KEY, JSON.stringify(this._collapseState));
        } catch (_) { /* localStorage full or disabled — non-fatal */ }
        this._persistGoalsReportCollapse();
    }

    // One-time (per browser): drop every stored Steps-per-Recipe expand/collapse
    // key so the new collapsed-by-default preview + tree gear takes effect. Only
    // touches fastest_craft keys — other sections' saved layout is untouched.
    _maybeResetFcCollapse() {
        try {
            if (localStorage.getItem(FC_COLLAPSE_RESET_KEY)) return;
        } catch (_) { /* no localStorage — run once in-memory */ }
        const st = this._collapseState;
        if (st && typeof st === 'object') {
            let changed = false;
            for (const k of Object.keys(st)) {
                if (k === 'section:fastest_craft'
                    || k.startsWith('category:fastest_craft:')
                    || k.startsWith('skill:fastest_craft:')
                    || k.startsWith('fcprev:')
                    || k.startsWith('fcgear:')) {
                    delete st[k];
                    changed = true;
                }
            }
            if (changed) this._saveCollapseState();   // push cleaned map to local + session
        }
        try { localStorage.setItem(FC_COLLAPSE_RESET_KEY, '1'); } catch (_) { /* non-fatal */ }
    }

    /**
     * Persist the section/category/skill expand-collapse map to the SESSION's
     * ui_config (under `goalsReportCollapse`), mirroring
     * _persistGoalsReportConfig. Keeps the layout with the session (each debug
     * session remembers its own expanded sections) and copies into snapshot
     * sessions via the full-ui_config snapshot copy. The map is a plain sparse
     * dict keyed by 'section:*' / 'category:*' / 'skill:*' etc., so it is
     * already auto-expandable — newly-added sections just fall back to the
     * _isExpanded() defaults until the user toggles them.
     */
    _persistGoalsReportCollapse() {
        try {
            if (store && store.state) {
                if (!store.state.ui) store.state.ui = {};
                store.state.ui.goalsReportCollapse = this._collapseState;
            }
            const uuid = store && store.state && store.state.session && store.state.session.uuid;
            if (uuid && api && typeof api.updateConfig === 'function') {
                // Best-effort; failure is non-fatal (localStorage still holds it).
                api.updateConfig(uuid, 'ui.goalsReportCollapse', this._collapseState);
            }
        } catch (_) { /* non-fatal — localStorage remains the fallback */ }
    }

    /**
     * Persist the per-(section, skill/chest) "show more" expanded set to the
     * SESSION's ui_config (under `goalsReportShowMore`), mirroring
     * _persistGoalsReportCollapse so an expanded group stays expanded across a
     * page reload. Stored as a plain array of `${section}::${subKey}` strings;
     * absent keys default to collapsed (top-1 only), so it is auto-expandable.
     */
    _persistShowMore() {
        try {
            const arr = Array.from(this._showMoreExpanded);
            if (store && store.state) {
                if (!store.state.ui) store.state.ui = {};
                store.state.ui.goalsReportShowMore = arr;
            }
            const uuid = store && store.state && store.state.session && store.state.session.uuid;
            if (uuid && api && typeof api.updateConfig === 'function') {
                api.updateConfig(uuid, 'ui.goalsReportShowMore', arr);
            }
        } catch (_) { /* non-fatal */ }
    }

    /**
     * Hydrate `_selectedSkills` from localStorage if present, else default
     * to ALL skills from SKILL_GROUPS. Called once after loadSkillGroups()
     * resolves (so SKILL_GROUPS is populated).
     *
     * Storage shape: array of skill display-names (e.g. ["Mining","Fishing"]).
     * Reading null/missing key triggers the "all selected" default. Reading
     * an explicit empty array preserves the user's "no skills" choice.
     */
    _allSkillNames() {
        const all = [];
        for (const group of SKILL_GROUPS) {
            for (const s of group.skills) all.push(s.name);
        }
        return all;
    }

    _hydrateSelectedSkills() {
        if (this._selectedSkillsHydrated) return;
        this._selectedSkillsHydrated = true;
        // Storage shape: { xp: [...], coins: [...] }. A category absent from
        // the saved map is lazily defaulted to "all selected" by _skillsFor.
        try {
            const raw = localStorage.getItem(SELECTED_SKILLS_KEY);
            if (raw != null) {
                const obj = JSON.parse(raw);
                if (obj && typeof obj === 'object' && !Array.isArray(obj)) {
                    for (const cat of SKILL_CHIP_CATEGORIES) {
                        if (Array.isArray(obj[cat])) {
                            this._selectedSkillsByCat[cat] = new Set(obj[cat]);
                        }
                    }
                }
            }
        } catch (_) { /* fall through — categories default to all on access */ }
    }

    /** Per-category selected-skills set, defaulting to all skills selected. */
    _skillsFor(categoryKey) {
        this._hydrateSelectedSkills();
        if (!this._selectedSkillsByCat[categoryKey]) {
            this._selectedSkillsByCat[categoryKey] = new Set(this._allSkillNames());
        }
        return this._selectedSkillsByCat[categoryKey];
    }

    _saveSelectedSkills() {
        try {
            const obj = {};
            for (const cat of SKILL_CHIP_CATEGORIES) {
                if (this._selectedSkillsByCat[cat]) {
                    obj[cat] = Array.from(this._selectedSkillsByCat[cat]);
                }
            }
            localStorage.setItem(SELECTED_SKILLS_KEY, JSON.stringify(obj));
        } catch (_) { /* localStorage full or disabled — non-fatal */ }
        this._persistGoalsReportConfig();
    }

    _hydrateSelectedChests() {
        if (this._selectedChestsHydrated) return;
        this._selectedChestsHydrated = true;
        // Storage shape: { chests: [...], chests_recipes: [...] }.
        try {
            const raw = localStorage.getItem(SELECTED_CHESTS_KEY);
            if (raw != null) {
                const obj = JSON.parse(raw);
                if (obj && typeof obj === 'object' && !Array.isArray(obj)) {
                    for (const cat of CHEST_CHIP_CATEGORIES) {
                        if (Array.isArray(obj[cat])) {
                            this._selectedChestsByCat[cat] = new Set(obj[cat]);
                        }
                    }
                }
            }
        } catch (_) { /* fall through — categories default to all on access */ }
    }

    /** Per-category selected-chests set, defaulting to all chests selected. */
    _chestsFor(categoryKey) {
        this._hydrateSelectedChests();
        if (!this._selectedChestsByCat[categoryKey]) {
            this._selectedChestsByCat[categoryKey] = new Set(ALL_CHEST_NAMES);
        }
        return this._selectedChestsByCat[categoryKey];
    }

    _saveSelectedChests() {
        try {
            const obj = {};
            for (const cat of CHEST_CHIP_CATEGORIES) {
                if (this._selectedChestsByCat[cat]) {
                    obj[cat] = Array.from(this._selectedChestsByCat[cat]);
                }
            }
            localStorage.setItem(SELECTED_CHESTS_KEY, JSON.stringify(obj));
        } catch (_) { /* localStorage full or disabled — non-fatal */ }
        this._persistGoalsReportConfig();
    }

    /**
     * Hydrate `_selectedKinds` from localStorage if present, else default
     * to ALL kinds. Same default-all + persisted-on-change semantic as
     * skills/chests. Used by the WTO sub-filter under
     * "Fastest New Item Activities" so users can scope the run to just
     * gear / tools / eggs / collectibles.
     */
    _hydrateSelectedKinds() {
        if (this._selectedKindsHydrated) return;
        this._selectedKindsHydrated = true;
        try {
            const raw = localStorage.getItem(SELECTED_KINDS_KEY);
            if (raw != null) {
                const arr = JSON.parse(raw);
                if (Array.isArray(arr)) {
                    this._selectedKinds = new Set(arr);
                    return;
                }
            }
        } catch (_) { /* fall through */ }
        this._selectedKinds = new Set(ALL_KINDS);
    }

    _saveSelectedKinds() {
        try {
            localStorage.setItem(
                SELECTED_KINDS_KEY,
                JSON.stringify(Array.from(this._selectedKinds))
            );
        } catch (_) { /* non-fatal */ }
        this._persistGoalsReportConfig();
    }

    /**
     * Hydrate `_selectedTargetCategories` from localStorage, else default to
     * ALL target-categories. Same default-all + persisted-on-change semantic
     * as the new_items kind filter. Scopes the target_items run to the
     * selected drop categories (Normal Items, Gems, Fine Items, etc.).
     */
    _hydrateSelectedTargetCategories() {
        if (this._selectedTargetCategoriesHydrated) return;
        this._selectedTargetCategoriesHydrated = true;
        try {
            const raw = localStorage.getItem(SELECTED_TARGET_CATEGORIES_KEY);
            if (raw != null) {
                const arr = JSON.parse(raw);
                if (Array.isArray(arr)) {
                    this._selectedTargetCategories = new Set(arr);
                    return;
                }
            }
        } catch (_) { /* fall through */ }
        this._selectedTargetCategories = new Set(ALL_TARGET_CATEGORIES);
    }

    _saveSelectedTargetCategories() {
        try {
            localStorage.setItem(
                SELECTED_TARGET_CATEGORIES_KEY,
                JSON.stringify(Array.from(this._selectedTargetCategories))
            );
        } catch (_) { /* non-fatal */ }
    }

    /** Sync the "Select all / Deselect all" toggle label to current state. */
    _refreshTargetcatAllToggle($wrap) {
        if (!$wrap || !$wrap.length) return;
        $wrap.find('.stats-report-targetcat-all-toggle')
            .text(this._allTargetItemsSelected() ? 'Deselect all' : 'Select all');
    }

    // ========================================================================
    // TARGET-ITEMS ROSTER + PER-ITEM SELECTION (2026-11-14 jwbail)
    // ========================================================================

    /** Fetch the per-category item roster once, then re-render the list. */
    _ensureTargetItemsRoster(attempt = 0) {
        if (this._targetItemsRosterLoaded || this._targetItemsRosterLoading) return;
        this._targetItemsRosterLoading = true;
        fetch('/api/stats-report/target-items-roster')
            .then(r => (r.ok ? r.json() : null))
            .then((resp) => {
                if (resp && Array.isArray(resp.roster)) this._ingestTargetItemsRoster(resp.roster);
            })
            .catch((err) => {
                console.warn('[StatsReportPage] target-items roster fetch failed:', err);
                if (attempt < 3) {
                    this._targetItemsRosterLoading = false;
                    setTimeout(() => this._ensureTargetItemsRoster(attempt + 1), 800);
                }
            })
            .finally(() => { this._targetItemsRosterLoading = false; });
    }

    _ingestTargetItemsRoster(roster) {
        this._targetItemsRoster = roster;
        this._rosterBySlug = {};
        for (const g of roster) this._rosterBySlug[g.slug] = g;
        this._targetItemsRosterLoaded = true;
        this._hydrateSelectedTargetItems();
        this._recomputeSelectedTargetCategories();
        // Refresh the top "select/deselect all" label, then build+mount the
        // SettingsPanel into the (previously "Loading…") slot.
        const $row = this._$el && this._$el.find('.stats-report-category-row[data-category="target_items"]');
        if ($row && $row.length) {
            $row.find('.stats-report-targetcat-all-toggle')
                .text(this._allTargetItemsSelected() ? 'Deselect all' : 'Select all');
        }
        this._targetItemsPanel = null; // rebuild from fresh roster
        this._mountTargetItemsPanel();
    }

    _itemsForCat(slug) {
        const g = this._rosterBySlug[slug];
        return (g && Array.isArray(g.items)) ? g.items : [];
    }

    _selItemsFor(slug) {
        if (!this._selectedTargetItems[slug]) this._selectedTargetItems[slug] = new Set();
        return this._selectedTargetItems[slug];
    }

    _catSelCount(slug) { return this._selItemsFor(slug).size; }
    _catTotal(slug) { return this._itemsForCat(slug).length; }
    _catIsLit(slug) { return this._catSelCount(slug) > 0; }
    _catAllSelected(slug) {
        const t = this._catTotal(slug);
        return t > 0 && this._catSelCount(slug) === t;
    }

    _allTargetItemsSelected() {
        const roster = this._targetItemsRoster || [];
        return roster.length > 0 && roster.every(g => this._catAllSelected(g.slug));
    }

    /** The multi-item category parent toggles (those with an options box). */
    _multiTargetCats() {
        return Object.values(this._titemParentToggles || {}).filter(t => t && t.hasOptions && t.hasOptions());
    }
    /** True if ANY multi-item category is currently expanded. */
    _anyTargetCatExpanded() {
        return this._multiTargetCats().some(t => !t._collapsed);
    }
    /** Refresh the top "Select all" + "Expand all" labels to current state. */
    _refreshTitemHeaderButtons() {
        if (!this._$el) return;
        const $row = this._$el.find('.stats-report-category-row[data-category="target_items"]');
        if (!$row || !$row.length) return;
        $row.find('.stats-report-targetcat-all-toggle')
            .text(this._allTargetItemsSelected() ? 'Deselect all' : 'Select all');
        $row.find('.stats-report-targetcat-expand-toggle')
            .text(this._anyTargetCatExpanded() ? 'Collapse all' : 'Expand all');
    }
    /** Refresh one category's inline box-header "Select all / Deselect all". */
    _refreshCatHeader(slug) {
        const el = this._titemCatHeaderSpans && this._titemCatHeaderSpans[slug];
        if (el) el.textContent = this._catAllSelected(slug) ? 'Deselect all' : 'Select all';
    }

    _loadTargetItemsOpen() {
        if (this._targetItemsOpen) return;
        this._targetItemsOpen = new Set();
        try {
            const raw = localStorage.getItem(TARGET_ITEMS_OPEN_KEY);
            const obj = raw ? JSON.parse(raw) : null;
            if (obj && typeof obj === 'object') {
                for (const k of Object.keys(obj)) if (obj[k]) this._targetItemsOpen.add(k);
            }
        } catch (_) { /* default none-open */ }
    }
    _isTargetCatOpen(slug) { this._loadTargetItemsOpen(); return this._targetItemsOpen.has(slug); }
    _setTargetCatOpen(slug, open) {
        this._loadTargetItemsOpen();
        if (open) this._targetItemsOpen.add(slug); else this._targetItemsOpen.delete(slug);
        try {
            const obj = {};
            for (const k of this._targetItemsOpen) obj[k] = true;
            localStorage.setItem(TARGET_ITEMS_OPEN_KEY, JSON.stringify(obj));
        } catch (_) { /* non-fatal */ }
    }

    /** Hydrate per-item selection from localStorage; default = all items. */
    _hydrateSelectedTargetItems() {
        if (this._selectedTargetItemsHydrated) return;
        if (!this._targetItemsRosterLoaded) return; // need roster to validate slugs
        this._selectedTargetItemsHydrated = true;
        let persisted = null;
        try {
            const raw = localStorage.getItem(SELECTED_TARGET_ITEMS_KEY);
            persisted = raw ? JSON.parse(raw) : null;
        } catch (_) { persisted = null; }
        this._selectedTargetItems = {};
        for (const g of (this._targetItemsRoster || [])) {
            const all = g.items.map(it => it.slug);
            let chosen;
            if (persisted && Array.isArray(persisted[g.slug])) {
                // Keep only slugs that still exist in the roster.
                const valid = new Set(all);
                chosen = persisted[g.slug].filter(s => valid.has(s));
            } else {
                chosen = all; // default: every item selected
            }
            this._selectedTargetItems[g.slug] = new Set(chosen);
        }
    }

    _saveSelectedTargetItems() {
        try {
            const obj = {};
            for (const slug of Object.keys(this._selectedTargetItems)) {
                obj[slug] = Array.from(this._selectedTargetItems[slug]);
            }
            localStorage.setItem(SELECTED_TARGET_ITEMS_KEY, JSON.stringify(obj));
        } catch (_) { /* non-fatal */ }
        this._recomputeSelectedTargetCategories();
        this._persistGoalsReportConfig();
    }

    /** Derive _selectedTargetCategories (>=1 item selected) from item state. */
    _recomputeSelectedTargetCategories() {
        const set = new Set();
        for (const g of (this._targetItemsRoster || [])) {
            if (this._catSelCount(g.slug) > 0) set.add(g.slug);
        }
        this._selectedTargetCategories = set;
        this._selectedTargetCategoriesHydrated = true;
    }

    /** Re-mount the target-items SettingsPanel (counts/lit reflect state). */
    _rerenderTargetList() {
        this._mountTargetItemsPanel();
    }

    _recomputeSelectedFastestCraftCategories() {
        this._selectedFastestCraftCategories = new Set(
            this._fastestCraftCategories.filter(c => !this._fastestCraftDeselected.has(c)));
    }

    _saveSelectedFastestCraftCategories() {
        this._fastestCraftDeselected = new Set(
            this._fastestCraftCategories.filter(c => !this._selectedFastestCraftCategories.has(c)));
        try {
            localStorage.setItem(FASTEST_CRAFT_DESELECTED_KEY,
                JSON.stringify(Array.from(this._fastestCraftDeselected)));
        } catch (_) { /* non-fatal */ }
        this._persistGoalsReportConfig();
    }

    _fastestCraftGroupIds(groupKey) {
        const group = this._fastestCraftGroups.find(g => g.key === groupKey);
        return group ? group.chips.map(c => c.id) : [];
    }

    _refreshFastestCraftAllToggle($wrap) {
        if (!$wrap || !$wrap.length) return;
        const sel = this._selectedFastestCraftCategories;
        const all = this._fastestCraftCategories;
        const allSelected = all.length > 0 && all.every(c => sel.has(c));
        $wrap.find('.stats-report-fccat-all-toggle').text(allSelected ? 'Deselect all' : 'Select all');
        $wrap.find('.sr-skill-group-toggle[data-kind="fcgroup"]').each((_i, el) => {
            const $btn = $(el);
            const label = $btn.attr('data-group-label') || '';
            const ids = this._fastestCraftGroupIds($btn.attr('data-group'));
            const groupSel = ids.length > 0 && ids.every(id => sel.has(id));
            $btn.toggleClass('all-selected', groupSel);
            $btn.attr('title', `Click to ${groupSel ? 'deselect' : 'select'} all ${label}`);
        });
        $wrap.find('.stats-report-fccat-chip').each((_i, el) => {
            $(el).toggleClass('selected', sel.has($(el).attr('data-fccat-id')));
        });
    }

    /**
     * Fetch the grouped chip taxonomy once the FAC flag is known. The flag
     * is populated by an async fetch in main.js, so retry briefly until it
     * lands; a session without the flag never fetches. Re-renders the chip
     * list (and any rendered results, whose pills use the chip colors) once
     * the taxonomy arrives.
     */
    _ensureFastestCraftCategories(attempt = 0) {
        if (this._fastestCraftCategoriesLoaded || this._fastestCraftCategoriesLoading) return;
        if (!window._featureFlags) {
            if (attempt < 20) setTimeout(() => this._ensureFastestCraftCategories(attempt + 1), 500);
            return;
        }
        if (!window._featureFlags.fastest_craft_goals) return;
        // Prefer the taxonomy embedded in the feature-flags payload — synchronous,
        // so the sub-filter renders with no "Loading craftable categories…" flash.
        // Fall back to the dedicated endpoint if it isn't present.
        if (window._fastestCraftTaxonomy) {
            this._ingestFastestCraftTaxonomy(window._fastestCraftTaxonomy);
            return;
        }
        this._fastestCraftCategoriesLoading = true;
        fetch('/api/fastest-craft/categories').then(r => (r.ok ? r.json() : null)).then((resp) => {
            if (resp) this._ingestFastestCraftTaxonomy(resp);
        }).catch((err) => {
            console.warn('[StatsReportPage] fastest-craft categories fetch failed:', err);
        }).finally(() => {
            this._fastestCraftCategoriesLoading = false;
        });
    }

    /** Populate the Steps-per-Recipe chip taxonomy from a {groups:[...]} payload
     * (embedded flags copy or the fetch), then re-render the sub-filter in place. */
    _ingestFastestCraftTaxonomy(resp) {
        const groups = (Array.isArray(resp.groups) ? resp.groups : [])
            .map(g => ({ ...g, chips: Array.isArray(g.chips) ? g.chips : [] }));
        this._fastestCraftGroups = groups;
        this._fastestCraftCategories = groups.flatMap(g => g.chips.map(c => c.id));
        this._fastestCraftChipByLabel = {};
        for (const g of groups) {
            for (const c of g.chips) {
                if (!this._fastestCraftChipByLabel[c.label]) this._fastestCraftChipByLabel[c.label] = c;
            }
        }
        this._fastestCraftCategoriesLoaded = true;
        this._recomputeSelectedFastestCraftCategories();
        if (!this._hasRendered || !this._$el) return;
        const $row = this._$el.find('.stats-report-category-row[data-category="fastest_craft"]');
        $row.find('.stats-report-fccat-list').html(this._renderFastestCraftCategoryList('fastest_craft'));
        if (this._fastestCraftItems.length && this._isPageOpen) this._renderResults();
    }

    // ========================================================================
    // SESSION-LEVEL SELECTION PERSISTENCE (2026-07-06, jwbail)
    // ========================================================================
    // The "What to optimize" selection (category checkboxes + skill/chest/kind
    // chips + run flags) used to live ONLY in localStorage — per-browser, not
    // per-session. Swapping between debug sessions never carried the boxes
    // along, so the user had to re-check them every time. These two methods
    // add the authoritative copy in the SESSION's ui_config (under
    // `goalsReportConfig`), which:
    //   • follows the session when you swap (each session remembers its own),
    //   • is copied into snapshot sessions automatically (the snapshot path
    //     copies the whole ui_config), and
    //   • is auto-expandable: we persist DESELECTIONS, so any newly-shipped
    //     optimization category / skill / chest / kind defaults to SELECTED
    //     for existing sessions with no migration (see goals-report-selection.js).
    // localStorage is still written (by the individual _save* methods) as the
    // cross-session default seed for brand-new sessions that have no saved
    // goalsReportConfig yet.

    _allCategoryKeys() {
        return CATEGORIES.map((c) => c.key);
    }

    _categoryCountText() {
        const visible = CATEGORIES.filter(isCategoryVisible);
        const selected = visible.filter((c) => this._selectedCategories.has(c.key)).length;
        return `${selected}/${visible.length} categories`;
    }

    /**
     * Snapshot the current in-memory selection + flags into
     * ui_config.goalsReportConfig (in-memory store first, then a best-effort
     * PATCH). Called from every _save* method so all existing change handlers
     * persist to the session with no per-handler changes.
     */
    _persistGoalsReportConfig() {
        try {
            // Materialize per-category sets so deselections reflect reality.
            const selectedSkillsByCat = {};
            for (const cat of SKILL_CHIP_CATEGORIES) selectedSkillsByCat[cat] = this._skillsFor(cat);
            const selectedChestsByCat = {};
            for (const cat of CHEST_CHIP_CATEGORIES) selectedChestsByCat[cat] = this._chestsFor(cat);
            this._hydrateSelectedKinds();
            this._hydrateSelectedTargetCategories();

            const cfg = buildGoalsReportConfig({
                categoryKeys: this._allCategoryKeys(),
                selectedCategories: this._selectedCategories,
                skillChipCategories: SKILL_CHIP_CATEGORIES,
                allSkillNames: this._allSkillNames(),
                selectedSkillsByCat,
                chestChipCategories: CHEST_CHIP_CATEGORIES,
                allChestNames: ALL_CHEST_NAMES,
                selectedChestsByCat,
                allKinds: ALL_KINDS,
                selectedKinds: this._selectedKinds,
                flags: {
                    notifyOnComplete: this._notifyOnComplete,
                    includePets: this._includePets,
                    includeConsumables: this._includeConsumables,
                    useFineInputs: this._useFineInputs,
                    usePetAbility: this._usePetAbility,
                    fast: this._fast,
                    includeFineConsumables: this._includeFineConsumables !== false,
                    consumableMinOwnedEnabled: !!this._consumableMinOwnedEnabled,
                    consumableMinOwned: Number.isFinite(this._consumableMinOwned) ? this._consumableMinOwned : 5,
                    consumableMinOwnedOperator: (this._consumableMinOwnedOperator === 'lte') ? 'lte' : 'lt',
                    consumableUseHidden: !!this._consumableUseHidden,
                    consumablesCollapsed: !!this._panelConsumablesCollapsed,
                    petsCollapsed: !!this._panelPetsCollapsed,
                    includeUnavailable: !!this._includeUnavailable,
                    unavailByLevel: !!this._unavailByLevel,
                    unavailByLocation: !!this._unavailByLocation,
                    unavailByGear: !!this._unavailByGear,
                    unavailByInputs: this._unavailByInputs !== false,
                    unavailByOther: !!this._unavailByOther,
                    unavailCollapsed: !!this._panelUnavailCollapsed,
                    fastestCraftDeselected: Array.from(this._fastestCraftDeselected),
                },
            });

            // Update the in-memory store first so a concurrent read (or a
            // later loadSession merge) sees the latest value immediately.
            if (store && store.state) {
                if (!store.state.ui) store.state.ui = {};
                store.state.ui.goalsReportConfig = cfg;
            }
            const uuid = store && store.state && store.state.session && store.state.session.uuid;
            if (uuid && api && typeof api.updateConfig === 'function') {
                // Best-effort; failure is non-fatal (localStorage still holds it).
                api.updateConfig(uuid, 'ui.goalsReportConfig', cfg);
            }
        } catch (_) { /* non-fatal — localStorage remains the fallback */ }
    }

    /**
     * Override the in-memory selection AND the expand/collapse layout with the
     * session's saved goalsReportConfig / goalsReportCollapse (if any). Runs
     * once, after loadSkillGroups() resolves and after the localStorage
     * hydrators, so the SESSION copy wins over the per-browser localStorage
     * seed. Missing categories/skills/etc. default to SELECTED and missing
     * sections keep their _isExpanded() defaults (auto-expandable). The
     * selection block is a no-op when the session has no saved config; the
     * collapse block runs independently.
     */
    _hydrateSelectionsFromSession() {
        if (this._sessionSelectionsHydrated) return;
        this._sessionSelectionsHydrated = true;
        const ui = store && store.state && store.state.ui;
        // Section/category expand-collapse layout — independent of the
        // selection config (a session may have one without the other). Merge
        // over the localStorage-seeded defaults so the SESSION's saved layout
        // wins per-key, while sections it doesn't mention keep the
        // _isExpanded() defaults (auto-expandable for new sections).
        const savedCollapse = ui && ui.goalsReportCollapse;
        if (savedCollapse && typeof savedCollapse === 'object') {
            this._collapseState = { ...this._collapseState, ...savedCollapse };
        }
        // One-time reset of the Steps-per-Recipe expand/collapse state (local +
        // session), so the new collapsed-by-default preview/gear takes effect.
        // Runs after the session merge so it also clears session-sourced keys.
        this._maybeResetFcCollapse();
        // Per-(section, skill/chest) "show more" expanded set — same session
        // ui_config persistence as the collapse map, so expanded groups stay
        // expanded across a page reload.
        const savedShowMore = ui && ui.goalsReportShowMore;
        if (Array.isArray(savedShowMore)) {
            this._showMoreExpanded = new Set(savedShowMore);
        }
        const cfg = ui && ui.goalsReportConfig;
        if (!cfg || typeof cfg !== 'object') return; // no saved selection for this session
        const applied = applyGoalsReportConfig(cfg, {
            categoryKeys: this._allCategoryKeys(),
            skillChipCategories: SKILL_CHIP_CATEGORIES,
            allSkillNames: this._allSkillNames(),
            chestChipCategories: CHEST_CHIP_CATEGORIES,
            allChestNames: ALL_CHEST_NAMES,
            allKinds: ALL_KINDS,
        });
        this._selectedCategories = applied.selectedCategories;
        // The session config is authoritative for this session: replace the
        // localStorage-seeded per-category sets outright.
        this._selectedSkillsByCat = applied.selectedSkillsByCat;
        this._selectedSkillsHydrated = true;
        this._selectedChestsByCat = applied.selectedChestsByCat;
        this._selectedChestsHydrated = true;
        if (applied.selectedKinds) {
            this._selectedKinds = applied.selectedKinds;
            this._selectedKindsHydrated = true;
        }
        const f = applied.flags || {};
        if (typeof f.notifyOnComplete === 'boolean') this._notifyOnComplete = f.notifyOnComplete;
        if (typeof f.includePets === 'boolean') this._includePets = f.includePets;
        if (typeof f.includeConsumables === 'boolean') this._includeConsumables = f.includeConsumables;
        if (typeof f.useFineInputs === 'boolean') this._useFineInputs = f.useFineInputs;
        if (typeof f.usePetAbility === 'boolean') this._usePetAbility = f.usePetAbility;
        if (typeof f.fast === 'boolean') this._fast = f.fast;
        if (typeof f.includeFineConsumables === 'boolean') this._includeFineConsumables = f.includeFineConsumables;
        if (typeof f.consumableMinOwnedEnabled === 'boolean') this._consumableMinOwnedEnabled = f.consumableMinOwnedEnabled;
        if (Number.isFinite(f.consumableMinOwned)) this._consumableMinOwned = f.consumableMinOwned;
        if (f.consumableMinOwnedOperator === 'lt' || f.consumableMinOwnedOperator === 'lte') this._consumableMinOwnedOperator = f.consumableMinOwnedOperator;
        if (typeof f.consumableUseHidden === 'boolean') this._consumableUseHidden = f.consumableUseHidden;
        if (typeof f.consumablesCollapsed === 'boolean') this._panelConsumablesCollapsed = f.consumablesCollapsed;
        if (typeof f.petsCollapsed === 'boolean') this._panelPetsCollapsed = f.petsCollapsed;
        if (typeof f.includeUnavailable === 'boolean') this._includeUnavailable = f.includeUnavailable;
        if (typeof f.unavailByLevel === 'boolean') this._unavailByLevel = f.unavailByLevel;
        if (typeof f.unavailByLocation === 'boolean') this._unavailByLocation = f.unavailByLocation;
        if (typeof f.unavailByGear === 'boolean') this._unavailByGear = f.unavailByGear;
        if (typeof f.unavailByInputs === 'boolean') this._unavailByInputs = f.unavailByInputs;
        if (typeof f.unavailByOther === 'boolean') this._unavailByOther = f.unavailByOther;
        if (typeof f.unavailCollapsed === 'boolean') this._panelUnavailCollapsed = f.unavailCollapsed;
        if (Array.isArray(f.fastestCraftDeselected)) {
            this._fastestCraftDeselected = new Set(f.fastestCraftDeselected);
            this._recomputeSelectedFastestCraftCategories();
        }
    }

    /**
     * Refresh the .all-selected class on every group-toggle chip
     * inside the given grid. Called after individual chip toggles
     * and after group-toggle clicks so the visual state stays in
     * sync with `_selectedSkills` / `_selectedChests`.
     */
    _refreshGroupToggleStates($grid) {
        const self = this;
        if (!$grid || !$grid.length) return;
        $grid.find('.sr-skill-group-toggle').each(function () {
            const $btn = $(this);
            const group = $btn.data('group');
            const kind = $btn.data('kind');
            const cat = $btn.data('category');
            let names = [];
            if (kind === 'skill') {
                const groupObj = SKILL_GROUPS.find(g => g.label === group);
                if (!groupObj) return;
                names = groupObj.skills.map(s => s.name);
                const allSel = names.length > 0 && names.every(n => self._skillsFor(cat).has(n));
                $btn.toggleClass('all-selected', allSel);
                $btn.attr('title', `Click to ${allSel ? 'deselect' : 'select'} all ${group} skills`);
            } else if (kind === 'chest' || kind === 'chest-misc') {
                if (kind === 'chest-misc') {
                    names = ['Coral chest', 'Rusty chest', 'Sunken chest',
                             'Gem pouch', 'Coin pouch'];
                } else {
                    const groupObj = SKILL_GROUPS.find(g => g.label === group);
                    if (!groupObj) return;
                    names = groupObj.skills.map(s => `${s.name} chest`);
                }
                const renderedNames = $grid.find('.stats-report-chest-chip').map(function () {
                    return $(this).data('chest');
                }).get();
                const groupChests = names.filter(c => renderedNames.includes(c));
                const allSel = groupChests.length > 0 && groupChests.every(c => self._chestsFor(cat).has(c));
                $btn.toggleClass('all-selected', allSel);
                $btn.attr('title', `Click to ${allSel ? 'deselect' : 'select'} all ${group} chests`);
            }
        });
    }

    /**
     * Run-config (notify on complete, include pets, include consumables)
     * persistence. One JSON object under a single localStorage key so we
     * can add more flags later. Reading null/missing/invalid blob just
     * returns {} — the caller falls back to its hard-coded defaults.
     */
    _loadRunConfig() {
        try {
            const raw = localStorage.getItem(RUN_CONFIG_KEY);
            if (!raw) return {};
            const obj = JSON.parse(raw);
            return (obj && typeof obj === 'object') ? obj : {};
        } catch (_) {
            return {};
        }
    }

    _saveRunConfig() {
        try {
            localStorage.setItem(RUN_CONFIG_KEY, JSON.stringify({
                notifyOnComplete: !!this._notifyOnComplete,
                includePets: !!this._includePets,
                includeConsumables: !!this._includeConsumables,
                useFineInputs: !!this._useFineInputs,
                usePetAbility: !!this._usePetAbility,
                fast: !!this._fast,
                // 2026-09-18: report-local consumable sub-options + panel collapse.
                includeFineConsumables: this._includeFineConsumables !== false,
                consumableMinOwnedEnabled: !!this._consumableMinOwnedEnabled,
                consumableMinOwned: Number.isFinite(this._consumableMinOwned) ? this._consumableMinOwned : 5,
                consumableMinOwnedOperator: (this._consumableMinOwnedOperator === 'lte') ? 'lte' : 'lt',
                consumableUseHidden: !!this._consumableUseHidden,
                consumablesCollapsed: !!this._panelConsumablesCollapsed,
                petsCollapsed: !!this._panelPetsCollapsed,
                // 2026-10-01: report-local "Include unavailable" dimension flags.
                includeUnavailable: !!this._includeUnavailable,
                unavailByLevel: !!this._unavailByLevel,
                unavailByLocation: !!this._unavailByLocation,
                unavailByGear: !!this._unavailByGear,
                unavailByInputs: this._unavailByInputs !== false,
                unavailByOther: !!this._unavailByOther,
                unavailCollapsed: !!this._panelUnavailCollapsed,
                // 2026-05-21: also persist the WTO category checkboxes
                // so the user's selection survives a reload. Stored as
                // an array of category keys.
                selectedCategories: Array.from(this._selectedCategories),
            }));
        } catch (_) { /* localStorage full or disabled — non-fatal */ }
        this._persistGoalsReportConfig();
    }

    /**
     * Returns whether a section/category/skill/config is currently expanded.
     * Defaults: 'xp' section open, all other sections collapsed; categories
     * and skills open by default. The 'config:what-to-optimize' card is
     * open by default but persists collapsed once the user dismisses it.
     */
    _isExpanded(key) {
        if (key in this._collapseState) return !!this._collapseState[key];
        if (key === 'section:xp') return true;
        if (key.startsWith('section:')) return false;
        if (key === 'config:what-to-optimize') return true;
        if (key.startsWith('gear:')) return false; // gear previews start collapsed
        if (key.startsWith('alt:')) return false; // alternative-locations start collapsed
        if (key.startsWith('fcprev:')) return false; // Steps-per-Recipe preview starts collapsed
        if (key.startsWith('fcgear:')) return false; // Steps-per-Recipe tree gear starts collapsed
        if (key.startsWith('fcabout:')) return false; // Steps-per-Recipe "About" starts collapsed, independent of the category expanding
        return true; // categories and skills default-open inside an open section
    }

    _setExpanded(key, expanded) {
        this._collapseState[key] = !!expanded;
        this._saveCollapseState();
    }

    /** Load persisted per-item Steps-per-Recipe quality picks (ref -> quality). */
    _loadFcRowQuality() {
        try {
            const raw = localStorage.getItem(FASTEST_CRAFT_QUALITY_KEY);
            const obj = raw ? JSON.parse(raw) : null;
            return (obj && typeof obj === 'object') ? obj : {};
        } catch (_) {
            return {};
        }
    }

    /** Persist per-item Steps-per-Recipe quality picks (same store style as the
     *  collapse/expanded state — localStorage, keyed per session browser). */
    _saveFcRowQuality() {
        try {
            localStorage.setItem(FASTEST_CRAFT_QUALITY_KEY,
                JSON.stringify(this._fcRowQuality || {}));
        } catch (_) { /* localStorage full or disabled — non-fatal */ }
    }

    /** Load persisted per-item Normal/Fine picks (ref -> 'normal'|'fine'). */
    _loadFcRowVariant() {
        try {
            const raw = localStorage.getItem(FASTEST_CRAFT_VARIANT_KEY);
            const obj = raw ? JSON.parse(raw) : null;
            return (obj && typeof obj === 'object') ? obj : {};
        } catch (_) {
            return {};
        }
    }

    /** Persist per-item Normal/Fine picks (same localStorage store style). */
    _saveFcRowVariant() {
        try {
            localStorage.setItem(FASTEST_CRAFT_VARIANT_KEY,
                JSON.stringify(this._fcRowVariant || {}));
        } catch (_) { /* localStorage full or disabled — non-fatal */ }
    }

    /**
     * Cache /api/activities once per page session and build a name→record
     * map keyed by activity display name (matches the worker's activity_name
     * column). Result rows look up icon_path + first location here so we can
     * render the activity tile with its real game icon and location chip
     * without doing a server roundtrip per row.
     */
    async _loadActivitiesCache() {
        if (this._activitiesByName) return this._activitiesByName;
        if (this._activitiesByNamePromise) return this._activitiesByNamePromise;
        this._activitiesByNamePromise = (async () => {
            try {
                const resp = await $.get('/api/activities');
                // /api/activities returns:
                //   { activities: [<flat list>], by_skill: {<skill>: [...]}, count: N }
                // The previous version of this loader assumed activities was
                // a {skill: [...]} dict and walked Object.values(activities)
                // — which iterated INDIVIDUAL activity objects (not arrays),
                // so Array.isArray was false and the map stayed empty. That
                // produced the user-reported "every row uses
                // /assets/icons/activities/<skill>/generic.svg" fallback.
                const map = new Map();
                const allActs = [];
                if (resp && Array.isArray(resp.activities)) {
                    allActs.push(...resp.activities);
                } else if (resp && resp.by_skill) {
                    for (const skillActs of Object.values(resp.by_skill)) {
                        if (Array.isArray(skillActs)) allActs.push(...skillActs);
                    }
                }
                for (const a of allActs) {
                    if (a && a.name) map.set(a.name, a);
                }
                this._activitiesByName = map;
                // 2026-06-02 (jwbail): build a name→icon_name map for
                // locations harvested from the activities response. Used
                // by the chests_recipes serviceless-recipe path which
                // previously slugified the location name and produced
                // 404s for any location whose icon file isn't named
                // <slug>.svg (i.e. all of them — actual filenames are
                // type-themed like castle_white_icon.svg, port_green_icon.svg).
                // User-reported 404s for /assets/icons/locations/azurazera.svg
                // and /assets/icons/locations/bilgemont_port.svg.
                const locIconMap = new Map();
                for (const a of allActs) {
                    if (!a || !Array.isArray(a.locations)) continue;
                    for (const loc of a.locations) {
                        if (loc && loc.name && loc.icon_name && !locIconMap.has(loc.name)) {
                            locIconMap.set(loc.name, loc.icon_name);
                        }
                    }
                }
                this._locationIconByName = locIconMap;
                this._activitiesByNamePromise = null;
                return map;
            } catch (e) {
                console.warn('[StatsReportPage] Failed to load activities catalog:', e);
                this._activitiesByName = new Map();
                this._locationIconByName = new Map();
                this._activitiesByNamePromise = null;
                return this._activitiesByName;
            }
        })();
        return this._activitiesByNamePromise;
    }

    // ========================================================================
    // NAVIGATION LIFECYCLE
    // ========================================================================

    onNavigatedTo() {
        this._isPageOpen = true;
        // XP per Recipe loads its own rows (server-side solve, own endpoints).
        try { this._xpLoadResults(); } catch (_) { /* non-fatal */ }
        // Body-scroll (mobile): the window is the scroller, so track its scroll
        // position LIVE while the report is open. Reading it at close time is
        // unreliable — removing the open class reflows the layout (main columns
        // reappear) before onNavigatedFrom runs, corrupting window.scrollY.
        if (window.innerWidth <= 768) {
            if (!this._trackWinScroll) {
                this._trackWinScroll = () => {
                    this._savedScrollTop = window.scrollY || window.pageYOffset || 0;
                };
            }
            window.removeEventListener('scroll', this._trackWinScroll);
            window.addEventListener('scroll', this._trackWinScroll, { passive: true });
        }
        // Fire stats-report stale-detection annotation refresh.
        try { window.dispatchEvent(new CustomEvent('stats-report-opened')); } catch (_) {}
        this._staleDismissed = false;

        // 2026-05-29 (jwbail): persist content + scroll across nav. The
        // page used to fully re-render every onNavigatedTo, which (1)
        // refetched everything from the server and (2) reset scroll to
        // the top. With the dataset getting large after a full report,
        // that's a noticeable cost on every reopen. The first-open
        // path still does the full _render() + _loadInitialStatus, but
        // subsequent re-opens reuse the existing DOM and just restart
        // polling. State is invalidated only on hard refresh
        // (this._hasRendered is on the instance, lost on F5).
        if (this._hasRendered) {
            // Re-warm: nothing to fetch, nothing to render. Restart
            // polling if a run was in progress, restore scroll, and
            // refresh stale annotations (gear changes while away can
            // mark scopes stale).
            try { window.dispatchEvent(new CustomEvent('stats-report-stale-refresh')); } catch (_) {}
            // Restore scroll once the page is laid out — defer to next
            // frame so the page transition's translate/opacity has
            // resolved before we set scrollTop.
            requestAnimationFrame(() => {
                if (!this._isPageOpen) return;
                // A pending Job Board "Steps for you" reveal owns the scroll —
                // don't restore the old position on top of it (that was the
                // "jumps to the right row, then rejumps to another section").
                if (this._suppressScrollRestore) { console.log('[reveal] skip saved-scroll restore (reveal pending)'); return; }
                const saved = this._savedScrollTop || 0;
                if (window.innerWidth <= 768) {
                    // Body-scroll model: the window scrolls the overlay.
                    window.scrollTo(0, saved);
                } else if (this._$el && this._$el[0]) {
                    this._$el[0].scrollTop = saved;
                    // Some layouts scroll the inner container instead.
                    const $inner = this._$el.find('.stats-report-container, .stats-report-page');
                    if ($inner.length) $inner[0].scrollTop = saved;
                }
            });
            // Resume polling if a run is active. Reload status from API
            // either way — the user could have started/finished a run on
            // another tab while this one was hidden.
            this._loadInitialStatus();
            if (this._isRunning) {
                this._startPolling();
            }
            // Clear unread badge
            if (this._navIconState === 'unread') {
                this._updateNavIconState('idle');
            }
            return;
        }

        // First open: full render path.
        loadSkillGroups().then(() => {
            // Once SKILL_GROUPS is populated we can hydrate the selected-skill
            // set: read from localStorage if present, else default to ALL
            // skills selected. Must happen BEFORE _render() so the chip
            // .selected classes match the persisted state.
            this._hydrateSelectedSkills();
            // Chests don't depend on SKILL_GROUPS but we hydrate them in
            // the same callback to keep all "default-all" defaults in
            // one spot. Same semantic: localStorage-or-all.
            this._hydrateSelectedChests();
            this._hydrateSelectedKinds();
            this._hydrateSelectedTargetCategories();
            // 2026-07-06 (jwbail): the SESSION's saved selection (ui_config
            // .goalsReportConfig) wins over the localStorage seed above, so
            // swapping debug sessions carries each session's own boxes. Must
            // run AFTER the localStorage hydrators and BEFORE _render() so the
            // checkbox/chip .selected classes match the persisted state.
            this._hydrateSelectionsFromSession();
            this._render();
            this._attachEvents();
            this._hasRendered = true;
            // Body-scroll model (mobile): first open lands at the top (the
            // window scroll may be non-zero from a previously-scrolled column).
            if (window.innerWidth <= 768) {
                requestAnimationFrame(() => { if (this._isPageOpen && !this._suppressScrollRestore) window.scrollTo(0, this._savedScrollTop || 0); });
            }
            // 2026-06-19 (jwbail): first-open render is async (it awaits
            // loadSkillGroups), so it completes AFTER the
            // 'stats-report-opened' event already ran the stale annotator
            // against an empty DOM -- the WTO chips didn't exist yet, so no
            // (!) badges attached. The user then never learned that a
            // stale/degenerate chest (e.g. a tailoring chest whose recipe
            // rows are stuck at 0 steps/chest and only self-heal on a
            // re-run) needs re-optimizing. Re-fire the stale refresh now
            // that the chips are in the DOM so their badges attach.
            try { window.dispatchEvent(new CustomEvent('stats-report-stale-refresh')); } catch (_) {}
        });
        // Kick off activities catalog fetch in parallel — _renderResults
        // tolerates a missing cache and re-renders once it arrives.
        this._loadActivitiesCache().then(() => {
            this._activitiesCacheReady = true;   // gate for revealReportItem
            if (this._isPageOpen) {
                this._renderResults();
                // Results DOM was just (re)built; re-annotate so stale
                // badges survive the render (same first-open race as above).
                try { window.dispatchEvent(new CustomEvent('stats-report-stale-refresh')); } catch (_) {}
            }
        });

        // Clear unread badge
        if (this._navIconState === 'unread') {
            this._updateNavIconState('idle');
        }

        // Resume polling if a run is active.
        // Always reload the latest run status from API on page open — the
        // _isRunning flag can be wrong after close+reopen because instance
        // state doesn't persist across navigation. _loadInitialStatus
        // checks the server and starts polling if a run is in progress,
        // which restores the progress bar correctly.
        this._loadInitialStatus();
        if (this._isRunning) {
            this._startPolling();
        }
    }

    onNavigatedFrom() {
        // 2026-05-29 (jwbail): save scroll position so re-open lands the
        // user where they were. _$el is the page root; check inner
        // containers too in case scroll moved up the tree.
        try {
            if (window.innerWidth <= 768) {
                // Scroll position is tracked live by _trackWinScroll; just
                // detach the listener (do NOT re-read window.scrollY here — the
                // layout has already reflowed by this point).
                if (this._trackWinScroll) {
                    window.removeEventListener('scroll', this._trackWinScroll);
                }
            } else if (this._$el && this._$el[0]) {
                let scrollTop = this._$el[0].scrollTop || 0;
                if (!scrollTop) {
                    const $inner = this._$el.find('.stats-report-container, .stats-report-page');
                    if ($inner.length) scrollTop = $inner[0].scrollTop || 0;
                }
                this._savedScrollTop = scrollTop;
            }
        } catch (_) { /* non-fatal */ }
        this._isPageOpen = false;
        this._stopPolling();
        $(document).off('keydown.stats-report');
    }

    // ========================================================================
    // RENDER
    // ========================================================================

    _render() {
        const html = `
            <div class="stats-report-container">
                <!-- Header. flex-wrap so the About toggle below can occupy
                     its own full-width row INSIDE the header — that keeps it
                     ABOVE the header's bottom divider line (border-bottom),
                     per user direction (2026-06-17). -->
                <div class="stats-report-header" style="flex-wrap:wrap">
                    <h2 class="stats-report-title">
                        <img src="/assets/icons/stats-report.svg" alt="" width="22" height="22" style="vertical-align:middle">
                        Optimized Goals Report
                    </h2>
                    <button class="stats-report-close-btn" title="Close (O)">✕</button>

                    <!-- About / Help — plain inline toggle. Rendered INSIDE the
                         header on a wrapped full-width row (flex-basis:100%) so it
                         sits above the header divider line, not below it.
                         Collapsible, default open, persisted in
                         this._collapseState under key 'about:help'. -->
                    <div class="stats-report-about" style="flex-basis:100%;margin:4px 0 0 0">
                        <div class="stats-report-about-header" style="display:inline-flex;align-items:center;gap:6px;cursor:pointer;user-select:none;color:var(--text-secondary);font-weight:600">
                            <span class="stats-report-about-arrow" style="font-size:0.8em">${this._isExpanded('about:help') ? '▼' : '▶'}</span><span>About</span>
                        </div>
                        <div class="stats-report-about-body" style="display:${this._isExpanded('about:help') ? 'block' : 'none'};margin-top:8px;color:var(--text-secondary);font-size:0.9em;line-height:1.5">
                            <p style="margin:0 0 8px">Finds the best gear for each goal: fastest <strong>XP/step</strong>, most <strong>coins</strong>, fastest <strong>chests</strong>, and quickest path to <strong>new items</strong>, across every activity and recipe you can currently do.</p>
                            <p style="margin:0 0 8px"><strong>How to use:</strong> pick what to optimize below, click <strong>Optimize</strong>, then expand any row to see and equip its gearset.</p>
                            <p style="margin:0"><strong>The <span style="display:inline-block;background:#d33;color:#fff;border-radius:50%;width:16px;height:16px;line-height:16px;text-align:center;font-weight:bold;font-size: max(var(--min-text, 5px), calc(11px * var(--text-scale, 1)));vertical-align:middle;translate:0 -2px">!</span> badge</strong> means a row is out of date. Something on your character changed (an item, quality, pet/level, skill level, or custom stat) since it was last optimized, so its pick may no longer be best. Click <strong>Optimize</strong> to refresh the flagged rows; the badge popover lists what changed.</p>
                        </div>
                    </div>
                </div>

                <!-- Stale banner -->
                <div class="stats-report-stale-banner" id="stats-report-stale-banner" style="display:none">
                    <span style="font-size:1.3em;flex-shrink:0">⚠️</span>
                    <div style="flex:1">
                        <strong>Your inventory has changed since this report was generated.</strong>
                        <p style="margin:4px 0 10px;color:var(--text-secondary);font-size:0.9em">
                            Results may not reflect newly imported items, newly owned items, or hidden item changes.
                        </p>
                        <div style="display:flex;gap:8px;flex-wrap:wrap">
                            <button class="button button-secondary stats-report-keep-btn">Keep existing results</button>
                            <button class="button button-primary stats-report-rerun-btn">Rerun optimizer</button>
                        </div>
                    </div>
                </div>

                <div class="stats-report-no-category-msg" id="stats-report-no-cat-msg"
                    style="display:${(this._selectedCategories.size === 0 && !this._externalEntry) ? 'block' : 'none'};color:var(--text-muted);font-size:0.85em;margin:-8px 0 12px 0">
                    Select at least one category below to enable optimization.
                </div>

                <!-- Run summary: shown after a run completes live, persists until
                     a page refresh (not re-shown on reload). Filled by
                     _showRunSummary() from the poll is_complete branch. -->
                <div class="stats-report-card" id="stats-report-run-summary"
                    style="display:none;color:var(--text-secondary);font-size:0.9em"></div>

                <!-- Progress section -->
                <div class="stats-report-card" id="stats-report-progress" style="display:none">
                    <h3>Running Optimization…</h3>
                    <div class="stats-report-progress-bar-container">
                        <div class="stats-report-progress-bar-fill" id="stats-report-progress-fill" style="width:0%"></div>
                    </div>
                    <div class="stats-report-progress-meta">
                        <span id="stats-report-progress-label">0 / 0 complete</span>
                        <span id="stats-report-elapsed">0s elapsed</span>
                    </div>
                    <div id="stats-report-eta" style="color:var(--text-muted);font-size:0.82em;margin-top:2px"></div>
                </div>

                <!-- Categories — collapsible, state persisted in
                     this._collapseState under key 'config:what-to-optimize'. -->
                <div class="stats-report-card stats-report-config-card ${this._isExpanded('config:what-to-optimize') ? 'open' : ''}">
                    <div class="stats-report-config-header" data-config-section="what-to-optimize"
                         style="display:flex;align-items:center;gap:10px;cursor:pointer;user-select:none">
                        <span class="stats-report-arrow">▼</span>
                        <h3 style="margin:0;flex:1">What to optimize</h3>
                        <span class="stats-report-cat-count" style="color:var(--text-muted);font-size:0.85em">${this._categoryCountText()}</span>
                    </div>
                    <div class="stats-report-config-body">
                        <div class="stats-report-categories">
                            ${CATEGORIES.filter(isCategoryVisible).map(cat => `
                                <div class="stats-report-category-row" data-category="${cat.key}">
                                    <label class="optimizer-checkbox">
                                        <input type="checkbox" class="stats-report-cat-checkbox"
                                            data-category="${cat.key}"
                                            ${this._selectedCategories.has(cat.key) ? 'checked' : ''} />
                                        <span class="optimizer-checkbox-label" style="font-weight:500">${cat.label}</span>
                                    </label>
                                    ${cat.hasSkillFilter ? `
                                        <div class="stats-report-skill-filter ${this._selectedCategories.has(cat.key) ? '' : 'is-collapsed'}" data-for="${cat.key}">
                                            <div class="stats-report-skill-grid" data-category="${cat.key}">
                                                ${this._renderSkillChips(cat.key)}
                                            </div>
                                        </div>
                                    ` : ''}
                                    ${(cat.key === 'chests' || cat.key === 'chests_recipes') ? `
                                        <div class="stats-report-chest-list ${this._selectedCategories.has(cat.key) ? '' : 'is-collapsed'}" data-for="${cat.key}">
                                            ${this._renderChestList(cat.key)}
                                        </div>
                                    ` : ''}
                                    ${cat.hasKindFilter ? `
                                        <div class="stats-report-kind-list ${this._selectedCategories.has(cat.key) ? '' : 'is-collapsed'}" data-for="${cat.key}">
                                            ${this._renderKindList(cat.key)}
                                        </div>
                                    ` : ''}
                                    ${cat.key === 'target_items' ? `
                                        <div class="stats-report-kind-list ${this._selectedCategories.has(cat.key) ? '' : 'is-collapsed'}" data-for="${cat.key}">
                                            <div>
                                            <label class="optimizer-checkbox" style="display:flex;align-items:center;gap:6px;margin:6px 0 4px 2px;font-size:0.9em">
                                                <input type="checkbox" id="stats-report-include-fine-checkbox" ${this._includeFine ? 'checked' : ''} />
                                                <span>Include fine variants</span>
                                            </label>
                                            <div class="stats-report-targetcat-list-wrap">${this._renderTargetCategoryList(cat.key)}</div>
                                            </div>
                                        </div>
                                    ` : ''}
                                    ${cat.key === 'fastest_craft' ? `
                                        <div class="stats-report-kind-list stats-report-fccat-list ${this._selectedCategories.has(cat.key) ? '' : 'is-collapsed'}" data-for="${cat.key}">
                                            ${this._renderFastestCraftCategoryList(cat.key)}
                                        </div>
                                    ` : ''}
                                </div>
                            `).join('')}
                        </div>
                    </div>
                </div>

                <!-- Action row: 2026-05-21 reorder — moved BELOW the
                     "What to optimize" card per user direction so the
                     flow reads top-to-bottom (configure → run). The
                     toggle rows now sit ABOVE the Optimize All button
                     (was below). All three persist to localStorage. -->
                <div class="stats-report-action-row">
                    <!-- 2026-06-02 (jwbail): conditional push notification
                         affordance — banner with Enable button when push
                         not yet granted (and not dismissed), checkbox when
                         already granted. Mirrors the bug-report Notify
                         block pattern; cleaner UX than a checkbox the user
                         can't actually use without enabling push first. -->
                    <!-- 2026-09-18 (jwbail): the consumables/pets, run-locally,
                         and fast controls are now ONE reusable SettingsPanel of
                         chips, mounted here after render (append, no rebuild) by
                         _mountReportPanel(). The push-notify ENABLE banner still
                         renders above it (when push isn't granted yet); once
                         granted, the "Notify when done" chip joins the panel. -->
                    ${this._renderPushNotifySection()}
                    <div class="stats-report-opt-panel-slot"></div>
                    <button class="button button-primary stats-report-optimize-btn" id="stats-report-optimize-btn"
                        ${this._selectedCategories.size === 0 ? 'disabled' : ''}>
                        <svg width="16" height="16" viewBox="0 0 24 24" fill="currentColor" style="vertical-align:middle;margin-right:6px">
                            <path d="M17.65 6.35A7.958 7.958 0 0 0 12 4c-4.42 0-7.99 3.58-7.99 8s3.57 8 7.99 8c3.73 0 6.84-2.55 7.73-6h-2.08A5.99 5.99 0 0 1 12 18c-3.31 0-6-2.69-6-6s2.69-6 6-6c1.66 0 3.14.69 4.22 1.78L13 11h7V4l-2.35 2.35z"/>
                        </svg>
                        Optimize Selected
                    </button>
                    <!-- 2026-06-02 (jwbail): Cancel button. Hidden by
                         default; _updateOptimizeButtonRunningState
                         shows it whenever a run is in progress. Click
                         flips to a 3s 'Cancel?' confirm (mirrors the
                         settings-modal delete-confirm pattern), second
                         click within 3s hits /api/stats-report/cancel
                         which SIGTERMs the worker + marks run 'failed'
                         (preserves results, unlike Reset). Mitigates
                         the server-crash scenario where a deploy
                         force-recreate mid-optimization OOM-thrashes
                         the host (oracle 2026-06-02 incident).
                         Reuses the .cancel-optimize-btn red styling
                         from column-3 (consistent with the other Cancel
                         Optimization button users see) — width:auto so
                         it sits inline next to Optimize/Reset instead
                         of taking a full row. -->
                    <button class="cancel-optimize-btn stats-report-cancel-btn" id="stats-report-cancel-btn"
                        title="Stop the in-progress optimization without wiping prior results"
                        style="margin-top:0;display:none">
                        Cancel
                    </button>
                    <!-- 2026-05-22: debug Reset button. Wipes all stats_report_* rows
                         for this session (results, stale scopes, snapshot cache, runs).
                         Useful when a worker stalls and leaves a running status that
                         blocks new runs, or when iterating on stale-detection logic. -->
                    <button class="button button-secondary stats-report-reset-btn" id="stats-report-reset-btn"
                        title="Only reset if you believe your data is corrupted. A fresh optimization can take a while to rebuild.">
                        Emergency reset
                    </button>
                </div>

                <!-- 2026-05-26 (jwbail): initial loading indicator. Visible
                     by default while _loadInitialStatus() fetches the
                     server's run status + results on page open. Hidden
                     once the fetch resolves (regardless of outcome:
                     existing results, in-progress run, or no run yet).
                     Without this the area below the Optimize button sat
                     blank for a few hundred ms with no feedback. -->
                <div id="stats-report-initial-loading" class="stats-report-initial-loading">
                    <span class="stats-report-initial-loading-spinner"></span>
                    <span class="stats-report-initial-loading-text">Loading your last run…</span>
                </div>

                <!-- Results section -->
                <div id="stats-report-results" style="display:none">
                    <div id="stats-report-results-body"></div>
                </div>
            </div>
        `;
        this._$el.html(html);
        // Mount the reusable optimizer options panel (push-notify / consumables
        // + pets / run-locally + fast) into its slot. Append the persistent
        // element (no rebuild) so its in-place animations survive re-render.
        this._mountReportPanel();
        this._mountTargetItemsPanel();
        // Wire (i) info popovers in the main page render. The WTO
        // "Run locally" info icon lives in this markup, NOT in the
        // results body that the separate wireInfoIcons($body) call in
        // _renderResults() covers — without this its hover/click did
        // nothing (jwbail 2026-06-12). wireInfoIcons is idempotent
        // (skips already-wired icons), so re-running it is safe.
        try { wireInfoIcons(this._$el[0]); } catch (e) { console.warn('[StatsReportPage] wireInfoIcons (main render) failed:', e); }
    }

    _renderSkillChips(categoryKey) {
        // Render all groups in one flat grid (3 columns, left-to-right flow)
        // with group labels as full-width row separators. The group label
        // is a clickable chip — click toggles select-all/deselect-all of
        // every skill in the group. The chip lights up with the group's
        // category color when ALL skills in the group are selected.
        const skillSet = this._skillsFor(categoryKey);
        const onlyGroups = (CATEGORIES.find(c => c.key === categoryKey) || {}).skillGroups || null;
        let html = '<div class="sr-skill-flat-grid">';
        for (const group of SKILL_GROUPS) {
            if (group.skills.length === 0) continue;
            if (onlyGroups && !onlyGroups.includes(group.label)) continue;
            const groupColor = CATEGORY_COLORS[group.label] || 'var(--text-muted)';
            const allSelected = group.skills.every(s => skillSet.has(s.name));
            const groupIcon = CATEGORY_ICONS[group.label] || '';
            const iconHtml = groupIcon
                ? `<img src="${groupIcon}" alt="" width="25" height="25" onerror="this.style.display='none'">`
                : '';
            html += `<div class="sr-skill-group-label-row sr-skill-group-toggle ${allSelected ? 'all-selected' : ''}"
                data-group="${group.label}" data-category="${categoryKey}" data-kind="skill"
                style="--group-color:${groupColor}" title="Click to ${allSelected ? 'deselect' : 'select'} all ${group.label} skills">${iconHtml}<span>${group.label}</span></div>`;
            for (const s of group.skills) {
                const selected = skillSet.has(s.name);
                html += `
                    <div class="stats-report-skill-chip ${selected ? 'selected' : ''}"
                        data-skill="${s.name}" data-category="${categoryKey}"
                        style="--chip-color:${s.color}">
                        <img src="${s.icon}" alt="${s.name}" width="32" height="32" onerror="this.style.display='none'">
                        <span>${s.name}</span>
                    </div>`;
            }
        }
        html += '</div>';
        return html;
    }

    // Keep for backward compat
    _renderSkillOptions() {
        return '';
    }

    /**
     * Render chest list organized by skill group (like skills), with misc chests below.
     * For 'chests': all skill chests + misc (Coral, Rusty, Sunken)
     * For 'chests_recipes': only artisan skill chests
     */
    _renderChestList(categoryKey) {
        // Skill chests mapped to their skill with icon paths
        const SKILL_CHESTS = {
            Agility: { name: 'Agility chest', icon: '/assets/icons/items/containers/agility_chest.svg' },
            Fishing: { name: 'Fishing chest', icon: '/assets/icons/items/containers/fishing_chest.svg' },
            Foraging: { name: 'Foraging chest', icon: '/assets/icons/items/containers/foraging_chest.svg' },
            Hunting: { name: 'Hunting chest', icon: '/assets/icons/items/containers/hunting_chest.svg' },
            Mining: { name: 'Mining chest', icon: '/assets/icons/items/containers/mining_chest.svg' },
            Woodcutting: { name: 'Woodcutting chest', icon: '/assets/icons/items/containers/woodcutting_chest.svg' },
            Carpentry: { name: 'Carpentry chest', icon: '/assets/icons/items/containers/carpentry_chest.svg' },
            Cooking: { name: 'Cooking chest', icon: '/assets/icons/items/containers/cooking_chest.svg' },
            Crafting: { name: 'Crafting chest', icon: '/assets/icons/items/containers/crafting_chest.svg' },
            Smithing: { name: 'Smithing chest', icon: '/assets/icons/items/containers/smithing_chest.svg' },
            Tailoring: { name: 'Tailoring chest', icon: '/assets/icons/items/containers/tailoring_chest.svg' },
            Trinketry: { name: 'Trinketry chest', icon: '/assets/icons/items/containers/trinketry_chest.svg' },
        };
        // Misc chests (activity drops only, NOT faction chests). Each gets
        // an icon-derived chip color so the highlight matches the chest's
        // visual identity (per user spec):
        //   Coral chest → mint (per user direction 2026-05-21)
        //   Rusty chest → rust  (matches rusty_chest.svg)
        //   Sunken chest → green (matches sunken_chest.svg)
        const MISC_CHESTS = [
            { name: 'Coral chest',  icon: '/assets/icons/items/containers/coral_chest.svg',  color: '#92E8C0' },
            { name: 'Rusty chest',  icon: '/assets/icons/items/containers/rusty_chest.svg',  color: '#b7410e' },
            { name: 'Sunken chest', icon: '/assets/icons/items/containers/sunken_chest.svg', color: '#5ec47a' },
            { name: 'Gem pouch',    icon: '/assets/icons/items/containers/gem_pouch.svg',    color: '#3FA9F5' },
            { name: 'Coin pouch',   icon: '/assets/icons/items/containers/coin_pouch.svg',   color: '#fec880' },
        ];

        const isRecipes = categoryKey === 'chests_recipes';
        // For recipes: only artisan skills have recipes
        const artisanSkills = new Set(['Carpentry', 'Cooking', 'Crafting', 'Smithing', 'Tailoring', 'Trinketry']);

        // Fallback skill groups if API hasn't loaded yet
        const groups = SKILL_GROUPS.some(g => g.skills.length > 0) ? SKILL_GROUPS : [
            { label: 'Gathering', skills: ['Fishing', 'Foraging', 'Hunting', 'Mining', 'Woodcutting'].map(n => ({ name: n, icon: SKILL_META[n.toLowerCase()]?.icon || '', color: SKILL_META[n.toLowerCase()]?.color || '' })) },
            { label: 'Artisan', skills: ['Carpentry', 'Cooking', 'Crafting', 'Smithing', 'Tailoring', 'Trinketry'].map(n => ({ name: n, icon: SKILL_META[n.toLowerCase()]?.icon || '', color: SKILL_META[n.toLowerCase()]?.color || '' })) },
            { label: 'Utility', skills: ['Agility'].map(n => ({ name: n, icon: SKILL_META[n.toLowerCase()]?.icon || '', color: SKILL_META[n.toLowerCase()]?.color || '' })) },
        ];

        const chestSet = this._chestsFor(categoryKey);
        let html = '<div class="sr-skill-flat-grid" style="margin-top:8px">';

        for (const group of groups) {
            if (group.skills.length === 0) continue;
            // For recipes, only show Artisan group
            if (isRecipes && group.label !== 'Artisan') continue;

            const groupChests = group.skills
                .filter(s => SKILL_CHESTS[s.name])
                .filter(s => !isRecipes || artisanSkills.has(s.name));

            if (groupChests.length === 0) continue;

            const groupColor = CATEGORY_COLORS[group.label] || 'var(--text-muted)';
            const groupChestNames = groupChests.map(s => SKILL_CHESTS[s.name].name);
            const allSelected = groupChestNames.every(n => chestSet.has(n));
            const groupIcon = CATEGORY_ICONS[group.label] || '';
            const iconHtml = groupIcon
                ? `<img src="${groupIcon}" alt="" width="25" height="25" onerror="this.style.display='none'">`
                : '';
            html += `<div class="sr-skill-group-label-row sr-skill-group-toggle ${allSelected ? 'all-selected' : ''}"
                data-group="${group.label}" data-category="${categoryKey}" data-kind="chest"
                style="--group-color:${groupColor}" title="Click to ${allSelected ? 'deselect' : 'select'} all ${group.label} chests">${iconHtml}<span>${group.label}</span></div>`;
            for (const s of groupChests) {
                const chest = SKILL_CHESTS[s.name];
                const selected = chestSet.has(chest.name);
                html += `
                    <div class="stats-report-skill-chip stats-report-chest-chip ${selected ? 'selected' : ''}"
                        data-chest="${chest.name}" data-category="${categoryKey}"
                        style="--chip-color:${s.color}">
                        <img src="${chest.icon}" alt="${chest.name}" onerror="this.style.display='none'" style="width:32px;height:32px">
                        <span>${chest.name}</span>
                    </div>`;
            }
        }

        // Misc chests (only for activity chest farming, not recipes)
        if (!isRecipes && MISC_CHESTS.length > 0) {
            const miscColor = '#888';  // Neutral gray for the Misc group toggle
            const miscNames = MISC_CHESTS.map(c => c.name);
            const allMiscSelected = miscNames.every(n => chestSet.has(n));
            html += `<div class="sr-skill-group-label-row sr-skill-group-toggle ${allMiscSelected ? 'all-selected' : ''}"
                data-group="Misc" data-category="${categoryKey}" data-kind="chest-misc"
                style="--group-color:${miscColor}" title="Click to ${allMiscSelected ? 'deselect' : 'select'} all misc chests"><span>Misc</span></div>`;
            for (const chest of MISC_CHESTS) {
                const selected = chestSet.has(chest.name);
                html += `
                    <div class="stats-report-skill-chip stats-report-chest-chip ${selected ? 'selected' : ''}"
                        data-chest="${chest.name}" data-category="${categoryKey}"
                        style="--chip-color:${chest.color}">
                        <img src="${chest.icon}" alt="${chest.name}" onerror="this.style.display='none'" style="width:32px;height:32px">
                        <span>${chest.name}</span>
                    </div>`;
            }
        }

        html += '</div>';
        return html;
    }

    /**
     * 2026-05-22 (T17 follow-up): WTO sub-filter chip list for the
     * "Fastest New Item Activities" category. Renders 4 plain-colored
     * chips (Gear / Tools / Eggs / Collectibles) — no group toggle since
     * there's only one row. Default = all selected. Toggle/persist
     * via the .stats-report-kind-chip click handler.
     *
     * Mirrors `_renderChestList` / `_renderSkillChips` styling so the
     * three sub-filters look consistent.
     */
    _renderKindList(categoryKey) {
        let html = '<div class="sr-skill-flat-grid" style="margin-top:8px">';
        for (const kind of ALL_KINDS) {
            const meta = KIND_META[kind];
            const selected = this._selectedKinds.has(kind);
            // Icon: 30x30 per user direction (2026-05-22), with 1px
            // vertical margin so the chip stays aligned. Inline style
            // overrides the global `.stats-report-skill-chip img` rule
            // (which is 32x32 for the other chip kinds).
            const iconHtml = meta.icon
                ? `<img src="${meta.icon}" alt="${meta.label}" onerror="this.style.display='none'" style="width:30px;height:30px;margin-top:1px;margin-bottom:1px">`
                : '';
            html += `
                <div class="stats-report-skill-chip stats-report-kind-chip ${selected ? 'selected' : ''}"
                    data-kind-name="${kind}" data-category="${categoryKey}"
                    style="--chip-color:${meta.color}">
                    ${iconHtml}<span style="font-weight:500">${meta.label}</span>
                </div>`;
        }
        html += '</div>';
        return html;
    }

    /**
     * Render the target-category chips for the "Fastest Target Item Activities"
     * sub-filter (Gems, Normal Items, etc.). 2026-11-14 (jwbail): rebuilt on the
     * shared SettingsPanel component — each category is a parent chip (linkedSubs)
     * whose caret opens an attached, bordered options box of per-item sub-chips.
     * This returns only the top "select all" link + an empty slot; the panel is
     * mounted into the slot by _mountTargetItemsPanel() after render.
     */
    _renderTargetCategoryList(categoryKey) {
        this._ensureTargetItemsRoster();
        const loaded = this._targetItemsRosterLoaded;
        const allSelected = loaded && this._allTargetItemsSelected();
        const anyExpanded = loaded && this._anyTargetCatExpanded();
        const btnStyle = 'cursor:pointer;font-size:0.82em;font-weight:600;color:var(--accent-color,#5B8BD9);user-select:none';
        return `<div style="margin:8px 0 6px 2px;display:flex;gap:16px;align-items:center">
            <span class="stats-report-targetcat-all-toggle" data-category="${categoryKey}"
                role="button" tabindex="0" style="${btnStyle}">
                ${allSelected ? 'Deselect all' : 'Select all'}
            </span>
            <span class="stats-report-targetcat-expand-toggle" data-category="${categoryKey}"
                role="button" tabindex="0" style="${btnStyle}">
                ${anyExpanded ? 'Collapse all' : 'Expand all'}
            </span>
        </div>
        <div class="stats-report-titems-panel-slot">${loaded ? '' : '<span style="color:var(--text-muted);font-size:0.85em">Loading target items…</span>'}</div>`;
    }

    /**
     * Build the target-items SettingsPanel: one parent chip per category, with
     * item sub-chips attached as its collapsable options box. linkedSubs gives
     * the "lit iff >=1 item" + "box stays open with none selected" behavior; the
     * sub-chips carry item icons (grayscale when off). Clicking the parent
     * selects/deselects all its items (restoring the prior set when re-enabled).
     */
    _buildTargetItemsPanel() {
        if (!this._targetItemsRosterLoaded) return null;
        this._hydrateSelectedTargetItems();
        const ST = 'stats-report';
        const panel = new SettingsPanel({
            settingType: ST,
            uniformCols: 3, // 1/3-width category chips (consistent columns)
            align: 'left',  // partial rows sit in the first column, not centered
            // Persist each category's expand/collapse so a reload restores it.
            // Store the OPEN set (default none → all collapsed on first load).
            onCollapseChange: (key, collapsed) => {
                if (typeof key === 'string' && key.startsWith('titem:')) {
                    this._setTargetCatOpen(key.slice('titem:'.length), !collapsed);
                    this._refreshTitemHeaderButtons();
                }
            },
        });
        this._titemCountSpans = {};
        this._titemParentToggles = {};
        this._titemCatHeaderSpans = {};
        let _brokeForMaterial = false;
        for (const g of (this._targetItemsRoster || [])) {
            // Line break after the currency + finding groups (before the
            // keyword material groups) — a fresh row after Ectoplasm.
            if (!_brokeForMaterial && g.kind === 'material') { panel.addNewLine(); _brokeForMaterial = true; }
            const slug = g.slug;
            const meta = TARGET_CATEGORY_META[slug] || { label: g.label, color: 'var(--text-secondary)', icon: '' };
            const total = g.items.length;
            const multi = total > 1;
            const labelHtml = `<span class="sr-titem-label">${escapeHtml(meta.label)}</span>`
                + (multi ? ` <span class="sr-titem-count">(${this._catSelCount(slug)}/${total})</span>` : '');
            const parent = new Toggle(meta.icon || '', labelHtml, meta.color, ST, null, {
                linkedSubs: multi ? true : undefined,
                stayOpen: multi ? true : undefined, // deselect-all keeps the box open
                collapseKey: multi ? ('titem:' + slug) : undefined,
                // Inline "Select all / Deselect all" at the top of the box, before
                // the first item. Multi categories only (single-item cats have no box).
                boxHeader: multi ? (() => {
                    const span = document.createElement('span');
                    span.className = 'sr-titem-cat-selall';
                    span.setAttribute('role', 'button');
                    span.setAttribute('tabindex', '0');
                    span.dataset.slug = slug;
                    span.textContent = this._catAllSelected(slug) ? 'Deselect all' : 'Select all';
                    this._titemCatHeaderSpans[slug] = span;
                    return span;
                }) : undefined,
                readOn: () => this._catSelCount(slug) > 0,
                onToggle: (on) => {
                    if (!multi) {
                        const only = g.items[0].slug;
                        const sel = this._selItemsFor(slug);
                        if (on) sel.add(only); else sel.delete(only);
                        this._afterTitemChange(slug);
                    }
                    // multi: linkedSubs cascade drives each sub's onToggle below.
                },
            });
            parent.chip.dataset.targetcatName = slug; // keep for stale-badge attach
            parent.chip.dataset.category = 'target_items'; // stale annotator needs both attrs
            parent.chip.classList.add('sr-titem-parent');
            if (multi) {
                const subs = g.items.map((it) => {
                    const sel = this._selItemsFor(slug);
                    const icon = resolveItemIcon({ itemRef: it.ref, itemName: it.name }) || '';
                    return new Toggle(icon, escapeHtml(it.name), meta.color, ST, null, {
                        defaultOn: true, // so a parent "select all" restores every item
                        readOn: () => sel.has(it.slug),
                        onToggle: (on) => {
                            if (on) sel.add(it.slug); else sel.delete(it.slug);
                            this._afterTitemChange(slug);
                        },
                    });
                });
                parent.attachCollapsableOption(...subs);
                // Default collapsed; restore the persisted open state on reload.
                parent._collapsed = !this._isTargetCatOpen(slug);
            }
            this._titemParentToggles[slug] = parent;
            const cspan = parent.chip.querySelector('.sr-titem-count');
            if (cspan) this._titemCountSpans[slug] = cspan;
            panel.addToggle(parent);
        }
        return panel;
    }

    /** Mount (or re-mount) the target-items panel into the current slot. */
    _mountTargetItemsPanel() {
        if (!this._$el || !this._targetItemsRosterLoaded) return;
        const slot = this._$el.find('.stats-report-titems-panel-slot')[0];
        if (!slot) return;
        if (!this._targetItemsPanel) this._targetItemsPanel = this._buildTargetItemsPanel();
        if (!this._targetItemsPanel) return;
        slot.innerHTML = '';
        this._targetItemsPanel.mount(slot);
        this._targetItemsPanel.syncState();
        this._refreshTitemHeaderButtons();
    }

    _updateTitemCount(slug) {
        const el = this._titemCountSpans && this._titemCountSpans[slug];
        if (el) el.textContent = `(${this._catSelCount(slug)}/${this._catTotal(slug)})`;
    }

    _afterTitemChange(slug) {
        this._updateTitemCount(slug);
        // Re-sync the parent chip directly from the current selection count so
        // it lights the moment ≥1 item is selected, independent of the
        // component's internal reconcile timing.
        const p = this._titemParentToggles && this._titemParentToggles[slug];
        if (p && typeof p._syncChipState === 'function') p._syncChipState();
        this._refreshCatHeader(slug);
        this._refreshTitemHeaderButtons();
        clearTimeout(this._titemPersistT);
        this._titemPersistT = setTimeout(() => this._saveSelectedTargetItems(), 150);
    }

    /**
     * Render the "Fastest Craft" sub-filter: four groups (Gear / Tools /
     * Consumables / Materials), each a clickable group label that toggles all
     * of its chips (the xp skill-group pattern), followed by its child chips.
     * The taxonomy is fetched async by `_ensureFastestCraftCategories`, which
     * re-renders this list in place.
     */
    _renderFastestCraftCategoryList(categoryKey) {
        this._ensureFastestCraftCategories();
        // Collapsible "About" at the TOP of Steps per Recipe. Its open/closed
        // state is a separate persisted key (fcabout:fastest_craft), so it never
        // auto-expands when the category/card expands — only an explicit click.
        const _aboutOpen = this._isExpanded('fcabout:fastest_craft');
        const aboutHtml = `
            <div class="stats-report-fcabout" style="margin:4px 2px 10px 2px;border:1px solid var(--border,rgba(255,255,255,0.08));border-radius:8px;padding:8px 10px;background:var(--bg-elevated,rgba(255,255,255,0.03))">
                <div class="stats-report-fcabout-header" style="display:inline-flex;align-items:center;gap:6px;cursor:pointer;user-select:none;color:var(--text-secondary);font-weight:600;font-size:0.9em">
                    <span class="stats-report-fcabout-arrow" style="display:inline-block;transition:transform 0.2s ease;transform:rotate(${_aboutOpen ? '0' : '-90'}deg);font-size:0.8em">▼</span><span>About</span>
                </div>
                <div class="stats-report-fcabout-body" style="display:${_aboutOpen ? 'block' : 'none'};margin-top:8px;color:var(--text-secondary);font-size:0.86em;line-height:1.5">
                    <ul style="margin:0;padding-left:18px">
                        <li style="margin:0 0 6px">It pulls from your <strong>Fastest Target Items</strong> and <strong>Best Chest Farming for Activities</strong> results if they already exist. If they don't, it optimizes them with your current settings and stores them too for reuse.</li>
                        <li style="margin:0 0 6px">Sometimes the <strong>steps/item</strong> is less than the total steps of all the nodes. Stats like double rewards, double action, and no materials consumed can give you two of an item for one item's worth of work.</li>
                        <li style="margin:0">When you click <strong>Crafting tree</strong>, the total there won't match the total here. The crafting tree rounds actions and steps up so the number is the real expected cost for at least one item. The more you craft in the same actions, the closer it gets to the steps/item shown here.</li>
                    </ul>
                </div>
            </div>`;
        const groups = this._fastestCraftGroups.filter(g => g.chips.length > 0);
        if (!groups.length) {
            // Single wrapper child so the fccat-list grid collapse (0fr) hides
            // everything when the category is unchecked (see below).
            return `<div class="stats-report-fccat-inner">${aboutHtml}<div style="margin:8px 0 2px 2px;color:var(--text-muted);font-size:0.85em">Loading craftable categories…</div></div>`;
        }
        const sel = this._selectedFastestCraftCategories;
        // Per-group parent toggles (below) now cover select/deselect-all, so the
        // old top-level "Select all" link is removed per user direction.
        // The fccat-list collapses via a CSS grid (grid-template-rows 1fr->0fr)
        // that only shrinks its ONE grid child. Wrap the About block + chip grid
        // in a single inner div so unchecking "Steps per Recipe" collapses the
        // whole section again (two direct children left the About block showing).
        let html = '<div class="stats-report-fccat-inner">';
        html += aboutHtml;
        html += '<div class="sr-skill-flat-grid" style="margin-top:4px">';
        for (const group of groups) {
            const groupSel = group.chips.every(c => sel.has(c.id));
            const label = escapeHtml(group.label);
            const iconHtml = group.icon
                ? `<img src="${escapeHtml(group.icon)}" alt="" width="25" height="25" onerror="this.style.display='none'">`
                : '';
            html += `<div class="sr-skill-group-label-row sr-skill-group-toggle ${groupSel ? 'all-selected' : ''}"
                data-group="${escapeHtml(group.key)}" data-group-label="${label}" data-category="${categoryKey}" data-kind="fcgroup"
                role="button" tabindex="0"
                style="--group-color:${group.color || 'var(--text-muted)'}" title="Click to ${groupSel ? 'deselect' : 'select'} all ${label}">${iconHtml}<span>${label}</span></div>`;
            for (const chip of group.chips) {
                html += `
                    <div class="stats-report-skill-chip stats-report-targetcat-chip stats-report-fccat-chip ${sel.has(chip.id) ? 'selected' : ''}"
                        data-fccat-id="${escapeHtml(chip.id)}" data-category="${categoryKey}"
                        style="--chip-color:${chip.color || 'var(--text-secondary)'}">
                        ${fastestCraftChipIconHtml(chip, 30)}<span style="font-weight:500">${escapeHtml(chip.label)}</span>
                    </div>`;
            }
        }
        html += '</div>';   // .sr-skill-flat-grid
        html += '</div>';   // .stats-report-fccat-inner
        return html;
    }

    // ========================================================================
    // EVENTS
    // ========================================================================

    /**
     * Build the reusable optimizer options panel for the goals report:
     *   line 1: push-notify (report-local notifyOnComplete)
     *   line 2: Use consumables (+ sub-options) · Use pets (+ ability)  [shared factory]
     *   line 3: Run locally (global) · Fast (greedy) (report-local)
     * All chips bind to REPORT-LOCAL state (readOn/onToggle) except Run locally,
     * which is the shared global settingsModal.runLocalOptimization.
     * @returns {SettingsPanel}
     */
    _buildReportPanel() {
        const ST = 'stats-report';
        const persist = () => { this._saveRunConfig(); if (this._reportPanel) this._reportPanel.syncState(); };
        const panel = new SettingsPanel({
            settingType: ST,
            onCollapseChange: (key, collapsed) => {
                if (key === 'consumables') this._panelConsumablesCollapsed = collapsed;
                else if (key === 'pets') this._panelPetsCollapsed = collapsed;
                else if (key === 'includeUnavailable') this._panelUnavailCollapsed = collapsed;
                this._saveRunConfig();
            },
        });

        // Line 1 — push notification when done.
        const notify = new Toggle('/assets/icons/ui/mailbox_big.svg', 'Notify when done', '#EA3348', ST,
            'notifyOnComplete', { readOn: () => !!this._notifyOnComplete, onToggle: (on) => this._toggleReportNotify(on) });
        // Only surface the chip once push is granted; until then the enable
        // banner (_renderPushNotifySection) drives turning notifications on.
        if (this._pushNotifyGranted()) panel.addToggle(notify);

        // Line 2 — consumables (+subs) + pets (+ability), from the shared factory.
        const { consumables, pets, runLocal } = createStandardOptimizerChips({
            settingType: ST,
            consumables: {
                settingName: 'includeConsumables',
                readOn: () => !!this._includeConsumables,
                onToggle: (on) => { this._includeConsumables = on; persist(); },
                collapsed: this._panelConsumablesCollapsed,
                minOwned: { value: this._consumableMinOwned, operator: this._consumableMinOwnedOperator },
                sub: {
                    fine: { settingName: 'includeFineConsumables', readOn: () => this._includeFineConsumables !== false, onToggle: (on) => { this._includeFineConsumables = on; persist(); } },
                    minOwned: { settingName: 'consumableMinOwnedEnabled', readOn: () => !!this._consumableMinOwnedEnabled, onToggle: (on) => { this._consumableMinOwnedEnabled = on; persist(); } },
                    hidden: { settingName: 'consumableUseHidden', readOn: () => !!this._consumableUseHidden, onToggle: (on) => { this._consumableUseHidden = on; persist(); } },
                },
            },
            pets: {
                settingName: 'includePets',
                readOn: () => !!this._includePets,
                onToggle: (on) => { this._includePets = on; persist(); },
                collapsed: this._panelPetsCollapsed,
                ability: { settingName: 'usePetAbility', readOn: () => !!this._usePetAbility, onToggle: (on) => { this._usePetAbility = on; persist(); } },
            },
            runLocal: {
                settingName: 'runLocalOptimization',
                readOn: () => !!(window.settingsModal && window.settingsModal.runLocalOptimization),
                onToggle: (on) => this._setReportRunLocal(on),
            },
        });
        panel.addToggle(consumables, pets);

        // "Use Fine Inputs" (R2): goals-report hunting input-slot only. Placed
        // immediately after the pets toggle per user direction. Uses the Fine
        // variant of a hunting activity's input item (e.g. arrows) when one
        // exists. Report-local; cyan to match the keyword/fine theme.
        const useFineInputs = new Toggle(
            '/assets/icons/keywords/arrows.svg',
            `Use fine inputs <span class="travel-info-icon opt-simple-chip-info" role="button" tabindex="0" aria-label="About use fine inputs" data-info="Uses the Fine variant of a hunting activity's input item (e.g. arrows) when a Fine version exists. Affects the hunting input slot in this report only.">ⓘ</span>`,
            '#22d3ee', ST, 'useFineInputs',
            { readOn: () => !!this._useFineInputs, onToggle: (on) => { this._useFineInputs = on; persist(); } });
        panel.addToggle(useFineInputs);

        // Line 3 — "Include unavailable" (report-local) parent + 4 sub-dimensions.
        // Sits between the pets line and the run-locally line per user direction.
        const { includeUnavailable } = createIncludeUnavailableChip({
            settingType: ST,
            settingName: 'includeUnavailable',
            readOn: () => !!this._includeUnavailable,
            onToggle: (on) => { this._includeUnavailable = on; persist(); },
            collapsed: this._panelUnavailCollapsed,
            sub: {
                level:    { settingName: 'unavailByLevel',    readOn: () => !!this._unavailByLevel,    onToggle: (on) => { this._unavailByLevel = on; persist(); } },
                location: { settingName: 'unavailByLocation', readOn: () => !!this._unavailByLocation, onToggle: (on) => { this._unavailByLocation = on; persist(); } },
                gear:     { settingName: 'unavailByGear',     readOn: () => !!this._unavailByGear,     onToggle: (on) => { this._unavailByGear = on; persist(); } },
                inputs:   { settingName: 'unavailByInputs',   readOn: () => this._unavailByInputs !== false, onToggle: (on) => { this._unavailByInputs = on; persist(); } },
                other:    { settingName: 'unavailByOther',    readOn: () => !!this._unavailByOther,    onToggle: (on) => { this._unavailByOther = on; persist(); } },
            },
        });
        panel.addToggle(includeUnavailable);

        // Line 4 — run locally + fast (greedy).
        const fastSpan = `Fast (greedy) <span class="travel-info-icon opt-simple-chip-info" role="button" tabindex="0" aria-label="About fast mode" data-info="Greedy mode skips the local-search refinement pass, so it runs much faster but will NOT always choose fully optimal gear sets. Turn it off for the best possible results.">ⓘ</span>`;
        const fast = new Toggle('/assets/icons/ui/fast_mode.svg', fastSpan, '#63AB3F', ST,
            'fast', { readOn: () => !!this._fast, onToggle: (on) => { this._fast = on; persist(); } });
        panel.addToggle(runLocal, fast);

        return panel;
    }

    /** Re-mount the persistent report panel into its slot after each render. */
    _mountReportPanel() {
        if (!this._$el || !this._$el.find) return;
        const slot = this._$el.find('.stats-report-opt-panel-slot')[0];
        if (!slot) return;
        // Rebuild when push-granted state flips (the notify chip appears/disappears).
        const sig = this._pushNotifyGranted() ? 'G' : '-';
        if (!this._reportPanel || this._reportPanelSig !== sig) {
            this._reportPanel = this._buildReportPanel();
            this._reportPanelSig = sig;
        }
        this._reportPanel.mount(slot);
        this._reportPanel.syncState();
        try { wireInfoIcons(this._reportPanel.element); } catch (_) { /* non-fatal */ }
    }

    /**
     * Enable/disable the "notify when done" chip. When enabling and push
     * permission isn't granted yet, request it (reusing the settings-modal
     * push init when available); revert the chip if the user denies.
     */
    async _toggleReportNotify(on) {
        if (on && typeof Notification !== 'undefined' && Notification.permission !== 'granted') {
            try {
                if (window.settingsModal && typeof window.settingsModal._initPushNotifications === 'function') {
                    window.settingsModal._pushPermission = 'granted';
                    await window.settingsModal._initPushNotifications();
                } else {
                    await Notification.requestPermission();
                }
            } catch (err) {
                console.warn('[StatsReportPage] enable notifications failed:', err);
            }
            if (typeof Notification !== 'undefined' && Notification.permission === 'denied') on = false;
        }
        this._notifyOnComplete = on;
        this._saveRunConfig();
        if (this._reportPanel) this._reportPanel.syncState();
    }

    /** Run locally is the SHARED global setting — mirror + broadcast like the old checkbox. */
    _setReportRunLocal(on) {
        if (window.settingsModal) {
            window.settingsModal.runLocalOptimization = on;
            try { window.settingsModal.saveGlobalOptimizationSettings(); } catch (_) { /* non-fatal */ }
        }
        try { window.dispatchEvent(new CustomEvent('runLocalOptimizationChanged', { detail: { enabled: on } })); } catch (_) { /* non-fatal */ }
        if (this._reportPanel) this._reportPanel.syncState();
    }

    _attachEvents() {
        const $el = this._$el;

        // Strip prior handlers BEFORE (re-)attaching anything. _attachEvents()
        // runs on every onNavigatedTo(), so without this every nav fires the
        // click handler an extra time — user-reported "Equip triggers twice"
        // and a 3rd-time-back trigger fires it 3x. Namespacing scopes the
        // teardown to our handlers only. This MUST come first: the teardown
        // used to live mid-method (below the min-owned handlers), so the
        // .statsReport handlers attached above it were torn down immediately
        // and never re-attached — that's why the goals-report "stay below"
        // consumable count silently failed to save.
        $el.off('.statsReport');
        $(document).off('keydown.stats-report');
        this._xpBindEvents($el);

        // Report options panel — min-owned inline controls (rendered by the
        // shared chip factory inside the panel). Editing either implies enabling
        // the min-owned sub-option; persist report-locally + reflect the chip.
        $el.on('change.statsReport', '.opt-consumable-minowned-op', (e) => {
            this._consumableMinOwnedOperator = (e.target.value === 'lte') ? 'lte' : 'lt';
            this._consumableMinOwnedEnabled = true;
            this._saveRunConfig();
            if (this._reportPanel) this._reportPanel.syncState();
        });
        $el.on('change.statsReport blur.statsReport', '.opt-consumable-minowned-input', (e) => {
            let v = parseInt(e.target.value, 10);
            if (!Number.isFinite(v)) v = 5;
            v = Math.max(1, Math.min(100, Math.round(v)));
            e.target.value = v;
            this._consumableMinOwned = v;
            this._consumableMinOwnedEnabled = true;
            this._saveRunConfig();
            if (this._reportPanel) this._reportPanel.syncState();
        });
        // Don't let clicks on the inline controls bubble to the chip toggle.
        $el.on('click.statsReport mousedown.statsReport', '.opt-consumable-minowned-op, .opt-consumable-minowned-input', (e) => e.stopPropagation());

        // Close button (✕). Delegated through $el so the .off('.statsReport')
        // teardown above cleans these up on every nav back to the page.
        $el.on('click.statsReport', '.stats-report-close-btn', () => {
            window.location.hash = '';
        });

        // About/Help section toggle — persists collapsed state in
        // _collapseState ('about:help') so the user only dismisses it once.
        $el.on('click.statsReport', '.stats-report-about-header', (e) => {
            const $about = $(e.currentTarget).closest('.stats-report-about');
            const $body = $about.find('.stats-report-about-body');
            const willOpen = $body.is(':hidden');
            $about.find('.stats-report-about-arrow').text(willOpen ? '▼' : '▶');
            // slideToggle for a smooth height animation (not instant
            // show/hide). stop(true,true) jumps any in-flight animation to
            // its end so rapid clicks don't queue.
            $body.stop(true, true).slideToggle(180);
            this._setExpanded('about:help', willOpen);
        });

        // Steps per Recipe "About" toggle — independent persisted key
        // (fcabout:fastest_craft), so it stays closed when the category/card
        // expands and only opens on an explicit click. stopPropagation keeps
        // the click off the surrounding category row.
        $el.on('click.statsReport', '.stats-report-fcabout-header', (e) => {
            e.stopPropagation();
            const $about = $(e.currentTarget).closest('.stats-report-fcabout');
            const $body = $about.find('.stats-report-fcabout-body');
            const willOpen = $body.is(':hidden');
            $about.find('.stats-report-fcabout-arrow').css('transform', willOpen ? 'rotate(0deg)' : 'rotate(-90deg)');
            $body.stop(true, true).slideToggle(180);
            this._setExpanded('fcabout:fastest_craft', willOpen);
        });

        // Escape key closes the page (same as crafting tree)
        this._escHandler = (e) => {
            if (e.key === 'Escape') {
                window.location.hash = '';
            }
        };
        $(document).on('keydown.stats-report', this._escHandler);

        // Target items search box: live-filter rows by item/activity name or
        // keyword. The input now lives INSIDE the (clickable) section header,
        // so stop clicks/mousedowns in it from toggling the section collapse.
        $el.on('click.statsReport mousedown.statsReport', '.stats-report-ti-search', (e) => {
            e.stopPropagation();
        });
        $el.on('input.statsReport', '#stats-report-target-items-search-input', (e) => {
            this._tiSearchQuery = e.target.value || '';
            this._applyTargetItemsSearch();
        });
        // Steps-per-Recipe search (reuses the .stats-report-ti-search click guard
        // above so typing in the box doesn't collapse the section).
        $el.on('input.statsReport', '#stats-report-fc-search-input', (e) => {
            this._fcSearchQuery = e.target.value || '';
            this._applyFastestCraftSearch();
        });
        // Steps-per-Recipe per-row quality dropdown — quality is now per-row
        // (the sub-group is the CATEGORY). Switching re-renders the row's steps,
        // fine pill, and ranking. Guard click/mousedown so opening the native
        // select doesn't bubble up and toggle a group/section collapse.
        $el.on('click.statsReport mousedown.statsReport', '.sr-fc-qsel .target-dropdown-button', (e) => {
            e.stopPropagation();                       // don't toggle the group/section
            if (e.type !== 'click') return;            // mousedown only guards bubbling
            const $sel = $(e.currentTarget).closest('.sr-fc-qsel');
            const $panel = $sel.find('.sr-fc-qpanel');
            const open = $panel.is(':visible');
            // close any other open FC quality panels first
            this._$el.find('.sr-fc-qpanel:visible').not($panel).slideUp(150)
                .closest('.sr-fc-qsel').find('.expand-arrow').removeClass('expanded');
            this._fcCloseOtherPanels($panel);   // also collapse the Normal/Fine dropdown
            if (open) {
                $panel.slideUp(150);
                $sel.find('.expand-arrow').removeClass('expanded');
            } else {
                this._fcFloatPanel($sel, $panel);
                $panel.stop(true, true).slideDown(180);
                $sel.find('.expand-arrow').addClass('expanded');
            }
        });
        $el.on('click.statsReport', '.sr-fc-qsel .target-item', (e) => {
            e.stopPropagation();
            const $item = $(e.currentTarget);
            const ref = $item.closest('.sr-fc-qsel').attr('data-item-ref');
            const val = $item.attr('data-value');
            if (!ref || !val) return;
            if (!this._fcRowQuality) this._fcRowQuality = {};
            this._fcRowQuality[ref] = val;
            this._saveFcRowQuality();
            this._renderResults();
            try { this._applyFastestCraftSearch(); } catch (_) { /* non-fatal */ }
        });
        // Steps-per-Recipe per-row "with owned materials" checkbox. Toggles the
        // row between from-scratch (default) and banked (owned-deducted) steps.
        // State is persisted to the session ui_config (server) + localStorage.
        $el.on('change.statsReport', '.sr-fc-owned-cb', (e) => {
            const cb = e.currentTarget;
            const ref = cb && cb.getAttribute('data-item-ref');
            if (!ref) return;
            const m = this._fcOwnedMap();
            if (cb.checked) m[ref] = true; else delete m[ref];
            this._persistFcOwned();
            // Update ONLY this row (steps, color, fine note, (i) counts). A full
            // _renderResults() rebuilt the whole category and made the page jump.
            if (!this._fcRerenderRow(ref)) this._renderResults();
            try { this._applyFastestCraftSearch(); } catch (_) { /* non-fatal */ }
        });
        // Close any open FC quality dropdown on an outside click (bound once).
        if (!this._fcQselOutsideBound) {
            this._fcQselOutsideBound = true;
            $(document).on('click.srFcQsel', (e) => {
                if ($(e.target).closest('.sr-fc-qsel').length) return;
                if (this._$el && this._$el.find) {
                    this._$el.find('.sr-fc-qpanel:visible').slideUp(150)
                        .closest('.sr-fc-qsel').find('.expand-arrow').removeClass('expanded');
                }
            });
        }
        // Steps-per-Recipe per-row ROUTE dropdown (items with 2+ ways to make
        // them). Same open/close as the quality selector. Selecting a route
        // POSTs the pick, then reloads so the card steps/craft, (i), preview and
        // crafting-tree all follow it.
        $el.on('click.statsReport mousedown.statsReport', '.sr-fc-route .target-dropdown-button', (e) => {
            e.stopPropagation();
            if (e.type !== 'click') return;
            const $sel = $(e.currentTarget).closest('.sr-fc-route');
            const $panel = $sel.find('.sr-fc-rpanel');
            const open = $panel.is(':visible');
            this._$el.find('.sr-fc-rpanel:visible').not($panel).slideUp(150)
                .closest('.sr-fc-route').find('.expand-arrow').removeClass('expanded');
            this._fcCloseOtherPanels($panel);
            if (open) {
                $panel.slideUp(150);
                $sel.find('.expand-arrow').removeClass('expanded');
            } else {
                this._fcFloatPanel($sel, $panel);
                $panel.stop(true, true).slideDown(180);
                $sel.find('.expand-arrow').addClass('expanded');
            }
        });
        $el.on('click.statsReport', '.sr-fc-route .target-item', (e) => {
            e.stopPropagation();
            const $item = $(e.currentTarget);
            const $sel = $item.closest('.sr-fc-route');
            const ref = $sel.attr('data-item-ref');
            const variant = $sel.attr('data-variant') || 'normal';
            const quality = $sel.attr('data-quality') || 'Normal';
            const routeKey = $item.attr('data-value');
            if (!ref || !routeKey) return;
            $sel.find('.sr-fc-rpanel').slideUp(150);
            $sel.find('.expand-arrow').removeClass('expanded');
            fetch('/api/fastest-craft/route-select', {
                method: 'POST', headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ item_ref: ref, route_key: routeKey, variant, quality }),
            }).then(r => (r.ok ? r.json() : null)).then((resp) => {
                if (resp && resp.success) {
                    this._loadFastestCraftResults(['fastest_craft']).then(() => {
                        try { this._applyFastestCraftSearch(); } catch (_) { /* non-fatal */ }
                    });
                }
            }).catch(() => { /* non-fatal */ });
        });
        // Close any open FC route dropdown on an outside click (bound once).
        if (!this._fcRouteOutsideBound) {
            this._fcRouteOutsideBound = true;
            $(document).on('click.srFcRoute', (e) => {
                if ($(e.target).closest('.sr-fc-route').length) return;
                if (this._$el && this._$el.find) {
                    this._$el.find('.sr-fc-rpanel:visible').slideUp(150)
                        .closest('.sr-fc-route').find('.expand-arrow').removeClass('expanded');
                }
            });
        }
        // Normal/Fine input-variant dropdown (Material/Consumable rows). Mirrors
        // the quality selector's open/close/select behavior; sets _fcRowVariant
        // and re-renders so the row's steps + icon outline switch to that variant.
        $el.on('click.statsReport mousedown.statsReport', '.sr-fc-vsel .target-dropdown-button', (e) => {
            e.stopPropagation();
            if (e.type !== 'click') return;
            const $sel = $(e.currentTarget).closest('.sr-fc-vsel');
            const $panel = $sel.find('.sr-fc-vpanel');
            const open = $panel.is(':visible');
            this._$el.find('.sr-fc-vpanel:visible').not($panel).slideUp(150)
                .closest('.sr-fc-vsel').find('.expand-arrow').removeClass('expanded');
            this._fcCloseOtherPanels($panel);   // also collapse the quality dropdown
            if (open) {
                $panel.slideUp(150);
                $sel.find('.expand-arrow').removeClass('expanded');
            } else {
                this._fcFloatPanel($sel, $panel);
                $panel.stop(true, true).slideDown(180);
                $sel.find('.expand-arrow').addClass('expanded');
            }
        });
        $el.on('click.statsReport', '.sr-fc-vsel .variant-item', (e) => {
            e.stopPropagation();
            const $item = $(e.currentTarget);
            const ref = $item.closest('.sr-fc-vsel').attr('data-item-ref');
            const val = $item.attr('data-value');
            if (!ref || (val !== 'normal' && val !== 'fine')) return;
            if (!this._fcRowVariant) this._fcRowVariant = {};
            this._fcRowVariant[ref] = val;
            this._saveFcRowVariant();
            this._renderResults();
            try { this._applyFastestCraftSearch(); } catch (_) { /* non-fatal */ }
        });
        if (!this._fcVselOutsideBound) {
            this._fcVselOutsideBound = true;
            $(document).on('click.srFcVsel', (e) => {
                if ($(e.target).closest('.sr-fc-vsel').length) return;
                if (this._$el && this._$el.find) {
                    this._$el.find('.sr-fc-vpanel:visible').slideUp(150)
                        .closest('.sr-fc-vsel').find('.expand-arrow').removeClass('expanded');
                }
            });
        }
        // Floated (position:fixed) FC dropdown panels don't track their button
        // on scroll/resize — close them so they never hang detached. Bound once.
        if (!this._fcPanelReflowBound) {
            this._fcPanelReflowBound = true;
            const close = () => { try { this._fcCloseAllPanels(); } catch (_) {} };
            window.addEventListener('scroll', close, true);
            window.addEventListener('resize', close);
        }
        // Steps-per-Recipe Reset (section / master-category). Distinct from the
        // goals-report reset — hits the FC store endpoint.
        $el.on('click.statsReport', '.stats-report-fc-reset', (e) => {
            e.stopPropagation();
            const $btn = $(e.currentTarget);
            const scope = $btn.data('fc-scope');
            const group = $btn.attr('data-cat-group') || null;
            const quality = $btn.attr('data-quality') || null;
            const label = scope === 'all' ? 'all Steps per Recipe results'
                : scope === 'category' ? `the "${group}" category`
                    : `${group} / ${quality}`;
            if (!confirm(`Reset ${label}? This deletes the saved results for that scope so they recompute on the next Optimize run. Character and gear data are not affected.`)) {
                return;
            }
            this._resetFastestCraft(scope, group, quality);
        });

        // Per-row Reset (right of each row's quality selector): reset just this
        // item's saved cells so it recomputes on the next Optimize.
        $el.on('click.statsReport', '.sr-fc-row-reset', (e) => {
            e.stopPropagation();
            const ref = $(e.currentTarget).attr('data-item-ref');
            if (!ref) return;
            const it = (this._fastestCraftItems || []).find(x => x.item_ref === ref);
            const label = (it && (it.output_name || it.item_ref)) || 'this item';
            if (!confirm(`Reset ${label}? This deletes its saved Steps-per-Recipe result so it recomputes on the next Optimize run. Character and gear data are not affected.`)) {
                return;
            }
            this._resetFastestCraftItem(ref);
        });

        // Notify checkbox — also persisted to localStorage so unchecking
        // it survives a reload (was the silent "checkbox isn't working"
        // bug the user hit).
        $el.on('change.statsReport', '#stats-report-notify-checkbox', (e) => {
            this._notifyOnComplete = e.target.checked;
            this._saveRunConfig();
        });
        // 2026-06-02 (jwbail): push-notification banner Enable button +
        // permanent-dismiss X. Mirrors bug-report's Notify block.
        $el.on('click.statsReport', '#stats-report-enable-notifications', (e) => {
            e.preventDefault();
            this._handleEnableNotificationsClick();
        });
        $el.on('click.statsReport', '#stats-report-notify-dismiss', (e) => {
            e.preventDefault();
            this._persistPushNotifyDismissed();
            this._refreshPushNotifySection();
        });
        // Include-pets checkbox — wires through to the worker's
        // optimize_activity_gearsets.INCLUDE_PETS / PET_ITEMS flags.
        $el.on('change.statsReport', '#stats-report-include-pets-checkbox', (e) => {
            this._includePets = e.target.checked;
            // 2026-08-31 (jwbail): slide the "Use pet ability" child toggle
            // in/out horizontally, mirroring the settings-modal parent/child
            // pair. Purely visual — the flag itself is preserved either way so
            // re-checking Include pets restores the user's ability choice.
            if (this._$el && this._$el.find) {
                this._$el.find('.stats-report-use-ability-slide')
                    .toggleClass('open', !!e.target.checked);
            }
            this._saveRunConfig();
        });
        // Include-consumables checkbox — same as above for the consumable
        // slot. Both checkboxes only affect the next run; existing rows
        // aren't re-optimized until the user clicks "Optimize All" again.
        $el.on('change.statsReport', '#stats-report-include-consumables-checkbox', (e) => {
            this._includeConsumables = e.target.checked;
            this._saveRunConfig();
        });
        // "Use pet ability" child checkbox (2026-08-31 jwbail) — merges each
        // candidate pet's active applicable (adult-level) ability stats into
        // scoring, and on Equip checks column-2's per-pet "use ability" box.
        // Mirrors include-pets/consumables: affects only the NEXT run — existing
        // rows are not invalidated here (that's what "Optimize All" is for).
        $el.on('change.statsReport', '#stats-report-use-pet-ability-checkbox', (e) => {
            this._usePetAbility = e.target.checked;
            this._saveRunConfig();
        });
        // Run-locally checkbox — mirrors Settings > Optimization > Run
        // locally. It is the SAME setting on two surfaces: update the
        // shared settingsModal state, persist via the settings save path,
        // and broadcast so the settings modal (if open) and any other
        // listener stay in sync. isLocalComputeEnabled() reads
        // window.settingsModal.runLocalOptimization, so toggling here
        // controls whether the next Optimize All runs in the browser.
        $el.on('change.statsReport', '#stats-report-run-local-checkbox', (e) => {
            const checked = e.target.checked;
            if (window.settingsModal) {
                window.settingsModal.runLocalOptimization = checked;
                try { window.settingsModal.saveGlobalOptimizationSettings(); } catch (_) { /* non-fatal */ }
            }
            try {
                window.dispatchEvent(new CustomEvent('runLocalOptimizationChanged',
                    { detail: { enabled: checked } }));
            } catch (_) { /* non-fatal */ }
        });
        // 2026-05-23 testing-only checkbox: skip local-search refinement
        // and use just the greedy initial gearset. ~10x faster but
        // suboptimal. Only meant for verifying the run starts at all.
        $el.on('change.statsReport', '#stats-report-fast-checkbox', (e) => {
            this._fast = e.target.checked;
            this._saveRunConfig();
        });

        // Category checkboxes. 2026-05-21: dropped jQuery slideToggle in
        // favor of a CSS-only `.is-collapsed` class + max-height
        // transition (see styles.css). Reason: jQuery's slideToggle sets
        // an inline `overflow: hidden` during the animation and removes
        // it at the end, which produced the "weird little section that
        // appears at the end" jump the user kept reporting on the
        // "What to optimize" sub-sections. CSS transitions don't
        // touch overflow at the end of the animation.
        $el.on('change.statsReport', '.stats-report-cat-checkbox', (e) => {
            const cat = $(e.target).data('category');
            if (e.target.checked) {
                this._selectedCategories.add(cat);
            } else {
                this._selectedCategories.delete(cat);
            }
            $el.find(`.stats-report-skill-filter[data-for="${cat}"]`)
                .toggleClass('is-collapsed', !e.target.checked);
            $el.find(`.stats-report-chest-list[data-for="${cat}"]`)
                .toggleClass('is-collapsed', !e.target.checked);
            $el.find(`.stats-report-kind-list[data-for="${cat}"]`)
                .toggleClass('is-collapsed', !e.target.checked);
            // Live-update the "N/5 categories" counter. Previously this only
            // re-rendered on a full page reload, so the count looked stuck.
            $el.find('.stats-report-cat-count')
                .text(this._categoryCountText());
            this._updateOptimizeButtonState();
            // Persist to localStorage so the user's category selection
            // survives a reload.
            this._saveRunConfig();
        });

        // Skill chips (toggle selection). Note: chest chips and kind chips
        // use separate handlers below so a non-skill chip class doesn't
        // accidentally mutate _selectedSkills with `undefined`.
        $el.on('click.statsReport', '.stats-report-skill-chip:not(.stats-report-chest-chip):not(.stats-report-kind-chip)', (e) => {
            const $chip = $(e.currentTarget);
            const skill = $chip.data('skill');
            if (!skill) return; // group label rows etc.
            const cat = $chip.data('category');
            const skillSet = this._skillsFor(cat);
            if (skillSet.has(skill)) {
                skillSet.delete(skill);
                $chip.removeClass('selected');
            } else {
                skillSet.add(skill);
                $chip.addClass('selected');
            }
            // Persist after every toggle so the state survives reloads.
            this._saveSelectedSkills();
            // Refresh any group-toggle's all-selected class — the chip
            // we just toggled may have flipped its group's all-or-none
            // state.
            this._refreshGroupToggleStates($chip.closest('.sr-skill-flat-grid'));
        });

        // Chest chips (toggle selection). Default-all + persisted to
        // localStorage, mirroring the skill-chip behavior. Empty
        // selection = "no chests" (the user explicitly turned them all
        // off); a missing key = default-all on first visit.
        $el.on('click.statsReport', '.stats-report-chest-chip', (e) => {
            const $chip = $(e.currentTarget);
            const chest = $chip.data('chest');
            if (!chest) return;
            const cat = $chip.data('category');
            const chestSet = this._chestsFor(cat);
            if (chestSet.has(chest)) {
                chestSet.delete(chest);
                $chip.removeClass('selected');
            } else {
                chestSet.add(chest);
                $chip.addClass('selected');
            }
            this._saveSelectedChests();
            this._refreshGroupToggleStates($chip.closest('.sr-skill-flat-grid'));
        });

        // 2026-05-22 (T17 follow-up): kind chips for "Fastest New Item
        // Activities" sub-filter (gear / tools / eggs / collectibles).
        // Toggle/persist mirrors the chest-chip pattern; no group toggle
        // since there's only one row of 4 chips.
        $el.on('click.statsReport', '.stats-report-kind-chip', (e) => {
            const $chip = $(e.currentTarget);
            const kind = $chip.data('kind-name');
            if (!kind) return;
            if (this._selectedKinds.has(kind)) {
                this._selectedKinds.delete(kind);
                $chip.removeClass('selected');
            } else {
                this._selectedKinds.add(kind);
                $chip.addClass('selected');
            }
            this._saveSelectedKinds();
        });

        // 2026-11-14 (jwbail): top "Select all / Deselect all" for the
        // target-items SettingsPanel. Category pills + item sub-chips handle
        // their own clicks via the component; this only drives the bulk toggle.
        $el.on('click.statsReport', '.stats-report-targetcat-all-toggle', (e) => {
            const selectAll = !this._allTargetItemsSelected();
            // Mutate each category's Set IN PLACE (clear/add) — do NOT replace
            // it. The item toggles captured a reference to this Set at build
            // time; replacing it detaches them so re-selecting never registers.
            for (const g of (this._targetItemsRoster || [])) {
                const sel = this._selItemsFor(g.slug);
                sel.clear();
                if (selectAll) for (const it of g.items) sel.add(it.slug);
            }
            this._saveSelectedTargetItems();
            if (this._targetItemsPanel) this._targetItemsPanel.syncState();
            for (const g of (this._targetItemsRoster || [])) { this._updateTitemCount(g.slug); this._refreshCatHeader(g.slug); }
            this._refreshTitemHeaderButtons();
        });
        $el.on('keydown.statsReport', '.stats-report-targetcat-all-toggle', (e) => {
            if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); $(e.currentTarget).trigger('click'); }
        });

        // 2026-11-19 (jwbail): top "Expand all / Collapse all" for the
        // target-items categories. Collapse if ANY is open, else expand all.
        $el.on('click.statsReport', '.stats-report-targetcat-expand-toggle', () => {
            const expand = !this._anyTargetCatExpanded();
            const cats = this._multiTargetCats();
            cats.forEach(t => t.setCollapsed(!expand, false)); // persists via onCollapseChange
            if (this._targetItemsPanel) this._targetItemsPanel.relayout();
            this._refreshTitemHeaderButtons();
        });
        $el.on('keydown.statsReport', '.stats-report-targetcat-expand-toggle', (e) => {
            if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); $(e.currentTarget).trigger('click'); }
        });

        // 2026-11-19 (jwbail): per-category inline "Select all / Deselect all"
        // at the top of each expanded category box.
        $el.on('click.statsReport', '.sr-titem-cat-selall', (e) => {
            e.stopPropagation();
            const slug = $(e.currentTarget).attr('data-slug');
            const g = slug && this._rosterBySlug[slug];
            if (!g) return;
            const selectAll = !this._catAllSelected(slug);
            const sel = this._selItemsFor(slug); // mutate IN PLACE (see note above)
            sel.clear();
            if (selectAll) for (const it of g.items) sel.add(it.slug);
            this._saveSelectedTargetItems();
            if (this._targetItemsPanel) this._targetItemsPanel.syncState();
            this._afterTitemChange(slug);
        });
        $el.on('keydown.statsReport', '.sr-titem-cat-selall', (e) => {
            if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); $(e.currentTarget).trigger('click'); }
        });

        $el.on('click.statsReport', '.stats-report-fccat-chip', (e) => {
            const $chip = $(e.currentTarget);
            const id = $chip.attr('data-fccat-id');
            if (!id) return;
            if (this._selectedFastestCraftCategories.has(id)) {
                this._selectedFastestCraftCategories.delete(id);
            } else {
                this._selectedFastestCraftCategories.add(id);
            }
            this._saveSelectedFastestCraftCategories();
            this._refreshFastestCraftAllToggle($chip.closest('.stats-report-kind-list'));
        });

        $el.on('click.statsReport', '.stats-report-fccat-all-toggle', (e) => {
            const $wrap = $(e.currentTarget).closest('.stats-report-kind-list');
            const all = this._fastestCraftCategories;
            const allSelected = all.length > 0 && all.every(c => this._selectedFastestCraftCategories.has(c));
            this._selectedFastestCraftCategories = allSelected ? new Set() : new Set(all);
            this._saveSelectedFastestCraftCategories();
            this._refreshFastestCraftAllToggle($wrap);
        });

        $el.on('keydown.statsReport', '.stats-report-fccat-all-toggle, .sr-skill-group-toggle[data-kind="fcgroup"]', (e) => {
            if (e.key !== 'Enter' && e.key !== ' ') return;
            e.preventDefault();
            $(e.currentTarget).trigger('click');
        });

        $el.on('click.statsReport', '.stats-report-fc-tree-btn', async (e) => {
            e.stopPropagation();
            const $btn = $(e.currentTarget);
            const ref = $btn.attr('data-item-ref');
            if (!ref || typeof window._openCraftingTreeGlobal !== 'function') return;
            if ($btn.prop('disabled')) return;
            // Port the row's current quality + fine mode so the crafting tree
            // opens matching what the FC row shows (5.8).
            const it = (this._fastestCraftItems || []).find(x => x.item_ref === ref);
            const q = (this._fcRowQuality || {})[ref] || 'Normal';
            let variant = 'normal';
            try {
                variant = (it && this._fcHasVariantSelector(it))
                    ? this._fcRowVariantFor(it, q)
                    : ((it && this._fcFineWins(it, q)) ? 'fine' : 'normal');
            } catch (_) { variant = 'normal'; }
            // #5: build the FC-solved tree server-side and stash it so the
            // crafting tree opens with the SAME gearsets/locations/services the
            // row computed, instead of re-optimizing from scratch. Transient
            // (no saved_crafting_trees row). On failure, fall back to the plain
            // item open so the button still works.
            const label = $btn.text();
            $btn.prop('disabled', true).text('Opening…');
            try {
                const r = await fetch('/api/fastest-craft/build-tree', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ item_ref: ref, quality: q, variant }),
                }).then(x => (x.ok ? x.json() : null));
                if (r && r.ok && r.tree_data) {
                    window._fcPendingTreeData = {
                        tree_data: r.tree_data,
                        target_item_id: r.target_item_id || ref,
                    };
                }
            } catch (err) {
                console.warn('[StatsReportPage] FC build-tree failed; opening plain tree:', err);
            } finally {
                $btn.prop('disabled', false).text(label);
            }
            // Port the row's "use banked materials" state so the crafting tree
            // opens with the same banked toggle as the FC row (bug e08894bf #3).
            const useBanked = this._fcUseBanked(it);
            window._openCraftingTreeGlobal(ref, { quality: q, useFine: variant === 'fine', useBanked: useBanked });
        });

        $el.on('click.statsReport', '.stats-report-fc-save-btn', async (e) => {
            e.stopPropagation();
            const $btn = $(e.currentTarget);
            const ref = $btn.attr('data-item-ref');
            if (!ref || $btn.prop('disabled')) return;
            // Save the row's CURRENT quality + variant, not a hardcoded Normal (5.9).
            const it = (this._fastestCraftItems || []).find(x => x.item_ref === ref);
            const q = (this._fcRowQuality || {})[ref] || 'Normal';
            let variant = 'normal';
            try {
                variant = (it && this._fcHasVariantSelector(it))
                    ? this._fcRowVariantFor(it, q)
                    : ((it && this._fcFineWins(it, q)) ? 'fine' : 'normal');
            } catch (_) { variant = 'normal'; }
            $btn.prop('disabled', true).text('Saving…');
            try {
                const r = await fetch('/api/fastest-craft/save-tree', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ item_ref: ref, quality: q, variant: variant }),
                });
                if (!r.ok) throw new Error(`HTTP ${r.status}`);
                $btn.text('Saved');
                api.showSuccess('Crafting tree saved');
            } catch (err) {
                console.warn('[StatsReportPage] fastest-craft save failed:', err);
                $btn.prop('disabled', false).text('Save');
                api.showError('Could not save crafting tree');
            }
        });

        // Steps-per-Recipe per-row "Preview" button: toggle an inline mini
        // breakdown tree (main node steps/item -> children name+icon+qty+steps/
        // item, recursing) built on demand from /api/fastest-craft/tree at the
        // row's current quality + variant.
        $el.on('click.statsReport', '.stats-report-fc-preview-btn', async (e, instant) => {
            e.stopPropagation();
            const $btn = $(e.currentTarget);
            const ref = $btn.attr('data-item-ref');
            if (!ref) return;
            const $box = $btn.closest('.stats-report-result-row').find('.sr-fc-preview').first();
            if (!$box.length) return;
            const $arrow = $btn.find('.expand-arrow');
            // `instant` (restore on reload/re-render): open with no slide so the
            // panel is just open and sticks, like the other optimization targets.
            if ($box.is(':visible') && instant) { return; }
            if ($box.is(':visible')) {
                $box.slideUp(140); $arrow.removeClass('expanded');
                try { this._setExpanded('fcprev:' + ref, false); } catch (_) {}
                return;
            }
            try { this._setExpanded('fcprev:' + ref, true); } catch (_) {}
            const it = (this._fastestCraftItems || []).find(x => x.item_ref === ref);
            const q = (this._fcRowQuality || {})[ref] || 'Normal';
            let variant = 'normal';
            try {
                variant = (it && this._fcHasVariantSelector(it))
                    ? this._fcRowVariantFor(it, q)
                    : ((it && this._fcFineWins(it, q)) ? 'fine' : 'normal');
            } catch (_) { variant = 'normal'; }
            // Cache key carries the row's current steps value, so a re-solve
            // (new number) misses and rebuilds while passive result reloads
            // (same number) hit the cache.
            let _sig = 'na';
            try { const _s = this._fcRowSteps(it, q); if (_s != null) _sig = String(_s); } catch (_) {}
            const cacheKey = `${ref}::${q}::${variant}::${_sig}`;
            if ($box.attr('data-loaded') === cacheKey) { if (instant) { $box.show(); } else { $box.slideDown(140); } $arrow.addClass('expanded'); this._restoreFcGearsIn($box); return; }
            // Persistent per-page-load preview cache: the built tree HTML lives
            // on the instance, NOT just the DOM. _renderResults() rebuilds the
            // section DOM every time the user navigates back, wiping the per-box
            // data-loaded cache and forcing a fresh /api/fastest-craft/tree fetch
            // + rebuild. Keeping the HTML here lets a re-open reuse it with no
            // fetch and no rebuild. Survives re-renders; auto-invalidated by the
            // steps signature in cacheKey when the craft is re-solved.
            this._fcPreviewCache = this._fcPreviewCache || {};
            const _cachedHtml = this._fcPreviewCache[cacheKey];
            if (_cachedHtml) {
                $box.html(_cachedHtml);
                $box.attr('data-loaded', cacheKey);
                if (instant) { $box.show(); } else { $box.slideDown(140); }
                $arrow.addClass('expanded');
                this._restoreFcGearsIn($box);
                return;
            }
            $box.html('<span style="color:var(--text-muted,#9aa)">Building preview…</span>');
            if (instant) { $box.show(); } else { $box.slideDown(140); }
            $arrow.addClass('expanded');
            $btn.prop('disabled', true);
            try {
                const url = `/api/fastest-craft/tree?item_ref=${encodeURIComponent(ref)}`
                    + `&quality=${encodeURIComponent(q)}&variant=${encodeURIComponent(variant)}`;
                const r = await fetch(url, { credentials: 'same-origin' });
                if (!r.ok) throw new Error(`HTTP ${r.status}`);
                const data = await r.json();
                const tree = data && data.tree;
                // The root is a fine OUTPUT only for a material/consumable row
                // (has the Normal/Fine selector) with Fine picked — a fine pine
                // plank. Gear/tool rows pass fine only for their INPUTS.
                const rootFine = !!(it && this._fcHasVariantSelector(it) && variant === 'fine');
                // A root that CANNOT be fine (gear/tools, no Normal/Fine selector)
                // borders by the item's base rarity, not the quality tier.
                const rootCanFine = !!(it && this._fcHasVariantSelector(it));
                try { if (api && typeof api.getCatalog === 'function') await api.getCatalog(); } catch (_) { /* rarity falls back to quality color */ }
                const _html = tree ? this._fcPreviewTreeHtml(tree, 0, variant === 'fine', q, rootFine, ref, variant, rootCanFine)
                    : '<span style="color:var(--text-muted,#9aa)">No preview available.</span>';
                $box.html(_html);
                $box.attr('data-loaded', cacheKey);
                if (tree) { try { this._fcPreviewCache[cacheKey] = _html; } catch (_) {} }
                this._restoreFcGearsIn($box);
            } catch (err) {
                console.warn('[StatsReportPage] fastest-craft preview failed:', err);
                $box.html('<span style="color:#e57373">Preview failed to build.</span>');
                $arrow.removeClass('expanded');
            } finally {
                $btn.prop('disabled', false);
            }
        });

        // Per-preview-node "Gear ▾" toggle. Slides the solved gearset open
        // (read-only) using the SAME renderMiniGearPreview the rest of the
        // report uses. Rendered lazily on first expand and cached on the box.
        $el.on('click.statsReport', '.sr-fc-preview-gear-btn', async (e, instant) => {
            e.stopPropagation();
            const $btn = $(e.currentTarget);
            const $box = $btn.closest('div').next('.sr-fc-preview-gear').first();
            if (!$box.length) return;
            const $arrow = $btn.find('.expand-arrow');
            const _gkey = 'fcgear:' + ($box.attr('data-root-ref') || '') + ':' + ($box.attr('data-node-ref') || '');
            if ($box.is(':visible') && instant) { return; }
            if ($box.is(':visible')) {
                $box.slideUp(140); $arrow.removeClass('expanded');
                try { this._setExpanded(_gkey, false); } catch (_) {}
                this._fcSyncGearAllLabel($btn.closest('.sr-fc-preview'));
                return;
            }
            $arrow.addClass('expanded');
            try { this._setExpanded(_gkey, true); } catch (_) {}
            if ($box.attr('data-rendered') !== '1') {
                const gearsetExport = $box.attr('data-gearset-export') || '';
                if (!gearsetExport) {
                    $box.html('<span style="color:var(--text-muted,#9aa);font-size:0.85em">No gear for this step.</span>');
                    $box.attr('data-rendered', '1');
                } else {
                    try { if (api && typeof api.getCatalog === 'function') await api.getCatalog(); }
                    catch (err) { console.warn('[StatsReportPage] getCatalog() failed', err); }
                    const slots = decodeGearsetSlots(gearsetExport) || {};
                    // The export string can't carry pet/consumable; merge the
                    // solve's picks (passed as data attrs) so their tiles show.
                    // The pet needs its icon DERIVED (the solve only stores
                    // name/level/variant) — without this the tile renders a
                    // blank/egg placeholder instead of e.g. the pixie.
                    try {
                        const petRaw = $box.attr('data-optimized-pet');
                        if (petRaw) {
                            const pet = JSON.parse(decodeURIComponent(petRaw));
                            if (pet && pet.name) {
                                let iconPath = pet.icon_path || '';
                                try {
                                    if (!iconPath) {
                                        iconPath = getPetIconPath(
                                            pet.name,
                                            pet.level !== undefined ? pet.level : 0,
                                            pet.variant || 'normal',
                                            pet.max_level || 0);
                                    }
                                } catch (_) { /* icon best-effort */ }
                                slots.pet = { ...pet, icon_path: iconPath, type: 'pet' };
                            }
                        }
                        const consRaw = $box.attr('data-optimized-consumable');
                        if (consRaw) {
                            const cons = JSON.parse(decodeURIComponent(consRaw));
                            if (cons && cons.name) {
                                let iconPath = cons.icon_path || '';
                                try {
                                    const items = (window.api && window.api._catalogCache
                                        && window.api._catalogCache.items) || [];
                                    const fi = items.find(it => it.id === cons.itemId
                                        || it.uuid === cons.itemId
                                        || (it.name && it.name.toLowerCase() === cons.name.toLowerCase()));
                                    if (fi && !iconPath) iconPath = fi.icon_path || '';
                                } catch (_) { /* icon best-effort */ }
                                slots.consumable = { ...cons, icon_path: iconPath, type: 'consumable' };
                            }
                        }
                    } catch (_) { /* leave slots as decoded */ }
                    $box.html(renderMiniGearPreview(slots, {}));
                    $box.attr('data-rendered', '1');
                }
            }
            if (instant) { $box.show(); } else { $box.slideDown(140); }
            this._fcSyncGearAllLabel($btn.closest('.sr-fc-preview'));
        });

        // "Expand/Collapse all gear" button at the top of a preview. Expands
        // every per-node Gear box if any is closed, else collapses them all.
        // Reuses the per-node gear-btn click so each box's lazy render + the
        // persisted fcgear:<root>:<node> state stay correct. Both directions
        // animate (slide) — only the reload/re-render restore opens instantly.
        $el.on('click.statsReport', '.sr-fc-gear-all-btn', (e) => {
            e.stopPropagation();
            const $btn = $(e.currentTarget);
            const $prev = $btn.closest('.sr-fc-preview');
            const $gbtns = $prev.find('.sr-fc-preview-gear-btn');
            let anyClosed = false;
            $gbtns.each((_i, el) => {
                const $gbox = $(el).closest('div').next('.sr-fc-preview-gear').first();
                if ($gbox.length && !$gbox.is(':visible')) anyClosed = true;
            });
            $gbtns.each((_i, el) => {
                const $gb = $(el);
                const $gbox = $gb.closest('div').next('.sr-fc-preview-gear').first();
                if (!$gbox.length) return;
                const vis = $gbox.is(':visible');
                // Slide both ways (no instant flag) so expand-all animates too.
                if (anyClosed && !vis) { $gb.trigger('click.statsReport'); }        // expand
                else if (!anyClosed && vis) { $gb.trigger('click.statsReport'); }   // collapse
            });
            // Label from persisted state (set synchronously by each gear-btn
            // handler), so it names the NEXT action correctly right away.
            this._fcSyncGearAllLabel($prev);
        });

        // Clickable preview gear slot: open the item popup for that slot and
        // recalc THIS node's steps for the pick (craft-cell / gather-cell
        // recalc). Mirrors the main report's in-place picker, but recalcs via
        // /api/fastest-craft/recalc-node (preview nodes have no result row).
        $el.on('click.statsReport', '.sr-fc-preview-gear .tree-gear-mini-slot', (e) => {
            e.stopPropagation();
            const $tile = $(e.currentTarget);
            if ($tile.attr('data-disabled') === '1') return;
            // XP per Recipe previews are read-only (the recalc is steps-only).
            if ($tile.closest('.sr-xp-preview').length) return;
            const slot = $tile.data('slot');
            if (!slot) return;
            this._fcPreviewSlotClick($tile.closest('.sr-fc-preview-gear'), slot);
        });

        // 2026-08-12 (jwbail): "Include fine variants" toggle for target_items.
        $el.on('change.statsReport', '#stats-report-include-fine-checkbox', (e) => {
            this._includeFine = !!e.target.checked;
            try { localStorage.setItem(INCLUDE_FINE_KEY, this._includeFine ? '1' : '0'); } catch (_) { /* non-fatal */ }
        });

        // 2026-05-21: clickable group label chips ("Gathering",
        // "Artisan", "Utility", "Misc"). Click toggles select-all /
        // deselect-all of every chip in the group. The chip itself
        // wears `.all-selected` when every chip in its group is
        // currently selected, and lights up with the group's category
        // color via CSS.
        $el.on('click.statsReport', '.sr-skill-group-toggle', (e) => {
            e.stopPropagation();
            const $btn = $(e.currentTarget);
            const group = $btn.data('group');
            const kind = $btn.data('kind');
            if (kind === 'fcgroup') {
                const ids = this._fastestCraftGroupIds(group);
                const sel = this._selectedFastestCraftCategories;
                const allSel = ids.length > 0 && ids.every(id => sel.has(id));
                ids.forEach(id => (allSel ? sel.delete(id) : sel.add(id)));
                this._saveSelectedFastestCraftCategories();
                this._refreshFastestCraftAllToggle($btn.closest('.stats-report-kind-list'));
                return;
            }
            const $grid = $btn.closest('.sr-skill-flat-grid');
            const cat = $btn.data('category');
            if (kind === 'skill') {
                const groupObj = SKILL_GROUPS.find(g => g.label === group);
                if (!groupObj) return;
                const names = groupObj.skills.map(s => s.name);
                const skillSet = this._skillsFor(cat);
                const allSel = names.every(n => skillSet.has(n));
                names.forEach(n => {
                    if (allSel) skillSet.delete(n);
                    else skillSet.add(n);
                    const $chip = $grid.find(`.stats-report-skill-chip[data-skill="${n}"]`);
                    $chip.toggleClass('selected', !allSel);
                });
                this._saveSelectedSkills();
            } else if (kind === 'chest' || kind === 'chest-misc') {
                // Pull chest names from the rendered chips inside this
                // grid that match the group's chips. Easier than
                // re-deriving from SKILL_GROUPS / MISC_CHESTS here.
                const chests = [];
                if (kind === 'chest-misc') {
                    // Misc group lives at the bottom of the grid — its
                    // chips are the ones AFTER the misc label and have
                    // chest names in MISC_CHESTS. Keep this list in sync with
                    // the MISC_CHESTS array in _renderChestGrid (Gem pouch /
                    // Coin pouch were added 2026-09-28); the renderedNames
                    // filter below drops any not actually shown in this grid.
                    chests.push('Coral chest', 'Rusty chest', 'Sunken chest',
                                'Gem pouch', 'Coin pouch');
                } else {
                    const groupObj = SKILL_GROUPS.find(g => g.label === group);
                    if (!groupObj) return;
                    for (const s of groupObj.skills) {
                        chests.push(`${s.name} chest`);
                    }
                }
                // Filter to chests actually rendered in this grid (recipes
                // mode may have only Artisan, etc.)
                const renderedNames = $grid.find('.stats-report-chest-chip').map(function () {
                    return $(this).data('chest');
                }).get();
                const groupChests = chests.filter(c => renderedNames.includes(c));
                const chestSet = this._chestsFor(cat);
                const allSel = groupChests.every(c => chestSet.has(c));
                groupChests.forEach(c => {
                    if (allSel) chestSet.delete(c);
                    else chestSet.add(c);
                    const $chip = $grid.find(`.stats-report-chest-chip[data-chest="${c}"]`);
                    $chip.toggleClass('selected', !allSel);
                });
                this._saveSelectedChests();
            }
            this._refreshGroupToggleStates($grid);
        });

        // Optimize All button
        $el.on('click.statsReport', '#stats-report-optimize-btn', () => {
            this._startRun();
        });

        // 2026-06-02 (jwbail): Cancel button. Two-click confirm pattern
        // matching settings-modal's delete-confirm (3-second revert).
        // First click swaps label to "Cancel?" and arms a 3s timer that
        // reverts the label if the user doesn't click again. Second
        // click within the window hits /api/stats-report/cancel which
        // SIGTERMs the worker subprocess and marks the run 'failed'
        // without wiping any results — unlike Reset.
        // Reuses the .cancel-optimize-btn red styling + .confirm-pending
        // pulse animation from the column-3 cancel button (see
        // styles.css ~10179) so users see a consistent Cancel
        // affordance across the app.
        $el.on('click.statsReport', '#stats-report-cancel-btn', async (e) => {
            e.preventDefault();
            const $btn = $el.find('#stats-report-cancel-btn');
            if ($btn.data('confirm-armed')) {
                // Second click — actually cancel.
                clearTimeout($btn.data('confirm-timer'));
                $btn.data('confirm-armed', false);
                $btn.data('confirm-timer', null);
                $btn.prop('disabled', true);
                $btn.removeClass('confirm-pending');
                $btn.text('Cancelling…');
                try {
                    const resp = await fetch('/api/stats-report/cancel', {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        credentials: 'same-origin',
                        body: '{}',
                    });
                    const result = await resp.json();
                    if (result && (result.success || result.no_run)) {
                        // Stop polling and clear local running state so
                        // the UI immediately reflects "not running".
                        // _updateOptimizeButtonRunningState (driven by
                        // _isRunning) re-hides the cancel button + flips
                        // the optimize button back to its idle face.
                        try { this._stopPolling && this._stopPolling(); } catch (_) {}
                        this._isRunning = false;
                        this._fcHoldActive = false;
                        this._hideProgressSection && this._hideProgressSection();
                        this._updateOptimizeButtonRunningState();
                        // Re-fetch status so we pick up the now-failed
                        // run record + any results that did finish before
                        // the SIGTERM. Mirrors what /reset does.
                        try {
                            await this._loadInitialStatus();
                        } catch (_) { /* non-fatal */ }
                        api.showSuccess(
                            'Cancelled. Prior results kept — start a new run anytime.'
                        );
                    } else {
                        api.showError(
                            (result && result.error) || 'Failed to cancel optimization'
                        );
                    }
                } catch (err) {
                    console.warn('[StatsReportPage] cancel failed:', err);
                    api.showError('Failed to cancel optimization');
                }
                // No matter what happens with the API call, the running-
                // state machine reconciles the button via
                // _updateOptimizeButtonRunningState, so we don't need to
                // restore "Cancel" label here.
                return;
            }
            // First click — arm the confirm. Add .confirm-pending so the
            // button pulses red (animation defined in styles.css).
            $btn.text('Cancel?');
            $btn.addClass('confirm-pending');
            $btn.data('confirm-armed', true);
            const t = setTimeout(() => {
                if ($btn.data('confirm-armed')) {
                    $btn.text('Cancel');
                    $btn.removeClass('confirm-pending');
                    $btn.data('confirm-armed', false);
                    $btn.data('confirm-timer', null);
                }
            }, 3000);
            $btn.data('confirm-timer', t);
        });

        // 2026-05-22: debug Reset button. Confirms, hits the new
        // /api/stats-report/reset endpoint, then clears in-page state
        // and re-fetches the (now-empty) status+results to rebuild the
        // UI without a full page reload. Native confirm() — same
        // pattern as reports.js for snapshot deletion.
        $el.on('click.statsReport', '#stats-report-reset-btn', async () => {
            if (!confirm('Emergency reset: only reset if you believe your data is corrupted, because a new fresh optimization can take a while. This deletes all goals report data for this session (results, stale scopes, runs). Character data and gear sets are not affected. Continue?')) {
                return;
            }
            const $btn = $el.find('#stats-report-reset-btn');
            $btn.prop('disabled', true).text('Resetting...');
            try {
                const resp = await fetch('/api/stats-report/reset', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    credentials: 'same-origin',
                    body: '{}',
                });
                const result = await resp.json();
                if (result && result.success) {
                    api.showSuccess('Goals report data reset.');
                    // Tear down any in-browser (Pyodide) local run too, so a
                    // later "Continue locally" can't resume the pre-reset
                    // browser session's work. Terminates the shard-worker pool
                    // and clears active-run tracking.
                    try { resetLocalGoalsReport(); } catch (_) {}
                    // Clear all in-page state. Avoids window.location.reload()
                    // which loses the user's scroll position, expanded panels,
                    // and reloads every other column for no benefit.
                    try { this._stopPolling && this._stopPolling(); } catch (_) {}
                    this._isRunning = false;
                    this._localRunActive = false;
                    this._fcHoldActive = false;
                    this._runId = null;
                    this._totalJobs = 0;
                    this._completedJobs = 0;
                    this._peakLocalDone = 0;
                    this._peakLocalTotal = 0;
                    this._startedAt = null;
                    this._results = {};
                    this._alteredRows = new Map();
                    this._staleDismissed = false;
                    // Hide running banners and stale banner.
                    this._hideProgressSection && this._hideProgressSection();
                    this._$el.find('#stats-report-stale-banner').hide();
                    // Return the Optimize All button to its idle, ENABLED
                    // state. A reset performed MID-RUN leaves the button in its
                    // disabled "Optimizing…" render (rendered-running=true);
                    // we just set _isRunning=false but never re-rendered it, so
                    // the next click landed on a disabled button and did
                    // nothing until a page reload re-rendered it (user-reported:
                    // "reset then Optimize All does nothing; refresh fixes it").
                    // _updateNavIconState('idle') transitively calls
                    // _updateOptimizeButtonRunningState (idle render +
                    // re-enable via _updateOptimizeButtonState) and clears the
                    // nav spinner.
                    try { this._updateNavIconState('idle'); } catch (_) {}
                    // Re-render the (now-empty) results region. _renderResults
                    // handles the empty state — same path the page hits on
                    // first open before any run completes.
                    this._renderResults();
                    // Reset annotator badges (red ! on nav + per-skill chips)
                    // by firing the stale-detection refresh event.
                    try {
                        window.dispatchEvent(new CustomEvent('stats-report-stale-refresh'));
                    } catch (_) {}
                    $btn.prop('disabled', false).text('Reset');
                } else {
                    api.showError((result && result.error) || 'Reset failed');
                    $btn.prop('disabled', false).text('Reset');
                }
            } catch (e) {
                console.error('[StatsReportPage] reset failed', e);
                api.showError('Reset failed: ' + (e && e.message ? e.message : 'network error'));
                $btn.prop('disabled', false).text('Reset');
            }
        });

        // Stale banner buttons
        $el.on('click.statsReport', '.stats-report-keep-btn', () => {
            this._staleDismissed = true;
            $el.find('#stats-report-stale-banner').hide();
            if (this._runId) {
                localStorage.setItem(`stats_report_stale_dismissed_${this._runId}`, '1');
            }
        });

        $el.on('click.statsReport', '.stats-report-rerun-btn', () => {
            $el.find('#stats-report-stale-banner').hide();
            $el.find('#stats-report-config')[0]?.scrollIntoView({ behavior: 'smooth' });
            $el.find('#stats-report-optimize-btn').addClass('stats-report-highlight');
            setTimeout(() => $el.find('#stats-report-optimize-btn').removeClass('stats-report-highlight'), 2000);
        });

        // ---- Result row button handlers (event delegation) ----
        // Using delegation on $el so handlers survive _renderResults() re-renders.

        $el.on('click.statsReport', '.stats-report-save-btn', (e) => {
            const $btn = $(e.currentTarget);
            const resultId = $btn.data('result-id');
            this._saveGearset(resultId, $btn);
        });

        $el.on('click.statsReport', '.stats-report-equip-btn', (e) => {
            const $btn = $(e.currentTarget);
            const resultId = $btn.data('result-id');
            this._equipResult(resultId, $btn);
        });

        // Copy a row's gearset export code straight to the clipboard, so the
        // user doesn't have to Equip → switch to column 2 → export. Mirrors
        // the travel-region-card export button (navigator.clipboard + api
        // toast). Brief "✓ Copied" affordance on the button itself.
        $el.on('click.statsReport', '.stats-report-export-btn', async (e) => {
            const $btn = $(e.currentTarget);
            const exp = $btn.attr('data-gearset-export') || '';
            if (!exp) return;
            try {
                await copyAndLaunchGearset(exp);
                if (api && api.showSuccess) api.showSuccess('Export code copied to clipboard.');
                const orig = $btn.text();
                $btn.text('✓ Copied');
                setTimeout(() => { $btn.text(orig); }, 1500);
            } catch (err) {
                if (api && api.showError) api.showError('Failed to copy to clipboard.');
            }
        });

        $el.on('click.statsReport', '.stats-report-gear-toggle-btn', (e) => {
            const $btn = $(e.currentTarget);
            const resultId = $btn.data('result-id');
            this._toggleGearPreview(resultId, $btn);
        });

        // 2026-07-20 (user request): expand/collapse the new-items per-item
        // breakdown with an animated slide + chevron. Drives the inline
        // grid-template-rows 0fr↔1fr transition on the sibling wrap and
        // rotates the chevron 0°↔90°. Delegated so it survives re-renders.
        $el.on('click.statsReport', '.stats-report-ni-toggle', (e) => {
            const btn = e.currentTarget;
            const expanded = btn.dataset.expanded === '1';
            btn.dataset.expanded = expanded ? '0' : '1';
            const arrow = btn.querySelector('.stats-report-ni-arrow');
            if (arrow) arrow.style.transform = expanded ? 'rotate(0deg)' : 'rotate(90deg)';
            const wrap = btn.parentElement
                && btn.parentElement.querySelector('.stats-report-ni-wrap');
            if (wrap) wrap.style.gridTemplateRows = expanded ? '0fr' : '1fr';
            const label = btn.querySelector('.stats-report-ni-toggle-label');
            if (label) {
                label.textContent = (expanded ? 'Show all ' : 'Hide ')
                    + (label.textContent.match(/\d+/) || [''])[0] + ' items';
            }
        });

        // Inc 4b: Alternative locations / service locations slide toggle.
        // Same grid-rows 0fr<->1fr slide as ni-toggle but WITHOUT the label
        // rewrite (its label is "Alternative locations (N)", not "N items").
        $el.on('click.statsReport', '.stats-report-alt-toggle', (e) => {
            const btn = e.currentTarget;
            const expanded = btn.dataset.expanded === '1';
            btn.dataset.expanded = expanded ? '0' : '1';
            const arrow = btn.querySelector('.stats-report-alt-arrow');
            if (arrow) arrow.style.transform = expanded ? 'rotate(0deg)' : 'rotate(90deg)';
            const wrap = btn.parentElement
                && btn.parentElement.querySelector('.stats-report-alt-wrap');
            if (wrap) wrap.style.gridTemplateRows = expanded ? '0fr' : '1fr';
            // Persist per-row so the expanded state survives leaving/returning
            // the report (mirrors gear/show-more persistence).
            if (btn.dataset.altKey) this._setExpanded(btn.dataset.altKey, !expanded);
        });

        // Inc 4b: Save an alternative location's/service's gearset directly from
        // its export (alts have no result row). Distinct class from the main
        // .stats-report-save-btn (which saves by result_id).
        $el.on('click.statsReport', '.stats-report-alt-save-btn', (e) => {
            const $btn = $(e.currentTarget);
            const exp = $btn.attr('data-gearset-export') || '';
            const name = $btn.attr('data-alt-name') || '';
            if (!exp) return;
            $btn.prop('disabled', true).text('Saving…');
            api.saveGearsetFromExport(exp, name).then((r) => {
                if (r && r.success) {
                    $btn.text('✓ Saved').css('opacity', '0.5').prop('disabled', true);
                    api.showSuccess(`Saved as "${r.name}"`);
                } else {
                    $btn.prop('disabled', false).text('Save');
                    api.showError((r && r.error) || 'Failed to save gearset');
                }
            }).catch(() => {
                $btn.prop('disabled', false).text('Save');
                api.showError('Failed to save gearset');
            });
        });

        // 2026-05-21: in-place gear-slot picker. Click a slot tile inside
        // a row's gear preview to open the same popup the column-2 path
        // uses, scoped to that row's context (activity skill, current
        // gearset). On select we LOCALLY update the row's slots, recalc
        // the metric via /api/stats-report/recalc-row, and add an
        // asterisk to the pill — without re-running the optimizer or
        // changing the row's rank position.
        $el.on('click.statsReport', '.stats-report-gear-preview-container .tree-gear-mini-slot', (e) => {
            e.stopPropagation();
            const $tile = $(e.currentTarget);
            // Defensive: level-locked tool slots are non-interactive. The
            // tree-node click handler does the same bail; mirror it.
            if ($tile.attr('data-disabled') === '1') return;
            const slot = $tile.data('slot');
            if (!slot) return;
            const $container = $tile.closest('.stats-report-gear-preview-container');
            const resultId = $container.data('result-id');
            if (!resultId) return;
            this._handleSlotClick(resultId, slot);
        });

        $el.on('click.statsReport', '.stats-report-run-skill-btn', (e) => {
            const $btn = $(e.currentTarget);
            const skill = $btn.data('skill');
            const category = $btn.data('category');
            this._mergeSkill(skill, category);
        });

        // 2026-05-25: hide-new-item button on new_items rows. Two-click
        // confirm pattern (matches the delete-confirm UX used elsewhere
        // in the app — e.g. settings-modal color-preset deletion,
        // travel-region-card reset). First click swaps the button text
        // to "Hide?" with the .delete-confirm class; second click within
        // 3 seconds actually hides; otherwise the button reverts.
        //
        // Hidden items: write user_overrides.items.<itemId>.hide=true
        // via the store (same path column-1's hide checkbox uses), then
        // locally drop the row so the section reflows immediately.
        // Toast tells the user how to un-hide via column 1's eye icon.
        if (!this._hidePendingByResultId) {
            this._hidePendingByResultId = new Map();
        }
        $el.on('click.statsReport', '.stats-report-hide-new-item-btn', (e) => {
            e.stopPropagation();
            const $btn = $(e.currentTarget);
            const itemName = $btn.data('item-name') || '';
            const itemRef = $btn.data('item-ref') || '';
            const resultId = String($btn.data('result-id') || '');
            if (!itemRef || !resultId) return;

            const pendingMap = this._hidePendingByResultId;
            const pending = pendingMap.get(resultId);
            if (!pending) {
                // First click — arm the confirm. Visually shift to a
                // "Hide?" state and queue a 3s revert.
                $btn.addClass('delete-confirm');
                $btn.find('.stats-report-hide-label').text('Hide?');
                const timer = setTimeout(() => {
                    if (pendingMap.get(resultId) !== entry) return;
                    pendingMap.delete(resultId);
                    $btn.removeClass('delete-confirm');
                    $btn.find('.stats-report-hide-label').text('Hide');
                }, 3000);
                const entry = { timer };
                pendingMap.set(resultId, entry);
                return;
            }

            // Second click within the 3s window — perform the hide.
            clearTimeout(pending.timer);
            pendingMap.delete(resultId);

            // Convention: Item.PARKOUR_GLOVES → 'parkour_gloves'
            const refParts = String(itemRef).split('.');
            const itemId = refParts.length === 2
                ? String(refParts[1]).toLowerCase()
                : String(itemRef).toLowerCase();

            try {
                store.update(['ui', 'user_overrides', 'items', itemId, 'hide'], true);
            } catch (_e) {
                console.warn('[StatsReportPage] hide store.update failed:', _e);
            }
            // Drop the row from the current report so the user sees the
            // section reflow without waiting for a rerun. The SAME item can
            // be a "fastest to obtain" target under multiple activities (e.g.
            // Gecko egg drops from both Lizard hunting and Mine coal), so
            // filtering by resultId alone left the sibling rows behind until
            // a refresh — where the server-side ownership/hide filter drops
            // them all (user report 2026-09-01). Match every single-item
            // new_items row whose targeted drop resolves to the SAME hidden
            // itemId and drop them together, mirroring what the next load
            // does. Combined "N new <kind>" rows (new_items_combined.count>1)
            // are left alone: they aggregate several items, so dropping the
            // whole row would hide still-wanted siblings — they self-heal on
            // the next load once the hidden item is excluded.
            const rowTargetsHiddenItem = (r) => {
                let mj = r && r.metrics_json;
                if (typeof mj === 'string') {
                    try { mj = JSON.parse(mj || '{}'); } catch (_) { mj = {}; }
                }
                mj = mj || {};
                const combined = mj.new_items_combined;
                if (combined && Number(combined.count) > 1) return false;
                const bd = mj.best_drop || {};
                const ref = bd.item_ref || '';
                if (!ref) return false;
                const parts = String(ref).split('.');
                const rid = parts.length === 2
                    ? String(parts[1]).toLowerCase()
                    : String(ref).toLowerCase();
                return rid === itemId;
            };
            for (const cat of Object.keys(this._results || {})) {
                if (cat !== 'new_items') continue;
                this._results[cat] = (this._results[cat] || []).filter(
                    r => String(r.id) !== resultId && !rowTargetsHiddenItem(r)
                );
            }
            this._renderResults();
            try {
                api.showSuccess(
                    `Hidden "${itemName}". To un-hide, click the eye icon next to the item in your owned items list (column 1).`
                );
            } catch (_) {}
        });

        // 2026-06-17: "Already done" button on single-completion activity
        // rows (currently just "Repair the bank"). Mirrors the hide-new-item
        // two-click confirm. On confirm we persist the completion as a custom
        // stat (same path the Custom Stats popup writes) so the next run's
        // is_unlocked() drops the activity, AND we locally remove every row
        // for that activity across all sections (XP / chests / new items) so
        // the report reflows immediately. Undo is via the Custom Stats popup.
        if (!this._alreadyDonePendingByResultId) {
            this._alreadyDonePendingByResultId = new Map();
        }
        $el.on('click.statsReport', '.stats-report-already-done-btn', (e) => {
            e.stopPropagation();
            const $btn = $(e.currentTarget);
            const statId = $btn.data('stat-id');
            const activityName = $btn.data('activity-name') || '';
            const resultId = String($btn.data('result-id') || '');
            if (!statId) return;

            const pendingMap = this._alreadyDonePendingByResultId;
            const pending = pendingMap.get(resultId);
            if (!pending) {
                // First click — arm the confirm.
                $btn.addClass('delete-confirm');
                $btn.find('.stats-report-already-done-label').text('Already done?');
                const timer = setTimeout(() => {
                    if (pendingMap.get(resultId) !== entry) return;
                    pendingMap.delete(resultId);
                    $btn.removeClass('delete-confirm');
                    $btn.find('.stats-report-already-done-label').text('Already done');
                }, 3000);
                const entry = { timer };
                pendingMap.set(resultId, entry);
                return;
            }

            // Second click within the 3s window — persist + drop rows.
            clearTimeout(pending.timer);
            pendingMap.delete(resultId);

            try {
                if (!store.state.ui.custom_stats) {
                    store.state.ui.custom_stats = {};
                }
                store.state.ui.custom_stats[statId] = true;
                store.update(`ui.custom_stats.${statId}`, true);
            } catch (_e) {
                console.warn('[StatsReportPage] already-done store.update failed:', _e);
            }

            // Drop every row for this activity across all sections so the
            // report reflows without waiting for a rerun.
            for (const cat of Object.keys(this._results || {})) {
                this._results[cat] = (this._results[cat] || []).filter(
                    r => (r.activity_name || '') !== activityName
                );
            }
            this._renderResults();
            try {
                api.showSuccess(
                    `Marked "${activityName}" as already done — removed from the goals report. To undo, open Custom Stats and turn off "Has Repaired the Bank at Wraithwater".`
                );
            } catch (_) {}
        });

        // ---- Hierarchy collapse/expand handlers ----

        // Per-category Reset button (in each section header). Scoped sibling
        // of the global Emergency reset: clears ONLY this category's saved
        // results so it recomputes fresh on the next run, leaving every
        // other category's cached results intact. stopPropagation keeps the
        // click from also toggling the section's collapse state.
        $el.on('click.statsReport', '.stats-report-section-reset-btn', async (e) => {
            e.stopPropagation();
            const $btn = $(e.currentTarget);
            const category = $btn.data('category');
            if (!category) return;
            const catLabel = (CATEGORIES.find(c => c.key === category) || {}).label || category;
            if (!confirm(`Emergency reset "${catLabel}": only reset if you believe this category's data is corrupted, because a fresh optimization can take a while. This deletes the saved goals report data for "${catLabel}" (results, stale scopes). Other categories, character data, and gear sets are not affected. Continue?`)) {
                return;
            }
            $btn.prop('disabled', true).text('Resetting...');
            try {
                const resp = await fetch('/api/stats-report/reset-category', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    credentials: 'same-origin',
                    body: JSON.stringify({ category }),
                });
                const result = await resp.json();
                if (result && result.success) {
                    api.showSuccess(`"${catLabel}" reset. Re-run it to rebuild.`);
                    // Drop just this category's in-memory rows and re-render so
                    // the section disappears until the user re-runs it. Other
                    // categories' results stay on screen.
                    if (this._results) this._results[category] = [];
                    this._renderResults();
                    // Refresh the stale badges (nav ! + per-skill chips) so the
                    // category shows as needing a run again.
                    try {
                        window.dispatchEvent(new CustomEvent('stats-report-stale-refresh'));
                    } catch (_) {}
                } else {
                    api.showError((result && result.error) || 'Category reset failed');
                }
            } catch (err) {
                console.error('[StatsReportPage] category reset failed', err);
                api.showError('Category reset failed: ' + (err && err.message ? err.message : 'network error'));
            } finally {
                $btn.prop('disabled', false).text('Reset');
            }
        });

        // Per-subcategory Reset button (in each group header: skill / chest /
        // kind / target-category / target-item). Scoped sibling of the section
        // Reset — clears ONLY this subgroup's saved results so it recomputes
        // fresh on the next run, leaving every other subgroup and category
        // intact. stopPropagation keeps the click from also toggling the
        // group's collapse. Uses the identical "Emergency reset" confirm
        // wording as the section-level Reset (per user direction).
        $el.on('click.statsReport', '.stats-report-subcat-reset-btn', async (e) => {
            e.stopPropagation();
            const $btn = $(e.currentTarget);
            const $header = $btn.closest('.stats-report-cat-header, .stats-report-skill-header');
            if (!$header.length) return;
            const category = $header.data('section');
            if (!category) return;
            const scopes = this._scopesForHeader(category, $header);
            if (!scopes.length) return;
            // Header label = the flex:1 title element (h4 for cat headers, span
            // for skill/chest/item headers), minus the arrow/meta siblings.
            const $label = $header.children().filter(
                (_i, el) => ((el.getAttribute && el.getAttribute('style')) || '').includes('flex:1')
            ).first();
            const label = ($label.text() || '').trim() || 'this subcategory';
            if (!confirm(`Emergency reset "${label}": only reset if you believe this subcategory's data is corrupted, because a fresh optimization can take a while. This deletes the saved goals report data for "${label}" (results, stale scopes). Other subcategories, character data, and gear sets are not affected. Continue?`)) {
                return;
            }
            $btn.prop('disabled', true).text('Resetting...');
            try {
                const resp = await fetch('/api/stats-report/reset-subcategory', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    credentials: 'same-origin',
                    body: JSON.stringify({ category, scopes }),
                });
                const result = await resp.json();
                if (result && result.success) {
                    api.showSuccess(`"${label}" reset. Re-run it to rebuild.`);
                    // Drop just this subgroup's in-memory rows and re-render so
                    // the subgroup disappears until re-run; sibling subgroups
                    // and other categories stay on screen.
                    if (this._results && this._results[category]) {
                        this._results[category] = this._results[category].filter(
                            r => !scopes.some(s => this._rowMatchesResetScope(category, r, s))
                        );
                    }
                    this._renderResults();
                    // Refresh stale badges (nav ! + per-skill chips) so the
                    // subgroup shows as needing a run again.
                    try {
                        window.dispatchEvent(new CustomEvent('stats-report-stale-refresh'));
                    } catch (_) {}
                } else {
                    api.showError((result && result.error) || 'Subcategory reset failed');
                }
            } catch (err) {
                console.error('[StatsReportPage] subcategory reset failed', err);
                api.showError('Subcategory reset failed: ' + (err && err.message ? err.message : 'network error'));
            } finally {
                $btn.prop('disabled', false).text('Reset');
            }
        });

        // Section header (e.g. Best XP / Best Coins) — collapse the whole
        // results card. We toggle the .open class + slideToggle the body
        // and persist the new state to localStorage so refreshes preserve
        // the user's layout choices.
        $el.on('click.statsReport', '.stats-report-section-header', (e) => {
            const $header = $(e.currentTarget);
            const $section = $header.closest('.stats-report-section');
            const sectionId = $header.data('section');
            const key = `section:${sectionId}`;
            const willOpen = !this._isExpanded(key);
            this._setExpanded(key, willOpen);
            $section.toggleClass('open', willOpen);
            const $secBody = $section.find('> .stats-report-section-body');
            // While slideToggle clips the body with overflow:hidden, any
            // sticky descendant header (cat / skill / chest) is constrained
            // inside the short clipped box and then SNAPS to its real position
            // when overflow is released at the end — the "pop" the user saw.
            // Mark the group as toggling so CSS drops those headers to
            // position:static for the duration; they flow at their final
            // position the whole time (no snap), and sticky pinning resumes
            // once the class is removed.
            $section.addClass('stats-report-toggling');
            $secBody.slideToggle(150, () => {
                $section.removeClass('stats-report-toggling');
            });
        });

        // "What to optimize" config card collapse — uses the same arrow
        // pattern as the result sections so the chevron is consistent.
        // 2026-05-21: dropped jQuery slideToggle here too. The card's
        // `.open` class is already used by other CSS rules (the chevron
        // rotation, the collapsed-padding hug, etc.) — we now also drive
        // a CSS max-height transition off it for the body. Avoids the
        // overflow:hidden jump at the end of jQuery animations.
        $el.on('click.statsReport', '.stats-report-config-header', (e) => {
            const $header = $(e.currentTarget);
            const $card = $header.closest('.stats-report-config-card');
            const which = $header.data('config-section');
            const key = `config:${which}`;
            const willOpen = !this._isExpanded(key);
            this._setExpanded(key, willOpen);
            $card.toggleClass('open', willOpen);
            // Body shows / hides via CSS rule keyed off .open — no JS
            // animation here. The body element keeps display:block at
            // all times; max-height + opacity drive the visible state.
        });

        // Side-collapse strip — colored 9px bar pinned to the left edge of
        // each cat-group / skill-group. Mirrors the crafting tree's
        // .tree-node-side-collapse: clicking the bar toggles the same
        // collapse as the header. The bar itself glows on hover (CSS-only).
        // We synthesize a click on the matching header so all the existing
        // header-click logic runs unchanged (state persistence + animation).
        $el.on('click.statsReport', '.stats-report-side-collapse', (e) => {
            e.stopPropagation();
            const $strip = $(e.currentTarget);
            const target = $strip.data('target'); // 'cat-group' or 'skill-group'
            const $group = $strip.closest(target === 'cat-group'
                ? '.stats-report-cat-group' : '.stats-report-skill-group');
            const headerSel = target === 'cat-group'
                ? '.stats-report-cat-header' : '.stats-report-skill-header';
            $group.find(`> ${headerSel}`).first().trigger('click.statsReport');
        });

        // Category-group header (Gathering / Artisan / Utility)
        $el.on('click.statsReport', '.stats-report-cat-header', (e) => {
            const $header = $(e.currentTarget);
            const $group = $header.closest('.stats-report-cat-group');
            const sectionId = $header.data('section');
            const catGroup = $header.data('cat-group');
            const key = `category:${sectionId}:${catGroup}`;
            const willOpen = !this._isExpanded(key);
            this._setExpanded(key, willOpen);
            $group.toggleClass('open', willOpen);
            $group.addClass('stats-report-toggling');
            $group.find('> .stats-report-cat-body').slideToggle(150, () => {
                $group.removeClass('stats-report-toggling');
            });
        });

        // Skill / Chest header — second-level grouping inside a category.
        $el.on('click.statsReport', '.stats-report-skill-header', (e) => {
            const $header = $(e.currentTarget);
            const $group = $header.closest('.stats-report-skill-group');
            const sectionId = $header.data('section');
            const skillName = $header.data('skill-group');
            const chestName = $header.data('chest-group');
            const subKey = skillName ? `skill:${sectionId}:${skillName}`
                                     : `chest:${sectionId}:${chestName}`;
            const willOpen = !this._isExpanded(subKey);
            this._setExpanded(subKey, willOpen);
            $group.toggleClass('open', willOpen);
            const $skBody = $group.find('> .stats-report-skill-body');
            $group.addClass('stats-report-toggling');
            $skBody.slideToggle(150, () => {
                $group.removeClass('stats-report-toggling');
            });
        });

        // "Show more" / "Show less" — reveals the 2nd–Nth ranked rows
        // within a skill or chest group. State is in-memory only (per-session)
        // since the user might want fresh-default behavior on a new run.
        // Arrow rotation is CSS-driven (.open class) so no innerHTML swap;
        // only the label text changes — keeps the chevron animation smooth.
        $el.on('click.statsReport', '.stats-report-show-more-btn', (e) => {
            e.stopPropagation();
            const $btn = $(e.currentTarget);
            const sectionId = $btn.data('section');
            const skillName = $btn.data('skill-group');
            const chestName = $btn.data('chest-group');
            const subKey = `${sectionId}::${skillName || chestName}`;
            const willExpand = !this._showMoreExpanded.has(subKey);
            if (willExpand) this._showMoreExpanded.add(subKey);
            else this._showMoreExpanded.delete(subKey);
            this._persistShowMore();
            const $extras = $btn.closest('.stats-report-skill-body, .stats-report-cat-body')
                .find(`.stats-report-skill-extras[data-section="${sectionId}"][data-${skillName ? 'skill' : 'chest'}-group="${skillName || chestName}"]`);
            $extras.slideToggle(150);
            $btn.toggleClass('open', willExpand);
            // Update label text only (arrow stays put — CSS rotates it).
            const restCount = $extras.children().length;
            $btn.find('.stats-report-show-more-label').text(
                willExpand ? 'Show fewer' : `Show ${restCount} more`
            );
        });
    }

    _updateOptimizeButtonState() {
        const $btn = this._$el.find('#stats-report-optimize-btn');
        const $msg = this._$el.find('#stats-report-no-cat-msg');
        if (this._selectedCategories.size === 0) {
            $btn.prop('disabled', true);
            // Opened from Job Board / Trading forces categories, so the "select a
            // category" hint just confuses — hide it for those entries.
            if (this._externalEntry) $msg.hide(); else $msg.show();
        } else {
            $btn.prop('disabled', false);
            $msg.hide();
        }
    }

    /**
     * 2026-06-02 (jwbail): swap the Optimize All button's icon + label
     * to the rotating hourglass while a run is in progress, mirroring
     * the column-2 / crafting-tree optimize buttons. Idempotent — safe
     * to call from poll updates without thrashing the DOM.
     */
    _updateOptimizeButtonRunningState() {
        const $btn = this._$el.find('#stats-report-optimize-btn');
        if (!$btn.length) return;
        const running = !!this._isRunning;
        if (running === !!$btn.data('rendered-running')) return;
        $btn.data('rendered-running', running);
        // 2026-06-02 (jwbail): mirror the running state onto the
        // Cancel button — visible only while a run is in progress.
        // If the user navigates away and back during a run, the
        // status poll re-flips _isRunning=true and this re-shows
        // the button. Reset confirm-armed state so a stale "Cancel?"
        // label from a previous run doesn't carry over.
        const $cancelBtn = this._$el.find('#stats-report-cancel-btn');
        if ($cancelBtn.length) {
            // Always reset to the idle "Cancel" label whenever the
            // running state transitions — the click handler restores
            // it on a 3s timer, but a state flip should immediately
            // win.
            const cancelTimer = $cancelBtn.data('confirm-timer');
            if (cancelTimer) clearTimeout(cancelTimer);
            $cancelBtn.data('confirm-armed', false);
            $cancelBtn.data('confirm-timer', null);
            $cancelBtn.removeClass('confirm-pending');
            $cancelBtn.text('Cancel');
            $cancelBtn.prop('disabled', false);
            if (running) {
                $cancelBtn.show();
            } else {
                $cancelBtn.hide();
            }
        }
        if (running) {
            $btn.html(`
                <span class="spinner" style="display:inline-block;margin-right:6px">⏳</span>
                Optimizing…
            `);
            $btn.prop('disabled', true);
        } else {
            $btn.html(`
                <svg width="16" height="16" viewBox="0 0 24 24" fill="currentColor" style="vertical-align:middle;margin-right:6px">
                    <path d="M17.65 6.35A7.958 7.958 0 0 0 12 4c-4.42 0-7.99 3.58-7.99 8s3.57 8 7.99 8c3.73 0 6.84-2.55 7.73-6h-2.08A5.99 5.99 0 0 1 12 18c-3.31 0-6-2.69-6-6s2.69-6 6-6c1.66 0 3.14.69 4.22 1.78L13 11h7V4l-2.35 2.35z"/>
                </svg>
                Optimize Selected
            `);
            // Re-evaluate disabled state from selected-categories count.
            this._updateOptimizeButtonState();
        }
    }

    // ========================================================================
    // PUSH NOTIFICATION AFFORDANCE (banner vs checkbox)
    // ========================================================================

    /**
     * 2026-06-02 (jwbail): mirrors the bug-report "Enable Notifications"
     * block. When push isn't granted yet and the user hasn't dismissed,
     * we render an inline banner with an Enable button + description;
     * otherwise we either render the regular "Push notification when
     * done" checkbox (if granted) or hide the whole row (if dismissed
     * / unsupported / iOS non-PWA). User-reported pain: a checkbox the
     * user can't actually use because push isn't enabled is confusing.
     */
    _renderPushNotifySection() {
        const supported = this._pushSupported();
        const iosNonPwa = this._isIosNonPwa();
        const dismissed = this._isPushNotifyDismissed();
        const permission = (typeof Notification !== 'undefined')
            ? Notification.permission : 'denied';

        // Hidden entirely: no support, iOS non-PWA, dismissed, or denied.
        if (!supported || iosNonPwa || dismissed || permission === 'denied') {
            return '';
        }

        if (permission === 'granted') {
            // Granted — the "Notify when done" chip in the options panel handles
            // this now (no banner, no separate checkbox row).
            return '';
        }

        // permission === 'default' (or anything else not handled above):
        // banner with Enable button + permanent dismiss X.
        return `
            <div class="stats-report-notify-banner" id="stats-report-notify-banner"
                 style="position:relative;display:flex;flex-direction:column;gap:8px;padding:12px 36px 12px 14px;margin-bottom:10px;border:1px solid var(--border-color, #444);border-radius:6px;background:var(--bg-secondary, #1f2530)">
                <button type="button" class="stats-report-notify-dismiss" id="stats-report-notify-dismiss"
                        aria-label="Dismiss notifications prompt"
                        title="Don't show this again"
                        style="position:absolute;top:6px;right:8px;width:22px;height:22px;line-height:1;font-size: max(var(--min-text, 5px), calc(18px * var(--text-scale, 1)));background:transparent;border:none;color:var(--text-muted,#888);cursor:pointer;padding:0">&times;</button>
                <p style="margin:0;font-size:0.95em;color:var(--text-primary)"><strong>Get a notification when your goals report finishes.</strong></p>
                <button type="button" class="button button-primary" id="stats-report-enable-notifications"
                        style="align-self:flex-start;font-size:0.95em">
                    🔔 Enable Notifications
                </button>
                <p style="margin:0;font-size:0.85em;color:var(--text-muted,#888)">These options are under Settings &rsaquo; Personalization and can be turned off at any time.</p>
            </div>
        `;
    }

    _pushSupported() {
        try {
            return 'serviceWorker' in navigator && 'PushManager' in window;
        } catch (_) {
            return false;
        }
    }

    /** True once the user has granted push permission (drives whether the
     *  "Notify when done" chip is shown in the options panel). */
    _pushNotifyGranted() {
        try { return typeof Notification !== 'undefined' && Notification.permission === 'granted'; }
        catch (_) { return false; }
    }

    _isIosNonPwa() {
        try {
            const ua = navigator.userAgent || '';
            const isIos = /iPad|iPhone|iPod/.test(ua) && !window.MSStream;
            const isPwa = window.navigator.standalone === true
                || window.matchMedia('(display-mode: standalone)').matches;
            return isIos && !isPwa;
        } catch (_) { return false; }
    }

    _isPushNotifyDismissed() {
        try {
            if (window.store?.state?.ui?.goalsReportNotifyDismissed) return true;
        } catch (_) { /* noop */ }
        try {
            return localStorage.getItem('goalsReportNotifyDismissed') === '1';
        } catch (_) {
            return false;
        }
    }

    _persistPushNotifyDismissed() {
        try { localStorage.setItem('goalsReportNotifyDismissed', '1'); } catch (_) {}
        try { window.store.state.ui.goalsReportNotifyDismissed = true; } catch (_) {}
        try {
            const uuid = window.store?.state?.session?.uuid;
            if (uuid && window.api?.updateConfig) {
                window.api.updateConfig(uuid, 'ui.goalsReportNotifyDismissed', true);
            }
        } catch (_) {}
    }

    /**
     * Click handler for the Enable Notifications button. Reuses the
     * settings modal's push init flow so prefs/subscription stay
     * consistent with the Personalization tab.
     */
    async _handleEnableNotificationsClick() {
        const $btn = this._$el.find('#stats-report-enable-notifications');
        $btn.prop('disabled', true).text('Setting up notifications…');
        try {
            if (window.settingsModal && typeof window.settingsModal._initPushNotifications === 'function') {
                window.settingsModal._pushPermission = 'granted';
                await window.settingsModal._initPushNotifications();
            } else {
                const permission = await Notification.requestPermission();
                if (permission !== 'granted') {
                    // Re-render to reflect denied state.
                    this._refreshPushNotifySection();
                    return;
                }
            }
        } catch (err) {
            console.error('[StatsReportPage] Failed to enable notifications:', err);
        }
        this._refreshPushNotifySection();
    }

    /**
     * Re-render the push notify section in place (without nuking the
     * rest of the page). Called after Enable / Dismiss clicks.
     */
    _refreshPushNotifySection() {
        if (!this._$el || !this._$el.find) return;
        const $row = this._$el.find('.stats-report-action-row');
        if (!$row.length) return;
        // Remove any existing banner, then re-inject if still applicable
        // (banner shows only while push is supported, un-dismissed, and not yet
        // granted/denied).
        this._$el.find('#stats-report-notify-banner').remove();
        const html = this._renderPushNotifySection();
        if (html) $row.prepend(html);
        // Rebuild + re-mount the options panel so the "Notify when done" chip
        // appears (or disappears) in step with the push-granted state.
        this._reportPanel = null;
        this._mountReportPanel();
        this._mountTargetItemsPanel();
    }

    // ========================================================================
    // RUN MANAGEMENT
    // ========================================================================

    /**
     * 2026-10-27 (jwbail): "Find Best Source" entry point, called from the
     * owned-items list / item popup (item-row.js) for an activity-sourced
     * material. Opens the goals report overlay (if not already open) and kicks
     * a run scoped to a SINGLE target item, so the report computes only that
     * one material's best activity source instead of the full grind.
     *
     * `itemName` is the display name (e.g. "Oak logs"); the backend scopes
     * build_target_items_jobs by normalize_item_id(itemName) — mirrored here by
     * _normalizeItemId so the leaf slug matches exactly.
     */
    async runForTargetItem(itemName) {
        this._externalEntry = true;   // opened from Job Board / Trading
        const slug = this._normalizeItemId(itemName);
        if (!slug) return;
        // Open the report overlay if it isn't already the active hash. The
        // hash-change handler shows the page and runs onNavigatedTo().
        if (window.location.hash !== '#goals-report') {
            window.location.hash = '#goals-report';
            // Let the hash handler paint the page before we touch its DOM.
            await new Promise((r) => setTimeout(r, 80));
        }
        // Don't stack a second run on top of an in-progress one.
        if (this._isRunning) {
            try { api.showError('A run is already in progress — let it finish, then Find Best Source again.'); } catch (_) {}
            return;
        }
        this._scopedTargetItemName = itemName;
        this._scopedChestName = null;
        // Make target_items the only visible/active section for this scoped run
        // and surface which item we're finding a source for.
        try {
            const $summary = this._$el.find('#stats-report-run-summary');
            if ($summary.length) $summary.show().text(`Finding best source for: ${itemName}…`);
        } catch (_) { /* non-fatal */ }
        await this._startRun({ targetItemSlug: slug, targetItemName: itemName });
        this._scrollToTopProgress();
    }

    // "Find source" for a chest goal item — runs ONLY the Best Chest Farming
    // for Activities report, scoped to this one chest.
    async runForChest(chestName) {
        this._externalEntry = true;
        if (!chestName) return;
        if (window.location.hash !== '#goals-report') {
            window.location.hash = '#goals-report';
            await new Promise((r) => setTimeout(r, 80));
        }
        if (this._isRunning) {
            try { api.showError('A run is already in progress — let it finish, then try again.'); } catch (_) {}
            return;
        }
        try {
            const $summary = this._$el.find('#stats-report-run-summary');
            if ($summary.length) $summary.show().text(`Finding best chest farming for: ${chestName}…`);
        } catch (_) { /* non-fatal */ }
        this._scopedChestName = chestName;
        this._scopedTargetItemName = null;
        await this._startRun({ chestScopeName: chestName });
        this._scrollToTopProgress();
    }

    // "Find and rerun steps for you" — run every stale / newly-unlocked scope
    // (the standard stale run), which refreshes the job items that need it.
    async runAllStale(runOpts = {}) {
        this._externalEntry = true;
        if (window.location.hash !== '#goals-report') {
            window.location.hash = '#goals-report';
            await new Promise((r) => setTimeout(r, 80));
        }
        if (this._isRunning) {
            try { api.showError('A run is already in progress — let it finish, then try again.'); } catch (_) {}
            return;
        }
        this._scopedTargetItemName = null;
        this._scopedChestName = null;
        await this._startRun(runOpts || {});
        this._scrollToTopProgress();
    }

    /**
     * JS mirror of util/stats_report/normalize.normalize_item_id. Turns a
     * display name ("Oak logs", "Adventurer's enamel pin", "99-year-old wine")
     * into its canonical snake_case leaf id. MUST stay byte-identical to the
     * Python transform — the backend scopes jobs on that exact slug.
     */
    _normalizeItemId(name) {
        if (!name) return '';
        let s = String(name).toLowerCase();
        s = s.replace(/['\u2019]/g, '');      // drop straight + curly apostrophes
        s = s.replace(/[ \-/]/g, '_');        // space / hyphen / slash -> underscore
        while (s.indexOf('__') !== -1) s = s.split('__').join('_');  // collapse repeats
        return s.replace(/^_+|_+$/g, '');      // strip leading/trailing underscores
    }

    // Clear the report's own search filters (Steps-per-Recipe + Target Items)
    // before a deep-link reveal — a stale query filters the section and hides
    // the very row we're revealing ("clicked a job-board number, landed on the
    // report, but the row was filtered out"). Clears state + the live inputs and
    // re-applies the (now empty) FC filter so the stored layout is restored.
    _clearReportSearches() {
        try {
            this._fcSearchQuery = '';
            this._tiSearchQuery = '';
            this._xpSearchQuery = '';
            const root = this._$el && this._$el[0];
            if (root) {
                const fc = root.querySelector('#stats-report-fc-search-input');
                if (fc) fc.value = '';
                const xp = root.querySelector('#stats-report-xp-search-input');
                if (xp) xp.value = '';
                const ti = root.querySelector('#stats-report-target-items-search-input');
                if (ti) ti.value = '';
            }
            try { this._applyFastestCraftSearch(); } catch (_) { /* non-fatal */ }
            try { if (typeof this._xpApplySearch === 'function') this._xpApplySearch(); } catch (_) { /* non-fatal */ }
        } catch (_) { /* non-fatal */ }
    }

    // Navigate to an item/chest in the report WITHOUT running anything (used
    // when the Job Board "Steps for you" number is already fresh).
    async revealReportItem(name, isChest) {
        this._externalEntry = true;
        if (!name) return;
        this._clearReportSearches();   // a stale search filter would hide the row
        this._revealStartTs = Date.now();
        console.log('[reveal] revealReportItem ENTER name=' + name + ' isChest=' + !!isChest
            + ' pageOpen=' + this._isPageOpen + ' rendered=' + this._hasRendered
            + ' cacheReady=' + this._activitiesCacheReady + ' t=' + this._revealStartTs);
        // cat is a HINT, not a hard filter: the finder searches this section
        // first, then falls back to every other section (see _revealInSection).
        const cat = isChest ? 'chests' : 'target_items';
        // A self-retrying "pending reveal": the page finishes rendering in
        // several async stages (first-open render, activities-cache re-render,
        // results-data load), and any of them can rebuild the DOM and collapse
        // what we expanded. So we keep re-asserting the expand+scroll until the
        // item row actually exists AND survives a few trailing renders — rather
        // than guessing a single moment. Also handles "report not loaded yet":
        // it keeps trying until the data renders the row, then scrolls.
        this._pendingReveal = { cat, name, deadline: Date.now() + 15000, hits: 0, stable: 0, lastOff: undefined };
        this._suppressScrollRestore = true;   // this reveal owns the scroll until it settles
        console.log('[reveal] start name=' + name + ' cat=' + cat + ' pageOpen=' + this._isPageOpen + ' rendered=' + this._hasRendered + ' cacheReady=' + this._activitiesCacheReady);
        if (window.location.hash !== '#goals-report') {
            window.location.hash = '#goals-report';
        }
        // The Job Board only shows a clickable "Steps for you" link when the
        // goals report already has a STORED result for this item — but on a
        // re-warm navigation the stats-report page reuses its old DOM and does
        // NOT reload/re-render results, so #stats-report-results can be empty
        // (zero .stats-report-section elements). Then the reveal loop searches
        // an empty DOM for 15s and "nothing happens". Ensure results are loaded
        // + rendered so there's actually a row to find. Fire-and-forget: the
        // 150ms retry loop picks the row up as soon as the render lands.
        this._ensureResultsForReveal();
        this._runPendingReveal();
    }

    // Job Board "Find" for a CRAFT goal — solve + store Steps-per-Recipe for
    // this ONE craft (all qualities/variants, plus its crafted intermediates)
    // via the single-craft endpoint. Compute-only: does NOT navigate. The caller
    // (job board) reloads its FC map and re-renders so the number appears in the
    // steps cell; the user then clicks the number to open the report.
    // Returns true on success. Dedups concurrent solves of the same ref.
    async runForCraft(ref) {
        this._externalEntry = true;
        if (!ref) return false;
        if (!this._fcSolvingRefs) this._fcSolvingRefs = new Set();
        if (this._fcSolvingRefs.has(ref)) return false;
        this._fcSolvingRefs.add(ref);
        // Solve-one is the foreground action when Find is clicked, so ALWAYS
        // give it a fresh elapsed baseline. The earlier guard (skip reset while
        // a run flag is set) misfired when _localRunActive / _isRunning was left
        // stuck true by an un-finalized local run, so the timer read a stale
        // this._startedAt and showed a bogus "69m 0s elapsed". Reset
        // unconditionally — a genuinely-live full run re-sets _startedAt from its
        // own status on the next poll, so this is safe. Remember whether a run
        // was active so the finally only tears the card/timer down when nothing
        // else owns it.
        const _fullRunActive = !!(this._isRunning || this._localRunActive);
        // Solve-one uses its OWN elapsed baseline (_fcSolveStartedAt) that
        // _loadInitialStatus / _pollProgress NEVER touch. Sharing this._startedAt
        // let a background or stuck run's started_at (e.g. 89m ago) re-stamp over
        // the Find baseline on the next status poll, so the card read "89m
        // elapsed". Leave this._startedAt alone; _updateElapsedDisplay +
        // _updateProgressBar prefer _fcSolveStartedAt while a Find is in flight.
        this._fcSolveStartedAt = new Date().toISOString();
        if (!_fullRunActive) { this._completedJobs = 0; this._totalJobs = 0; }
        // Show the report's progress card so the single-craft solve isn't silent
        // ("no way to tell that's what it's doing"). It's a blocking server call,
        // so the bar is indeterminate (no N/M) and there's no cancel.
        try {
            this._showProgressSection();
            const $h = this._$el.find('#stats-report-progress h3'); if ($h.length) $h.text('Optimizing this craft…');
            const $lbl = this._$el.find('#stats-report-progress-label'); if ($lbl.length) $lbl.text('Solving…');
            const $eta = this._$el.find('#stats-report-eta'); if ($eta.length) $eta.text('');
            this._startElapsedTimer();
            this._scrollToTopProgress();
        } catch (_) { /* non-fatal */ }
        try {
            // Send the SAME pet/consumable + consumable-option selections the
            // normal run threads onto ui_config, so solve-one optimizes
            // identically (pets, consumables, fine) — not a pet/consumable-free
            // solve. Mirrors the run payload + local-compute's _fcUi overlay.
            const resp = await fetch('/api/fastest-craft/solve-one', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    item_ref: ref,
                    include_pets: this._includePets,
                    include_consumables: this._includeConsumables,
                    use_pet_ability: this._usePetAbility,
                    include_fine_consumables: this._includeFineConsumables !== false,
                    consumable_min_owned_enabled: !!this._consumableMinOwnedEnabled,
                    consumable_min_owned: Number.isFinite(this._consumableMinOwned) ? this._consumableMinOwned : 5,
                    consumable_min_owned_operator: (this._consumableMinOwnedOperator === 'lte') ? 'lte' : 'lt',
                    consumable_use_hidden: !!this._consumableUseHidden,
                    use_fine_inputs: !!this._useFineInputs,
                    include_fine: this._includeFine,
                }),
            }).then((r) => (r.ok ? r.json() : null));
            if (!resp || !resp.ok) {
                try { api.showError('Could not compute steps for this craft — try again.'); } catch (_) {}
                return false;
            }
            // Pull the freshly-stored rows into the goals-report FC section too,
            // so opening the report (via the number link) finds the row.
            try { await this._loadFastestCraftResults(['fastest_craft']); } catch (_) {}
            // solve-one also GENERATES the craft's chest leaves (Best Chest
            // Farming, e.g. the Woodcutting chest a Hydrilium log splitter needs)
            // and its gather sub-leaves (Fastest Target Item Activities). Those
            // land in the stored stats-report results, NOT the FC results, so
            // _loadFastestCraftResults above doesn't surface them — they only
            // appeared after a full page reload. Merge just those sections from
            // the stored results and re-render so they show up IMMEDIATELY,
            // without clobbering any other category already in _results.
            try {
                const uuid = store.state.session?.uuid;
                const rr = await api.getStatsReportResults(uuid);
                if (rr && rr.success && rr.results) {
                    this._results = this._results || {};
                    ['chests', 'chests_recipes', 'target_items'].forEach((k) => {
                        if (rr.results[k] !== undefined) this._results[k] = rr.results[k];
                    });
                    if (this._isPageOpen) { try { this._renderResults(); } catch (_) {} }
                }
            } catch (_) { /* non-fatal — a reload still shows them */ }
            return true;
        } catch (e) {
            console.warn('[StatsReportPage] runForCraft failed:', (e && e.message) || e);
            try { api.showError('Could not compute steps for this craft — try again.'); } catch (_) {}
            return false;
        } finally {
            this._fcSolvingRefs.delete(ref);
            // Release the solve-one baseline so the elapsed reverts to any
            // background run's (or stops when nothing owns it).
            this._fcSolveStartedAt = null;
            // Tear down the card + timer only when nothing else owns the
            // progress UI (no full run was active at start and none is now).
            // _hideProgressSection only hides; it doesn't clear the interval, so
            // stop the timer explicitly.
            if (!_fullRunActive && !this._isRunning && !this._localRunActive) {
                try { this._stopElapsedTimer(); } catch (_) {}
                try { this._hideProgressSection(); } catch (_) {}
            }
        }
    }

    // Open the goals report and reveal a Steps-per-Recipe row at a specific
    // quality (the Job Board craft "steps for you" number / Alt link). Sets the
    // row's quality pill, ensures the FC section is loaded + rendered, expands
    // it, and scrolls the row into view (retrying while the report reflows).
    async revealFastestCraftItem(ref, quality) {
        this._externalEntry = true;
        if (!ref) return;
        this._clearReportSearches();   // a stale search filter would hide the row
        this._revealStartTs = Date.now();
        console.log('[reveal] revealFastestCraftItem ENTER ref=' + ref + ' q=' + (quality || 'Normal')
            + ' pageOpen=' + this._isPageOpen + ' rendered=' + this._hasRendered
            + ' cacheReady=' + this._activitiesCacheReady + ' t=' + this._revealStartTs);
        const q = quality || 'Normal';
        if (!this._fcRowQuality) this._fcRowQuality = {};
        this._fcRowQuality[ref] = q;
        this._saveFcRowQuality();
        if (window.location.hash !== '#goals-report') {
            window.location.hash = '#goals-report';
            await new Promise((r) => setTimeout(r, 80));
        }
        // Scroll to the row RIGHT AWAY from the DOM that's already there — do NOT
        // block the scroll on a network reload. On a re-warm nav the FC section
        // is already rendered with this row, so waiting on _loadFastestCraftResults
        // was the ~5s "takes forever to even start scrolling" delay. The reload
        // only matters when the row is missing; run it in the background and
        // re-assert the reveal once it lands.
        this._suppressScrollRestore = true;
        this._pendingFcReveal = { ref, deadline: Date.now() + 15000, lastOff: undefined, stable: 0, hits: 0 };
        this._runPendingFcReveal();
        this._loadFastestCraftResults(['fastest_craft']).then(() => {
            if (this._isPageOpen) { try { this._renderResults(); } catch (_) {} }
            // If the first pass already settled (scroll released), the background
            // re-render just rebuilt the DOM — re-assert the scroll onto the fresh
            // row so it doesn't drift.
            if (!this._pendingFcReveal) {
                this._suppressScrollRestore = true;
                this._pendingFcReveal = { ref, deadline: Date.now() + 8000, lastOff: undefined, stable: 0, hits: 0 };
                this._runPendingFcReveal();
            }
        }).catch(() => {});
    }

    // The FC result row DOM element for a ref, scoped to the Steps-per-Recipe
    // section (target-item rows also carry data-item-ref, so never search globally).
    _fcRowEl(ref) {
        const root = this._$el && this._$el[0];
        if (!root || !ref) return null;
        const sec = root.querySelector('.stats-report-section[data-section="fastest_craft"]');
        if (!sec) return null;
        const rows = sec.querySelectorAll('.stats-report-result-row[data-item-ref]');
        for (const r of rows) {
            if (r.getAttribute('data-item-ref') === ref) return r;
        }
        return null;
    }

    // Self-retrying scroll to an FC row (mirrors _runPendingReveal): the report
    // reflows for a couple seconds after open, so MEASURE until the row holds
    // the same spot, then scroll ONCE and release the scroll lock.
    _runPendingFcReveal() {
        if (this._pendingFcRevealTimer) { clearTimeout(this._pendingFcRevealTimer); this._pendingFcRevealTimer = null; }
        const pr = this._pendingFcReveal;
        if (!pr) return;
        const done = () => { this._pendingFcReveal = null; this._suppressScrollRestore = false; };
        if (Date.now() > pr.deadline) {
            try { const el = this._fcRowEl(pr.ref); if (el) el.scrollIntoView({ behavior: 'smooth', block: 'center' }); } catch (_) {}
            return done();
        }
        if (this._isPageOpen && this._hasRendered) {
            const el = this._fcRowEl(pr.ref);
            if (el) {
                // Persist + open the row's whole path (section + its cat/skill
                // group), not just the section, so the background FC reload's
                // re-render keeps the recipe open instead of re-collapsing it
                // ("expands, then 5s later collapses").
                try { const sec = el.closest('.stats-report-section'); if (sec) this._expandRevealPath(sec, el); } catch (_) {}
                const off = Math.round(el.getBoundingClientRect().top);
                const moved = (pr.lastOff === undefined) || (Math.abs(off - pr.lastOff) > 2);
                pr.stable = moved ? 0 : (pr.stable + 1);
                pr.lastOff = off; pr.hits += 1;
                console.log('[reveal] fc tick ref=' + pr.ref + ' off=' + off + ' moved=' + moved + ' stable=' + pr.stable + ' hits=' + pr.hits);
                if (pr.stable >= 3) {
                    this._scrollRevealTarget(el);
                    const _el = this._revealStartTs ? (Date.now() - this._revealStartTs) : -1;
                    console.log('[reveal] fc settled -> scrolled ref=' + pr.ref + ' off=' + off + ' elapsed=' + _el + 'ms hits=' + pr.hits);
                    return done();
                }
            }
        } else {
            console.log('[reveal] fc tick waiting-for-page isOpen=' + this._isPageOpen + ' rendered=' + this._hasRendered);
        }
        this._pendingFcRevealTimer = setTimeout(() => this._runPendingFcReveal(), 150);
    }

    // Make sure the goals-report result sections are in the DOM before/while a
    // reveal searches for a row. No-op when sections already exist. If results
    // are held in memory, just (re)render; otherwise fetch the session's stored
    // results and render. Best-effort and non-fatal.
    async _ensureResultsForReveal() {
        try {
            const root = this._$el && this._$el[0];
            if (root && root.querySelector('.stats-report-section')) return; // already rendered
            if (this._results && Object.keys(this._results).length) {
                if (this._isPageOpen) this._renderResults();
                if (root && root.querySelector('.stats-report-section')) return;
            }
            const uuid = store && store.state && store.state.session && store.state.session.uuid;
            if (!uuid) return;
            const resp = await api.getStatsReportResults(uuid);
            if (resp && resp.success && resp.results) {
                this._results = resp.results;
                if (this._isPageOpen) this._renderResults();
                console.log('[reveal] ensured results rendered sections=' + ((root && root.querySelectorAll('.stats-report-section').length) || 0));
            }
        } catch (e) {
            console.warn('[reveal] _ensureResultsForReveal failed:', (e && (e.stack || e.message)) || e);
        }
    }

    _runPendingReveal() {
        if (this._pendingRevealTimer) { clearTimeout(this._pendingRevealTimer); this._pendingRevealTimer = null; }
        const pr = this._pendingReveal;
        if (!pr) return;
        if (Date.now() > pr.deadline) {
            // Never settled in time — do one best-effort scroll to wherever the
            // row is now, rather than leaving the user mid-report.
            try { const ok = this._revealInSection(pr.cat, pr.name, false); if (ok && this._lastRevealEl) this._scrollRevealTarget(this._lastRevealEl); } catch (_) {}
            const _eld = this._revealStartTs ? (Date.now() - this._revealStartTs) : -1;
            console.log('[reveal] deadline reached, final-scroll name=' + pr.name + ' hits=' + pr.hits + ' elapsed=' + _eld + 'ms');
            this._pendingReveal = null; this._suppressScrollRestore = false; return;
        }
        if (this._isPageOpen && this._hasRendered) {
            try { this._setExpanded(`section:${pr.cat}`, true); } catch (_) {}
            // Expand + locate the row, but DON'T scroll yet. The results DOM
            // keeps re-rendering for a couple seconds after open, which swings
            // the row's position by thousands of px. Scrolling on every swing
            // is exactly the "jump up and down". So we only MEASURE here, and
            // scroll ONCE after the position stops moving.
            const found = this._revealInSection(pr.cat, pr.name, false);
            const el = this._lastRevealEl;
            if (found && el) {
                const off = Math.round(el.getBoundingClientRect().top);
                const moved = (pr.lastOff === undefined) || (Math.abs(off - pr.lastOff) > 2);
                pr.stable = moved ? 0 : (pr.stable + 1);
                pr.lastOff = off;
                pr.hits += 1;
                console.log('[reveal] tick name=' + pr.name + ' off=' + off + ' moved=' + moved + ' cacheReady=' + this._activitiesCacheReady + ' stable=' + pr.stable + ' hits=' + pr.hits);
                // Row has held the same spot for ~450ms AND results are built:
                // the reflow is done. One smooth scroll, then release.
                if (pr.stable >= 3 && this._activitiesCacheReady) {
                    this._scrollRevealTarget(el);
                    const _el = this._revealStartTs ? (Date.now() - this._revealStartTs) : -1;
                    console.log('[reveal] settled -> scrolled & staying name=' + pr.name + ' off=' + off
                        + ' elapsed=' + _el + 'ms hits=' + pr.hits);
                    this._pendingReveal = null; this._suppressScrollRestore = false; return;
                }
            } else {
                console.log('[reveal] tick name=' + pr.name + ' row-not-rendered-yet');
                // If no result sections are in the DOM, the results aren't
                // rendered yet (re-warm nav reused an empty DOM). Re-assert the
                // load+render, throttled to ~1s, so we recover once the page has
                // finished opening (the up-front call may have run before
                // _isPageOpen flipped true).
                const root = this._$el && this._$el[0];
                if (root && !root.querySelector('.stats-report-section')) {
                    const now = Date.now();
                    if (!pr.lastEnsure || (now - pr.lastEnsure) > 1000) {
                        pr.lastEnsure = now;
                        this._ensureResultsForReveal();
                    }
                }
            }
        } else {
            console.log('[reveal] tick waiting-for-page isOpen=' + this._isPageOpen + ' rendered=' + this._hasRendered);
        }
        this._pendingRevealTimer = setTimeout(() => this._runPendingReveal(), 150);
    }

    // Scroll-invariant absolute top of an element: sum of offsetTop up the
    // offsetParent chain. Unlike getBoundingClientRect().top it does NOT change
    // when the page/container scrolls, so comparing it tick-to-tick detects
    // genuine relayout only — not our own scrollIntoView.
    _absTop(el) {
        let y = 0, n = el;
        while (n) { y += (n.offsetTop || 0); n = n.offsetParent; }
        return Math.round(y);
    }

    // One authoritative scroll to the settled row, then re-assert it twice over
    // ~500ms to beat any final reflow / saved-scroll restore, then release
    // scroll ownership. Keeping _suppressScrollRestore true across the grace
    // window is what stops the post-settle re-render from stealing the scroll.
    _finalizeReveal(el, name) {
        this._pendingReveal = null;
        if (this._pendingRevealTimer) { clearTimeout(this._pendingRevealTimer); this._pendingRevealTimer = null; }
        const doScroll = () => { try { this._scrollRevealTarget(el); } catch (_) {} };
        doScroll();
        console.log('[reveal] settled -> scrolled name=' + name);
        setTimeout(doScroll, 220);
        setTimeout(() => {
            doScroll();
            this._suppressScrollRestore = false;
            console.log('[reveal] released name=' + name);
        }, 500);
    }

    // On a scoped Find / Rerun, jump to the TOP so the progress bar is in view
    // while it computes; _scrollToScopedResult hops down to the result after
    // the run finalizes. Setting _savedScrollTop=0 defeats onNavigatedTo's
    // saved-scroll restore (which otherwise lands back on a prior item).
    _scrollToTopProgress() {
        this._savedScrollTop = 0;
        const doScroll = () => {
            if (!this._isPageOpen) return;
            if (window.innerWidth <= 768) { window.scrollTo(0, 0); }
            else if (this._$el && this._$el[0]) {
                this._$el[0].scrollTop = 0;
                const $inner = this._$el.find('.stats-report-container, .stats-report-page');
                if ($inner.length) $inner[0].scrollTop = 0;
            }
            const prog = this._$el && this._$el.find('#stats-report-progress')[0];
            if (prog && prog.scrollIntoView) prog.scrollIntoView({ behavior: 'smooth', block: 'start' });
        };
        requestAnimationFrame(() => requestAnimationFrame(doScroll));
    }

    // Expand the section + its nested groups and scroll to the named row.
    // Returns true only when the SPECIFIC item/chest row was found (so the
    // caller's retry loop knows when the results have actually rendered).
    // Scroll a revealed element into view. A GROUP target (a chest / skill /
    // cat group — e.g. the foraging chest a chest-sourced item reveals to) is
    // TOP-aligned just below the sticky page + section headers; centering a
    // tall group showed its bottom (report: "scrolled to foraging chest but to
    // the very bottom instead of the top"). A single leaf row still centers.
    _scrollRevealTarget(el) {
        if (!el || !el.scrollIntoView) return;
        const isGroup = el.classList && (
            el.classList.contains('stats-report-section')
            || el.classList.contains('stats-report-skill-group')
            || el.classList.contains('stats-report-cat-group')
            || (el.hasAttribute && el.hasAttribute('data-chest-group')));
        try {
            if (isGroup) {
                el.style.scrollMarginTop = 'calc(var(--header-height, 60px) + var(--sticky-section-h, 42px) + 8px)';
                el.scrollIntoView({ behavior: 'smooth', block: 'start' });
            } else {
                el.scrollIntoView({ behavior: 'smooth', block: 'center' });
            }
        } catch (_) { /* non-fatal */ }
    }

    _revealInSection(cat, name, scroll = true) {
        this._lastRevealEl = null;
        this._lastRevealCat = null;
        try {
            if (!this._$el || !this._$el[0]) return false;
            const needle = name ? String(name).trim().toLowerCase() : '';
            const needleId = name ? this._normalizeItemId(name) : '';
            // Search the caller's hinted section FIRST, then every other
            // section. The Job Board "Steps for you" deep-link can't know which
            // report section an item renders in: a loot drop like "Rough opal"
            // or "Basic hide" lives in new_items / chests, NOT target_items, so
            // a fixed cat hint used to miss the row entirely (15s deadline,
            // hits=0, then a blind scroll to the wrong place). We now fall back
            // to scanning all sections and reveal whichever one holds the row.
            // _findInSection queries the DOM even inside collapsed (display:none)
            // bodies, so we can locate the match BEFORE expanding anything and
            // then expand only the one section that actually contains it.
            const all = Array.from(this._$el[0].querySelectorAll('.stats-report-section'));
            const hinted = cat ? all.filter((s) => s.getAttribute('data-section') === cat) : [];
            const ordered = hinted.concat(all.filter((s) => hinted.indexOf(s) === -1));
            let target = null, foundSection = null;
            if (needle || needleId) {
                for (const section of ordered) {
                    const cand = this._findInSection(section, needle, needleId);
                    if (cand) { target = cand; foundSection = section; break; }
                }
            }
            if (target && foundSection) {
                // Open ONLY the reveal path (section -> the row's own groups) in
                // both the DOM and the persisted collapse state, so a later
                // re-render reproduces this exact layout and nothing collapses or
                // shifts under the scroll. (Was _expandSection, which force-opened
                // every sibling DOM-only and left them to snap shut on re-render.)
                this._expandRevealPath(foundSection, target);
                target.classList.add('open');
                this._lastRevealEl = target;
                this._lastRevealCat = foundSection.getAttribute('data-section');
                if (scroll) this._scrollRevealTarget(target);
                return true;
            }
            // Not found in any section. On a best-effort scroll, at least open +
            // land on the hinted section header rather than yanking elsewhere.
            if (scroll && hinted[0]) { this._expandSection(hinted[0]); hinted[0].scrollIntoView({ behavior: 'smooth', block: 'start' }); }
            return false;
        } catch (_) { /* non-fatal */ return false; }
    }

    // Record the revealed section + every ancestor group's expand key in
    // _collapseState (mirrors the header click-handler key formats), so a
    // re-render driven by _isExpanded keeps the revealed row open instead of
    // re-collapsing it from the saved layout. Writes only on a false->true
    // flip, so it runs at most once per group across the reveal's retry ticks.
    _persistRevealExpansion(section, target) {
        try {
            const sectionId = section.getAttribute('data-section');
            const setOnce = (key) => { if (key && !this._isExpanded(key)) this._setExpanded(key, true); };
            if (sectionId) setOnce('section:' + sectionId);
            let node = target;
            while (node && node !== section) {
                if (node.getAttribute) {
                    const sid = node.getAttribute('data-section') || sectionId;
                    const cg = node.getAttribute('data-cat-group');
                    const sk = node.getAttribute('data-skill-group');
                    const ch = node.getAttribute('data-chest-group');
                    if (cg != null) setOnce(`category:${sid}:${cg}`);
                    if (sk != null) setOnce(`skill:${sid}:${sk}`);
                    else if (ch != null) setOnce(`chest:${sid}:${ch}`);
                }
                node = node.parentElement;
            }
        } catch (_) { /* non-fatal */ }
    }

    // Locate the item/chest row inside one section WITHOUT mutating the DOM.
    // Rows render each item as a sub-group carrying data-item-name (the display
    // name, e.g. "Pine logs (Fine)"); match by NORMALIZED id so a fine goal
    // lands on its "(Fine)" sub-group, not the cheaper normal one. Chests group
    // by data-chest-group. Fall back to exact header text. querySelectorAll
    // sees collapsed (display:none) subtrees, so this works pre-expansion.
    _findInSection(section, needle, needleId) {
        if (!section) return null;
        let cand = needleId
            ? Array.from(section.querySelectorAll('[data-item-name]'))
                .find((el) => this._normalizeItemId(el.getAttribute('data-item-name')) === needleId)
            : null;
        if (!cand && needleId) {
            cand = Array.from(section.querySelectorAll('[data-chest-group]'))
                .find((el) => this._normalizeItemId(el.getAttribute('data-chest-group')) === needleId);
        }
        if (!cand && needle) {
            cand = Array.from(section.querySelectorAll('h3, h4, strong, .stats-report-skill-header, .stats-report-cat-header, .stats-report-result-name'))
                .find((el) => (el.textContent || '').trim().toLowerCase() === needle);
        }
        return cand || null;
    }

    // Open a section and every nested collapsible group so the target row is
    // visible. Collapsed groups render their body with an INLINE display:none,
    // which the .open CSS class cannot override — so clear the inline none on
    // every body too, otherwise previously-collapsed sub-groups stay hidden.
    _expandSection(section) {
        if (!section) return;
        section.classList.add('open');
        section.querySelectorAll('.stats-report-section').forEach((s) => s.classList.add('open'));
        section.querySelectorAll('.stats-report-skill-group, .stats-report-cat-group, .stats-report-skill-extras')
            .forEach((g) => g.classList.add('open'));
        section.querySelectorAll('.stats-report-section-body, .stats-report-cat-body, .stats-report-skill-body')
            .forEach((b) => { if (b.style.display === 'none') b.style.display = ''; });
    }

    // Open ONLY the target row's ancestor chain (its section -> cat/skill/chest
    // groups) in BOTH the DOM and the persisted _collapseState, in the render's
    // key format. Unlike _expandSection it does NOT force every sibling group
    // open. That matters because a later _renderResults() (the background FC
    // reload / stale-refresh re-poll) rebuilds the DOM from _collapseState: with
    // the full reveal PATH persisted, the row stays open; and because we left
    // siblings as the user had them, nothing shifts under the scroll. Fixes
    // "it goes there then 5s later collapses" and "scrolled to the bottom of the
    // section" (siblings were force-opened, then snapped shut, stranding the
    // scroll). Idempotent + safe to call every reveal tick (persist writes only
    // on a false->true flip).
    _expandRevealPath(section, target) {
        if (!section) return;
        const openEl = (el, bodySel) => {
            if (!el) return;
            el.classList.add('open');
            const body = el.querySelector(bodySel);
            if (body && body.style.display === 'none') body.style.display = '';
        };
        const persist = (key) => { if (key && !this._isExpanded(key)) this._setExpanded(key, true); };
        // Section root carries the RAW section id (e.g. "chests"); its key is
        // `section:<raw>`. Sub-group elements carry data-section = sectionKey
        // (e.g. "section:chests"), so their keys embed that already.
        openEl(section, ':scope > .stats-report-section-body');
        const rawSectionId = section.getAttribute('data-section');
        if (rawSectionId) persist(`section:${rawSectionId}`);
        let node = target;
        while (node && node !== section) {
            if (node.classList && (node.classList.contains('stats-report-cat-group')
                || node.classList.contains('stats-report-skill-group'))) {
                openEl(node, ':scope > .stats-report-cat-body, :scope > .stats-report-skill-body');
                const sid = node.getAttribute('data-section');
                const cg = node.getAttribute('data-cat-group');
                const sk = node.getAttribute('data-skill-group');
                const ch = node.getAttribute('data-chest-group');
                if (sid != null && cg != null) persist(`category:${sid}:${cg}`);
                else if (sid != null && sk != null) persist(`skill:${sid}:${sk}`);
                else if (sid != null && ch != null) persist(`chest:${sid}:${ch}`);
            }
            node = node.parentElement;
        }
    }

    // After a scoped single-item / single-chest run, expand that result section
    // and scroll to it (the scoped run leaves only that item/chest in it).
    _scrollToScopedResult() {
        const name = this._scopedTargetItemName || this._scopedChestName || null;
        const cat = this._scopedTargetItemName ? 'target_items'
            : (this._scopedChestName ? 'chests' : null);
        this._scopedTargetItemName = null;
        this._scopedChestName = null;
        if (!cat || !this._isPageOpen) return;
        try { this._setExpanded(`section:${cat}`, true); } catch (_) {}
        try { this._renderResults(); } catch (_) {}
        setTimeout(() => this._revealInSection(cat, name), 160);
    }

    async _startRun(runOpts = {}) {
        const uuid = store.state.session?.uuid;
        if (!uuid) return;

        // 2026-08-12 (jwbail): build provenance on EVERY Start click. Logs the
        // literal build tag compiled into the JS the browser is actually
        // running, plus a live /api/version fetch (server's current commit +
        // the commit it booted from). This settles "is my browser on the fixed
        // code?" from the debug log alone — no guessing, no assuming the user
        // didn't reload. Non-fatal; never blocks the run.
        try {
            let server = '(unfetched)';
            try {
                const vr = await fetch('/api/version', { cache: 'no-store' }).then(r => r.json());
                server = 'commit=' + (vr.commit_hash || '?') + ' data_version=' + (vr.data_version || '?')
                    + ' updated=' + (vr.last_updated || '?');
            } catch (e) {
                server = 'fetch-failed:' + ((e && e.message) || e);
            }
            console.log('[goals-build] START clicked'
                + ' | js_module_build=' + STATS_REPORT_JS_BUILD
                + ' | main_js_v=' + (document.querySelector('script[src*="main.js"]')?.src || '(none)')
                + ' | server ' + server
                + ' | now=' + new Date().toISOString());
        } catch (_) { /* non-fatal */ }

        // One-time nudge if this device benchmarked faster than the server.
        try { await maybeShowLocalSpeedWarning(); } catch (_) { /* non-fatal */ }

        let categories = Array.from(this._selectedCategories).filter(
            (key) => isCategoryVisible(CATEGORIES.find((c) => c.key === key) || {}));
        let fastestCraftCategories = Array.from(this._selectedFastestCraftCategories);
        // Job Board "Find & rerun": solve EVERY craftable, not just the FC
        // sub-filter the user has checked. An empty list means "all craftables"
        // to the solver, so the board's recipes (not only toolboxes) get queued.
        const _allFastestCraft = !!(runOpts && runOpts.allFastestCraft);
        if (_allFastestCraft) {
            fastestCraftCategories = [];
        } else if (this._fastestCraftCategoriesLoaded && fastestCraftCategories.length === 0) {
            // Nothing selected in the sub-filter; an empty list would mean "all".
            categories = categories.filter((key) => key !== 'fastest_craft');
        }
        // XP per Recipe rides in the main run (a phase after Steps per Recipe,
        // on the same worker pool). With no artisan skill picked it has nothing
        // to solve, so drop it.
        if (categories.includes('xp_per_recipe') && this._skillsFor('xp_per_recipe').size === 0) {
            categories = categories.filter((key) => key !== 'xp_per_recipe');
        }
        const kinds = Array.from(this._selectedKinds);
        // 2026-10-27 (jwbail): "Find Best Source" single-item scope. When the
        // run is scoped to one target item, force the category list to just
        // target_items (no point running XP/Coins/Chests/etc. for a single
        // material) and carry the leaf slug through to the backend, which
        // restricts build_target_items_jobs to that one item.
        const _targetItemSlug = (runOpts && typeof runOpts.targetItemSlug === 'string' && runOpts.targetItemSlug)
            ? runOpts.targetItemSlug : null;
        if (_targetItemSlug) {
            categories = ['target_items'];
        }
        const _chestScope = (runOpts && typeof runOpts.chestScopeName === 'string' && runOpts.chestScopeName)
            ? runOpts.chestScopeName : null;
        if (_chestScope) {
            categories = ['chests'];
        }
        // 2026-11-16 (jwbail): "Find & rerun steps for you" (Job Board bulk
        // button). The Steps-for-you column is backed by the target_items +
        // chests report scopes, which the user may have DESELECTED in
        // What-to-optimize. Force those categories in regardless of the WTO
        // selection so the bulk button actually refreshes the column — this is
        // why the individual Find buttons worked (they force the category) but
        // the top button did nothing. stale_only (below) still limits the run
        // to missing + stale scopes, so fresh items are skipped.
        const _forceCategories = (runOpts && Array.isArray(runOpts.forceCategories) && runOpts.forceCategories.length)
            ? runOpts.forceCategories.slice() : null;
        if (_forceCategories) {
            categories = _forceCategories.filter(
                (key) => isCategoryVisible(CATEGORIES.find((c) => c.key === key) || {}));
        }
        this._ensureTargetItemsRoster();
        let targetCategories;
        let targetItemSlugs = null;
        let targetItemGroups = null;
        // A forced bulk run ("do it for all") must build the FULL target_items
        // set — never the partial per-item roster scope — so every missing
        // board item is covered. _targetItemSlug and _forceCategories both skip
        // the partial-roster scoping below.
        if (this._targetItemsRosterLoaded && !_targetItemSlug && !_forceCategories) {
            this._hydrateSelectedTargetItems();
            this._recomputeSelectedTargetCategories();
            targetCategories = Array.from(this._selectedTargetCategories);
            const groups = [];
            const slugs = [];
            for (const g of (this._targetItemsRoster || [])) {
                const total = this._catTotal(g.slug);
                const sel = this._selItemsFor(g.slug);
                if (total > 1 && sel.size > 0 && sel.size < total) {
                    groups.push(g.slug);
                    for (const it of g.items) if (sel.has(it.slug)) slugs.push(it.slug);
                }
            }
            if (groups.length) { targetItemGroups = groups; targetItemSlugs = slugs; }
        } else {
            this._hydrateSelectedTargetCategories();
            targetCategories = Array.from(this._selectedTargetCategories);
        }
        // 2026-06-16 (jwbail): per-category skill/chest selections. XP and
        // Coins keep independent skill picks; Chests (activities) and
        // Chests-recipes keep independent chest picks. The worker applies each
        // category's own list. Flat `skills`/`chests` are the union, used as
        // the default for any non-per-category consumer (precount/merge).
        const skillsByCategory = {};
        for (const c of SKILL_CHIP_CATEGORIES) skillsByCategory[c] = Array.from(this._skillsFor(c));
        const chestsByCategory = {};
        for (const c of CHEST_CHIP_CATEGORIES) chestsByCategory[c] = Array.from(this._chestsFor(c));
        if (_chestScope) chestsByCategory['chests'] = [_chestScope];   // scope to one chest
        const skills = Array.from(new Set([].concat(...Object.values(skillsByCategory))));
        const chests = Array.from(new Set([].concat(...Object.values(chestsByCategory))));

        // UI polish (2026-05-22, fixed 2026-05-26):
        //  1. Add loading spinner to the Optimize button so user gets feedback.
        //  2. Collapse the WTO config panel so the progress section is the focus.
        // The earlier code referenced `#stats-report-start-btn` and
        // `#stats-report-config` — neither exists in this page (button id
        // is #stats-report-optimize-btn, the WTO is .stats-report-config-card
        // toggled via .open class). The selectors are corrected here.
        const $optimizeBtn = this._$el.find('#stats-report-optimize-btn').first();
        if ($optimizeBtn.length) {
            $optimizeBtn.prop('disabled', true);
            $optimizeBtn.data('originalText', $optimizeBtn.html());
            // Hourglass spinner — matches the pattern used elsewhere in the
            // app for "starting" actions. The animation reuses the existing
            // stats-report-spin keyframes from styles.css.
            $optimizeBtn.html(
                '<span class="stats-report-spinner" style="display:inline-block;width:14px;height:14px;border:2px solid rgba(255,255,255,0.3);border-top-color:#fff;border-radius:50%;animation:stats-report-spin 0.8s linear infinite;vertical-align:middle;margin-right:6px"></span>'
                + 'Starting…'
            );
        }
        // Collapse the WTO config card so progress is immediately visible.
        // Same expanded-state machinery the user uses to manually collapse
        // the section, so it persists and re-opens via the header on
        // demand. _setExpanded handles localStorage; toggling .open
        // triggers the CSS max-height/opacity transition.
        const $wtoCard = this._$el.find('.stats-report-config-card').first();
        if ($wtoCard.length && $wtoCard.hasClass('open')) {
            this._setExpanded('config:what-to-optimize', false);
            $wtoCard.removeClass('open');
        }
        try {
            // Stats-report stale-detection: ALWAYS pass stale_only=true.
            // The worker filters to stale + newly-unlocked scopes only.
            // - First run: stats_report_results is empty → all configured scopes
            //   are "newly_unlocked" → all run.
            // - Subsequent run, nothing changed: 0 stale + 0 newly_unlocked → 0 jobs run
            //   (UI shows "nothing to update" instead of re-grinding all 808).
            // - Subsequent run, something changed: only the changed scopes rerun.
            //
            // To force a full rerun (e.g. for debugging), the user can clear
            // stats_report_results manually OR a future "Force full rerun"
            // override button can pass stale_only=false explicitly.
            const staleOnly = (_targetItemSlug || _chestScope) ? false : true;
            // 2026-11-20 (jwbail): client-side trace of the per-item narrowing
            // payload. Open DevTools console and grep '[titem-send]' to see
            // EXACTLY what the browser sends — this is the fastest way to tell
            // whether the selection reaches the backend (vs the server logs,
            // which aren't always reachable).
            try {
                console.log('[titem-send]', JSON.stringify({
                    targetCategories: targetCategories,
                    targetItemGroups: targetItemGroups,
                    targetItemSlugs: targetItemSlugs,
                    rosterLoaded: this._targetItemsRosterLoaded,
                    perGroup: (this._targetItemsRoster || []).map(g => ({
                        slug: g.slug,
                        total: this._catTotal(g.slug),
                        selected: this._catSelCount(g.slug),
                    })),
                }));
            } catch (_) { /* non-fatal */ }
            const result = await api.startStatsReportRun(uuid, categories, skills, this._notifyOnComplete, {
                include_pets: this._includePets,
                include_consumables: this._includeConsumables,
                use_pet_ability: this._usePetAbility,
                // Consumable Options are REPORT-LOCAL here (2026-09-18): send this
                // report's own choices so the server + local (Pyodide) paths both
                // filter to them (the run endpoint lets a body value take
                // precedence over the global ui_config).
                include_fine_consumables: this._includeFineConsumables !== false,
                consumable_min_owned_enabled: !!this._consumableMinOwnedEnabled,
                consumable_min_owned: Number.isFinite(this._consumableMinOwned) ? this._consumableMinOwned : 5,
                consumable_min_owned_operator: (this._consumableMinOwnedOperator === 'lte') ? 'lte' : 'lt',
                consumable_use_hidden: !!this._consumableUseHidden,
                // "Use Fine Inputs" (R2): report-local hunting input-slot toggle.
                use_fine_inputs: !!this._useFineInputs,
                stale_only: staleOnly,
                kinds: kinds,
                target_categories: targetCategories,
                include_fine: this._includeFine,
                // 2026-10-27 (jwbail): single-item "Find Best Source" scope.
                target_item_slug: _targetItemSlug,
                // 2026-11-14 (jwbail): per-item target selection (null = all).
                target_item_slugs: targetItemSlugs,
                target_item_groups: targetItemGroups,
                fastest_craft_categories: fastestCraftCategories,
                // Job-board "Find & rerun steps for you" scopes the FC solve to
                // the board's own goal craft refs (null = every craftable).
                fastest_craft_refs: (runOpts && Array.isArray(runOpts.fastestCraftRefs) && runOpts.fastestCraftRefs.length)
                    ? runOpts.fastestCraftRefs : null,
                chests: chests,
                skills_by_category: skillsByCategory,
                chests_by_category: chestsByCategory,
                fast: !!this._fast,
                // 2026-10-01: report-local "Include unavailable" dimensions. Send
                // the raw master + per-dimension sub-flags; the server derives the
                // EFFECTIVE map (effective[dim] = includeUnavailable && by<Dim>).
                include_unavailable: !!this._includeUnavailable,
                unavail_by_level: !!this._unavailByLevel,
                unavail_by_location: !!this._unavailByLocation,
                unavail_by_gear: !!this._unavailByGear,
                unavail_by_inputs: this._unavailByInputs !== false,
                unavail_by_other: !!this._unavailByOther,
            });
            if (!result.success) {
                api.showError(result.error || 'Failed to start optimization run');
                return;
            }
            this._runId = result.run_id;
            this._isRunning = true;
            // _fcHoldActive now ONLY defers the run-summary swap until FC
            // finishes (see the is_complete path + _loadFastestCraftResults).
            // Results — including Steps per Recipe — paint INCREMENTALLY during
            // the run (the poll refreshes FC items via _refreshFastestCraftItems
            // and _renderResults no longer holds the paint), so FC streams in
            // like every other category instead of all-at-once at the end.
            this._fcHoldActive = !!(window._featureFlags?.fastest_craft_goals
                && Array.isArray(categories) && categories.includes('fastest_craft'));
            this._totalJobs = result.total_jobs || 0;
            this._completedJobs = 0;
            this._peakLocalDone = 0;
            this._peakLocalTotal = 0;
            this._startedAt = new Date().toISOString();
            this._pollFailures = 0;
            this._lastProgressAt = Date.now();
            // Clear any prior run-summary banner as a new run starts.
            try { this._$el.find('#stats-report-run-summary').hide().text(''); } catch (_) {}
            // 2026-06-11 (jwbail): do NOT wipe this._results here. Results
            // are now ADDITIVE — a stale_only re-run only recomputes the
            // changed scopes, and the /results endpoint returns the latest
            // row per scope across all runs. Keeping the existing rows
            // displayed means the report stays populated during the run
            // (prior behavior blanked it until the run finished). The
            // first poll merges the fresh additive set in.

            this._updateNavIconState('running');
            this._showProgressSection();
            this._startPolling();
        } catch (err) {
            api.showError('Failed to start optimization run');
        } finally {
            // Restore the Optimize button ONLY if the run did NOT start
            // (handshake failed / no run). When a run IS in progress,
            // _updateOptimizeButtonRunningState (via _updateNavIconState
            // 'running' above) already swapped the button to the ⏳
            // "Optimizing…" spinner AND set its rendered-running guard —
            // restoring the original "Optimize All" text here would clobber
            // that spinner, and the guard then blocks poll ticks from
            // re-rendering it, so the button wrongly showed a STATIC
            // "Optimize All" for the whole first run (only a page reload,
            // which goes through _loadInitialStatus, picked up the spinner).
            // This was the long-standing "no loading icon on first press"
            // report. Leave the running render untouched when _isRunning.
            const $optimizeBtn2 = this._$el.find('#stats-report-optimize-btn').first();
            if (!this._isRunning) {
                const originalText = $optimizeBtn2.data('originalText');
                if (originalText) {
                    $optimizeBtn2.html(originalText);
                }
            }
        }
    }

    async _loadInitialStatus() {
        const uuid = store.state.session?.uuid;
        if (!uuid) {
            this._hideInitialLoading();
            return;
        }
        // 2026-07-06 (jwbail) bug d8f4ea98: track whether we reached a
        // definitive server answer. On a dropped fetch (mobile tab freeze) we
        // deliberately DON'T hide the loader in finally, so the retry /
        // visibilitychange recovery can resolve it instead of leaving a blank
        // report that needs a manual refresh.
        let settled = false;
        try {
            const status = await api.getStatsReportStatus(uuid);
            if (!status.success || !status.run_id) {
                settled = true;
                this._hideInitialLoading();
                return;
            }

            this._runId = status.run_id;
            // A local run owns the total via statsReportLocalProgress (it adds
            // the FC cells the server never counts). Don't overwrite it with the
            // server's FC-blind total_jobs — that's the 58-vs-64 mismatch. Same
            // gate as the main poll loop.
            if (!this._localRunActive) this._totalJobs = status.total_jobs || 0;
            this._completedJobs = status.completed_jobs || 0;
            this._startedAt = status.started_at;

            if (status.status === 'running') {
                this._isRunning = true;
                this._showProgressSection();
                this._startPolling();
                // 2026-06-02 (jwbail) Issue 4: when arriving at the
                // goals report page while a run is already in progress,
                // the optimize button must immediately swap to the
                // hourglass + disabled state instead of waiting for
                // the next poll tick. Without this explicit call,
                // _pollProgress only triggers the running-state UI
                // after its first interval (~2 s), so the user briefly
                // sees a clickable Optimize All on a running report.
                // _updateNavIconState('running') transitively calls
                // _updateOptimizeButtonRunningState (and reveals the
                // Cancel button via the same machine).
                this._updateNavIconState('running');
            } else {
                // Any terminal status: 'complete', 'failed', or
                // 'interrupted'. 2026-06-24 (jwbail): a failed or
                // interrupted run PRESERVES its persisted results — the
                // cancel/interrupt/SIGTERM paths keep stats_report_results
                // rows (only Reset wipes them). Previously ONLY the
                // 'complete' branch loaded + rendered those rows, so a user
                // whose last run ended 'failed'/'interrupted' (e.g. a deploy
                // 502 or SIGTERM mid-run — note its run counts can even go
                // corrupt, completed>total) returned to a BLANK report and
                // had to regenerate every time (bug 026c1737). Load + render
                // any preserved results for every terminal status, then drop
                // to idle so they can re-run if they want.
                this._isRunning = false;
                this._updateNavIconState('idle');
                const results = await api.getStatsReportResults(uuid);
                if (results.success) {
                    this._results = results.results || {};
                    // When this run includes Steps per Recipe, DEFER the paint to
                    // _loadFastestCraftResults below so the report renders ONCE
                    // (regular + Steps per Recipe together). Rendering here too
                    // made the whole section disappear and reappear TWICE on
                    // return (bug: double render — once here, once after FC
                    // loads). Render now only when FC isn't part of this run
                    // (then FC load won't paint).
                    if (!this._fcRunIncludesCategory(status.categories)) {
                        this._renderResults();
                    }
                }
                this._loadFastestCraftResults(status.categories);
                try { this._xpLoadResults(); } catch (_) { /* non-fatal */ }
                // Surface the stale banner if the server flagged staleness
                // and the user hasn't dismissed it for this run.
                if (status.is_stale && !this._staleDismissed &&
                    !localStorage.getItem(`stats_report_stale_dismissed_${this._runId}`)) {
                    this._$el.find('#stats-report-stale-banner').show();
                }
            }
            // Reached a definitive answer (a running run, or a terminal run
            // whose results loaded). Safe to clear the loader in finally.
            settled = true;
        } catch (err) {
            console.warn('[StatsReportPage] Failed to load initial status:', err);
            // 2026-07-06 (jwbail) bug d8f4ea98: on mobile, backgrounding the
            // browser can drop the in-flight status/results fetch. Keep the
            // "Loading your last run…" indicator visible and auto-retry once
            // so returning to the tab self-heals instead of showing a blank
            // report that only a manual refresh recovered.
            this._initialLoadFailed = true;
            if (!this._initialLoadRetryScheduled) {
                this._initialLoadRetryScheduled = true;
                setTimeout(() => {
                    this._initialLoadRetryScheduled = false;
                    const hasResults = this._results &&
                        Object.keys(this._results).length > 0;
                    if (this._isPageOpen && !this._isRunning && !hasResults) {
                        this._loadInitialStatus();
                    }
                }, 1500);
            }
        } finally {
            // 2026-05-26 (jwbail): hide the initial loading indicator once
            // we've reached a definitive server answer — the empty-state
            // (no rows, optimize button visible) is the user's signal then.
            // 2026-07-06 (jwbail) bug d8f4ea98: but on a dropped fetch
            // (settled=false) keep it visible so the retry / visibility
            // recovery resolves it, not a blank page that needs a refresh.
            if (settled) {
                this._initialLoadFailed = false;
                this._hideInitialLoading();
            }
        }
    }

    _hideInitialLoading() {
        const $el = this._$el && this._$el.find && this._$el.find('#stats-report-initial-loading');
        if ($el && $el.length) $el.hide();
    }

    // 2026-07-06 (jwbail) bug d8f4ea98: re-show the "Loading your last run…"
    // indicator when the visibilitychange / pageshow recovery re-triggers an
    // initial load, so the user gets feedback instead of a blank page while
    // the re-fetch runs.
    _showInitialLoading() {
        const $el = this._$el && this._$el.find && this._$el.find('#stats-report-initial-loading');
        if ($el && $el.length) $el.show();
    }

    // ========================================================================
    // POLLING
    // ========================================================================

    _startPolling() {
        this._stopPolling();
        this._pollInterval = setInterval(() => this._pollProgress(), POLL_INTERVAL_MS);
        // Also start elapsed timer
        this._startElapsedTimer();
    }

    _stopPolling() {
        if (this._pollInterval) {
            clearInterval(this._pollInterval);
            this._pollInterval = null;
        }
        this._stopElapsedTimer();
    }

    _startElapsedTimer() {
        this._stopElapsedTimer();
        this._elapsedInterval = setInterval(() => this._updateElapsedDisplay(), 1000);
    }

    _stopElapsedTimer() {
        if (this._elapsedInterval) {
            clearInterval(this._elapsedInterval);
            this._elapsedInterval = null;
        }
    }

    async _pollProgress() {
        // Guard: if polling was stopped (run completed or page closed),
        // ignore this stale callback to prevent re-rendering over user actions.
        if (!this._pollInterval) return;

        const uuid = store.state.session?.uuid;
        if (!uuid) return;

        try {
            // Fetch only the tiny /status payload every tick — it drives the
            // progress bar. The (potentially multi-MB) results payload is
            // fetched separately below, and only when new scopes have actually
            // completed (throttled), so a long run no longer transfers hundreds
            // of MB by re-pulling the full results set every 3s.
            const status = await api.getStatsReportStatus(uuid, this._runId || null);

            // Re-check after await — polling may have been stopped while we waited
            if (!this._pollInterval) return;

            this._pollFailures = 0;

            if (!status.success) return;

            // 2026-08-12 (jwbail): finishing-hang diagnostics. Logs every poll
            // tick so a stuck "Finishing…" is fully explained in the client
            // debug log (bug 079d91d4): whether /status reports the run as
            // complete, the server vs UI job counts, and the local/poll state.
            try {
                console.log('[goals-finish-debug] poll ' + JSON.stringify({
                    run_id: status.run_id, status: status.status,
                    is_complete: status.is_complete, is_failed: status.is_failed,
                    srv_total: status.total_jobs, srv_completed: status.completed_jobs,
                    ui_total: this._totalJobs, ui_completed: this._completedJobs,
                    isRunning: this._isRunning, localActive: this._localRunActive,
                    pollActive: !!this._pollInterval, finishingSince: this._finishingSince,
                }));
            } catch (_) { /* non-fatal */ }

            // 2026-06-16 (jwbail): reconcile to the LATEST run. After a local-run
            // interruption + resume / finish-on-server, the server's latest run
            // can be a NEW run id (the remaining stale scopes run as a fresh
            // run). Keeping the old _runId + monotonic _completedJobs made the
            // bar show stale counts (the interrupted 22 carried into a new
            // 8-job run) and let "Finishing…" stick. Adopt the new id and reset
            // the completed counter so the bar reflects the current run.
            if (status.run_id && this._runId && status.run_id !== this._runId) {
                // The poll is scoped to this._runId; a DIFFERENT id coming back
                // means the server fell back to 'latest run' because our run
                // row isn't found yet. If that fallback run is already TERMINAL
                // (complete/failed), it's a STALE prior run — NOT ours — so
                // ignore this tick entirely: never let it fire a bogus "Goals
                // report failed" toast or mark our UI complete. (This was the
                // bug: a days-old failed run hijacked a fresh local FC run.)
                // A legitimate server-resume successor is still 'running', so
                // it falls through and is adopted below.
                if (status.is_complete) {
                    return;
                }
                this._runId = status.run_id;
                this._completedJobs = 0;
                this._localRunActive = false;  // a server-side run owns it now
            } else if (status.run_id && !this._runId) {
                this._runId = status.run_id;
            }

            const prevCompleted = this._completedJobs;
            // Use the server's authoritative job count directly — the worker
            // lowers it from the precount (e.g. 35) to the stale-filtered count
            // (e.g. 3), so the bar MUST be allowed to decrease (showing "0/3",
            // not a stuck "0/35"). During a local run the live
            // statsReportLocalProgress events own the total instead (see
            // _localRunActive) to avoid flip-flopping against the lagging
            // server count.
            if (!this._localRunActive) {
                this._totalJobs = status.total_jobs || 0;
            }
            // Monotonic max: the local (Pyodide) per-scope progress events
            // (statsReportLocalProgress) run ahead of the backend, which only
            // sees a whole batch of 8 at a time. Taking max prevents the
            // batch-lagged backend count from yanking the bar backwards
            // (e.g. local at 6/10 then a poll reports backend 0 -> would
            // regress). On the server path the backend count is the only
            // source and increases monotonically anyway, so max is a no-op.
            this._completedJobs = Math.max(this._completedJobs || 0, status.completed_jobs || 0);
            if (this._completedJobs > prevCompleted) {
                this._lastProgressAt = Date.now();
            }

            // Update progress bar
            this._updateProgressBar();

            // XP per Recipe rows land as each craft is solved; pull them in
            // while the run is going (every 5s), same as Steps per Recipe.
            if (this._isPageOpen && !status.is_complete
                && Array.isArray(status.categories) && status.categories.includes('xp_per_recipe')
                && (Date.now() - (this._xpLiveLoadAt || 0)) >= 5000) {
                this._xpLiveLoadAt = Date.now();
                try { this._xpLoadResults(); } catch (_) { /* non-fatal */ }
            }

            // Update results incrementally — but only fetch the heavy results
            // payload + rebuild the results DOM (which recreates every gear/item
            // <img>) when new scopes have actually completed, throttled to at
            // most once per RESULTS_RENDER_MIN_INTERVAL_MS, plus a forced final
            // render at completion. Previously this ran on every 3s tick for the
            // whole run, re-downloading the full (growing) results set and
            // reloading every icon — the "hundreds of MB" + "images reload every
            // 2s" the user saw. A completed count that went backwards means a
            // reset / new run was adopted, so refresh immediately. When the page
            // is closed we skip both the fetch and the render (the page-open
            // path reloads results on its own).
            const nowMs = Date.now();
            const lastRendered = this._lastRenderedCompleted || 0;
            const wentBackwards = this._completedJobs < lastRendered;
            const newWork = this._completedJobs > lastRendered;
            const throttleOk = (nowMs - (this._lastResultsRenderAt || 0)) >= RESULTS_RENDER_MIN_INTERVAL_MS;
            const shouldRefreshResults = this._isPageOpen &&
                (status.is_complete || wentBackwards || (newWork && throttleOk));
            if (shouldRefreshResults) {
                const resultsResp = await api.getStatsReportResults(uuid);
                // 2026-08-12 (jwbail) BUGFIX: do NOT early-return here. On the
                // local (Pyodide) path _pollProgress is driven directly (no
                // active _pollInterval), so the previous `if (!this._pollInterval)
                // return;` ALWAYS fired after this await — bailing out before the
                // `if (status.is_complete)` finalize block below. Result: the
                // server run flips to complete, the client even logs
                // status:"complete", but the UI never leaves "Finishing…" and
                // only escapes via the 12s watchdog. Every local run hung ~12s.
                // Render the refreshed results unless polling was torn down
                // mid-await AND the run isn't complete; then ALWAYS fall through
                // to the completion finalize.
                if (resultsResp.success && resultsResp.results &&
                        (this._pollInterval || status.is_complete)) {
                    this._results = resultsResp.results;
                    // Stream Steps-per-Recipe rows too: refresh FC items from the
                    // server's growing fastest_craft_results so the FC section
                    // fills in as cells land (like every other category), not
                    // only at completion. Best-effort; never blocks the paint.
                    if (!status.is_complete) {
                        try { await this._refreshFastestCraftItems(status.categories); }
                        catch (_) { /* non-fatal */ }
                    }
                    this._lastRenderedCompleted = this._completedJobs;
                    this._lastResultsRenderAt = nowMs;
                    this._renderResults();
                }
            }

            // Check for stall
            // 2026-05-22: temporarily hidden — the worker has known stall
            // triggers (heavy optimizer + long activities, dual-write
            // overhead). Surfacing this message confused users into thinking
            // the run had crashed when it was just slow. Re-enable once the
            // backend stall causes are fixed.
            if (this._isRunning && Date.now() - this._lastProgressAt > STALL_TIMEOUT_MS) {
                console.warn('[StatsReportPage] No progress in', STALL_TIMEOUT_MS, 'ms — possible stall (UI message suppressed)');
            }

            // Check completion. For a LOCAL run the server marks the run
            // complete when its regular jobs finish (e.g. 32/32), but the
            // browser's FC craft phase is STILL running (32/58). Don't finalize
            // (summary + stop polling + terminate workers) until the local run
            // itself settles — statsReportLocalRunFinished clears
            // _localRunActive after the FC phase, and the next poll finalizes
            // at the true 58/58. Server runs have _localRunActive=false always.
            if (status.is_complete && !this._localRunActive) {
                this._isRunning = false;
                this._localRunActive = false;
                this._finishingSince = null;
                this._finishingRecoveryFired = false;
                // Our tracked run is terminal (complete/failed). Kill any
                // in-flight local Pyodide workers so they stop grinding CPU
                // after the UI has settled (bug: [local-fc] solves continued
                // for minutes past the terminal state). No-op on server runs
                // (empty pools) and on a clean local finish (already drained).
                try { terminateLocalComputeWorkers(); } catch (_) { /* non-fatal */ }
                this._stopPolling();
                // When this run includes Steps per Recipe, keep the progress
                // card up and defer the run summary until FC finishes — the
                // unified render releases both via _loadFastestCraftResults.
                const holdForFc = !!this._fcHoldActive;
                if (!holdForFc) this._hideProgressSection();

                if (status.is_failed) {
                    // Surface the failure to the user so they don't stare at a
                    // silent progress bar. Worker logs at /tmp/stats_report_worker_*.log.
                    this._fcHoldActive = false;   // release hold so results can paint
                    this._hideProgressSection();
                    this._updateNavIconState('idle');
                    api.showError('Goals report failed. Check server logs and try again.');
                    return;
                }

                if (this._isPageOpen) {
                    this._updateNavIconState('idle');
                    if (!holdForFc) this._showRunSummary();
                    this._loadFastestCraftResults(status.categories);
                    try { this._xpLoadResults(); } catch (_) { /* non-fatal */ }
                    // Show stale banner if needed
                    if (status.is_stale && !this._staleDismissed &&
                        !localStorage.getItem(`stats_report_stale_dismissed_${this._runId}`)) {
                        this._$el.find('#stats-report-stale-banner').show();
                    }
                } else {
                    this._updateNavIconState('unread');
                }

                // 2026-06-02 (jwbail): refresh stale annotations now that
                // the worker has cleared its stale_scopes cache at
                // end-of-run. Without this dispatch, lingering (!)
                // badges from BEFORE the run hang around until the next
                // navigation event, even though the underlying data
                // says "nothing stale" once the run completes.
                try { window.dispatchEvent(new CustomEvent('stats-report-stale-refresh')); } catch (_) {}

                // Always show in-app toast
                api.showSuccess('Goals report complete — your optimization report is ready to view', {
                    onClick: () => { window.location.hash = '#goals-report'; }
                });
                // Scoped single-item / single-chest run → scroll to it
                // (expanding its category section).
                try { this._scrollToScopedResult(); } catch (_) { /* non-fatal */ }
            }

        } catch (err) {
            this._pollFailures++;
            if (this._pollFailures >= MAX_POLL_FAILURES) {
                api.showInfo('Lost connection to optimization worker. Will retry when you return.');
                this._stopPolling();
            }
        }
    }

    // ========================================================================
    // PROGRESS UI
    // ========================================================================

    _fmtElapsed(ms) {
        const s = Math.max(0, Math.round(ms / 1000));
        const m = Math.floor(s / 60);
        const rem = s % 60;
        return m > 0 ? `${m}m${rem}s` : `${rem}s`;
    }

    _showRunSummary() {
        try {
            // On a LOCAL Fastest-Craft-only run the server run row has
            // total_jobs=0 (FC isn't a sharded job), so _pollProgress keeps
            // reassigning this._totalJobs = status.total_jobs (0) each tick,
            // while this._completedJobs is monotonic (Math.max of FC's own
            // done). That produced "26/0". completed can never exceed the true
            // total in a correct run, so clamp the denominator up to completed:
            // fixes "26/0" -> "26/26" and never regresses server runs (where
            // total >= completed already).
            // A local run reached a higher peak (chests + FC cells) than the
            // completion poll's chest-blind server counts; honor the peak so
            // the summary matches the "X/35" the bar showed, not "24/24".
            const completed = Math.max(this._completedJobs || 0, this._peakLocalDone || 0);
            const total = Math.max(this._totalJobs || 0, completed, this._peakLocalTotal || 0);
            let elapsedMs = 0;
            if (this._startedAt) {
                const start = new Date(this._startedAt).getTime();
                if (!isNaN(start)) elapsedMs = Date.now() - start;
            }
            const txt = `${completed}/${total} optimizations ran in ${this._fmtElapsed(elapsedMs)}`;
            this._$el.find('#stats-report-run-summary').text(txt).show();
        } catch (_) { /* non-fatal */ }
    }

    _showProgressSection() {
        this._$el.find('#stats-report-progress').show();
        this._updateProgressBar();
    }

    _hideProgressSection() {
        this._$el.find('#stats-report-progress').hide();
    }

    _updateProgressBar() {
        // A single-craft Find owns the card: indeterminate (no N/M). Keep the
        // "Solving…" label + its OWN elapsed and skip the run-count math, which
        // would otherwise flip the label to "Starting…"/counts and fold in a
        // background run's progress + elapsed.
        if (this._fcSolveStartedAt) {
            try { this._$el.find('#stats-report-progress-label').text('Solving…'); } catch (_) { /* non-fatal */ }
            this._updateElapsedDisplay();
            return;
        }
        // Fold Fastest Craft's live progress (from /api/fastest-craft/run-status,
        // tracked in _fastestCraftRunning) into the bar. On a LOCAL (Pyodide)
        // run with only Fastest Craft selected there are 0 regular jobs, so the
        // base counts are 0/0 and FC is the only work — without this the bar
        // read 0/0. On the server path FC is already in _totalJobs/_completedJobs
        // and _fastestCraftRunning is null (no background task), so no double count.
        const fc = this._fastestCraftRunning || null;
        const total = (this._totalJobs || 0) + (fc ? (fc.total || 0) : 0);
        const completed = (this._completedJobs || 0) + (fc ? (fc.done || 0) : 0);
        // 2026-05-21: was `total = this._totalJobs || 1` which made the
        // label show "0/1" while the worker was still starting up
        // (total_jobs=0 in DB during that 200-300ms window before the
        // worker writes the real count). With total=0 below we now show
        // a "Starting…" placeholder. Once total > 0 we show the real
        // counter, and once we hit completed >= total we show a
        // "Finishing…" placeholder so the user never sees "10/10" right
        // before the progress section hides on completion.
        const pct = total > 0 ? Math.min(100, Math.round((completed / total) * 100)) : 0;

        this._$el.find('#stats-report-progress-fill').css('width', `${pct}%`);
        const $label = this._$el.find('#stats-report-progress-label');
        if (total === 0) {
            $label.text('Starting…');
            this._finishingSince = null;
            this._finishingRecoveryFired = false;
        } else if (completed >= total) {
            $label.text('Finishing…');
            // 2026-06-16 (jwbail): watchdog — "Finishing…" means completed>=total
            // but the run hasn't transitioned to complete in the UI yet. If the
            // page is open and we think we're running but no poll is active
            // (e.g. after a local-run interruption / finish-on-server handoff
            // where polling stopped), start polling so the latest run's
            // completion (or supersession) clears this stuck state.
            if (this._isPageOpen && this._isRunning && !this._pollInterval) {
                try { this._startPolling(); } catch (_) {}
            }
            // 2026-06-30 (jwbail): one-shot recovery for a "Finishing…" that
            // sticks. The label can hang indefinitely when a local (Pyodide)
            // run finished computing all scopes client-side but the server run
            // row never flipped to complete (dropped /local-complete AND a lost
            // final /local-scope POST). After FINISHING_WATCHDOG_MS of
            // contiguous "Finishing…", re-fire the finalize + force a poll; if
            // still stuck, offer an escape hatch. Bug report def8e0d5.
            if (this._isPageOpen && this._isRunning && this._runId
                    && !this._finishingRecoveryFired) {
                if (this._finishingSince == null) {
                    this._finishingSince = Date.now();
                } else if (Date.now() - this._finishingSince >= FINISHING_WATCHDOG_MS) {
                    this._finishingRecoveryFired = true;
                    try { this._recoverStuckFinishing(); } catch (_) {}
                }
            }
        } else {
            $label.text(`${completed} / ${total} complete`);
            this._finishingSince = null;
            this._finishingRecoveryFired = false;
        }
        this._updateElapsedDisplay();
    }

    _updateElapsedDisplay() {
        // A solve-one Find owns the baseline while in flight, so its elapsed is
        // immune to _startedAt churn from _loadInitialStatus / _pollProgress.
        const base = this._fcSolveStartedAt || this._startedAt;
        if (!base) return;
        const elapsed = Math.floor((Date.now() - new Date(base).getTime()) / 1000);
        const elapsedStr = elapsed < 60 ? `${elapsed}s` : `${Math.floor(elapsed / 60)}m ${elapsed % 60}s`;
        this._$el.find('#stats-report-elapsed').text(`${elapsedStr} elapsed`);

        // ETA: only show after first job completes
        const completed = this._completedJobs || 0;
        const total = this._totalJobs || 0;
        if (completed > 0 && total > completed) {
            const avgPerJob = elapsed / completed;
            const remaining = total - completed;
            const etaSecs = Math.round(avgPerJob * remaining);
            const etaStr = etaSecs < 60 ? `~${etaSecs}s remaining` : `~${Math.floor(etaSecs / 60)}m ${etaSecs % 60}s remaining`;
            this._$el.find('#stats-report-eta').text(etaStr);
        } else {
            this._$el.find('#stats-report-eta').text('');
        }
    }

    // ========================================================================
    // "FINISHING…" WATCHDOG RECOVERY (bug report def8e0d5)
    // ========================================================================

    /**
     * One-shot recovery when the progress bar has been stuck on "Finishing…"
     * for FINISHING_WATCHDOG_MS. Fired from _updateProgressBar.
     *
     * Order of attempts:
     *   1. Re-fire /local-complete (idempotent server-side — only completes a
     *      run still in status 'running'). Covers the common case where the
     *      browser's end-of-run finalize POST was dropped but every scope did
     *      land, so the run is "done but not flipped".
     *   2. Ensure polling is alive and force an immediate /status poll. If the
     *      re-finalize (or the server-side lazy-finalize safety net) flipped the
     *      run to complete, _pollProgress's completion path renders results and
     *      clears the stuck UI.
     *   3. If it STILL hasn't completed (e.g. the server lost the final scope
     *      POSTs so completed_jobs<total and no finalize path applies), surface
     *      an escape-hatch toast to load whatever results landed.
     */
    async _recoverStuckFinishing() {
        const runId = this._runId;
        if (!runId) return;
        console.warn('[StatsReportPage] "Finishing…" stuck > watchdog threshold — '
            + 'attempting recovery for run', runId);
        try {
            await api.forceFinalizeStatsReport(runId);
        } catch (_) { /* non-fatal — fall through to a forced poll */ }
        if (!this._pollInterval && this._isPageOpen && this._isRunning) {
            try { this._startPolling(); } catch (_) {}
        }
        try { await this._pollProgress(); } catch (_) {}
        if (this._isRunning && this._isPageOpen) {
            // 2026-08-12 (jwbail): auto-load whatever results landed and clear
            // the stuck UI instead of only offering a tap-toast — the run has
            // been on "Finishing…" past the watchdog and re-finalize+poll didn't
            // flip it, so waiting on a user tap just reads as "hangs forever"
            // (bug 079d91d4). Still surface a brief note so the user knows.
            console.warn('[goals-finish-debug] recovery: still running after '
                + 'forceFinalize+poll — auto-loading available results for run', runId);
            try { await this._loadAvailableResultsAndClear(); } catch (_) {}
            api.showInfo('Goals report finalized with the results that were ready.',
                { duration: 6000 });
        } else {
            console.log('[goals-finish-debug] recovery: run cleared (isRunning='
                + this._isRunning + ', pageOpen=' + this._isPageOpen + ')');
        }
    }

    /**
     * Escape hatch: load whatever results were persisted for this session and
     * clear the stuck "running"/"Finishing…" UI back to an idle, usable state.
     * Invoked from the recovery toast in _recoverStuckFinishing.
     */
    async _loadAvailableResultsAndClear() {
        try {
            const uuid = store.state.session?.uuid;
            const resp = await api.getStatsReportResults(uuid);
            if (resp && resp.success && resp.results) {
                this._results = resp.results;
                this._renderResults();
            }
        } catch (e) {
            console.warn('[StatsReportPage] _loadAvailableResultsAndClear failed:',
                (e && (e.stack || e.message)) || (typeof e === 'object' ? JSON.stringify(e) : e));
        }
        this._isRunning = false;
        this._localRunActive = false;
        this._finishingSince = null;
        this._finishingRecoveryFired = false;
        this._stopPolling();
        this._hideProgressSection();
        this._updateNavIconState('idle');
    }

    // ========================================================================
    // RESULTS RENDERING
    // ========================================================================

    _renderResults() {
        if (this._pendingReveal || this._pendingFcReveal) {
            const _since = this._revealStartTs ? (Date.now() - this._revealStartTs) : -1;
            console.log('[reveal] _renderResults during pending reveal (pendingReveal=' + !!this._pendingReveal
                + ' pendingFc=' + !!this._pendingFcReveal + ' +' + _since + 'ms) — rebuilds DOM from _collapseState');
        }
        const $body = this._$el.find('#stats-report-results-body');
        if (!$body.length) return;

        // Steps-per-Recipe streams in like every other category: while a run
        // that includes FC is still computing, keep the progress card up but
        // STILL paint whatever has landed so far (regular sections + the FC
        // rows the poll has fetched incrementally), instead of holding the
        // whole report back until FC finishes. _fcHoldActive now only defers
        // the run-summary swap at completion (see _pollProgress), not the paint.
        if (this._fcHoldActive) {
            try { this._showProgressSection(); } catch (_) { /* non-fatal */ }
        }

        const hasResults = Object.values(this._results).some(arr => arr.length > 0)
            || this._fastestCraftItems.length > 0
            || this._xpHasItems() || this._xpTaskRunning();
        if (!hasResults) {
            // No results to render — clear the previously-rendered body and
            // hide the wrapper so the user sees an empty UI after Reset.
            // Without this, an early `return` here left the prior run's
            // sections (Best XP, Best Coins, etc.) visible below the Reset
            // button even though the in-memory `this._results` was wiped.
            $body.empty();
            this._$el.find('#stats-report-results').hide();
            return;
        }

        this._$el.find('#stats-report-results').show();

        const html = CATEGORIES
            .map(cat => {
                const rows = this._results[cat.key];
                if (!rows || rows.length === 0) return '';
                // 2026-08-12 (jwbail): render each section in isolation. A throw
                // in one section's renderer (e.g. a bad target_items row) used to
                // bubble out of _renderResults — which is called from the poll's
                // results-refresh block, so the exception aborted the poll BEFORE
                // its `if (status.is_complete)` finalize ran. Net effect: the run
                // completed server-side but the UI stuck on "Finishing…" and
                // showed nothing, and the watchdog recovery hit the same throw
                // ("_loadAvailableResultsAndClear failed: {}"). Now a bad section
                // logs its exact error + stack and renders a small inline notice
                // instead of taking down the whole report + the finalize path.
                try {
                    return this._renderSection(cat, rows);
                } catch (e) {
                    console.error('[goals-render-error] section=' + cat.key
                        + ' rows=' + rows.length + ' err=' + (e && (e.stack || e.message) || e));
                    return `<div class="stats-report-section" data-section="${cat.key}">`
                        + `<div class="stats-report-section-header"><h3 style="margin:0;flex:1;text-align:left">${cat.label}</h3></div>`
                        + `<div style="padding:8px 12px;color:var(--text-muted);font-size:0.85em">`
                        + `Couldn't render this section (${(e && e.message) || 'error'}). The data is saved; this is a display bug.</div></div>`;
                }
            })
            .join('') + this._renderFastestCraftSection() + this._xpRenderSectionSafe();
        const act = document.activeElement;
        const focusId = (act && act.tagName === 'INPUT' && act.id && $body[0].contains(act)) ? act.id : '';
        const focusSel = focusId ? [act.selectionStart || 0, act.selectionEnd || 0] : null;
        $body.html(html);

        // Phase 4 (Item Upgrades Tracker): inject "Add all to upgrades tracker"
        // controls into the new_items section + kind headers (FAC-gated inside).
        try { injectGoalsReportAddToTracker($body, this); } catch (_e) { /* non-fatal */ }

        // 2026-08-12 (jwbail): tint each target_items item sub-header's side
        // bar with the item icon's dominant (non-black/white) color. Async —
        // loads each icon, samples pixels, sets --chip-color/--glow-color.
        try { this._applyTargetItemColors($body); } catch (_) { /* non-fatal */ }
        try { this._applyFastestCraftRowColors($body); } catch (_) { /* non-fatal */ }
        // Wire the blue (i) info popovers rendered inside the results body (e.g.
        // the Steps-per-Recipe per-row material-usage icon). The main page
        // render wires the shell before this body exists, so re-wire here.
        try { wireInfoIcons($body[0]); } catch (_) { /* non-fatal */ }

        // Re-apply the target_items search filter (if any) so a live query
        // survives poll / stale-refresh re-renders instead of resetting.
        try { this._applyTargetItemsSearch(); } catch (_) { /* non-fatal */ }
        try { this._applyFastestCraftSearch(); } catch (_) { /* non-fatal */ }
        try { if (typeof this._xpApplySearch === 'function') this._xpApplySearch(); } catch (_) { /* non-fatal */ }
        // The body was rebuilt: put focus + caret back in the search box the
        // user was typing in, so a live poll re-render doesn't cut them off.
        if (focusId) {
            const inp = $body[0].querySelector('#' + focusId);
            if (inp) {
                try { inp.focus({ preventScroll: true }); inp.setSelectionRange(focusSel[0], focusSel[1]); } catch (_) { /* non-fatal */ }
            }
        }

        // Wire (i) info icons (Secondary popover etc.). wireInfoIcons() is
        // idempotent — skips icons already wired — so calling it on every
        // re-render is safe.
        try { wireInfoIcons($body[0]); } catch (e) { console.warn('[StatsReportPage] wireInfoIcons failed:', e); }

        // 2026-05-24: wire the new_items item-name + item-icon as drop
        // popover anchors. Mirrors the column-3 drops list — hover/click
        // on the item shows the full stats + Wiki / Sources buttons.
        // wireDropAnchor is idempotent (early-returns when dataset.dropWired
        // is set), so calling it on every re-render is safe.
        try {
            const anchors = $body[0].querySelectorAll('.stats-report-drop-anchor');
            anchors.forEach(a => {
                const name = a.dataset.dropName;
                const ref = a.dataset.dropRef || '';
                if (!name) return;
                const isContainer = ref.startsWith('Container.');
                wireDropAnchor(a, name, isContainer);
            });
        } catch (e) {
            console.warn('[StatsReportPage] wireDropAnchor failed:', e);
        }

        // 2026-06-05 (jwbail): re-expand gear previews the user had open
        // before this re-render / leave-and-return. Section/category/skill
        // collapse already persists via _collapseState; gear previews now
        // do too (gear:<resultId>). Done after the body HTML is rebuilt so
        // the toggle buttons + containers exist.
        this._restoreExpandedGearPreviews();
        this._restoreFcExpanded();
    }

    /**
     * Re-open gear previews whose gear:<resultId> state is persisted as
     * expanded. Called after _renderResults rebuilds the body. Expands
     * instantly (no slide) to avoid a cascade of animations on restore.
     */
    /** Re-open FC Preview boxes whose fcprev:<ref> state is persisted expanded
     *  (mirrors _restoreExpandedGearPreviews for the Fastest Craft section).
     *  Triggers the normal preview-build click so the tree loads; the build
     *  then restores any persisted per-node Gear boxes inside it. */
    _restoreFcExpanded() {
        try {
            const $root = this._$el;
            if (!$root) return;
            $root.find('.stats-report-fc-preview-btn').each((_i, el) => {
                const $btn = $(el);
                const ref = $btn.attr('data-item-ref');
                if (!ref) return;
                const $box = $btn.closest('.stats-report-result-row').find('.sr-fc-preview').first();
                if ($box.length && $box.is(':visible')) return;  // already open
                if (this._isExpanded('fcprev:' + ref)) {
                    $btn.trigger('click.statsReport', [true]);  // instant: no slide on restore
                }
            });
        } catch (_) { /* non-fatal */ }
    }

    /** Re-open per-node Gear boxes inside a built preview whose
     *  fcgear:<root>:<node> state is persisted expanded. */
    _restoreFcGearsIn($box) {
        try {
            if (!$box || !$box.length) return;
            $box.find('.sr-fc-preview-gear-btn').each((_i, el) => {
                const $gb = $(el);
                const $gbox = $gb.closest('div').next('.sr-fc-preview-gear').first();
                if (!$gbox.length || $gbox.is(':visible')) return;
                const _k = 'fcgear:' + ($gbox.attr('data-root-ref') || '') + ':' + ($gbox.attr('data-node-ref') || '');
                if (this._isExpanded(_k)) $gb.trigger('click.statsReport', [true]);  // instant: no slide on restore
            });
            // Keep the "Expand/Collapse all gear" label in sync after restore.
            this._fcSyncGearAllLabel($box);
        } catch (_) { /* non-fatal */ }
    }

    /** Set a preview's "Expand/Collapse all gear" button label from the CURRENT
     *  per-node gear state (the persisted fcgear:* flags, which each gear-btn
     *  handler sets synchronously), so the label always names the action a
     *  click will perform: ANY box closed -> "Expand all gear"; all open ->
     *  "Collapse all gear". Reading persisted state (not :visible) makes it
     *  correct immediately, before any slide animation finishes. */
    _fcSyncGearAllLabel($prev) {
        try {
            if (!$prev || !$prev.length) return;
            const $allBtn = $prev.find('.sr-fc-gear-all-btn').first();
            if (!$allBtn.length) return;
            let anyClosed = false;
            $prev.find('.sr-fc-preview-gear').each((_i, el) => {
                const $gbox = $(el);
                const _k = 'fcgear:' + ($gbox.attr('data-root-ref') || '') + ':' + ($gbox.attr('data-node-ref') || '');
                if (!this._isExpanded(_k)) anyClosed = true;
            });
            $allBtn.text(anyClosed ? 'Expand all gear' : 'Collapse all gear');
        } catch (_) { /* non-fatal */ }
    }

    _restoreExpandedGearPreviews() {
        try {
            const $btns = this._$el.find('.stats-report-gear-toggle-btn');
            $btns.each((_i, el) => {
                const $btn = $(el);
                const resultId = $btn.data('result-id');
                if (resultId == null) return;
                if ($btn.attr('data-expanded') === '1') return; // already open
                if (this._isExpanded(`gear:${resultId}`)) {
                    this._toggleGearPreview(resultId, $btn, true);
                }
            });
        } catch (_) { /* non-fatal */ }
    }

    /**
     * Small per-subcategory "Reset" button injected into each group header
     * (skill / chest / new-item kind / target-category / target-item). Scoped
     * sibling of the section-level Reset — clears ONLY this subgroup's saved
     * results so it recomputes fresh on the next run, leaving every other
     * subgroup's cached results intact. flex:0 0 auto so it never stretches the
     * header; the .stats-report-subcat-reset-btn handler stopPropagation()s so
     * the click doesn't also toggle the group's collapse.
     */
    _subcatResetBtn() {
        return `<button class="button button-secondary stats-report-subcat-reset-btn"
            title="Reset only this subcategory's saved results so it recomputes fresh on the next run. Other subcategories and your character/gear data are untouched."
            style="margin:0 0 0 8px;padding:1px 7px;font-size:0.72em;line-height:1.4;flex:0 0 auto">Reset</button>`;
    }

    /**
     * Build the reset scope(s) for a group header from its data-* attributes.
     * Returns a list of {subcategory, leaf?} matching the backend contract.
     * A cat-header in xp/coins (Gathering/Artisan/Utility) is a pure UI bucket
     * with no stored key, so it expands to one scope per child skill-group.
     */
    _scopesForHeader(category, $header) {
        const isCat = $header.hasClass('stats-report-cat-header');
        const scopes = [];
        if (category === 'chests' || category === 'chests_recipes') {
            const cn = $header.attr('data-chest-group');
            if (cn) scopes.push({ subcategory: chestSubcategory(cn) });
        } else if (category === 'target_items') {
            if (isCat) {
                const catSlug = ($header.attr('data-cat-group') || '').toLowerCase();
                if (catSlug) scopes.push({ subcategory: catSlug });
            } else {
                const sc = targetItemScope($header.attr('data-skill-group'));
                if (sc) scopes.push(sc);
            }
        } else if (category === 'new_items') {
            const k = ($header.attr('data-skill-group') || '').toLowerCase();
            if (k) scopes.push({ subcategory: k });
        } else { // xp / coins
            if (isCat) {
                // Category bucket -> one scope per child skill-group.
                const $group = $header.closest('.stats-report-cat-group');
                $group.find('.stats-report-skill-group[data-skill-group]').each((_i, g) => {
                    const sk = (g.getAttribute('data-skill-group') || '').toLowerCase();
                    if (sk) scopes.push({ subcategory: sk });
                });
            } else {
                const sk = ($header.attr('data-skill-group') || '').toLowerCase();
                if (sk) scopes.push({ subcategory: sk });
            }
        }
        return scopes;
    }

    /** Thin instance wrapper over the pure rowMatchesResetScope helper. */
    _rowMatchesResetScope(category, row, scope) {
        return rowMatchesResetScope(category, row, scope);
    }

    /**
     * Top-level section (e.g. "Best XP/Leveling Activity per Skill").
     * Header is collapsible; body groups rows by Gathering/Artisan/Utility
     * → individual skill (or by chest name for chests/chests_recipes).
     */
    _renderSection(cat, rows) {
        const sectionKey = `section:${cat.key}`;
        const expanded = this._isExpanded(sectionKey);
        let groupingMode = 'skill';
        if (cat.key === 'chests' || cat.key === 'chests_recipes') groupingMode = 'chest';
        else if (cat.key === 'new_items') groupingMode = 'kind';
        else if (cat.key === 'target_items') groupingMode = 'target_category';

        return `
            <div class="stats-report-section ${expanded ? 'open' : ''}" data-section="${cat.key}">
                <div class="stats-report-section-header ${cat.key === 'target_items' ? 'stats-report-section-header--has-search' : ''}" data-section="${cat.key}">
                    <span class="stats-report-arrow">▼</span>
                    <h3 style="margin:0;flex:1;text-align:left">${cat.label}</h3>
                    <span class="stats-report-section-meta" style="color:var(--text-muted);font-size:0.85em">${rows.length} results</span>
                    <button class="button button-secondary stats-report-section-reset-btn"
                        data-category="${cat.key}"
                        title="Reset only this category's saved results so it recomputes fresh on the next run. Other categories and your character/gear data are untouched."
                        style="margin:0 0 0 10px;padding:2px 9px;font-size:0.78em;line-height:1.4">Reset</button>
                    ${cat.key === 'target_items' ? `
                        <div class="stats-report-ti-search">
                            <input type="text" id="stats-report-target-items-search-input"
                                placeholder="Search items or activities (name or keyword)…"
                                value="${(this._tiSearchQuery || '').replace(/"/g, '&quot;')}"
                                style="width:100%;padding:6px 10px;border-radius:6px;border:1px solid var(--border-color,#444);background:var(--bg-secondary,#252540);color:var(--text-primary,#eee);font-size:0.9em;box-sizing:border-box" />
                        </div>
                    ` : ''}
                </div>
                <div class="stats-report-section-body" style="${expanded ? '' : 'display:none'}">
                    ${groupingMode === 'skill'
                        ? this._renderSectionGroupedBySkill(cat.key, rows)
                        : groupingMode === 'kind'
                            ? this._renderSectionGroupedByKind(cat.key, rows)
                            : groupingMode === 'target_category'
                                ? this._renderSectionGroupedByTargetCategory(cat.key, rows)
                                : this._renderSectionGroupedByChest(cat.key, rows)}
                </div>
            </div>
        `;
    }

    /**
     * Lightweight incremental refresh of the Fastest Craft items DURING a run:
     * pull the server's growing fastest_craft_results and update
     * _fastestCraftItems (+ the "Solving N/M" banner) so the FC section streams
     * in like every other category. Unlike _loadFastestCraftResults it schedules
     * NO re-poll timer and runs NO completion/finalize logic — the main poll
     * loop owns cadence and the is_complete path owns finalize. Best-effort.
     */
    async _refreshFastestCraftItems(runCategories) {
        let cats = runCategories;
        if (typeof cats === 'string') {
            try { cats = JSON.parse(cats); } catch (_) { cats = []; }
        }
        const included = Array.isArray(cats) && cats.includes('fastest_craft')
            && !!window._featureFlags?.fastest_craft_goals;
        if (!included) return;
        const resp = await fetch('/api/fastest-craft/results').then(r => (r.ok ? r.json() : null));
        const items = (resp && resp.count > 0 && resp.items) ? Object.values(resp.items) : [];
        this._fastestCraftItems = items
            .map(it => ({ ...it, _steps: this._fastestCraftSteps(it) }))
            .sort((a, b) => (a._steps ?? Infinity) - (b._steps ?? Infinity)
                || String(a.output_name || a.item_ref).localeCompare(String(b.output_name || b.item_ref)));
        try {
            const st = await fetch('/api/fastest-craft/run-status').then(r => (r.ok ? r.json() : null));
            const active = !!st && (st.status === 'running' || st.status === 'pending');
            this._fastestCraftRunning = active
                ? { done: Number(st.done) || 0, total: Number(st.total) || 0 }
                : this._fastestCraftRunning;
        } catch (_) { /* banner is best-effort */ }
    }

    /**
     * Load stored Fastest Craft rows when the latest run included the
     * fastest_craft category, then re-render the results. While a background
     * Fastest Craft compute is still running (local-compute runs host it in a
     * server thread), re-poll until it settles.
     */
    /** True if a run's categories include Steps per Recipe (and the feature is
     *  on). Used to defer the initial-status paint to _loadFastestCraftResults
     *  so the report renders once, not twice, on return. */
    _fcRunIncludesCategory(cats) {
        if (typeof cats === 'string') {
            try { cats = JSON.parse(cats); } catch (_) { cats = []; }
        }
        return Array.isArray(cats) && cats.includes('fastest_craft')
            && !!(window._featureFlags && window._featureFlags.fastest_craft_goals);
    }

    async _loadFastestCraftResults(runCategories) {
        let cats = runCategories;
        if (typeof cats === 'string') {
            try { cats = JSON.parse(cats); } catch (_) { cats = []; }
        }
        if (this._fastestCraftPollTimer) {
            clearTimeout(this._fastestCraftPollTimer);
            this._fastestCraftPollTimer = null;
        }
        const featureOn = !!window._featureFlags?.fastest_craft_goals;
        const inThisRun = Array.isArray(cats) && cats.includes('fastest_craft');
        if (!featureOn) {
            const releasedHold = !!this._fcHoldActive;
            this._fcHoldActive = false;
            const hadItems = this._fastestCraftItems.length > 0;
            if (hadItems) {
                this._fastestCraftItems = [];
                this._fastestCraftRunning = null;
            }
            if (hadItems || releasedHold) this._renderResults();
            return;
        }
        // Feature ON: ALWAYS load stored Steps-per-Recipe rows, even when THIS
        // run didn't include fastest_craft. FC results persist across runs (they
        // are not re-solved every run like the other categories), so a later run
        // of other goals must NOT blank the section. Only release the render hold
        // when this run skipped FC.
        if (!inThisRun) this._fcHoldActive = false;
        try {
            const resp = await fetch('/api/fastest-craft/results').then(r => (r.ok ? r.json() : null));
            const items = (resp && resp.count > 0 && resp.items) ? Object.values(resp.items) : [];
            this._fastestCraftItems = items
                .map(it => ({ ...it, _steps: this._fastestCraftSteps(it) }))
                .sort((a, b) => (a._steps ?? Infinity) - (b._steps ?? Infinity)
                    || String(a.output_name || a.item_ref).localeCompare(String(b.output_name || b.item_ref)));
            const st = await fetch('/api/fastest-craft/run-status').then(r => (r.ok ? r.json() : null));
            // Surface Fastest Craft's own progress (done/total) so a run that
            // selected ONLY fastest_craft doesn't look like "0/0 nothing ran" —
            // the goals-report job bar is 0 in that case because FC isn't a
            // regular job. We show a dedicated "Solving N/M items…" banner in the
            // FC section instead (see _renderFastestCraftSection), driven here.
            const active = !!st && (st.status === 'running' || st.status === 'pending');
            const wasActive = !!this._fastestCraftRunning;
            const heldBefore = !!this._fcHoldActive;
            this._fastestCraftRunning = active
                ? { done: Number(st.done) || 0, total: Number(st.total) || 0 }
                : null;
            // FC done -> release the unified-render hold BEFORE painting so the
            // full report (regular + Steps per Recipe) renders in one shot.
            if (!active && this._fcHoldActive) this._fcHoldActive = false;
            if (this._isPageOpen) this._renderResults();
            if (active && this._isPageOpen) {
                // Keep the progress card visible and the MAIN bar moving while
                // Fastest Craft computes server-side — this is what makes a
                // local (Pyodide) FC-only run show N/M instead of 0/0 (the base
                // job bar is 0/0 because Pyodide has no regular jobs to run).
                this._showProgressSection();
                this._updateProgressBar();
                this._fastestCraftPollTimer = setTimeout(
                    () => this._loadFastestCraftResults(cats), 5000);
            } else if (!active && (wasActive || heldBefore)) {
                // FC just finished (server background task ended, or local path
                // where FC was already done at is_complete). Now that the base
                // run is done too, finalize the progress UI + run summary. The
                // (wasActive || heldBefore) guard keeps this from firing on a
                // passive page-open of an already-finished run.
                this._updateProgressBar();
                if (!this._isRunning) {
                    this._hideProgressSection();
                    this._showRunSummary();
                }
            }
        } catch (err) {
            console.warn('[StatsReportPage] fastest-craft results fetch failed:', err);
        }
    }

    /** Fewest steps/craft: Normal quality, else the min across qualities. */
    _fastestCraftSteps(item) {
        const headline = (item && item.headline) || {};
        const normal = headline.Normal && headline.Normal.total_steps;
        if (normal != null) return normal;
        const vals = Object.values(headline)
            .map(h => h && h.total_steps)
            .filter(v => v != null && Number.isFinite(Number(v)))
            .map(Number);
        return vals.length ? Math.min(...vals) : null;
    }

    _renderFastestCraftSection() {
        const items = this._fastestCraftItems;
        if (!items.length) return '';
        this._ensureFastestCraftCategories();
        const key = 'fastest_craft';
        const expanded = this._isExpanded(`section:${key}`);
        const QUALS = ['Normal', 'Good', 'Great', 'Excellent', 'Perfect', 'Eternal'];
        if (!this._fcRowQuality) this._fcRowQuality = {};

        // Master-group meta (label/icon/color) + display order from the WTO taxonomy.
        const groupMeta = {};
        for (const g of (this._fastestCraftGroups || [])) groupMeta[g.key] = g;
        const masterOrder = (this._fastestCraftGroups || []).map(g => g.key);
        const order = masterOrder.length ? masterOrder : ['gear', 'tools', 'cons', 'mat'];

        // Preferred category (chip) order per master = chip order in the taxonomy.
        const catOrderByGroup = {};
        for (const g of (this._fastestCraftGroups || [])) {
            catOrderByGroup[g.key] = (g.chips || []).map(c => c.label);
        }

        // Row's displayed quality (per item) — defaults to Normal, switchable
        // via the per-row dropdown. Normal always exists for every output.
        const rowQ = (it) => this._fcRowQuality[it.item_ref] || 'Normal';

        // Bucket items: master -> category(label) -> [items]. Grouping is now by
        // CATEGORY (the chip, e.g. "Toolboxes" / "Plank"), mirroring Target
        // Items — the category is the sub-group (icon + its own color), NOT a
        // pill on the row, and NOT the quality (quality is a per-row dropdown).
        const byGroupCat = {};
        for (const it of items) {
            const gk = it.group || 'mat';
            const cats = (it.categories && it.categories.length) ? it.categories : ['Other'];
            for (const c of cats) {
                const m = (byGroupCat[gk] = byGroupCat[gk] || {});
                (m[c] = m[c] || []).push(it);
            }
        }

        let body = '';
        for (const gk of order) {
            const cats = byGroupCat[gk];
            if (!cats) continue;
            const meta = groupMeta[gk] || { label: gk, color: 'var(--text-secondary)', icon: '' };
            const masterColor = meta.color || 'var(--text-secondary)';
            const catExpanded = this._isExpanded(`category:${key}:${gk}`);
            const iconHtml = meta.icon
                ? `<img src="${escapeHtml(meta.icon)}" alt="" width="32" height="32" onerror="this.style.display='none'">`
                : '';

            // Category (chip) subsections, in taxonomy order then any extras alpha.
            const present = Object.keys(cats);
            const known = (catOrderByGroup[gk] || []).filter(c => present.includes(c));
            const ordered = known.concat(present.filter(c => !known.includes(c)).sort());

            let catBody = '';
            let masterCount = 0;
            for (const catLabel of ordered) {
                const chip = this._fastestCraftChipByLabel[catLabel]
                    || { label: catLabel, color: masterColor };
                const chipColor = chip.color || masterColor;   // DISTINCT from master -> clean 2-tone nesting
                // One row per item, ordered ALPHABETICALLY by item name (not by
                // steps). All rows shown — no podium/"show more" collapsing. The
                // per-row left bar is recolored from the item icon async
                // (_applyFastestCraftRowColors), matching Target Items.
                const seen = new Set();
                const rows = cats[catLabel]
                    .filter(it => (seen.has(it.item_ref) ? false : seen.add(it.item_ref)))
                    .map(it => ({ it, steps: this._fcRowSteps(it, rowQ(it)) }))
                    .filter(x => x.steps != null)
                    .sort((a, b) => String(a.it.output_name || a.it.item_ref)
                        .localeCompare(String(b.it.output_name || b.it.item_ref),
                            undefined, { sensitivity: 'base', numeric: true }));
                if (!rows.length) continue;
                masterCount += rows.length;
                // Steps/craft gradient domain: min/max across EVERY (item,
                // variant, quality) cell in this category, so the green→red
                // scale is stable regardless of which quality each row shows.
                let gLo = Infinity, gHi = -Infinity;
                for (const x of rows) {
                    for (const v of this._fcAllStepValues(x.it)) {
                        if (v < gLo) gLo = v;
                        if (v > gHi) gHi = v;
                    }
                }
                const sg = `${gk}::${catLabel}`;             // unique skill-group key per (master, category)
                const sgExpanded = this._isExpanded(`skill:${key}:${sg}`);
                const total = rows.length;
                const catIcon = fastestCraftChipIconHtml(chip, 28);
                catBody += `
                    <div class="stats-report-skill-group ${sgExpanded ? 'open' : ''}"
                         data-section="${key}" data-skill-group="${sg}"
                         style="--chip-color:${chipColor};--glow-color:${chipColor}">
                        <div class="stats-report-side-collapse" data-target="skill-group" title="Collapse / expand"></div>
                        <div class="stats-report-skill-header" data-section="${key}" data-skill-group="${sg}">
                            <span class="stats-report-arrow">▼</span>
                            ${catIcon}
                            <span style="flex:1;text-align:left;font-weight:600">${escapeHtml(catLabel)}</span>
                            <span class="stats-report-group-meta">${total} item${total === 1 ? '' : 's'}</span>
                        </div>
                        <div class="stats-report-skill-body" style="${sgExpanded ? '' : 'display:none'}">
                            ${rows.map(x => this._renderFastestCraftRow(x.it, rowQ(x.it), x.steps, chipColor, this._fcStepsGradientColor(x.steps, gLo, gHi))).join('')}
                        </div>
                    </div>`;
            }
            if (!catBody) continue;
            body += `
                <div class="stats-report-cat-group ${catExpanded ? 'open' : ''}"
                     data-section="${key}" data-cat-group="${gk}"
                     data-group-name="${escapeHtml(meta.label || gk)}"
                     style="--cat-color:${masterColor};--glow-color:${masterColor}">
                    <div class="stats-report-side-collapse" data-target="cat-group" title="Collapse / expand"></div>
                    <div class="stats-report-cat-header" data-section="${key}" data-cat-group="${gk}">
                        <span class="stats-report-arrow">▼</span>
                        ${iconHtml}
                        <h4 style="margin:0;flex:1;text-align:left">${escapeHtml(meta.label || gk)}</h4>
                        <span class="stats-report-group-meta">${masterCount} item${masterCount === 1 ? '' : 's'}</span>
                        ${this._fcResetBtn({ scope: 'category', group: gk })}
                    </div>
                    <div class="stats-report-cat-body" style="${catExpanded ? '' : 'display:none'}">
                        ${catBody}
                    </div>
                </div>`;
        }

        const runSearchGroups = body;
        return `
            <div class="stats-report-section ${expanded ? 'open' : ''}" data-section="${key}">
                <div class="stats-report-section-header stats-report-section-header--has-search" data-section="${key}">
                    <span class="stats-report-arrow">▼</span>
                    <h3 style="margin:0;flex:1;text-align:left">Steps per Recipe</h3>
                    <span class="stats-report-section-meta" style="color:var(--text-muted);font-size:0.85em">${items.length} results</span>
                    ${this._fcResetBtn({ scope: 'all' })}
                    <div class="stats-report-ti-search">
                        <input type="text" id="stats-report-fc-search-input"
                            placeholder="Search recipes (item name)…"
                            value="${(this._fcSearchQuery || '').replace(/"/g, '&quot;')}"
                            style="width:100%;padding:6px 10px;border-radius:6px;border:1px solid var(--border-color,#444);background:var(--bg-secondary,#252540);color:var(--text-primary,#eee);font-size:0.9em;box-sizing:border-box" />
                    </div>
                </div>
                <div class="stats-report-section-body" style="${expanded ? '' : 'display:none'}">
                    ${runSearchGroups}
                </div>
            </div>`;
    }

    /** Per-row "with owned materials" flag map (item_ref -> true). Default
     *  OFF: FC shows FROM-SCRATCH steps (total_steps). When a row's flag is on,
     *  it shows the banked (owned-deducted) number instead. Persisted to the
     *  session's ui_config (ui.fcOwnedMaterials) + localStorage fallback. The
     *  gear/route solve is unchanged either way — banked is pure arithmetic on
     *  the stored from-scratch solve. */
    _fcOwnedMap() {
        if (!this._fcOwned) {
            let m = null;
            try {
                if (store && store.state && store.state.ui && store.state.ui.fcOwnedMaterials) {
                    m = store.state.ui.fcOwnedMaterials;
                }
            } catch (_) { /* fall through */ }
            if (!m) {
                try { const raw = localStorage.getItem('stats_report_fc_owned_v1'); if (raw) m = JSON.parse(raw); } catch (_) { /* ignore */ }
            }
            this._fcOwned = (m && typeof m === 'object' && !Array.isArray(m)) ? m : {};
        }
        return this._fcOwned;
    }

    _persistFcOwned() {
        const m = this._fcOwned || {};
        try { localStorage.setItem('stats_report_fc_owned_v1', JSON.stringify(m)); } catch (_) { /* ignore */ }
        try {
            if (store && store.state) { if (!store.state.ui) store.state.ui = {}; store.state.ui.fcOwnedMaterials = m; }
            const uuid = store && store.state && store.state.session && store.state.session.uuid;
            if (uuid && api && typeof api.updateConfig === 'function') {
                api.updateConfig(uuid, 'ui.fcOwnedMaterials', m);   // server-persist, best-effort
            }
        } catch (_) { /* non-fatal — localStorage holds it */ }
    }

    /** Whether this row currently shows the owned-deducted (banked) number. */
    _fcUseBanked(it) { return !!(this._fcOwnedMap()[it && it.item_ref]); }

    /** Pick the shown steps from a headline/variant cell: from-scratch
     *  (total_steps) by default, banked (with_banked_steps) when the row's
     *  "with owned materials" flag is on. Falls back to the other field if the
     *  preferred one is absent. */
    _fcCellVal(it, h) {
        if (!h) return null;
        // A real craft never costs <= 0 steps; treat a stored 0/negative value
        // (a stale/degenerate solve) as "no value" so it never renders as
        // "0 steps". Falls back to the other field, else null -> row shows "—".
        const pos = (x) => (x != null && Number.isFinite(Number(x)) && Number(x) > 0) ? Number(x) : null;
        const useB = this._fcUseBanked(it);
        let v = useB ? pos(h.with_banked_steps) : pos(h.total_steps);
        if (v == null) v = useB ? pos(h.total_steps) : pos(h.with_banked_steps);
        return v;
    }

    /** Steps/craft for one item at a quality tier (owned-flag aware). */
    _fcQualitySteps(it, q) {
        return this._fcCellVal(it, (it.headline || {})[q]);
    }

    /** Steps/craft for a specific input variant ('normal'|'fine') at quality q. */
    _fcVariantSteps(it, variant, q) {
        return this._fcCellVal(it, ((it.variants || {})[variant] || {})[q]);
    }

    /** Material/Consumable rows get a Normal/Fine input-variant dropdown, but
     *  only when a fine variant was actually solved (has data). Items
     *  (gear/tools) never show it — fine inputs don't apply to their rows. */
    _fcHasVariantSelector(it) {
        const g = (it && it.group) || 'mat';
        if (g !== 'mat' && g !== 'cons') return false;
        const fine = (it.variants || {}).fine || {};
        return Object.values(fine).some(v =>
            v && (v.total_steps != null || v.with_banked_steps != null));
    }

    /** The input variant a row currently shows: an explicit user pick, else the
     *  variant that owns the headline (min) at this quality — so the default
     *  number matches what was shown before the selector existed. */
    _fcRowVariantFor(it, q) {
        const picked = this._fcRowVariant && this._fcRowVariant[it.item_ref];
        if (picked === 'normal' || picked === 'fine') return picked;
        return this._fcFineWins(it, q) ? 'fine' : 'normal';
    }

    /** Steps shown for a row: variant-aware for Material/Consumable rows with a
     *  Normal/Fine selector, else the headline (min across variants). */
    _fcRowSteps(it, q) {
        if (this._fcHasVariantSelector(it)) {
            const s = this._fcVariantSteps(it, this._fcRowVariantFor(it, q), q);
            if (s != null) return s;
        }
        return this._fcQualitySteps(it, q);
    }

    /** Every (variant, quality) steps value for an item — the domain used to
     *  scale the per-category green→red steps/craft gradient so it covers ALL
     *  qualities, not just each row's current one. */
    _fcAllStepValues(it) {
        // FIXED gradient domain: the FROM-SCRATCH headline (min across variants)
        // at every quality. Deliberately independent of the row's current
        // quality / variant / "with owned materials" toggle, so a given steps
        // value always maps to the SAME color across re-renders (toggling one
        // row never recolors the others). Using the headline min (not both
        // variants' cells) avoids the non-displayed variant's larger cells
        // inflating the category max.
        const hl = it.headline || {};
        const out = [];
        for (const q of Object.keys(hl)) {
            const v = hl[q] && hl[q].total_steps;
            if (v != null && Number.isFinite(Number(v)) && Number(v) > 0) out.push(Number(v));
        }
        return out;
    }

    /** Green (fewest steps) → red (most) gradient color for a steps value within
     *  a category's [lo, hi] domain. Dark enough (L=35%) that white text stays
     *  readable even at the yellow midpoint. */
    _fcStepsGradientColor(steps, lo, hi) {
        if (steps == null || !Number.isFinite(Number(steps))) return 'var(--text-secondary)';
        let t = (Number.isFinite(lo) && Number.isFinite(hi) && hi > lo)
            ? (Number(steps) - lo) / (hi - lo) : 0;
        t = Math.max(0, Math.min(1, t));
        const hue = Math.round(120 * (1 - t));   // 120 = green … 0 = red
        return `hsl(${hue}, 70%, 35%)`;
    }

    /** 4-direction drop-shadow outline for an FC row icon. Reflects the row's
     *  shown quality (rarity color); a fine-variant row outlines in the fine
     *  color so switching Normal<->Fine recolors the icon just like quality. */
    _fcIconOutline(q, variant) {
        const c = (variant === 'fine')
            ? 'var(--fine-color)'
            : `var(--rarity-${FC_QUALITY_RARITY[q] || 'common'}-border)`;
        return `drop-shadow(1px 0 0 ${c}) drop-shadow(-1px 0 0 ${c})`
            + ` drop-shadow(0 1px 0 ${c}) drop-shadow(0 -1px 0 ${c})`;
    }

    /** 4-direction outline in an item's BASE RARITY color (from the catalog).
     *  Used for a preview ROOT that cannot be fine (gear/tools like the log
     *  splitter / miner's magnet): its border should read the item's rarity
     *  (e.g. rare), NOT the craft-quality tier. null when rarity is unknown
     *  (catalog not loaded) so the caller falls back to the quality color. */
    /** True when the node's item has a Fine variant (materials/consumables that
     *  can be fine). Gear/tools have none, so they border by rarity, never fine.
     *  Reads the catalog's has_fine_material flag; unknown item => treat as
     *  can't-be-fine so it falls back to a rarity border. */
    _fcNodeCanBeFine(node) {
        try {
            const items = (window.api && window.api._catalogCache
                && window.api._catalogCache.items) || [];
            const ref = node && node.item_ref;
            const nm = (node && node.name || '').toLowerCase();
            const fi = items.find(it => (ref && (it.id === ref || it.uuid === ref))
                || (nm && it.name && it.name.toLowerCase() === nm));
            return !!(fi && (fi.has_fine_material || fi.has_fine));
        } catch (_) { return false; }
    }

    _fcRootRarityOutline(node) {
        try {
            const items = (window.api && window.api._catalogCache
                && window.api._catalogCache.items) || [];
            const ref = node && node.item_ref;
            const nm = (node && node.name || '').toLowerCase();
            const fi = items.find(it => (ref && (it.id === ref || it.uuid === ref))
                || (nm && it.name && it.name.toLowerCase() === nm));
            const rarity = (fi && fi.rarity) ? String(fi.rarity).toLowerCase() : null;
            if (!rarity) return null;
            const c = `var(--rarity-${rarity}-border)`;
            return `drop-shadow(1px 0 0 ${c}) drop-shadow(-1px 0 0 ${c})`
                + ` drop-shadow(0 1px 0 ${c}) drop-shadow(0 -1px 0 ${c})`;
        } catch (_) { return null; }
    }

    /** Normal/Fine input-variant dropdown for an FC Material/Consumable row —
     *  same crafting-tree selector markup/animation as the quality dropdown. */
    _fcVariantSelectorHtml(ref, current) {
        // Darker fine background (vs the light --fine-color #B1F7ED, which made
        // the white "Fine" text unreadable). Mirrors the quality dropdown's
        // bg + darker-border formatting. Normal reuses the common rarity colors.
        const VBG = { normal: 'var(--rarity-common)', fine: '#0e7a70' };
        const VBORDER = { normal: 'var(--rarity-common-border)', fine: 'var(--fine-color)' };
        const VLABEL = { normal: 'Normal', fine: 'Fine' };
        const cur = (current === 'fine') ? 'fine' : 'normal';
        const btnStyle = `background:${VBG[cur]};border:2px solid ${VBORDER[cur]};`;
        const items = ['normal', 'fine'].map(v =>
            `<div class="target-item quality-item variant-item" data-value="${v}" style="background:${VBG[v]};color:#fff;"><span>${VLABEL[v]}</span></div>`
        ).join('');
        return `<div class="target-selector sr-fc-vsel" data-item-ref="${ref}" style="margin:0;display:inline-block;vertical-align:middle;width:150px">
            <div class="target-dropdown-button" style="${btnStyle}width:100%;box-sizing:border-box">
                <div class="target-dropdown-value"><span style="color:#fff">${VLABEL[cur]}</span></div>
                <button class="target-dropdown-toggle" type="button"><span class="expand-arrow">▼</span></button>
            </div>
            <div class="target-dropdown sr-fc-vpanel" data-item-ref="${ref}" style="display:none;">${items}</div>
        </div>`;
    }

    /** Float an open FC dropdown panel with position:fixed so it renders on top
     *  of everything. FC rows use isolation:isolate, which traps an absolutely
     *  positioned panel's z-index inside the row (later rows paint over it) and
     *  can clip it. Fixed positioning escapes to the viewport stacking context.
     *  Flips upward when there isn't room below. */
    _fcFloatPanel($sel, $panel) {
        try {
            const btn = $sel.find('.target-dropdown-button')[0];
            const panel = $panel[0];
            if (!btn || !panel) return;
            const r = btn.getBoundingClientRect();
            const vh = window.innerHeight || document.documentElement.clientHeight || 800;
            const n = panel.children.length || 1;
            const estH = Math.min(300, n * 44 + 8);
            const openUp = (r.bottom + 6 + estH > vh) && (r.top - 6 - estH > 0);
            panel.style.position = 'fixed';
            panel.style.right = 'auto';
            panel.style.left = Math.round(r.left) + 'px';
            panel.style.minWidth = Math.round(r.width) + 'px';
            panel.style.zIndex = '10001';
            if (openUp) {
                panel.style.top = 'auto';
                panel.style.bottom = Math.round(vh - r.top + 6) + 'px';
            } else {
                panel.style.bottom = 'auto';
                panel.style.top = Math.round(r.bottom + 6) + 'px';
            }
        } catch (_) { /* non-fatal — falls back to CSS absolute */ }
    }

    /** Close any open FC quality / variant dropdown panels. */
    _fcCloseAllPanels() {
        if (!this._$el || !this._$el.find) return;
        this._$el.find('.sr-fc-qpanel:visible, .sr-fc-vpanel:visible').slideUp(120)
            .closest('.target-selector').find('.expand-arrow').removeClass('expanded');
    }

    /** Close every open FC dropdown panel EXCEPT $keep — so opening one
     *  (quality or variant) collapses the other, which stopPropagation on the
     *  toggle button otherwise prevents the document outside-handler from doing. */
    _fcCloseOtherPanels($keep) {
        if (!this._$el || !this._$el.find) return;
        const keepEl = ($keep && $keep[0]) || null;
        this._$el.find('.sr-fc-qpanel:visible, .sr-fc-vpanel:visible, .sr-fc-rpanel:visible').each((_i, el) => {
            if (el === keepEl) return;
            $(el).slideUp(120).closest('.target-selector')
                .find('.expand-arrow').removeClass('expanded');
        });
    }

    /** True when the fine-materials variant wins (<= normal) at this quality. */
    _fcFineWins(it, q) {
        const n = ((it.variants || {}).normal || {})[q];
        const f = ((it.variants || {}).fine || {})[q];
        const nv = this._fcCellVal(it, n);
        const fv = this._fcCellVal(it, f);
        if (fv == null) return false;
        if (nv == null) return true;
        return Number(fv) <= Number(nv);
    }

    /** Crafting-tree-style target-quality dropdown for an FC row (same markup,
     * CSS classes, colors and slide animation as the Column-3 selector). */
    _fcQualitySelectorHtml(ref, current, availQ) {
        const bg = FC_QUALITY_BG[current] || '';
        const border = FC_QUALITY_BORDER[current] || '';
        const btnStyle = bg ? `background:${bg};border:2px solid ${border};` : '';
        const items = availQ.map(qq =>
            `<div class="target-item quality-item" data-value="${escapeHtml(qq)}" style="background:${FC_QUALITY_BG[qq] || ''};"><span>${escapeHtml(qq)}</span></div>`
        ).join('');
        return `<div class="target-selector sr-fc-qsel" data-item-ref="${ref}" style="margin:0;display:inline-block;vertical-align:middle;width:auto;min-width:104px;max-width:150px">
            <div class="target-dropdown-button" style="${btnStyle}width:100%;box-sizing:border-box">
                <div class="target-dropdown-value"><span>${escapeHtml(current)}</span></div>
                <button class="target-dropdown-toggle" type="button"><span class="expand-arrow">▼</span></button>
            </div>
            <div class="target-dropdown sr-fc-qpanel" data-item-ref="${ref}" style="display:none;">${items}</div>
        </div>`;
    }

    /** Stylized route dropdown (same widget as the quality selector) for an
     *  item made by 2+ routes — each producing recipe AND each gather route
     *  (e.g. Ectoplasm via Smelt/Cook/Cut/Weave + Ghost tag). Sorted cheapest
     *  first, each row shows its steps/craft. The button shows the selected
     *  route's skill and a red "!" when any route is stale (a losing skill got
     *  new gear — reoptimize to refresh). Returns '' for single-route items. */
    _fcRouteSelectorHtml(ref, variant, quality, it) {
        const rmap = ((it.routes || {})[variant || 'normal']) || {};
        const routes = rmap[quality] || [];
        if (!routes || routes.length < 2) return '';
        const cap = (s) => (s ? String(s).charAt(0).toUpperCase() + String(s).slice(1) : s);
        const sel = routes.find(r => r.is_selected) || routes[0];
        const anyStale = routes.some(r => r.is_stale);
        const btnLabel = cap(sel.skill) || sel.source_id || sel.route_key;
        const staleDot = anyStale
            ? `<span title="New gear for one of these skills — reoptimize to refresh the routes" style="display:inline-flex;align-items:center;justify-content:center;width:14px;height:14px;border-radius:50%;background:#e53935;color:#fff;font-size:0.68em;font-weight:700;margin-left:4px">!</span>`
            : '';
        const items = routes.map(r => {
            const stale = r.is_stale
                ? `<span style="color:#e53935;font-weight:700;margin-left:4px" title="Reoptimize to refresh this route">!</span>` : '';
            const chk = r.is_selected ? '✓ ' : '';
            const steps = (r.steps_per_craft != null) ? formatFixed(r.steps_per_craft, 1) : '—';
            return `<div class="target-item fc-route-item${r.is_selected ? ' selected' : ''}" data-value="${escapeHtml(r.route_key)}" title="${escapeHtml(r.label || '')}">
                <span style="display:flex;justify-content:space-between;gap:8px;width:100%;align-items:center">
                    <span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${chk}${escapeHtml(cap(r.skill) || r.source_id || r.route_key)}${stale}</span>
                    <span style="opacity:0.8;font-size:0.85em;flex:0 0 auto">${steps}</span>
                </span></div>`;
        }).join('');
        return `<div class="target-selector sr-fc-route" data-item-ref="${ref}" data-variant="${escapeHtml(variant || 'normal')}" data-quality="${escapeHtml(quality)}" style="margin:0;display:inline-block;vertical-align:middle;width:auto;min-width:120px;max-width:190px">
            <div class="target-dropdown-button" style="width:100%;box-sizing:border-box">
                <div class="target-dropdown-value"><span>${escapeHtml(btnLabel)}${staleDot}</span></div>
                <button class="target-dropdown-toggle" type="button"><span class="expand-arrow">▼</span></button>
            </div>
            <div class="target-dropdown sr-fc-rpanel" data-item-ref="${ref}" style="display:none;">${items}</div>
        </div>`;
    }

    /** Re-render ONE Steps-per-Recipe row in place (used by the "with owned
     *  materials" toggle). Rebuilding the whole category on every check made
     *  the page jump and re-rendered sibling rows that didn't change; this
     *  swaps only the toggled row. Preserves the icon-derived left-bar color
     *  and an open preview. Returns false (caller falls back to a full render)
     *  if the row can't be resolved. */
    _fcRerenderRow(ref) {
        try {
            const it = (this._fastestCraftItems || []).find(x => x.item_ref === ref);
            const $root = this._$el || $(document);
            const $row = $root.find(`.stats-report-result-row[data-item-ref="${ref}"]`).first();
            if (!it || !$row.length) return false;
            const q = (this._fcRowQuality || {})[ref] || 'Normal';
            const steps = this._fcRowSteps(it, q);
            if (steps == null) return false;
            // Stable gradient domain = every cell of this category's rows
            // (toggle-independent), so only THIS row's color moves.
            const $grp = $row.closest('.stats-report-skill-group');
            let gLo = Infinity, gHi = -Infinity;
            const sibRefs = $grp.length
                ? $grp.find('.stats-report-result-row').map((_, el) => el.getAttribute('data-item-ref')).get()
                : [ref];
            for (const r of sibRefs) {
                const sit = (this._fastestCraftItems || []).find(x => x.item_ref === r);
                if (!sit) continue;
                for (const v of this._fcAllStepValues(sit)) { if (v < gLo) gLo = v; if (v > gHi) gHi = v; }
            }
            if (!Number.isFinite(gLo)) { gLo = steps; gHi = steps; }
            const chipColor = ($grp.length && $grp[0].style.getPropertyValue('--chip-color')) || '#888';
            const metricColor = this._fcStepsGradientColor(steps, gLo, gHi);
            // Preserve the async icon-derived left bar + any open preview.
            const prevBorder = $row[0].style.borderLeftColor;
            const $oldPrev = $row.find('.sr-fc-preview').first();
            const prevOpen = $oldPrev.length && $oldPrev.css('display') !== 'none';
            const prevHtml = prevOpen ? $oldPrev.html() : null;
            $row.replaceWith(this._renderFastestCraftRow(it, q, steps, chipColor, metricColor));
            const $new = $root.find(`.stats-report-result-row[data-item-ref="${ref}"]`).first();
            if (!$new.length) return true;
            if (prevBorder) $new[0].style.borderLeftColor = prevBorder;
            if (prevOpen) {
                const $np = $new.find('.sr-fc-preview').first();
                if (prevHtml != null) $np.html(prevHtml);
                $np.css('display', '');
                // Open state = the shared `.expanded` class (rotate(0deg) = ▼
                // down), NOT an inline rotate(180deg) — that pointed the ▼
                // glyph straight UP and, being inline, overrode the class so
                // the preview button's addClass/removeClass could no longer
                // move the arrow (only a full re-render cleared it). Clear any
                // stale inline transform too.
                $new.find('.stats-report-fc-preview-btn .expand-arrow')
                    .addClass('expanded').css('transform', '');
            }
            // Re-wire the (i) material-usage popover on the swapped row — a
            // single-row replace skips _renderResults' wireInfoIcons(), so the
            // new icon had no handler after the "with owned materials" toggle.
            try { wireInfoIcons($new[0]); } catch (_) { /* non-fatal */ }
            return true;
        } catch (_) {
            return false;
        }
    }

    _renderFastestCraftRow(it, q, steps, color, metricColor) {
        const name = it.output_name || it.item_ref;
        const icon = resolveItemIcon({ itemRef: it.item_ref, itemName: it.output_name });
        const ref = escapeHtml(it.item_ref);
        const nameAttr = String(name).replace(/"/g, '&quot;');
        // Quality moved OFF the grouping and onto the row (category is now the
        // sub-group). Default Normal; dropdown lists only qualities with data.
        const QUALS = ['Normal', 'Good', 'Great', 'Excellent', 'Perfect', 'Eternal'];
        const availQ = QUALS.filter(qq => this._fcQualitySteps(it, qq) != null);
        // Only render a quality control when there's more than one quality to
        // pick. Single-quality rows (e.g. plank materials) show NO quality pill.
        const qSel = availQ.length > 1
            ? this._fcQualitySelectorHtml(ref, q, availQ)
            : '';
        // Material/Consumable rows get a Normal/Fine input-variant dropdown; the
        // row's steps + icon outline follow the chosen variant. Item (gear/tools)
        // rows have no variant selector and keep the informational "fine" pill.
        const hasVar = this._fcHasVariantSelector(it);
        const variant = hasVar ? this._fcRowVariantFor(it, q) : null;
        const vSel = hasVar ? this._fcVariantSelectorHtml(ref, variant) : '';
        // Gear/tools rows (no variant selector) that solve cheaper with fine
        // inputs get an italic "Using fine materials" note UNDER the name, in
        // the fine color — replaces the old right-side "fine" pill.
        const fineNote = (!hasVar && this._fcFineWins(it, q))
            ? `<span style="font-style:italic;color:var(--fine-color,#22d3ee);font-size:0.8em">Using fine materials</span>`
            : '';
        const iconOutline = this._fcIconOutline(q, variant);
        // Per-row "with owned materials" toggle. Default OFF (from-scratch).
        // When on, the row shows the banked (owned-deducted) number — pure
        // arithmetic on the same solve, no gear/route change.
        const ownedChecked = this._fcUseBanked(it);
        // (i) popup: nested recipe material breakdown (per-craft qty + owned),
        // from the server-built material_usage_tree. Catalog-structured and
        // owned-independent, so the (i) ALWAYS shows for a craftable with inputs.
        let infoIcon = '';
        const _mlist = this._fcMaterialList(it, q);
        if (_mlist && _mlist.length) {
            const listHtml = this._fcMaterialListHtml(_mlist);
            infoIcon = `<span class="travel-info-icon" role="button" tabindex="0" aria-label="Materials per craft" data-info-title="Materials needed" data-info-html="${listHtml.replace(/"/g, '&quot;')}" style="font-style:normal;flex:0 0 auto">ⓘ</span>`;
        }
        // Own row below the name + quality selector. The label is content-width
        // so the blue (i) sits right next to the checkbox text.
        const ownedRow = `<div class="sr-fc-owned-row" style="display:flex;align-items:center;gap:6px;width:100%;margin-top:4px">
                    <label class="sr-fc-owned" title="Deduct materials you already own (your current stock). Does NOT change the optimized gear/route, just the step math." style="display:flex;align-items:center;gap:6px;font-size:0.82em;color:var(--text-muted,#9aa);cursor:pointer;user-select:none">
                        <input type="checkbox" class="sr-fc-owned-cb" data-item-ref="${ref}"${ownedChecked ? ' checked' : ''} style="margin:0;cursor:pointer">                        <span>with owned materials</span>
                    </label>${infoIcon}</div>`;
        // No per-row (!) on the report. FC staleness shows only on the "what to
        // optimize" pills, never on the steps-per-recipe rows themselves.
        return `
            <div class="stats-report-result-row" data-item-ref="${ref}" data-item-name="${nameAttr}"
                 data-fc-icon="${escapeHtml(icon || '')}"
                 style="border-left:6px solid ${color};isolation:auto">
                <div class="stats-report-row-top" style="display:flex;align-items:center;gap:10px;flex-wrap:wrap">
                    ${icon ? `<img src="${escapeHtml(icon)}" alt="" width="50" height="50" class="stats-report-activity-icon" style="flex-shrink:0;image-rendering:pixelated;filter:${iconOutline}" onerror="this.style.visibility='hidden'">` : ''}
                    <div style="flex:1 1 140px;min-width:130px;display:flex;flex-direction:column;gap:2px;text-align:left">
                        <span class="stats-report-activity-name" style="overflow:hidden;text-overflow:ellipsis">${escapeHtml(name)}</span>
                        ${fineNote}
                    </div>
                    <span style="display:flex;gap:6px;align-items:center;flex-shrink:0;flex-wrap:wrap;justify-content:flex-end">${qSel} ${vSel} ${this._fcRouteSelectorHtml(ref, variant, q, it)} ${this._fcRowResetBtn(ref)}</span>
                </div>
                ${ownedRow}
                <div class="stats-report-metric-row" style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">
                    <span class="stats-report-metric-value" style="background:${metricColor || color};color:#fff;padding:3px 8px;border-radius:4px;font-size:0.95em;text-align:center;font-weight:600">
                        ${steps != null ? formatFixed(steps, 1) : '—'} <span style="font-size:0.75em;opacity:0.8;font-weight:400">steps/craft</span>
                    </span>
                    <button class="button button-secondary stats-report-fc-preview-btn" data-item-ref="${ref}"
                        style="font-size:0.9em;padding:6px 12px" title="Show a mini breakdown tree (steps/item per node)">Preview <span class="expand-arrow" style="display:inline-block;transition:transform 0.15s ease">▼</span></button>
                    <button class="button button-secondary stats-report-fc-tree-btn" data-item-ref="${ref}"
                        style="font-size:0.9em;padding:6px 12px" title="Open this item in the crafting tree">Crafting tree</button>
                    <button class="button button-secondary stats-report-fc-save-btn" data-item-ref="${ref}"
                        style="font-size:0.9em;padding:6px 12px" title="Save the optimized crafting tree at this row's quality/variant">Save</button>
                </div>
                <div class="sr-fc-preview" data-item-ref="${ref}" style="display:none;margin-top:6px;padding:8px 10px;border:1px solid var(--border-color,#444);border-radius:6px;background:var(--bg-secondary,#1c1c2e);font-size:0.85em;overflow-x:auto"></div>
            </div>`;
    }

    /** The effective input variant whose number the row is CURRENTLY showing:
     *  the variant that owns the min of the displayed field (banked when the
     *  "with owned materials" box is on, else from-scratch). This is why a pine
     *  toolbox can read "normal materials" from-scratch but flip to fine once
     *  banked — and the (i) tooltip must follow it. */
    /** The variant the headline wins with "with owned materials" CHECKED
     *  (banked), regardless of the box's current state. The (i) breakdown
     *  always follows this so it shows the fine counts a fine-wanting craft
     *  will use (C3). */
    _fcCheckedWinnerVariant(it, q) {
        const pick = (vv) => {
            const cell = ((it.variants || {})[vv] || {})[q];
            const val = cell && cell.with_banked_steps;
            return (val != null && Number.isFinite(Number(val))) ? Number(val) : null;
        };
        const nv = pick('normal');
        const fv = pick('fine');
        if (fv == null) return 'normal';
        if (nv == null) return 'fine';
        return fv <= nv ? 'fine' : 'normal';
    }

    _fcEffectiveVariant(it, q) {
        const field = this._fcUseBanked(it) ? 'with_banked_steps' : 'total_steps';
        const pick = (vv) => {
            const cell = ((it.variants || {})[vv] || {})[q];
            const val = cell && cell[field];
            return (val != null && Number.isFinite(Number(val))) ? Number(val) : null;
        };
        const nv = pick('normal');
        const fv = pick('fine');
        if (fv == null) return 'normal';
        if (nv == null) return 'fine';
        return fv <= nv ? 'fine' : 'normal';
    }

    /** The material breakdown list for the (i) tooltip at the row's current
     *  quality + effective variant. Server payload is {variant:{quality:[...]}}
     *  (solved totals, fine-aware owned, shortfall); falls back through Normal /
     *  normal and the legacy flat array shape. */
    _fcMaterialList(it, q) {
        const mut = it && it.material_usage_tree;
        if (!mut) return null;
        if (Array.isArray(mut)) return mut;            // legacy flat payload
        if (typeof mut !== 'object') return null;
        // Variant for the (i) breakdown. A Material/Consumable row with a
        // Normal/Fine selector uses the EXPLICIT pick. An Item row ALWAYS uses
        // the variant the headline wins with "with owned materials" CHECKED
        // (the banked winner) — even when the box is unchecked — because that
        // is the variant the craft actually wants (owning fine mats makes fine
        // win). User C3: the (i) should match the after-checked headline.
        // Match the row's DISPLAYED variant exactly: a Material/Consumable row
        // with a Normal/Fine selector uses its explicit pick; an Item (gear/
        // tool) row follows _fcFineWins — the SAME decision that drives the
        // "Using fine materials" subtitle + the row's steps. (Was
        // _fcCheckedWinnerVariant, which could disagree with the subtitle and
        // show NORMAL material names under a "Using fine materials" craft.)
        const v = this._fcHasVariantSelector(it)
            ? this._fcRowVariantFor(it, q)
            : (this._fcFineWins(it, q) ? 'fine' : 'normal');
        const at = (vv, qq) => (mut[vv] && mut[vv][qq]) || null;
        if (at(v, q)) return at(v, q);
        if (at(v, 'Normal')) return at(v, 'Normal');
        if (at('normal', q)) return at('normal', q);
        if (at('normal', 'Normal')) return at('normal', 'Normal');
        // Any first available combo as a last resort.
        for (const vv of Object.keys(mut)) {
            for (const qq of Object.keys(mut[vv] || {})) {
                if (mut[vv][qq] && mut[vv][qq].length) return mut[vv][qq];
            }
        }
        return null;
    }

    /** Nested bulleted material list for the "with owned materials" (i) popup:
     *  each node is "Nx Name (M owned)" with children indented under it. Shows
     *  the TOTAL units the craft needs (not per-single-craft), colors the owned
     *  count green when you have enough / red + "need K more" when short, and
     *  the fine breakdown shows fine names + fine stock. */
    _fcMaterialListHtml(list) {
        if (!list || !list.length) return '';
        const lis = list.map(m => {
            const amt = (m.needed != null) ? m.needed : m.per_craft;
            const per = (amt != null) ? `${amt}x ` : '';
            const nm = escapeHtml(m.name || m.ref || '');
            const own = Number(m.owned) || 0;
            const needed = (m.needed != null && Number.isFinite(Number(m.needed)))
                ? Number(m.needed) : null;
            const enough = (m.enough != null)
                ? !!m.enough
                : (needed != null ? own >= needed : true);
            const col = enough ? '#4ade80' : '#f87171';
            let own_s = `<span style='color:${col}'>(${own} owned)</span>`;
            if (needed != null && !enough) {
                own_s += ` <span style='color:#f87171;opacity:0.85'>need ${needed - own} more</span>`;
            }
            const kids = this._fcMaterialListHtml(m.children);
            return `<li>${per}${nm} ${own_s}${kids}</li>`;
        }).join('');
        return `<ul style='margin:4px 0;padding-left:18px'>${lis}</ul>`;
    }

    /** Recursive HTML for the inline Preview mini-tree (Task 5.7): each node is
     *  icon + name + ×qty + steps/item, children indented beneath. V1 is a clean
     *  nested/indented layout; the fancy forking layout is a fast-follow. */
    _fcPreviewTreeHtml(node, depth, fine, quality, rootFine, rootRef, variant, rootCanFine) {
        if (!node) return '';
        depth = depth || 0;
        const pad = 10 + depth * 20;
        // Outline: a crafted-material ROOT whose OWN output is fine (the row has
        // a Normal/Fine selector and Fine is picked, e.g. a fine pine plank)
        // shows the fine-color outline, matching its row icon. A gear/tool ROOT
        // using fine INPUTS is not itself fine, so it keeps its quality color —
        // quality is a property of that output, not its materials. Fine-material
        // inputs BELOW any root get the fine-color outline.
        // Border: an item that CANNOT be fine (gear/tools — no fine variant,
        // e.g. Log splitter / Miner's magnet / Hydrilium log splitter) ALWAYS
        // borders by its base RARITY — at any depth, quality, or fine setting.
        // A fine-capable material borders fine when this tree is fine (the root
        // via rootFine), else quality tier at the root / nothing on a leaf.
        let outline;
        if (!this._fcNodeCanBeFine(node)) {
            outline = this._fcRootRarityOutline(node)
                || (depth === 0 ? this._fcIconOutline(quality || 'Normal', 'normal') : '');
        } else if (depth === 0) {
            outline = rootFine ? this._fcIconOutline('Normal', 'fine')
                               : this._fcIconOutline(quality || 'Normal', 'normal');
        } else {
            outline = fine ? this._fcIconOutline('Normal', 'fine') : '';
        }
        const icon = node.icon
            ? `<img src="${escapeHtml(node.icon)}" width="32" height="32" style="image-rendering:pixelated;vertical-align:middle;flex:0 0 auto;margin:0${outline ? `;filter:${outline}` : ''}" onerror="this.style.display='none'">`
            : '';
        const nm = escapeHtml(node.name || node.item_ref || '');
        let qty = '';
        if (node.qty != null && Number.isFinite(Number(node.qty))) {
            const nq = Number(node.qty);
            qty = `<span style="opacity:0.7">×${formatFixed(nq, nq >= 10 || Number.isInteger(nq) ? 0 : 2)}</span>`;
        }
        // steps/item sits right after the item (not pushed to the far side).
        const spi = (node.steps_per_item != null && Number.isFinite(Number(node.steps_per_item)))
            ? `<span class="sr-fc-node-spi" style="color:var(--text-muted,#9aa)">${formatFixed(Number(node.steps_per_item), 1)} steps/item</span>`
            : '<span class="sr-fc-node-spi" style="color:var(--text-muted,#9aa)"></span>';
        const branch = depth > 0 ? '<span style="opacity:0.45;flex:0 0 auto">└</span>' : '';
        // Per-node "Gear ▾" toggle: slides open the same mini gear preview the
        // report uses elsewhere (read-only — no in-place slot editing here).
        // Only rendered when the node carries a solved gearset export.
        const exp = node.gearset_export || '';
        let gearBtn = '';
        let gearBox = '';
        if (exp) {
            const petAttr = node.optimized_pet ? encodeURIComponent(JSON.stringify(node.optimized_pet)) : '';
            const consAttr = node.optimized_consumable ? encodeURIComponent(JSON.stringify(node.optimized_consumable)) : '';
            gearBtn = ` <button type="button" class="button button-secondary sr-fc-preview-gear-btn"`
                + ` style="font-size:0.9em;padding:6px 12px;flex:0 0 auto"`
                + ` title="Show the solved gear for this step">Gear`
                + ` <span class="expand-arrow" style="display:inline-block;transition:transform 0.15s ease">▼</span></button>`;
            gearBox = `<div class="sr-fc-preview-gear" data-gearset-export="${escapeHtml(exp)}"`
                + ` data-optimized-pet="${petAttr}" data-optimized-consumable="${consAttr}"`
                + ` data-root-ref="${escapeHtml(rootRef || '')}" data-node-ref="${escapeHtml(node.item_ref || '')}"`
                + ` data-variant="${escapeHtml(variant || 'normal')}" data-quality="${escapeHtml(quality || 'Normal')}"`
                + ` style="display:none;margin:2px 0 4px 10px"></div>`;
        }
        const kids = (node.children || []).map(c => this._fcPreviewTreeHtml(c, depth + 1, fine, quality, false, rootRef, variant)).join('');
        // At the top of the preview, a single "Expand/Collapse all gear" button
        // that toggles every per-node Gear box at once. Only when the tree
        // actually has gear somewhere.
        const allBar = (depth === 0 && this._fcTreeHasGear(node))
            ? `<div class="sr-fc-gear-all-bar" style="padding:1px 0 5px 10px">`
              + `<button type="button" class="button button-secondary sr-fc-gear-all-btn"`
              + ` style="font-size:0.9em;padding:3px 10px">Expand all gear</button></div>`
            : '';
        return `${allBar}<div class="sr-fc-prev-row" data-node-ref="${escapeHtml(node.item_ref || '')}" style="display:flex;align-items:center;gap:6px;margin:0;padding:1px 0 1px ${pad}px">`
            + `${branch}${icon}<span>${nm}</span>${qty ? ' ' + qty : ''}${spi ? ' ' + spi : ''}${gearBtn}</div>${gearBox}${kids}`;
    }

    /** True if `node` or any descendant carries a solved gearset export (so the
     *  preview has at least one per-node Gear box to toggle). */
    _fcTreeHasGear(node) {
        if (!node) return false;
        if (node.gearset_export) return true;
        return (node.children || []).some(c => this._fcTreeHasGear(c));
    }

    /** Decode a preview gear box's slots from its export + merge the solve's
     *  pet/consumable (the export can't carry them). Returns the slot map
     *  renderMiniGearPreview + the item popup both consume. */
    _fcDecodePreviewSlots($box) {
        const gearsetExport = $box.attr('data-gearset-export') || '';
        const slots = decodeGearsetSlots(gearsetExport) || {};
        try {
            const petRaw = $box.attr('data-optimized-pet');
            if (petRaw) {
                const pet = JSON.parse(decodeURIComponent(petRaw));
                if (pet && pet.name) {
                    let iconPath = pet.icon_path || '';
                    try {
                        if (!iconPath) iconPath = getPetIconPath(pet.name,
                            pet.level !== undefined ? pet.level : 0,
                            pet.variant || 'normal', pet.max_level || 0);
                    } catch (_) { /* best-effort */ }
                    slots.pet = { ...pet, icon_path: iconPath, type: 'pet' };
                }
            }
            const consRaw = $box.attr('data-optimized-consumable');
            if (consRaw) {
                const cons = JSON.parse(decodeURIComponent(consRaw));
                if (cons && cons.name) {
                    let iconPath = cons.icon_path || '';
                    try {
                        const items = (window.api && window.api._catalogCache
                            && window.api._catalogCache.items) || [];
                        const fi = items.find(it => it.id === cons.itemId || it.uuid === cons.itemId
                            || (it.name && it.name.toLowerCase() === cons.name.toLowerCase()));
                        if (fi && !iconPath) iconPath = fi.icon_path || '';
                    } catch (_) { /* best-effort */ }
                    slots.consumable = { ...cons, icon_path: iconPath, type: 'consumable' };
                }
            }
        } catch (_) { /* leave slots as decoded */ }
        return slots;
    }

    /** Open the item popup for a clicked preview gear slot. On pick, edit the
     *  slot locally and recalc the node via /api/fastest-craft/recalc-node. */
    async _fcPreviewSlotClick($box, slot) {
        if (!$box || !$box.length) return;
        if (!window.itemSelectionPopup || typeof window.itemSelectionPopup.show !== 'function') {
            api.showError('Item selection popup not available'); return;
        }
        try { if (api && typeof api.getCatalog === 'function') await api.getCatalog(); } catch (_) { /* non-fatal */ }
        const slots = $box.data('liveSlots') || this._fcDecodePreviewSlots($box);
        $box.data('liveSlots', slots);
        const nodeRef = $box.attr('data-node-ref') || '';
        const rootRef = $box.attr('data-root-ref') || '';
        const variant = $box.attr('data-variant') || 'normal';
        const quality = $box.attr('data-quality') || 'Normal';
        // Ranked item upgrades for this node. Mirror the row slot-popup
        // pattern: OPEN THE POPUP IMMEDIATELY, fetch ALL slots once in the
        // background, cache per (node, gearset), and hot-swap the result into
        // the live popup when it lands. The old code awaited the fetch BEFORE
        // show() — that made every slot click wait on the full alternatives
        // sweep. Now the popup opens instantly and shows a "finding upgrades"
        // affordance until the one background fetch fills every slot.
        this._fcAltCache = this._fcAltCache || new Map();
        const gearsetKey = JSON.stringify(slots);
        const cacheKey = `${rootRef}|${nodeRef}|${gearsetKey}`;
        let entry = this._fcAltCache.get(cacheKey);
        if (!entry && rootRef && nodeRef) {
            entry = {
                alternatives: {}, lockedAlternatives: {}, hiddenAlternatives: {},
                pending: fetch('/api/fastest-craft/slot-alternatives', {
                    method: 'POST', headers: { 'Content-Type': 'application/json' },
                    credentials: 'same-origin',
                    // No `slot` -> the endpoint returns EVERY slot in one pass,
                    // so later clicks on other slots of this node are instant.
                    body: JSON.stringify({ item_ref: rootRef, node_ref: nodeRef,
                        quality, variant, gearset_slots: slots }),
                }).then(x => (x.ok ? x.json() : null)),
            };
            this._fcAltCache.set(cacheKey, entry);
            entry.pending.then((ar) => {
                if (ar && ar.ok) {
                    entry.alternatives = ar.alternatives || {};
                    entry.lockedAlternatives = ar.locked_alternatives || {};
                    entry.hiddenAlternatives = ar.hidden_alternatives || {};
                }
                entry.pending = null;
                const popup = window.itemSelectionPopup;
                if (popup && popup.visible && popup._treeNodeContext
                    && String(popup._treeNodeContext.nodeId || '').startsWith(`fc-preview:${nodeRef}:`)) {
                    popup._treeNodeContext.alternatives = entry.alternatives;
                    popup._treeNodeContext.lockedAlternatives = entry.lockedAlternatives;
                    popup._treeNodeContext.hiddenAlternatives = entry.hiddenAlternatives;
                    popup._treeNodeContext.alternativesLoading = false;
                    const openSlot = String(popup._treeNodeContext.nodeId).split(':').pop();
                    const n = ((entry.alternatives || {})[openSlot] || []).length
                        + ((entry.lockedAlternatives || {})[openSlot] || []).length
                        + ((entry.hiddenAlternatives || {})[openSlot] || []).length;
                    const collapsed = typeof popup._altCollapsedPref === 'function' && popup._altCollapsedPref();
                    if (!collapsed && n > 0) popup._alternativesExpanded = true;
                    if (typeof popup._rerenderInPlace === 'function') {
                        try { popup._rerenderInPlace(); } catch (_) { /* non-fatal */ }
                    }
                }
            }).catch(() => {
                entry.pending = null;
                const popup = window.itemSelectionPopup;
                if (popup && popup.visible && popup._treeNodeContext
                    && String(popup._treeNodeContext.nodeId || '').startsWith(`fc-preview:${nodeRef}:`)) {
                    popup._treeNodeContext.alternativesLoading = false;
                    if (typeof popup._rerenderInPlace === 'function') {
                        try { popup._rerenderInPlace(); } catch (_) { /* non-fatal */ }
                    }
                }
            });
        }
        entry = entry || { alternatives: {}, lockedAlternatives: {}, hiddenAlternatives: {}, pending: null };
        // Anchor each alternative's "Steps for crafting tree" value to the whole
        // tree's total steps for the target (the row headline, e.g. 459.82),
        // not the node's raw per-item metric (54.399). The popup multiplies this
        // base by the alt's ratio, matching the crafting-tree slot popup exactly.
        let nodeDisplaySteps = NaN;
        try {
            const rootIt = (this._fastestCraftItems || []).find(x => x.item_ref === rootRef);
            if (rootIt) nodeDisplaySteps = Number(this._fcRowSteps(rootIt, quality));
        } catch (_) { /* leave NaN -> popup shows raw metric */ }
        window.itemSelectionPopup.show(slot, {
            treeNodeContext: {
                nodeId: `fc-preview:${nodeRef}:${slot}`,
                equippedSlots: slots,
                alternatives: entry.alternatives,
                lockedAlternatives: entry.lockedAlternatives,
                hiddenAlternatives: entry.hiddenAlternatives,
                // True while the one background sweep is still running, so the
                // popup shows "finding upgrades" instead of a premature
                // "No better alternatives".
                alternativesLoading: !!entry.pending,
                // Whole-tree total steps for the target so _ctAnchorTreeSteps
                // reanchors the alt deltas to it (459.82 ⟶ 422.85).
                nodeDisplaySteps,
                lockedSlots: {}, skill: null, sourceType: 'activity', location: null,
            },
            onSelect: (payload) => {
                if (!payload || payload.type === 'lock') return;
                const item = payload.slotItem || payload;
                if (!item || (!item.itemId && !item.id && !item.uuid && !item.name)) return;
                const next = { ...($box.data('liveSlots') || slots) };
                next[slot] = {
                    itemId: item.itemId || item.id || null,
                    // backend equipment lookup is by_uuid; fall back to the id
                    // when the popup item carries no explicit uuid.
                    uuid: item.uuid || item.itemId || item.id || null,
                    quality: item.quality || null,
                    is_fine: !!item.is_fine,
                    name: item.name,
                    icon_path: item.icon_path,
                    rarity: item.rarity,
                    level: item.level || undefined,
                    type: slot === 'pet' ? 'pet' : (slot === 'consumable' ? 'consumable' : undefined),
                };
                this._fcApplyPreviewEdit($box, next);
            },
            onUnequip: () => {
                const next = { ...($box.data('liveSlots') || slots) };
                delete next[slot];
                this._fcApplyPreviewEdit($box, next);
            },
        });
    }

    /** Re-render the preview gear box with edited slots and recalc the node's
     *  steps/item via the backend. Updates every row showing this node_ref. */
    async _fcApplyPreviewEdit($box, slots) {
        $box.data('liveSlots', slots);
        try { $box.html(renderMiniGearPreview(slots, {})); } catch (_) { /* ignore */ }
        const rootRef = $box.attr('data-root-ref') || '';
        const nodeRef = $box.attr('data-node-ref') || '';
        const variant = $box.attr('data-variant') || 'normal';
        const quality = $box.attr('data-quality') || 'Normal';
        if (!rootRef || !nodeRef) return;
        try {
            const r = await fetch('/api/fastest-craft/recalc-node', {
                method: 'POST', headers: { 'Content-Type': 'application/json' },
                credentials: 'same-origin',
                body: JSON.stringify({ item_ref: rootRef, node_ref: nodeRef,
                    quality, variant, gearset_slots: slots }),
            });
            if (!r.ok) throw new Error(`HTTP ${r.status}`);
            const data = await r.json();
            const spi = (data && Number.isFinite(Number(data.steps_per_item)))
                ? Number(data.steps_per_item) : null;
            if (spi != null) {
                const $section = this._$el || $(document);
                $section.find(`.sr-fc-prev-row[data-node-ref="${nodeRef}"] .sr-fc-node-spi`)
                    .text(`${formatFixed(spi, 1)} steps/item *`);
            }
        } catch (err) {
            console.warn('[StatsReportPage] fc recalc-node failed:', err);
            api.showError('Could not recalc this step.');
        }
    }

    /** Small Reset button for a Steps-per-Recipe scope (section/category/quality). */
    _fcResetBtn(opts) {
        const scope = opts.scope;
        const g = opts.group ? ` data-cat-group="${escapeHtml(opts.group)}"` : '';
        const q = opts.quality ? ` data-quality="${escapeHtml(opts.quality)}"` : '';
        const sz = scope === 'all'
            ? 'margin:0 0 0 10px;padding:2px 9px;font-size:0.78em'
            : 'margin:0 0 0 8px;padding:1px 7px;font-size:0.72em;flex:0 0 auto';
        return `<button class="button button-secondary stats-report-fc-reset" data-fc-scope="${scope}"${g}${q}
            title="Delete this scope's saved Steps-per-Recipe results so they recompute on the next run."
            style="${sz};line-height:1.4">Reset</button>`;
    }

    /** Per-row Reset button, shown to the right of each row's quality selector.
     *  Deletes just this item's saved Steps-per-Recipe cells so it recomputes
     *  fresh on the next Optimize. */
    _fcRowResetBtn(ref) {
        return `<button class="button button-secondary sr-fc-row-reset" data-item-ref="${escapeHtml(ref)}"
            title="Delete this item's saved Steps-per-Recipe result so it recomputes on the next Optimize."
            style="margin:0;padding:1px 7px;font-size:0.72em;line-height:1.4;flex:0 0 auto">Reset</button>`;
    }

    /** Reset ONE Steps-per-Recipe row's saved cells (all qualities for that
     *  item). Mirrors _resetFastestCraft but scoped to a single item_ref. */
    async _resetFastestCraftItem(ref) {
        if (!ref) return;
        try {
            const resp = await fetch('/api/fastest-craft/reset', {
                method: 'POST', headers: { 'Content-Type': 'application/json' },
                credentials: 'same-origin', body: JSON.stringify({ item_refs: [ref] }),
            });
            const result = await resp.json();
            if (result && result.success) {
                api.showSuccess('Row reset. Re-run Optimize to rebuild.');
                const r = await fetch('/api/fastest-craft/results').then(x => (x.ok ? x.json() : null));
                const its = (r && r.count > 0 && r.items) ? Object.values(r.items) : [];
                this._fastestCraftItems = its
                    .map(it => ({ ...it, _steps: this._fastestCraftSteps(it) }))
                    .sort((a, b) => (a._steps ?? Infinity) - (b._steps ?? Infinity));
                this._renderResults();
                try { window.dispatchEvent(new CustomEvent('stats-report-stale-refresh')); } catch (_) {}
            } else {
                api.showError((result && result.error) || 'Reset failed');
            }
        } catch (err) {
            api.showError('Reset failed: ' + (err && err.message ? err.message : 'network error'));
        }
    }

    /** item_refs in scope for an FC reset (all, or one master category). */
    _fcItemsForScope(group) {
        if (!group) return this._fastestCraftItems.map(it => it.item_ref);
        return this._fastestCraftItems
            .filter(it => (it.group || 'mat') === group).map(it => it.item_ref);
    }

    async _resetFastestCraft(scope, group, quality) {
        const body = {};
        if (scope !== 'all') body.item_refs = this._fcItemsForScope(group);
        if (scope === 'quality' && quality) body.quality = quality;
        try {
            const resp = await fetch('/api/fastest-craft/reset', {
                method: 'POST', headers: { 'Content-Type': 'application/json' },
                credentials: 'same-origin', body: JSON.stringify(body),
            });
            const result = await resp.json();
            if (result && result.success) {
                api.showSuccess('Steps per Recipe reset. Re-run Optimize to rebuild.');
                const r = await fetch('/api/fastest-craft/results').then(x => (x.ok ? x.json() : null));
                const its = (r && r.count > 0 && r.items) ? Object.values(r.items) : [];
                this._fastestCraftItems = its
                    .map(it => ({ ...it, _steps: this._fastestCraftSteps(it) }))
                    .sort((a, b) => (a._steps ?? Infinity) - (b._steps ?? Infinity));
                this._renderResults();
                try { window.dispatchEvent(new CustomEvent('stats-report-stale-refresh')); } catch (_) {}
            } else {
                api.showError((result && result.error) || 'Reset failed');
            }
        } catch (err) {
            api.showError('Reset failed: ' + (err && err.message ? err.message : 'network error'));
        }
    }

    /** Row-level name filter for the Steps-per-Recipe section (mirrors target items).
     *  While a query is active, matching groups are TRANSIENTLY expanded so the
     *  matched rows are visible even if the user had them collapsed — WITHOUT
     *  touching the stored _collapseState. Clearing the query restores the
     *  stored expand/collapse layout exactly. */
    _applyFastestCraftSearch() {
        const $el = this._$el;
        if (!$el) return;
        const sectionEl = $el.find('.stats-report-section[data-section="fastest_craft"]')[0];
        if (!sectionEl) return;
        const query = (this._fcSearchQuery || '').trim().toLowerCase();
        if (!query) {
            // Show everything, then put the stored layout back (the transient
            // search-expand never persisted, so re-read _isExpanded per group).
            sectionEl.querySelectorAll('.stats-report-result-row, .stats-report-skill-group, .stats-report-cat-group')
                .forEach((el) => { el.style.display = ''; });
            this._restoreFcCollapseLayout(sectionEl);
            return;
        }
        sectionEl.querySelectorAll('.stats-report-result-row').forEach((row) => {
            const nm = (row.dataset.itemName || '').toLowerCase();
            row.style.display = nm.includes(query) ? '' : 'none';
        });
        sectionEl.querySelectorAll('.stats-report-skill-group').forEach((sg) => {
            const anyRow = Array.from(sg.querySelectorAll('.stats-report-result-row'))
                .some(r => r.style.display !== 'none');
            sg.style.display = anyRow ? '' : 'none';
            if (anyRow) this._searchForceOpen(sg, '.stats-report-skill-body');
        });
        sectionEl.querySelectorAll('.stats-report-cat-group').forEach((cg) => {
            const anySg = Array.from(cg.querySelectorAll('.stats-report-skill-group'))
                .some(s => s.style.display !== 'none');
            cg.style.display = anySg ? '' : 'none';
            if (anySg) this._searchForceOpen(cg, '.stats-report-cat-body');
        });
        // Section itself must be open for any match to show.
        this._searchForceOpen(sectionEl, '.stats-report-section-body');
    }

    /** Visually open a group (add .open, clear its body's inline display:none)
     *  WITHOUT persisting — used for the transient search expand. */
    _searchForceOpen(groupEl, ...bodySels) {
        if (!groupEl) return;
        groupEl.classList.add('open');
        bodySels.forEach((sel) => {
            const b = groupEl.querySelector(':scope > ' + sel);
            if (b && b.style.display === 'none') b.style.display = '';
        });
    }

    /** Re-apply the STORED expand/collapse layout to the Steps-per-Recipe section
     *  (after a search filter clears). Pure DOM; reads _isExpanded only — never
     *  writes — so the user's real layout returns intact. FC sub-groups carry
     *  data-section="fastest_craft" (raw), so keys are category|skill:fastest_craft:X. */
    _restoreFcCollapseLayout(sectionEl) {
        if (!sectionEl) return;
        const setOpen = (el, open, bodySel) => {
            el.classList.toggle('open', open);
            const b = el.querySelector(':scope > ' + bodySel);
            if (b) b.style.display = open ? '' : 'none';
        };
        const sid = sectionEl.getAttribute('data-section');   // "fastest_craft"
        setOpen(sectionEl, this._isExpanded(`section:${sid}`), '.stats-report-section-body');
        sectionEl.querySelectorAll('.stats-report-cat-group').forEach((cg) => {
            const ds = cg.getAttribute('data-section');
            const cgName = cg.getAttribute('data-cat-group');
            setOpen(cg, this._isExpanded(`category:${ds}:${cgName}`), '.stats-report-cat-body');
        });
        sectionEl.querySelectorAll('.stats-report-skill-group').forEach((sg) => {
            const ds = sg.getAttribute('data-section');
            const g = sg.getAttribute('data-skill-group');
            const ch = sg.getAttribute('data-chest-group');
            const key = g != null ? `skill:${ds}:${g}` : `chest:${ds}:${ch}`;
            setOpen(sg, this._isExpanded(key), '.stats-report-skill-body');
        });
    }

    /**
     * Render new_items section grouped by kind (gear / tools / eggs / collectibles).
     * Worker overloads skill_name with the kind label, so we group on that field.
     * Empty subcategories show an "All accessible X obtained. Congrats!" message.
     */
    _renderSectionGroupedByKind(sectionKey, rows) {
        // 2026-05-22: source labels/colors/icons from the global KIND_META
        // (also used by the WTO chip list) so the WTO chip and the result
        // section header for a given kind look identical.
        const KINDS = ALL_KINDS;

        // Bucket rows by kind (skill_name carries the kind for new_items)
        const buckets = {};
        for (const r of rows) {
            const k = (r.skill_name || '').toLowerCase();
            if (!buckets[k]) buckets[k] = [];
            buckets[k].push(r);
        }

        // 2026-05-24 fix (jwbail): the prior implementation invented its
        // own DOM classes (.stats-report-cat-group + .stats-report-show-more-body
        // + data-kind-group) that none of the existing click handlers
        // recognized — so expand/collapse and "show more" silently no-op'd
        // for the new_items section while working everywhere else. The
        // user pointed out it should be using the same code as skill
        // groups. Now we mirror _renderSkillGroup exactly: same
        // .stats-report-skill-group / .stats-report-skill-header /
        // .stats-report-skill-body / .stats-report-skill-extras classes,
        // same data-skill-group attribute (carrying the kind label),
        // same data-target="skill-group" on the side bar. Result: the
        // existing cat-header / skill-header / show-more-btn click
        // handlers all fire correctly.
        let html = '';
        for (const kind of KINDS) {
            const kindRows = buckets[kind] || [];
            const meta = KIND_META[kind];
            const color = meta.color;
            const label = meta.label;
            const iconHtml = meta.icon
                ? `<img src="${meta.icon}" alt="${label}" width="32" height="32" onerror="this.style.display='none'">`
                : '';

            if (kindRows.length === 0) {
                // Empty kind group. Two very different reasons land here and
                // the worker can't tell them apart in the data: per spec
                // R5.13 it writes ZERO rows for a kind when every droppable
                // item is owned — and it also writes zero rows for a kind it
                // never ran. So an "all owned" kind and a "not optimized"
                // kind both arrive here with an empty bucket.
                //   (a) kind WAS in the optimize scope and all items owned
                //       -> "All owned. Congrats!"
                //   (b) kind was NOT in scope (user deselected it in the WTO
                //       sub-filter) -> we never optimized it, so claiming
                //       "All owned" is wrong. Show "Not optimized" instead.
                // _selectedKinds (default = all kinds) is the only signal
                // that separates these cases. User-reported: deselecting
                // tools still showed "All owned. Congrats!".
                this._hydrateSelectedKinds();
            this._hydrateSelectedTargetCategories();
                const wasOptimized = this._selectedKinds.has(kind);
                const emptyMsg = wasOptimized
                    ? `All accessible ${label.toLowerCase()} obtained. Congrats!`
                    : 'Not optimized';
                // Congrats empty-state per spec R14 — keep this in the
                // skill-group shell so the section is uniform but skip
                // the body content (no expand needed for an empty group).
                html += `
                    <div class="stats-report-skill-group"
                         data-section="${sectionKey}" data-skill-group="${kind}"
                         style="--chip-color:${color};--glow-color:${color}">
                        <div class="stats-report-skill-header" data-section="${sectionKey}" data-skill-group="${kind}" style="cursor:default">
                            ${iconHtml}
                            <span style="flex:1;text-align:left;font-weight:600">${label}</span>
                            <span class="stats-report-group-meta" style="color:#9c9;font-style:italic">${emptyMsg}</span>
                        </div>
                    </div>
                `;
                continue;
            }

            // Sort ascending by metric (lower steps = better). The kind
            // bucket key is the kind label itself so it survives across
            // re-renders without colliding with skill-group keys (skills
            // come pre-cased like 'Mining', kinds come lowercased here).
            kindRows.sort((a, b) =>
                Number(a.metric_value || Infinity) - Number(b.metric_value || Infinity)
            );
            // Partition gear-keyword-gated rows into a separate bottom
            // "Possible with more gear" sub-section; normal rows keep the
            // ranked top + show-more layout exactly as before.
            const { normal: _kNormal, gearGated: _kGear } = this._partitionGearGated(kindRows);
            const top = _kNormal[0];
            const rest = _kNormal.slice(1);
            const total = kindRows.length;

            const skillKey = `skill:${sectionKey}:${kind}`;
            const expanded = this._isExpanded(skillKey);
            const showMoreKey = `${sectionKey}::${kind}`;
            const showMore = this._showMoreExpanded.has(showMoreKey);

            const topMetric = top && top.metric_value != null
                ? Math.ceil(Number(top.metric_value)).toLocaleString() : '—';

            html += `
                <div class="stats-report-skill-group ${expanded ? 'open' : ''}"
                     data-section="${sectionKey}" data-skill-group="${kind}"
                     style="--chip-color:${color};--glow-color:${color}">
                    <div class="stats-report-side-collapse" data-target="skill-group" title="Collapse / expand"></div>
                    <div class="stats-report-skill-header" data-section="${sectionKey}" data-skill-group="${kind}">
                        <span class="stats-report-arrow">▼</span>
                        ${iconHtml}
                        <span style="flex:1;text-align:left;font-weight:600">${label}</span>
                        <span class="stats-report-group-meta">Top ${topMetric} · ${total} activities</span>
                        ${this._subcatResetBtn()}
                    </div>
                    <div class="stats-report-skill-body" style="${expanded ? '' : 'display:none'}">
                        ${top ? this._renderResultRow(top, 0, total, sectionKey, color) : ''}
                        ${rest.length > 0 ? `
                            <div class="stats-report-show-more-wrap">
                                <button class="button button-secondary stats-report-show-more-btn ${showMore ? 'open' : ''}"
                                    data-section="${sectionKey}" data-skill-group="${kind}">
                                    <span class="stats-report-show-more-arrow">▼</span>
                                    <span class="stats-report-show-more-label">${showMore ? 'Show fewer' : `Show ${rest.length} more`}</span>
                                </button>
                            </div>
                            <div class="stats-report-skill-extras" data-section="${sectionKey}" data-skill-group="${kind}" style="${showMore ? '' : 'display:none'}">
                                ${rest.map((r, i) => this._renderResultRow(r, i + 1, total, sectionKey, color)).join('')}
                            </div>
                        ` : ''}
                        ${this._renderGearGatedSubsection(sectionKey, color, _kGear)}
                    </div>
                </div>
            `;
        }
        return html;
    }

    /**
     * Original skill-grouped renderer — unchanged.
     */
    _renderSectionGroupedBySkill(sectionKey, rows) {
        // Bucket rows by category → skill
        const buckets = { Gathering: {}, Artisan: {}, Utility: {} };
        for (const r of rows) {
            const skill = r.skill_name || 'Other';
            const cat = SKILL_TO_CATEGORY[skill] || 'Utility';
            if (!buckets[cat]) buckets[cat] = {};
            if (!buckets[cat][skill]) buckets[cat][skill] = [];
            buckets[cat][skill].push(r);
        }

        let html = '';
        for (const catName of CATEGORY_ORDER) {
            const skillsInCat = buckets[catName];
            const skillNames = Object.keys(skillsInCat).sort();
            if (skillNames.length === 0) continue;

            const catKey = `category:${sectionKey}:${catName}`;
            const catExpanded = this._isExpanded(catKey);
            const totalRows = skillNames.reduce((acc, sn) => acc + skillsInCat[sn].length, 0);

            const catColor = CATEGORY_COLORS[catName] || 'var(--text-secondary)';
            html += `
                <div class="stats-report-cat-group ${catExpanded ? 'open' : ''}"
                     data-section="${sectionKey}" data-cat-group="${catName}"
                     style="--cat-color:${catColor};--glow-color:${catColor}">
                    <div class="stats-report-side-collapse" data-target="cat-group" title="Collapse / expand"></div>
                    <div class="stats-report-cat-header" data-section="${sectionKey}" data-cat-group="${catName}">
                        <span class="stats-report-arrow">▼</span>
                        <img src="${CATEGORY_ICONS[catName] || ''}" alt="${catName}" width="32" height="32" onerror="this.style.display='none'">
                        <h4 style="margin:0;flex:1;text-align:left">${catName}</h4>
                        <span class="stats-report-group-meta">${skillNames.length} skills · ${totalRows} results</span>
                        ${this._subcatResetBtn()}
                    </div>
                    <div class="stats-report-cat-body" style="${catExpanded ? '' : 'display:none'}">
                        ${skillNames.map(sn => this._renderSkillGroup(sectionKey, sn, skillsInCat[sn])).join('')}
                    </div>
                </div>
            `;
        }
        return html;
    }

    /**
     * One skill subsection. Top-1 result is always visible when expanded;
     * the rest are hidden behind a "Show more ▾" button per user spec.
     */
    _renderSkillGroup(sectionKey, skillName, rowsForSkill) {
        const skillKey = `skill:${sectionKey}:${skillName}`;
        const expanded = this._isExpanded(skillKey);
        const showMoreKey = `${sectionKey}::${skillName}`;
        const showMore = this._showMoreExpanded.has(showMoreKey);

        const skillId = (skillName || '').toLowerCase();
        const skillIcon = SKILL_META[skillId]?.icon || `/assets/icons/text/skill_icons/${skillId}.svg`;
        const chipColor = SKILL_META[skillId]?.color || 'var(--text-secondary)';

        // Sort consistent with category ranking direction (descending for
        // xp/coins, ascending for chests/new_items). The rows arrive
        // pre-sorted by the backend in get_stats_report_results, but be
        // defensive here in case a partial poll surfaces them out of order.
        const { normal: _sNormal, gearGated: _sGear } = this._partitionGearGated(rowsForSkill);
        const top = _sNormal[0];
        const rest = _sNormal.slice(1);
        const total = rowsForSkill.length;
        const topMetric = top && top.metric_value != null
            ? formatFixed(Number(top.metric_value), 2) : '—';
        return `
            <div class="stats-report-skill-group ${expanded ? 'open' : ''}"
                 data-section="${sectionKey}" data-skill-group="${skillName}"
                 style="--chip-color:${chipColor};--glow-color:${chipColor}">
                <div class="stats-report-side-collapse" data-target="skill-group" title="Collapse / expand"></div>
                <div class="stats-report-skill-header" data-section="${sectionKey}" data-skill-group="${skillName}">
                    <span class="stats-report-arrow">▼</span>
                    <img src="${skillIcon}" alt="${skillName}" width="32" height="32" onerror="this.style.display='none'">
                    <span style="flex:1;text-align:left;font-weight:600">${skillName}</span>
                    <span class="stats-report-group-meta">Top ${topMetric} · ${total} results</span>
                    ${this._subcatResetBtn()}
                </div>
                <div class="stats-report-skill-body" style="${expanded ? '' : 'display:none'}">
                    ${top ? this._renderResultRow(top, 0, total, sectionKey, chipColor) : ''}
                    ${rest.length > 0 ? `
                        <div class="stats-report-show-more-wrap">
                            <button class="button button-secondary stats-report-show-more-btn ${showMore ? 'open' : ''}"
                                data-section="${sectionKey}" data-skill-group="${skillName}">
                                <span class="stats-report-show-more-arrow">▼</span>
                                <span class="stats-report-show-more-label">${showMore ? 'Show fewer' : `Show ${rest.length} more`}</span>
                            </button>
                            </button>
                        </div>
                        <div class="stats-report-skill-extras" data-section="${sectionKey}" data-skill-group="${skillName}" style="${showMore ? '' : 'display:none'}">
                            ${rest.map((r, i) => this._renderResultRow(r, i + 1, total, sectionKey, chipColor)).join('')}
                        </div>
                    ` : ''}
                    ${this._renderGearGatedSubsection(sectionKey, chipColor, _sGear)}
                </div>
            </div>
        `;
    }

    /**
     * For chests/chests_recipes: group rows by chest_name, top-1 per chest
     * always visible, rest behind "Show more ▾".
     */
    _renderSectionGroupedByChest(sectionKey, rows) {
        const buckets = {};
        for (const r of rows) {
            // Hide 0/invalid-metric rows ENTIRELY (not just sink them). A
            // stored metric of 0 is never a valid chest result (you can't
            // farm a chest in 0 steps) -- it's a stuck artifact from a
            // transient local-optimize OOM. Dropping it here means a chest
            // whose rows are ALL degenerate renders no empty group at all,
            // and the "N results" count reflects only real rows. The
            // degenerate scopes are separately flagged stale ("new activity")
            // via /stale-check and self-heal recomputed on the next run.
            const mv = Number(r.metric_value);
            if (!(mv > 0)) continue;
            const cn = r.chest_name || 'Unknown chest';
            if (!buckets[cn]) buckets[cn] = [];
            buckets[cn].push(r);
        }
        const chestNames = Object.keys(buckets).sort();
        if (chestNames.length === 0) return '';

        return chestNames.map(cn => {
            const rowsForChest = buckets[cn];
            // Sort fewest-steps-first, pushing 0/invalid metrics LAST. `0 ||
            // Infinity` -> Infinity because 0 is falsy, so a stray 0-metric row
            // (e.g. a recipe that OOMed during local optimization) can't sort
            // to the top and blank the chest. Mirrors the skill/kind groupers.
            // Bug: "best chest farming from recipes ... everything else shows
            // blank" -- carpentry had no 0s so it rendered; other chests had 0s
            // ranked first by the server's ORDER BY metric_value.
            rowsForChest.sort((a, b) =>
                Number(a.metric_value || Infinity) - Number(b.metric_value || Infinity)
            );
            const chestKey = `chest:${sectionKey}:${cn}`;
            const expanded = this._isExpanded(chestKey);
            const showMoreKey = `${sectionKey}::${cn}`;
            const showMore = this._showMoreExpanded.has(showMoreKey);

            const chestSlug = cn.toLowerCase().replace(/\s+/g, '_').replace(/[^a-z0-9_]/g, '');
            const chestIcon = `/assets/icons/items/containers/${chestSlug}.svg`;
            const chestColor = chestColorFor(cn);

            const top = rowsForChest[0];
            const rest = rowsForChest.slice(1);
            const total = rowsForChest.length;
            const topMetric = top && top.metric_value != null
                ? Math.ceil(Number(top.metric_value)).toLocaleString() : '—';
            const { normal: _cNormal, gearGated: _cGear } = this._partitionGearGated(rowsForChest);
            const _cTop = _cNormal[0];
            const _cRest = _cNormal.slice(1);

            return `
                <div class="stats-report-skill-group ${expanded ? 'open' : ''}"
                     data-section="${sectionKey}" data-chest-group="${cn}"
                     style="--chip-color:${chestColor};--glow-color:${chestColor}">
                    <div class="stats-report-side-collapse" data-target="skill-group" title="Collapse / expand"></div>
                    <div class="stats-report-skill-header" data-section="${sectionKey}" data-chest-group="${cn}">
                        <span class="stats-report-arrow">▼</span>
                        <img src="${chestIcon}" alt="${cn}" width="32" height="32" onerror="this.style.display='none'">
                        <span style="flex:1;text-align:left;font-weight:600">${cn}</span>
                        <span class="stats-report-group-meta">Top ${topMetric} · ${total} results</span>
                        ${this._subcatResetBtn()}
                    </div>
                    <div class="stats-report-skill-body" style="${expanded ? '' : 'display:none'}">
                        ${_cTop ? this._renderResultRow(_cTop, 0, total, sectionKey, chestColor) : ''}
                        ${_cRest.length > 0 ? `
                            <div class="stats-report-show-more-wrap">
                                <button class="button button-secondary stats-report-show-more-btn ${showMore ? 'open' : ''}"
                                    data-section="${sectionKey}" data-chest-group="${cn}">
                                    <span class="stats-report-show-more-arrow">▼</span>
                                    <span class="stats-report-show-more-label">${showMore ? 'Show fewer' : `Show ${_cRest.length} more`}</span>
                                </button>
                            </div>
                            <div class="stats-report-skill-extras" data-section="${sectionKey}" data-chest-group="${cn}" style="${showMore ? '' : 'display:none'}">
                                ${_cRest.map((r, i) => this._renderResultRow(r, i + 1, total, sectionKey, chestColor)).join('')}
                            </div>
                        ` : ''}
                        ${this._renderGearGatedSubsection(sectionKey, chestColor, _cGear)}
                    </div>
                </div>
            `;
        }).join('');
    }

    /**
     * Render target_items section grouped by target-category (gems, normal_items, etc).
     * Worker stores target_category_slug in subcategory (row.skill_name).
     * Each group header shows the category label; rows are individual items sorted
     * by steps/item ascending (fastest first).
     *
     * DEFERRED: future per-target-category searchable checkbox list (name OR keyword,
     * with 'check/uncheck all filtered') to select which items run, as a perf escape hatch.
     */
    /**
     * Render a group's activity rows with a "Show X more" affordance mirroring
     * the XP/chest sections: the fastest row is always shown; the rest live in
     * a collapsed .stats-report-skill-extras block toggled by the shared
     * .stats-report-show-more-btn handler (keyed `${sectionKey}::${groupId}`).
     * `rows` are pre-sorted row objects; `groupId` must equal the enclosing
     * group's data-skill-group so the toggle handler + search restore match.
     */
    _renderActivityRowsWithShowMore(rows, sectionKey, color, groupId) {
        const total = rows.length;
        const top = rows[0];
        const rest = rows.slice(1);
        const showMoreKey = `${sectionKey}::${groupId}`;
        const showMore = this._showMoreExpanded.has(showMoreKey);
        return `
            ${top ? this._renderResultRow(top, 0, total, sectionKey, color) : ''}
            ${rest.length > 0 ? `
                <div class="stats-report-show-more-wrap">
                    <button class="button button-secondary stats-report-show-more-btn ${showMore ? 'open' : ''}"
                        data-section="${sectionKey}" data-skill-group="${groupId}">
                        <span class="stats-report-show-more-arrow">▼</span>
                        <span class="stats-report-show-more-label">${showMore ? 'Show fewer' : `Show ${rest.length} more`}</span>
                    </button>
                </div>
                <div class="stats-report-skill-extras" data-section="${sectionKey}" data-skill-group="${groupId}" style="${showMore ? '' : 'display:none'}">
                    ${rest.map((r, i) => this._renderResultRow(r, i + 1, total, sectionKey, color)).join('')}
                </div>
            ` : ''}
        `;
    }

    /**
     * Live-filter the target_items section by the search query. Matches each
     * activity row against item name, activity name, keywords, and the group
     * label. While a query is active every body + show-more block is force-
     * shown so hidden matches surface, and empty item/category groups are
     * hidden. When the query is cleared, row visibility and each group/show-
     * more block are restored to the user's expand state (so we don't leave
     * show-more-hidden rows revealed). Safe to call after every _renderResults
     * so the filter survives re-renders (poll / stale refresh).
     */
    _applyTargetItemsSearch() {
        const $el = this._$el;
        if (!$el) return;
        const $section = $el.find('.stats-report-section[data-section="target_items"]');
        if (!$section.length) return;
        const query = (this._tiSearchQuery || '').trim().toLowerCase();

        // IMPORTANT: search operates at the ITEM sub-group / group level only.
        // It never touches individual activity rows, the show-more extras, or
        // the show-more buttons — those are owned solely by the render +
        // show-more click handler, so search can't desync the "Show X more /
        // Show fewer" state (2026-08-13 bug: it was inverted because search
        // moved the extras out from under the button). Item NAMES live in the
        // sub-headers now, so we match on the item name + its keywords + the
        // group name — NOT activity names (per user 2026-08-13).
        if (!query) {
            // Cleared — reveal every group + item sub-group. Leave rows /
            // extras / bodies exactly as the render + user left them.
            $section.find('.stats-report-cat-group, .stats-report-skill-group')
                .each((_i, g) => { g.style.display = ''; });
            return;
        }

        // Material/finding groups: match each ITEM sub-group by item name +
        // keywords (+ its group label lives on the parent cat-group).
        $section.find('.stats-report-skill-group').each((_i, g) => {
            const hay = [g.dataset.itemName, g.dataset.itemKeywords]
                .map(s => (s || '').toLowerCase());
            g.style.display = hay.some(h => h.includes(query)) ? '' : 'none';
        });

        // Category groups: visible if the group/currency NAME matches, or (for
        // material/finding groups) any child item sub-group is still visible.
        // Currency groups have no item sub-groups — they match on name only.
        $section.find('.stats-report-cat-group').each((_i, g) => {
            const $g = $(g);
            const nameMatches = (g.dataset.groupName || '').toLowerCase().includes(query);
            const $subs = $g.find('.stats-report-skill-group');
            if (nameMatches && $subs.length) {
                // Searching the group name reveals all its items.
                $subs.each((_j, sg) => { sg.style.display = ''; });
            }
            const anyVisibleSub = $subs.filter((_j, sg) => sg.style.display !== 'none').length > 0;
            g.style.display = (nameMatches || anyVisibleSub) ? '' : 'none';
        });
    }

    _renderSectionGroupedByTargetCategory(sectionKey, rows) {
        // Bucket rows by group_slug, carrying the parsed metrics_json.
        // 2026-11-17 (jwbail): respect the per-item selection — a re-run with
        // stale_only leaves previously-computed (now-deselected) items in the
        // cache; hide them so the results match what's selected. Only filter
        // KNOWN roster leaves, so fine variants / unknown leaves still show.
        const _rosterSet = {};
        if (this._targetItemsRosterLoaded) {
            for (const gg of (this._targetItemsRoster || [])) {
                _rosterSet[gg.slug] = new Set((gg.items || []).map(i => i.slug));
            }
        }
        const buckets = {};
        for (const r of rows) {
            // Hide impossible/worthless rows: the gear-gated global-IF expansion
            // can still yield the optimizer's impossible-penalty (>=9e8) or a
            // 0-value currency find on a given activity. Steps/item and units/1k
            // are always > 0 for a real result, so drop null/NaN/<=0/penalty.
            const _mv = (r.metric_value != null) ? Number(r.metric_value) : NaN;
            if (!Number.isFinite(_mv) || _mv <= 0 || _mv >= 9e8) continue;
            const mj = (typeof r.metrics_json === 'string') ? JSON.parse(r.metrics_json || '{}') : (r.metrics_json || {});
            const groupSlug = mj.group_slug || mj.target_category || r.subcategory || r.skill_name || 'other';
            // Per-item selection filter (display only). FC-generated gather
            // rows (mj.fc_gather) are needed by a craftable, not a deselected
            // roster item, so they always show regardless of the selection.
            const _sel = this._selectedTargetItems ? this._selectedTargetItems[groupSlug] : null;
            const _rset = _rosterSet[groupSlug];
            // Match on the BASE leaf: fine-variant rows carry a '<base>_(fine)'
            // item_slug that is NOT in the roster set (roster lists base items
            // only). Without stripping, a DESELECTED item's fine row was never
            // hidden — so fines of unselected items leaked into results while
            // their normals were correctly hidden. Strip the suffix so a fine
            // row follows its base item's selection. 2026-11-20 (jwbail).
            const _rawSlug = mj.item_slug || '';
            const _baseSlug = _rawSlug.endsWith('_(fine)')
                ? _rawSlug.slice(0, -'_(fine)'.length) : _rawSlug;
            if (!mj.fc_gather && _sel && _rset && _baseSlug && _rset.has(_baseSlug) && !_sel.has(_baseSlug)) continue;
            if (!buckets[groupSlug]) buckets[groupSlug] = [];
            buckets[groupSlug].push({ row: r, mj });
        }

        // Display order: currency, finding (alpha: Bird Nest, Ectoplasm),
        // material (alpha by label), other last. Mirrors the selection
        // chip order (ALL_TARGET_CATEGORIES).
        const TARGET_GROUP_ORDER = [
            'adventurers_guild_tokens', 'sea_shells',
            'bird_nest', 'ectoplasm',
        ];
        const orderedFixed = TARGET_GROUP_ORDER.filter(c => buckets[c] && buckets[c].length > 0);
        const _labelOf = (c) => String((TARGET_GROUP_META[c] || {}).label || c);
        const remaining = Object.keys(buckets)
            .filter(c => !TARGET_GROUP_ORDER.includes(c) && c !== 'other' && buckets[c].length > 0)
            .sort((a, b) => _labelOf(a).localeCompare(_labelOf(b)));
        const allCats = orderedFixed.concat(remaining);
        if (buckets['other'] && buckets['other'].length > 0) allCats.push('other');

        const _mv = (e) => (e.row.metric_value != null ? Number(e.row.metric_value) : Infinity);

        let html = '';
        for (const catSlug of allCats) {
            const entries = buckets[catSlug];
            if (!entries || entries.length === 0) continue;
            const meta = TARGET_GROUP_META[catSlug] || { label: catSlug, color: 'var(--text-secondary)', icon: '', kind: 'material' };
            const groupColor = meta.color || 'var(--text-secondary)';
            const isSingleItem = meta.kind === 'currency';
            const isCurrency = meta.kind === 'currency';
            const catKey = `category:${sectionKey}:${catSlug}`;
            const catExpanded = this._isExpanded(catKey);

            let bodyHtml, metaText;
            if (isSingleItem) {
                // Single item (currency / finding): activities directly.
                const arr = entries.slice().sort((a, b) => isCurrency
                    ? (Number(b.row.metric_value || 0) - Number(a.row.metric_value || 0))
                    : (_mv(a) - _mv(b)));
                metaText = `${arr.length} activities`;
                bodyHtml = this._renderActivityRowsWithShowMore(arr.map(e => e.row), sectionKey, groupColor, catSlug);
            } else {
                // Keyword group: sub-bucket by item -> per-item sub-header.
                const byItem = {};
                for (const e of entries) {
                    const k = e.mj.item_slug || e.mj.item_name || (e.row.metric_name || 'item');
                    if (!byItem[k]) byItem[k] = [];
                    byItem[k].push(e);
                }
                // Items within a category: alphabetical by base name, with fine
                // variants immediately after their normal counterpart (user
                // request 2026-08-12). Activities WITHIN each item stay sorted
                // by speed (handled in _renderTargetItemSubGroup).
                const _itemSortInfo = (k) => {
                    const e0 = byItem[k][0] || {};
                    const nm = String((e0.mj && e0.mj.item_name) || (e0.row && e0.row.metric_name) || k);
                    const fine = !!(e0.mj && e0.mj.is_fine) || /\(fine\)\s*$/i.test(nm);
                    const base = nm.replace(/\s*\(fine\)\s*$/i, '').toLowerCase();
                    return { base, fine };
                };
                const itemKeys = Object.keys(byItem).sort((a, b) => {
                    const ia = _itemSortInfo(a), ib = _itemSortInfo(b);
                    if (ia.base !== ib.base) return ia.base.localeCompare(ib.base);
                    return (ia.fine ? 1 : 0) - (ib.fine ? 1 : 0);  // normal before fine
                });
                metaText = `${itemKeys.length} items`;
                bodyHtml = itemKeys.map(ik => this._renderTargetItemSubGroup(sectionKey, catSlug, byItem[ik])).join('');
            }

            const iconHtml = meta.icon
                ? `<img src="${meta.icon}" alt="${meta.label}" width="32" height="32" onerror="this.style.display='none'">`
                : '';
            html += `
                <div class="stats-report-cat-group ${catExpanded ? 'open' : ''}"
                     data-section="${sectionKey}" data-cat-group="${catSlug}"
                     data-group-name="${String((meta.label || '') + ' ' + catSlug).replace(/"/g, '&quot;')}"
                     style="--cat-color:${groupColor};--glow-color:${groupColor}">
                    <div class="stats-report-side-collapse" data-target="cat-group" title="Collapse / expand"></div>
                    <div class="stats-report-cat-header" data-section="${sectionKey}" data-cat-group="${catSlug}">
                        <span class="stats-report-arrow">▼</span>
                        ${iconHtml}
                        <h4 style="margin:0;flex:1;text-align:left">${meta.label}</h4>
                        <span class="stats-report-group-meta">${metaText}</span>
                        ${this._subcatResetBtn()}
                    </div>
                    <div class="stats-report-cat-body" style="${catExpanded ? '' : 'display:none'}">
                        ${bodyHtml}
                    </div>
                </div>
            `;
        }
        return html;
    }

    /**
     * One item sub-header inside a keyword target group (e.g. a single
     * crustacean under "Crustacean"). Colored collapsible side bar (item's
     * dominant icon color, applied async by _applyTargetItemColors), item icon
     * on the left, and its activities as rows underneath.
     */
    _renderTargetItemSubGroup(sectionKey, groupSlug, entries) {
        const first = entries[0];
        const mj = first.mj || {};
        const itemName = mj.item_name || first.row.metric_name || 'Item';
        const itemRef = mj.item_ref || '';
        const itemSlug = mj.item_slug || (itemName.toLowerCase().replace(/\s+/g, '_').replace(/[()']/g, ''));
        const isFine = !!(mj && mj.is_fine) || /\(fine\)\s*$/i.test(itemName);
        // Fine variants have no separate icon asset — resolve the BASE item's
        // icon (strip "(Fine)") and overlay the fine drop-shadow. Without this,
        // resolveItemIcon builds "gold_nugget_(fine).svg" which 404s and the
        // onerror handler hides the icon (user: "fine items still not showing
        // icons"). itemRef is already the base ref (classify keeps it).
        const iconName = isFine ? itemName.replace(/\s*\(Fine\)\s*$/i, '') : itemName;
        const itemIcon = resolveItemIcon({ itemRef, itemName: iconName });
        // Materials-folder fallback: a material item (e.g. Ectoplasm) whose ref
        // carries no/other type resolves to the equipment path and 404s, so the
        // onerror hid its icon. Retry the materials path once before hiding.
        const matFallback = `/assets/icons/items/materials/${iconName.toLowerCase().replace(/ /g, '_')}.svg`;
        const onErr = (itemIcon && itemIcon !== matFallback)
            ? `if(!this.dataset.fb){this.dataset.fb=1;this.src='${matFallback}'}else{this.style.display='none'}`
            : `this.style.display='none'`;
        const fineFilter = isFine
            ? 'filter:drop-shadow(1px 0 0 var(--fine-color)) drop-shadow(-1px 0 0 var(--fine-color)) drop-shadow(0 1px 0 var(--fine-color)) drop-shadow(0 -1px 0 var(--fine-color)) !important;'
            : '';
        const arr = entries.slice().sort((a, b) =>
            (a.row.metric_value != null ? Number(a.row.metric_value) : Infinity)
            - (b.row.metric_value != null ? Number(b.row.metric_value) : Infinity));
        const sgId = `${groupSlug}__${itemSlug}`;
        const key = `skill:${sectionKey}:${sgId}`;
        const expanded = this._isExpanded(key);
        const iconHtml = itemIcon
            ? `<img src="${itemIcon}" alt="${itemName}" width="28" height="28" style="${fineFilter}" onerror="${onErr}">`
            : '';
        const _itemKeywords = Array.isArray(mj.item_keywords)
            ? mj.item_keywords.join(' ')
            : (mj.item_keywords || '');
        return `
            <div class="stats-report-skill-group ${expanded ? 'open' : ''}"
                 data-section="${sectionKey}" data-skill-group="${sgId}"
                 data-item-name="${String(itemName).replace(/"/g, '&quot;')}"
                 data-item-keywords="${String(_itemKeywords).replace(/"/g, '&quot;')}"
                 data-ti-icon="${itemIcon}"
                 style="--chip-color:var(--text-secondary);--glow-color:var(--text-secondary)">
                <div class="stats-report-side-collapse" data-target="skill-group" title="Collapse / expand"></div>
                <div class="stats-report-skill-header" data-section="${sectionKey}" data-skill-group="${sgId}">
                    <span class="stats-report-arrow">▼</span>
                    ${iconHtml}
                    <span style="flex:1;text-align:left;font-weight:600">${itemName}</span>
                    <span class="stats-report-group-meta">${arr.length} activities</span>
                    ${this._subcatResetBtn()}
                </div>
                <div class="stats-report-skill-body" style="${expanded ? '' : 'display:none'}">
                    ${this._renderActivityRowsWithShowMore(arr.map(e => e.row), sectionKey, 'var(--text-secondary)', sgId)}
                </div>
            </div>
        `;
    }

    /**
     * Tint each target_items item sub-header's colored side bar with the
     * dominant NON-black/white color of the item's icon. Loads the icon into a
     * small canvas, samples pixels, picks the most common vivid color, caches
     * it by URL, and sets --chip-color / --glow-color on the group element.
     * Same-origin icons (/assets), so canvas is not tainted. Fully async and
     * best-effort — a failure just leaves the default side-bar color.
     */
    _applyTargetItemColors($body) {
        const root = ($body && $body[0]) ? $body[0] : (this._$el && this._$el[0]);
        if (!root) return;
        root.querySelectorAll('.stats-report-skill-group[data-ti-icon]').forEach((el) => {
            this._resolveItemBarColor(el.getAttribute('data-item-name'), el.getAttribute('data-ti-icon'), (color) => {
                el.style.setProperty('--chip-color', color);
                el.style.setProperty('--glow-color', color);
            });
        });
    }

    /**
     * Steps-per-Recipe row left-bar coloring — mirrors Target Items. Each row
     * carries data-fc-icon; recolor its left border from the item icon's
     * dominant color (instead of the flat category chip color).
     */
    _applyFastestCraftRowColors($body) {
        const root = ($body && $body[0]) ? $body[0] : (this._$el && this._$el[0]);
        if (!root) return;
        root.querySelectorAll('.stats-report-result-row[data-fc-icon]').forEach((el) => {
            this._resolveItemBarColor(el.getAttribute('data-item-name'), el.getAttribute('data-fc-icon'), (color) => {
                el.style.borderLeftColor = color;
                el.style.setProperty('--glow-color', color);
            });
        });
    }

    /**
     * Pick the left-bar color for an item, then invoke cb(color). Order:
     *   1. Explicit per-item hex (BAR_COLOR_OVERRIDES) — icons that sample wrong.
     *   2. Rings -> sample the GEM's material icon (gold/silver prefix stripped);
     *      fall back to the icon's top-right quadrant if the gem icon is missing.
     *   3. Tools (pickaxe/hatchet/sickle/arrows) -> sample the metal BAR icon;
     *      fall back to the icon's upper third.
     *   4. Amulets -> sample the icon's middle band.
     *   5. Everything else -> whole-icon dominant color (original behavior).
     * Material/gem/bar icons are same-origin (/assets) so sampling them is CORS-safe.
     */
    _resolveItemBarColor(name, iconUrl, cb) {
        const key = (name || '').trim().toLowerCase().replace(/\s+/g, ' ');
        const base = key.replace(/\s*\(fine\)\s*$/, '');
        const override = BAR_COLOR_OVERRIDES[key] || BAR_COLOR_OVERRIDES[base];
        if (override) { cb(override); return; }
        const matUrl = (slug) => `/assets/icons/items/materials/${slug.replace(/\s+/g, '_')}.svg`;

        if (/\bring\b/.test(base)) {
            const gem = base.replace(/\bring\b.*$/, '').replace(/^\s*(gold|silver)\s+/, '').trim();
            const fallback = () => this._sampleDominantIconColor(iconUrl, cb, { region: 'topright' });
            if (gem) this._sampleDominantIconColor(matUrl(gem), cb, { onFail: fallback });
            else fallback();
            return;
        }
        if (/\b(pickaxe|hatchet|sickle|arrows?)\b/.test(base)) {
            const metal = base.replace(/\b(pickaxe|hatchet|sickle|arrows?)\b.*$/, '').trim();
            const fallback = () => this._sampleDominantIconColor(iconUrl, cb, { region: 'top' });
            if (metal) this._sampleDominantIconColor(matUrl(metal + '_bar'), cb, { onFail: fallback });
            else fallback();
            return;
        }
        if (/\bamulet\b/.test(base)) {
            this._sampleDominantIconColor(iconUrl, cb, { region: 'middle' });
            return;
        }
        this._sampleDominantIconColor(iconUrl, cb);
    }

    /**
     * Sample an icon's dominant vivid (non-black/white) color, cached by URL,
     * and invoke cb(color). Loads the icon into a 24x24 canvas, buckets pixels
     * by quantized color, and scores by frequency x saturation. Same-origin
     * icons (/assets) so canvas isn't tainted. Best-effort — failures just
     * leave the caller's default. Shared by _applyTargetItemColors and
     * _applyFastestCraftRowColors.
     *
     * opts.region restricts the pixel scan to a sub-rectangle of the 24x24
     * canvas ('top' = upper third, 'middle' = middle band, 'topright' = top-
     * right quadrant). opts.onFail fires when the icon can't load or yields no
     * vivid color (used to fall back from a material-icon sample to a region
     * sample of the item's own icon).
     */
    _sampleDominantIconColor(url, cb, opts = {}) {
        if (!url) { if (opts.onFail) opts.onFail(); return; }
        const region = opts.region || '';
        const cacheKey = region ? `${url}#${region}` : url;
        this._tiColorCache = this._tiColorCache || {};
        if (this._tiColorCache[cacheKey]) { cb(this._tiColorCache[cacheKey]); return; }
        const img = new Image();
        img.crossOrigin = 'anonymous';
        img.onerror = () => { if (opts.onFail) opts.onFail(); };
        img.onload = () => {
            try {
                const c = document.createElement('canvas');
                const w = c.width = 24, h = c.height = 24;
                const ctx = c.getContext('2d');
                ctx.drawImage(img, 0, 0, w, h);
                const d = ctx.getImageData(0, 0, w, h).data;
                // Sub-rectangle for region sampling (inclusive-exclusive).
                let x0 = 0, x1 = w, y0 = 0, y1 = h;
                if (region === 'top') { y1 = Math.round(h / 3); }
                else if (region === 'middle') { y0 = Math.round(h / 3); y1 = Math.round(2 * h / 3); }
                else if (region === 'topright') { x0 = Math.round(w / 2); y1 = Math.round(h / 2); }
                const counts = {};
                let best = null, bestScore = 0;
                for (let i = 0; i < d.length; i += 4) {
                    const p = i >> 2, px = p % w, py = (p / w) | 0;
                    if (px < x0 || px >= x1 || py < y0 || py >= y1) continue; // outside region
                    const r = d[i], g = d[i + 1], b = d[i + 2], a = d[i + 3];
                    if (a < 128) continue;                 // transparent
                    const mx = Math.max(r, g, b), mn = Math.min(r, g, b);
                    if (mx < 45) continue;                 // near-black
                    if (mn > 210) continue;                // near-white
                    const sat = mx - mn;                   // rough saturation
                    // quantize to 4 bits/channel to bucket similar colors
                    const key = ((r >> 4) << 8) | ((g >> 4) << 4) | (b >> 4);
                    const bucket = (counts[key] = counts[key] || { n: 0, r: 0, g: 0, b: 0 });
                    bucket.n++; bucket.r += r; bucket.g += g; bucket.b += b;
                    // score favors frequent AND saturated colors
                    const score = bucket.n * (1 + sat / 64);
                    if (score > bestScore) {
                        bestScore = score;
                        best = [Math.round(bucket.r / bucket.n), Math.round(bucket.g / bucket.n), Math.round(bucket.b / bucket.n)];
                    }
                }
                if (best) {
                    const color = `rgb(${best[0]},${best[1]},${best[2]})`;
                    this._tiColorCache[cacheKey] = color;
                    cb(color);
                } else if (opts.onFail) {
                    opts.onFail();                         // no vivid pixel in region
                }
            } catch (_) { if (opts.onFail) opts.onFail(); /* canvas/CORS — leave default */ }
        };
        img.src = url;
    }

    /**
     * 2026-07-19 (bug 276fbd0a follow-up): render the expandable per-item
     * breakdown for a combined "N new <kind>" row. `nc` = {kind, count,
     * items:[{item_name, item_ref, steps}]} (steps are gear-aware, sorted
     * fastest-first by the worker).
     *
     * 2026-07-20 (user request): sits ABOVE the metric/buttons row, starts
     * COLLAPSED, and slides open/closed with an animated chevron. Uses the
     * grid-template-rows 0fr↔1fr trick (inline transition) so the content
     * animates to its natural height without measuring it; the toggle is
     * wired by a delegated handler in attachEvents (._stats-report-ni-toggle).
     * Item icons/names carry .stats-report-drop-anchor so the existing
     * wireDropAnchor pass makes them popover anchors even while collapsed
     * (the content stays in the DOM, just clipped to 0 height).
     */
    _renderNewItemsBreakdown(nc) {
        const items = (nc && nc.items) || [];
        if (items.length < 2) return '';
        const rowsHtml = items.map((it) => {
            const name = it.item_name || '';
            const ref = it.item_ref || '';
            const icon = resolveItemIcon({ itemRef: ref, itemName: name });
            const steps = (it.steps != null && Number(it.steps) > 0)
                ? Math.ceil(Number(it.steps)).toLocaleString() : '—';
            const nameEsc = name.replace(/"/g, '&quot;');
            const refEsc = ref.replace(/"/g, '&quot;');
            return `
                <div class="stats-report-ni-item" style="display:flex;align-items:center;gap:8px;padding:3px 0">
                    ${icon ? `<img src="${icon}" alt="${nameEsc}" width="24" height="24"
                         class="stats-report-drop-anchor"
                         data-drop-name="${nameEsc}" data-drop-ref="${refEsc}"
                         style="flex-shrink:0;cursor:pointer" onerror="this.style.visibility='hidden'">` : ''}
                    <span class="stats-report-drop-anchor" data-drop-name="${nameEsc}" data-drop-ref="${refEsc}"
                          style="flex:1;min-width:0;cursor:pointer;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${name || '—'}</span>
                    <span style="color:var(--text-secondary);font-size:0.9em;white-space:nowrap">${steps} <span style="opacity:0.7">steps/item</span></span>
                </div>`;
        }).join('');
        return `
            <div class="stats-report-new-items-breakdown" style="margin:2px 0 6px">
                <button type="button" class="stats-report-ni-toggle" data-expanded="0"
                        style="background:none;border:none;padding:2px 0;cursor:pointer;color:var(--text-secondary);font-size:0.9em;display:inline-flex;align-items:center;gap:6px;user-select:none">
                    <span class="stats-report-ni-arrow" aria-hidden="true"
                          style="display:inline-block;transition:transform .2s ease;transform:rotate(0deg)">▶</span>
                    <span class="stats-report-ni-toggle-label">Show all ${items.length} items</span>
                </button>
                <div class="stats-report-ni-wrap"
                     style="display:grid;grid-template-rows:0fr;transition:grid-template-rows .25s ease">
                    <div style="overflow:hidden;min-height:0">
                        <div style="padding:4px 0 2px 4px">${rowsHtml}</div>
                    </div>
                </div>
            </div>`;
    }

    /**
     * Alternative locations / service locations slide section (Inc 4b).
     * Consumes worker fields: alt_locations (activities: [{location,
     * metric_value, gearset_export}]) and service_alternatives (chests_recipes:
     * [{grouped_name, locations, metric_value, gearset_export, extras}]). Each
     * alt reuses the EXISTING Equip/Gear handlers via data-gearset-export + a
     * synthetic data-result-id (event delegation auto-binds). Save is omitted
     * on alts (Equip loads to column 2 where the normal Save applies) — a
     * save-from-export path is the only extra wiring, deferred. Uses the same
     * grid-rows 0fr<->1fr slide as the new-items breakdown; own toggle class so
     * the shared ni-toggle label rewrite doesn't clobber it.
     */
    _renderAltLocations(row, category, mb, parentIdx = 0, parentTotal = 1) {
        if (!mb) return '';
        // Alts are always WORSE than the parent row (higher steps/chest etc.),
        // so their pills must sit FURTHER down the green→red gradient than the
        // parent — never restart at green. Color them on the [parentT, 1]
        // segment (parentT = the parent's gradient position), progressively
        // redder. (User report: parent 14,210 red but its 14,599 alt showed
        // green because the alt gradient restarted at 0.)
        const parentT = (parentTotal > 1) ? (parentIdx / (parentTotal - 1)) : 1;
        const recipeSkill = mb.service_skill || '';
        let alts = [];
        let heading = '';
        if (category === 'chests_recipes'
                && Array.isArray(mb.service_alternatives) && mb.service_alternatives.length) {
            heading = 'Alternative service locations';
            alts = mb.service_alternatives.map(a => ({
                name: a.grouped_name || (a.locations || []).join(', '),
                locations: a.locations || [],
                metric: a.metric_value, export: a.gearset_export, extras: a.extras || [],
                serviceStats: a.service_stats || null, locationId: a.location_id || '',
                optCons: a.optimized_consumable || null, optPet: a.optimized_pet || null,
                // Region alts (service-less recipes) carry a concrete location id
                // in their region so Equip selects a real col-3 location (#5).
                regionLocationId: a.region_location_id || '',
                // Raw service name + a concrete location for the Equip button to
                // select the right service/location in column 3 (Bug 5).
                serviceName: a.service_name || '', serviceLocation: a.service_location || (a.locations || [])[0] || '',
                // Prefer the service icon (service recipes) or region icon
                // (service-less recipes) emitted by the worker; the location-icon
                // derivation is only a fallback for older rows.
                icon: a.service_icon || a.region_icon || '',
            }));
        } else if (Array.isArray(mb.alt_locations) && mb.alt_locations.length) {
            heading = 'Alternative locations';
            alts = mb.alt_locations.map(a => ({
                name: a.location, locations: a.locations || [],
                metric: a.metric_value, export: a.gearset_export, extras: [],
                optCons: a.optimized_consumable || null, optPet: a.optimized_pet || null,
                // Slugified first location id so the Equip button can select it
                // in the activity info section (activity-info matches loc.id). (#D)
                locId: (a.locations && a.locations[0])
                    ? String(a.locations[0]).toLowerCase().replace(/\s+/g, '_').replace(/'/g, '')
                    : '',
            }));
        }
        if (!alts.length) return '';
        const activityName = (row.activity_name || row.recipe_name || '').replace(/"/g, '&quot;');
        const isCurrency = !!(mb && (mb.metric_kind === 'per_1k' || mb.group_kind === 'currency'));
        const metricLabel = isCurrency ? '/1k steps' : (CATEGORY_METRIC_LABELS[category] || 'Metric');
        // Resolve a location's icon the same way the main row does: look up the
        // catalog icon_name, else slugify. Used for the alt group's first loc.
        const locIconFor = (nm) => {
            if (!nm) return '';
            const known = this._locationIconByName ? this._locationIconByName.get(nm) : null;
            if (known) return `/assets/icons/locations/${known}`;
            const slug = String(nm).toLowerCase().replace(/\s+/g, '_').replace(/'/g, '');
            return `/assets/icons/locations/${slug}.svg`;
        };
        const rowsHtml = alts.map((a, i) => {
            const altId = `${row.id}::alt::${i}`;
            const hasMetric = a.metric != null && Number(a.metric) > 0;
            const metricVal = hasMetric
                ? (isCurrency
                    ? formatFixed(Number(a.metric), 2)
                    : ((category === 'new_items' || category === 'chests' || category === 'chests_recipes' || category === 'target_items')
                        ? Math.ceil(Number(a.metric)).toLocaleString()
                        : formatFixed(Number(a.metric), 2)))
                : '—';
            const exp = a.export || '';
            const hasGear = !!exp;
            const nameEsc = (a.name || '—').replace(/"/g, '&quot;');
            const saveNm = `${(row.activity_name || row.recipe_name || 'Gearset')} - ${a.name || ''}`.replace(/"/g, '&quot;');
            // Pill color: give each alt its own green->red gradient slot. Alts
            // are collapsed by default, so this never disturbs the smooth main
            // display gradient — matching an existing hue is fine per spec.
            const color = this._colorForT(parentT + (1 - parentT) * ((i + 1) / alts.length));
            const firstLocName = (a.locations && a.locations[0]) || (a.name || '').split(' or ')[0];
            const firstIcon = a.icon || locIconFor(firstLocName);
            let iHtml = '';
            if (a.serviceStats && serviceHasStats(a.serviceStats)) {
                // Full column-3-style popover (shared renderer). Replaces the
                // old raw intrinsic-diff string that showed partial/mis-formatted
                // stats (user report: "wrong stats / not formatted like column 3").
                const popover = buildServiceStatsPopoverHtml(a.serviceStats, {
                    recipeSkill, contextLocation: a.locationId });
                if (popover) {
                    const escaped = popover.replace(/"/g, '&quot;');
                    iHtml = ` <span class="travel-info-icon service-info-icon" data-info-title="${nameEsc}" data-info-html="${escaped}" role="button" aria-label="Show service stats" style="cursor:pointer">ⓘ</span>`;
                }
            } else if (a.extras && a.extras.length) {
                // Legacy fallback (e.g. region alts, or rows from an older worker
                // without full service_stats).
                const stxt = a.extras.map(e => {
                    const st = Object.entries(e.stats || {})
                        .map(([k, v]) => `${k.replace(/_/g, ' ')}: ${v}`).join(', ');
                    return `${e.name || ''}${e.location ? ' (' + e.location + ')' : ''}: ${st}`;
                }).join(' • ').replace(/"/g, '&quot;');
                iHtml = ` <sup class="travel-info-icon" data-info-title="Extra service stats" data-info-html="${stxt}" style="cursor:pointer">ⓘ</sup>`;
            }
            return `
                <div class="stats-report-alt-item" style="padding:8px 0;border-top:1px solid var(--border-color,#333)">
                    <span class="stats-report-loc-row" style="display:flex;align-items:center;gap:6px">
                        ${firstIcon ? `<img src="${firstIcon}" alt="" width="30" height="30" class="stats-report-loc-icon" onerror="this.style.display='none'">` : ''}
                        <span>${nameEsc}${iHtml}</span>
                    </span>
                    <div class="stats-report-metric-row" style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-top:4px">
                        <span class="stats-report-metric-value" style="background:${color};color:#fff;padding:3px 8px;border-radius:4px;font-size:0.95em;text-align:center;font-weight:600">
                            ${metricVal}${hasMetric ? ` <span style="font-size:0.75em;opacity:0.8;font-weight:400">${metricLabel}</span>` : ''}
                        </span>
                        ${hasGear ? `
                        <button class="button button-secondary stats-report-gear-toggle-btn" data-result-id="${altId}" data-expanded="0" style="font-size:0.9em;padding:6px 12px" title="Show this location's gear">Gear <span class="stats-report-gear-toggle-arrow">▼</span></button>
                        <button class="button button-primary stats-report-equip-btn" data-result-id="${altId}" data-category="${category}" data-activity-name="${activityName}" data-gearset-export="${exp}" data-optimized-pet="${a.optPet ? encodeURIComponent(JSON.stringify(a.optPet)) : ''}" data-optimized-consumable="${a.optCons ? encodeURIComponent(JSON.stringify(a.optCons)) : ''}" data-optimized-service-name="${a.serviceName ? a.serviceName.replace(/"/g, '&quot;') : ''}" data-optimized-service-location="${a.serviceLocation ? a.serviceLocation.replace(/"/g, '&quot;') : ''}" data-optimized-location="${(a.regionLocationId || a.locId || '').replace(/"/g, '&quot;')}" style="font-size:0.9em;padding:6px 14px" title="Equip this location's gearset">Equip</button>
                        <button class="button button-secondary stats-report-alt-save-btn" data-gearset-export="${exp}" data-alt-name="${saveNm}" style="font-size:0.9em;padding:6px 12px" title="Save this gearset to Gear Sets">Save to Gear Sets</button>
                        ` : ''}
                    </div>
                    ${hasGear ? `<div class="stats-report-gear-preview-container" data-result-id="${altId}" data-gearset-export="${exp}" data-optimized-consumable="${a.optCons ? encodeURIComponent(JSON.stringify(a.optCons)) : ''}" data-optimized-pet="${a.optPet ? encodeURIComponent(JSON.stringify(a.optPet)) : ''}" style="display:none;margin-top:8px"></div>` : ''}
                </div>`;
        }).join('');
        const altExpanded = this._isExpanded('alt:' + row.id);
        return `
            <div class="stats-report-alt-locations" style="margin:4px 0 2px">
                <button type="button" class="stats-report-alt-toggle" data-expanded="${altExpanded ? '1' : '0'}" data-alt-key="alt:${row.id}"
                        style="background:none;border:none;padding:2px 0;cursor:pointer;color:var(--text-secondary);font-size:0.9em;display:inline-flex;align-items:center;gap:6px;user-select:none">
                    <span class="stats-report-alt-arrow" aria-hidden="true"
                          style="display:inline-block;transition:transform .2s ease;transform:rotate(${altExpanded ? '90' : '0'}deg)">▶</span>
                    <span>${heading} (${alts.length})</span>
                </button>
                <div class="stats-report-alt-wrap"
                     style="display:grid;grid-template-rows:${altExpanded ? '1fr' : '0fr'};transition:grid-template-rows .25s ease">
                    <div style="overflow:hidden;min-height:0">
                        <div style="padding:2px 0 2px 4px">${rowsHtml}</div>
                    </div>
                </div>
            </div>`;
    }

    /**
     * Parse a result row's metrics_json and report whether it was flagged
     * gear_gated by the worker (a gear-keyword requirement the player can't
     * satisfy from owned gear). Such rows render in a separate bottom
     * "Possible with more gear" sub-section with no rank badge.
     */
    _rowGearGated(row) {
        if (!row) return false;
        let mj = row.metrics_json;
        if (typeof mj === 'string') {
            try { mj = JSON.parse(mj); } catch (_) { return false; }
        }
        return !!(mj && mj.gear_gated);
    }

    /**
     * Split a group's rows into { normal, gearGated }. Order is preserved
     * within each bucket (the backend already sorts by score), so the
     * gear-gated rows arrive best-first.
     */
    _partitionGearGated(rows) {
        const normal = [];
        const gearGated = [];
        for (const r of (rows || [])) {
            (this._rowGearGated(r) ? gearGated : normal).push(r);
        }
        return { normal, gearGated };
    }

    /**
     * Render the bottom "Possible with more gear" sub-section for a group's
     * gear-keyword-gated rows. Each row renders with suppressRank=true so it
     * carries no rank/# badge (its ranking is meaningless — the player can't
     * actually run it until they own the required gear).
     */
    _renderGearGatedSubsection(sectionKey, color, gearGated) {
        if (!gearGated || !gearGated.length) return '';
        const total = gearGated.length;
        const rowsHtml = gearGated
            .map((r, i) => this._renderResultRow(r, i, total, sectionKey, color, { suppressRank: true }))
            .join('');
        return `
            <div class="stats-report-gear-gated-subsection" style="margin-top:8px;padding-top:6px;border-top:1px dashed var(--border-color,#555)">
                <div class="stats-report-gear-gated-header"
                     title="These activities need gear you don't own yet. The optimizer ran over your OWNED gear only — it never assumes you own the required gear."
                     style="font-size:0.85em;font-weight:600;color:var(--text-secondary);margin:2px 0 6px 2px;text-align:left">
                    Possible with more gear
                </div>
                ${rowsHtml}
            </div>
        `;
    }

    _renderResultRow(row, idx, total, category, rowColor, opts) {
        const suppressRank = !!(opts && opts.suppressRank);
        const color = this._metricColor(idx, total, category);
        let metricLabel = CATEGORY_METRIC_LABELS[category] || 'Metric';
        const activityName = row.activity_name || row.skill_name || '—';
        const isSaved = row._saved;
        const hasGearset = !!row.gearset_export;

        // Podium box for the top three rows. Per user direction, the
        // gold/silver/bronze color goes ONLY on a small rounded box
        // behind the rank number — not on the whole row's background.
        // All rank glyph text stays white; only the box background
        // changes for #1/#2/#3.
        const rankBoxClass = idx === 0 ? 'stats-report-rank-box-gold'
            : idx === 1 ? 'stats-report-rank-box-silver'
            : idx === 2 ? 'stats-report-rank-box-bronze'
            : '';

        // Per-row left border tinted to the parent group's color (skill or
        // chest). Mirrors the crafting tree's tree-node-card pattern —
        // `border-left: 6px solid var(--row-color)` + a hover box-shadow
        // glow defined in CSS, with --row-color set inline so the same
        // CSS rule colors every variant.
        const rowColorVar = rowColor || 'var(--text-secondary)';

        // Parse the metrics_breakdown blob the worker now writes. Older
        // rows (pre-migration) have NULL → we fall back gracefully.
        let metricsBreakdown = null;
        if (row.metrics_json) {
            try {
                metricsBreakdown = typeof row.metrics_json === 'string'
                    ? JSON.parse(row.metrics_json) : row.metrics_json;
            } catch (_) { metricsBreakdown = null; }
        }

        // 2026-05-21: if the user has manually edited this row's slots
        // via the in-place picker, prefer the altered value + breakdown
        // over the worker's. _alteredRows survives polls/re-renders
        // until the user reruns Optimize All. The asterisk indicator
        // below also keys off this map.
        const alteredEntry = this._alteredRows.get(String(row.id));
        if (alteredEntry && alteredEntry.metricValue != null) {
            // metricsJson may be missing on a stale entry — fall back
            // to the worker's blob in that case.
            if (alteredEntry.metricsJson) metricsBreakdown = alteredEntry.metricsJson;
        }

        // For XP rows, prefer the section-skill XP/step from the metrics
        // breakdown. The worker (commit 89e91d09) writes `metric_value`
        // already keyed to the section skill, but if a row was produced
        // by an older worker — or if `metric_value` somehow ended up
        // primary-keyed — `xp_per_step_by_skill[section_skill]` is the
        // authoritative number. This makes Gold panning correctly read
        // 0.518 (Fishing XP/step) under the Fishing section instead of
        // 0.83 (Mining XP/step) without requiring a fresh run on every
        // existing report.
        let metricValueNum = row.metric_value != null ? Number(row.metric_value) : null;
        if (alteredEntry && alteredEntry.metricValue != null) {
            metricValueNum = Number(alteredEntry.metricValue);
        }
        if (category === 'xp' && metricsBreakdown && row.skill_name) {
            const xpByskill = metricsBreakdown.xp_per_step_by_skill || {};
            const expSteps = Number(metricsBreakdown.expected_steps_per_action) || 0;
            // Try the per-skill map first (new metrics format).
            if (xpByskill[row.skill_name] != null) {
                metricValueNum = Number(xpByskill[row.skill_name]);
            } else {
                // Fallback for older runs: derive from secondary_xp_per_action
                // ÷ expected_steps_per_action when the section skill is a
                // secondary. For the primary skill the existing
                // metric_value already matches.
                const secByskill = metricsBreakdown.secondary_xp_per_action || {};
                if (expSteps > 0 && secByskill[row.skill_name] != null) {
                    metricValueNum = Number(secByskill[row.skill_name]) / expSteps;
                }
            }
        }
        let metricVal = metricValueNum != null
            ? (category === 'new_items' || category === 'chests' || category === 'chests_recipes' || category === 'target_items'
                ? Math.ceil(metricValueNum).toLocaleString()
                : formatFixed(metricValueNum, 2))
            : '—';

        // 2026-08-12 (jwbail): target_items CURRENCY groups (AGT, sea shells)
        // are units-per-1k-steps (higher = better), not steps/item. Override
        // the label + use a decimal format instead of the ceil'd steps format.
        if (category === 'target_items' && metricsBreakdown
                && (metricsBreakdown.group_kind === 'currency' || metricsBreakdown.metric_kind === 'per_1k')) {
            metricLabel = '/1k steps';
            metricVal = metricValueNum != null ? formatFixed(metricValueNum, 2) : '—';
        }

        // For new_items: the item name (from metric_name) is now rendered
        // as the row title in the new layout below — see the new_items
        // branch in the top-row block. The old subLabel ("Steps/new gear
        // (Birch skis)") was removed because it duplicated the metric
        // unit that the section banner already shows.
        const subLabel = '';

        // 2026-05-24: derive the item icon path for new_items rows from
        // metrics_breakdown.best_drop. Uses the canonical resolveItemIcon
        // helper (./utils/resolve-item-icon.js) so apostrophes/hyphens in
        // the item name (e.g. "Lost Timmy's sand shovel") survive into
        // the filename, AND eggs hit the correct `/pet_eggs/` folder
        // (NOT `/eggs/`). Bug fix per jwbail 2026-05-25 — previous
        // inline derivation produced wrong paths for both cases.
        let newItemIconPath = '';
        let newItemName = '';
        let newItemRef = '';
        let newItemNameTitle = '';
        let newItemsListHtml = '';
        if (category === 'new_items') {
            const bd = (metricsBreakdown && metricsBreakdown.best_drop) || null;
            const nc = (metricsBreakdown && metricsBreakdown.new_items_combined) || null;
            const kindKey = (nc && nc.kind) || (bd && bd.kind) || 'collectibles';
            const kindMeta = KIND_META[kindKey] || KIND_META.collectibles;
            if (nc && nc.count > 1) {
                // 2026-07-19 (bug 276fbd0a + follow-up): combined "any new
                // <kind>" row. One row per (activity, kind) representing the
                // odds of obtaining ANY still-missing item of that kind (each
                // reward roll can yield any of them, so the combined rate
                // beats the single fastest item — and improves the more you
                // are missing). Header shows a count + the kind's generic
                // icon; an expandable list below breaks down steps/item for
                // each specific item. Per-item drop popovers live in the list.
                newItemName = `${nc.count} new ${kindMeta.label.toLowerCase()}`;
                newItemRef = '';
                newItemIconPath = kindMeta.icon;
                metricLabel = 'steps/any new';
                newItemsListHtml = this._renderNewItemsBreakdown(nc);
            } else if (bd && bd.item_ref) {
                newItemRef = bd.item_ref;
                newItemName = bd.item_name || row.metric_name || '';
                newItemIconPath = resolveItemIcon({
                    itemRef: newItemRef,
                    itemName: newItemName,
                });
            } else if (row.metric_name) {
                // Fallback: older rows from before the best_drop CR
                // have just the item name in metric_name. We have no
                // ref to know the kind, so leave the icon empty and
                // let the row render with name only.
                newItemName = row.metric_name;
            }
        }

        // target_items: derive item icon + name from extras/metrics_json
        if (category === 'target_items') {
            const tiName = (metricsBreakdown && metricsBreakdown.item_name) || row.metric_name || '';
            const tiRef = (metricsBreakdown && metricsBreakdown.item_ref) || '';
            newItemName = tiName;
            newItemRef = tiRef;
            if (tiRef || tiName) {
                newItemIconPath = resolveItemIcon({
                    itemRef: tiRef,
                    itemName: tiName,
                });
            }
        }

        // Total XP/step + per-skill breakdown popover.
        // 2026-05-20 polish (per user direction):
        //   - The metric pill itself now shows just "<value> XP/step"
        //     without a leading skill name (the section already says
        //     which skill it is — e.g. inside Fishing).
        //   - For activities that grant XP to more than one skill, a
        //     "Total: X XP/step ⓘ" line renders below the pill. The
        //     ⓘ icon opens a popover with the full per-skill breakdown
        //     (Skill / Per step / Per action). Single-skill activities
        //     get no Total line — there's nothing to add.
        let totalXpHtml = '';
        if (category === 'xp' && metricsBreakdown) {
            const xpByskill = metricsBreakdown.xp_per_step_by_skill || {};
            const skillEntries = Object.entries(xpByskill)
                .filter(([, v]) => Number(v) > 0)
                .sort(([, a], [, b]) => Number(b) - Number(a));
            const sectionSkill = row.skill_name; // the skill grouping this row sits under
            const primarySkill = metricsBreakdown.primary_skill;
            const totalXp = Number(metricsBreakdown.total_xp_per_step)
                || skillEntries.reduce((acc, [, v]) => acc + Number(v), 0);

            if (skillEntries.length > 1) {
                // 2026-06-02 (jwbail): popover format pass —
                //   - drop "/step" and "/action" suffix on each value
                //     cell (header already says "Per step" / "Per action")
                //   - drop the "(primary)" tag — primary skill is just
                //     listed first
                //   - keep the section-skill row highlighted so the
                //     user knows which one they're viewing under
                //   - 2-decimal rounding on per-action so two rows that
                //     differ by <0.1 (e.g. Mining 873.09 vs Foraging
                //     873.09) read consistently with the equip view
                //
                // Sort: primary first, then remaining by XP descending.
                const primaryEntry = skillEntries.find(([sk]) =>
                    primarySkill && sk.toLowerCase() === primarySkill.toLowerCase()
                );
                const otherEntries = skillEntries.filter(([sk]) =>
                    !primarySkill || sk.toLowerCase() !== primarySkill.toLowerCase()
                );
                const ordered = primaryEntry
                    ? [primaryEntry, ...otherEntries]
                    : skillEntries;
                const rowsHtml = ordered.map(([sk, perStep]) => {
                    const perAction = (Number(metricsBreakdown.expected_steps_per_action) || 0) * Number(perStep);
                    const isSection = sectionSkill && sk.toLowerCase() === sectionSkill.toLowerCase();
                    const skLabel = sk.charAt(0).toUpperCase() + sk.slice(1);
                    const skIcon = SKILL_META[sk.toLowerCase()]?.icon || '';
                    const iconHtml = skIcon
                        ? `<img src="${skIcon}" alt="" width="16" height="16" style="vertical-align:middle;margin-right:6px" onerror="this.style.display='none'" />`
                        : '';
                    const rowStyle = isSection ? 'background:rgba(74,144,226,0.18);font-weight:600' : '';
                    return `<tr style="${rowStyle}"><td style="padding:3px 10px 3px 6px">${iconHtml}${skLabel}</td>` +
                        `<td style="padding:3px 10px 3px 0;text-align:right">${formatFixed(perStep, 3)}</td>` +
                        `<td style="padding:3px 6px 3px 0;text-align:right;color:var(--text-muted)">${formatFixed(perAction, 2)}</td></tr>`;
                }).join('');
                const totalRow = `<tr style="border-top:1px solid var(--border-color)">` +
                    `<td style="padding:3px 10px 3px 6px;font-weight:600">Total</td>` +
                    `<td style="padding:3px 10px 3px 0;text-align:right;font-weight:600">${formatFixed(totalXp, 3)}</td>` +
                    `<td style="padding:3px 6px 3px 0"></td></tr>`;
                const popoverHtml = (
                    `<div style=\"font-size:0.9em\"><table style=\"border-collapse:collapse;width:100%\">` +
                    `<thead><tr><th style=\"text-align:left;padding:0 10px 6px 6px\">Skill</th>` +
                    `<th style=\"text-align:right;padding:0 10px 6px 0\">Per step</th>` +
                    `<th style=\"text-align:right;padding:0 6px 6px 0\">Per action</th></tr></thead>` +
                    `<tbody>${rowsHtml}${totalRow}</tbody></table></div>`
                ).replace(/"/g, '&quot;');
                totalXpHtml = `
                    <span class="stats-report-total-xp" style="display:inline-flex;align-items:center;gap:4px;font-size:0.85em;color:var(--text-primary)">
                        <strong>Total:</strong> ${formatFixed(totalXp, 2)} XP/step
                        <span class="travel-info-icon"
                              data-info-title="XP breakdown by skill"
                              data-info-html="${popoverHtml}"
                              style="color:var(--accent, #4a90e2);font-weight:600">ⓘ</span>
                    </span>
                `;
            }
        }
        // The standalone "+N more ⓘ" element is gone — the (ⓘ) now lives
        // on the Total line above. `secondaryHtml` is kept as an empty
        // string so the existing `${stepsToNextHtml}${secondaryHtml}`
        // composition below doesn't need to change shape.
        const secondaryHtml = '';

        // 2026-06-03 (jwbail): Total steps/all-chests line for chests
        // category rows (and chests_recipes when the recipe path emits
        // chests_per_chest). Mirrors the Total XP line — only renders
        // when the activity drops 2+ chest types (e.g. via
        // treasure_grabber gear adding Treasure chest drops on top of
        // the activity's native chest). Single-chest activities don't
        // have anything to aggregate, so the line stays hidden.
        // Aggregation is harmonic: 1 / Σ(1/spc) so a chest at 1500
        // steps + a chest at 3000 steps gives 1000 steps/any-chest.
        let totalChestsHtml = '';
        if ((category === 'chests' || category === 'chests_recipes') && metricsBreakdown) {
            const chestsByName = metricsBreakdown.chests_per_chest || {};
            const chestEntries = Object.entries(chestsByName)
                .filter(([, v]) => Number(v) > 0 && isFinite(Number(v)))
                .sort(([, a], [, b]) => Number(a) - Number(b)); // ascending — fewest steps first
            const totalAny = Number(metricsBreakdown.steps_per_any_chest);
            const sectionChest = row.chest_name || '';

            if (chestEntries.length > 1 && totalAny > 0 && isFinite(totalAny)) {
                const rowsHtml = chestEntries.map(([cn, spc]) => {
                    const isSection = sectionChest && cn === sectionChest;
                    const rowStyle = isSection ? 'background:rgba(74,144,226,0.18);font-weight:600' : '';
                    return `<tr style="${rowStyle}"><td style="padding:3px 10px 3px 6px">${cn}</td>` +
                        `<td style="padding:3px 6px 3px 0;text-align:right">${formatFixed(spc, 0, { trim: true })}</td></tr>`;
                }).join('');
                const totalRow = `<tr style="border-top:1px solid var(--border-color)">` +
                    `<td style="padding:3px 10px 3px 6px;font-weight:600">Total (any chest)</td>` +
                    `<td style="padding:3px 6px 3px 0;text-align:right;font-weight:600">${formatFixed(totalAny, 0, { trim: true })}</td></tr>`;
                const popoverHtml = (
                    `<div style=\"font-size:0.9em\"><table style=\"border-collapse:collapse;width:100%\">` +
                    `<thead><tr><th style=\"text-align:left;padding:0 10px 6px 6px\">Chest</th>` +
                    `<th style=\"text-align:right;padding:0 6px 6px 0\">Steps/chest</th></tr></thead>` +
                    `<tbody>${rowsHtml}${totalRow}</tbody></table></div>`
                ).replace(/"/g, '&quot;');
                totalChestsHtml = `
                    <span class="stats-report-total-chests" style="display:inline-flex;align-items:center;gap:4px;font-size:0.85em;color:var(--text-primary)">
                        <strong>Total:</strong> ${formatFixed(totalAny, 0, { trim: true })} steps/all chests
                        <span class="travel-info-icon"
                              data-info-title="Steps breakdown by chest type"
                              data-info-html="${popoverHtml}"
                              style="color:var(--accent, #4a90e2);font-weight:600">ⓘ</span>
                    </span>
                `;
            }
        }

        // Steps to next level — only meaningful for XP/Coins (where there's
        // an XP-earning context) and where the row carries a primary skill.
        let stepsToNextHtml = '';
        if (category === 'xp' && metricsBreakdown && row.skill_name) {
            const charSkills = window.store?.state?.character?.skills || {};
            const stn = stepsToNextLevel(row.skill_name, metricsBreakdown, charSkills);
            if (stn != null && stn > 0) {
                stepsToNextHtml = `
                    <span class="stats-report-steps-to-next" style="display:inline-flex;align-items:center;gap:4px;font-size:0.78em;color:var(--text-muted);margin-left:6px"
                          title="Total steps to your next ${row.skill_name} level (uses the displayed steps for one action as a floor and expected steps × actions otherwise — same arithmetic the in-game calculator uses).">
                        Next level: <strong style="color:var(--text-primary);font-weight:600">${formatFixed(stn, 0, { trim: true })}</strong> steps
                    </span>
                `;
            } else if (stn === 0) {
                stepsToNextHtml = `
                    <span class="stats-report-steps-to-next" style="display:inline-flex;align-items:center;gap:4px;font-size:0.78em;color:var(--text-muted);margin-left:6px"
                          title="Already at max level for ${row.skill_name}">
                        ★ Max level
                    </span>
                `;
            }
        }

        // Resolve activity icon + first location from the cached
        // /api/activities catalog. If the cache hasn't loaded yet (cold
        // page open), we fall back to generic placeholders and let the
        // catalog's resolve callback re-render once it arrives.
        const actRecord = this._activitiesByName ? this._activitiesByName.get(activityName) : null;
        const actIcon = actRecord && actRecord.icon_path
            ? actRecord.icon_path
            : (row.skill_name
                ? `/assets/icons/activities/${row.skill_name.toLowerCase()}/generic.svg`
                : '/assets/icons/attributes/work_efficiency.svg');
        const firstLoc = actRecord && Array.isArray(actRecord.locations) && actRecord.locations.length > 0
            ? actRecord.locations[0] : null;
        let locName = firstLoc ? (firstLoc.name || '') : '';
        let locIcon = firstLoc && firstLoc.icon_name
            ? `/assets/icons/locations/${firstLoc.icon_name}`
            : (firstLoc ? `/assets/icons/locations/${(firstLoc.id || firstLoc.name || '').toLowerCase().replace(/\s+/g, '_')}.svg` : '');

        // 2026-05-22: chests_recipes rows display the recipe's SERVICE
        // (e.g. "Basic Sawmill (Granfiddich)") in the location slot.
        // The worker writes service_id/service_name/service_location/
        // service_icon into metrics_json for each chests_recipes job.
        // Recipes don't have an activity-style location, so the service
        // is the equivalent display piece.
        let recipeIconPath = null;
        if (category === 'chests_recipes' && metricsBreakdown) {
            const svcName = metricsBreakdown.service_name || '';
            const svcLoc = metricsBreakdown.service_location || '';
            const svcIcon = metricsBreakdown.service_icon || '';
            if (svcName) {
                locName = svcLoc ? `${svcName} (${svcLoc})` : svcName;
                locIcon = svcIcon || '';
            } else if (svcLoc) {
                // 2026-06-02 (jwbail): serviceless recipes — the worker
                // ran a location iteration and picked the region with
                // the best gear bonuses for this recipe. Render it as
                // a plain location pill (no service prefix) so users
                // see a meaningful "where" instead of a blank slot.
                locName = svcLoc;
                if (metricsBreakdown.is_region && metricsBreakdown.region_icon) {
                    // Service-less recipe: the worker grouped by accessible
                    // REGION and picked the best (svcLoc is a region name here).
                    // Render the region icon + region name, not a location icon.
                    locIcon = metricsBreakdown.region_icon;
                } else {
                    // 2026-06-02 (jwbail v2): look up the actual icon_name
                    // from the locations catalog before slugifying. Location
                    // SVG filenames are type-themed (e.g. castle_white_icon.svg,
                    // port_green_icon.svg) — they are NOT named after the
                    // location. Slugifying the location name produced 404s
                    // for /assets/icons/locations/azurazera.svg and
                    // /assets/icons/locations/bilgemont_port.svg. Falls
                    // back to slugify only if the name isn't in the catalog
                    // (preserving prior behavior for any new location the
                    // catalog hasn't been updated to include).
                    const knownIconName = this._locationIconByName
                        ? this._locationIconByName.get(svcLoc)
                        : null;
                    if (knownIconName) {
                        locIcon = `/assets/icons/locations/${knownIconName}`;
                    } else {
                        const locSlug = svcLoc.toLowerCase().replace(/\s+/g, '_').replace(/'/g, '');
                        locIcon = `/assets/icons/locations/${locSlug}.svg`;
                    }
                }
            }
            // 2026-06-02 (jwbail): row's main icon is the recipe OUTPUT
            // (the thing being crafted) — birch plank for "Cut a birch
            // plank", basic hatchet for "Make a basic hatchet", trash
            // for "Upcycle trash". Falls back to the chest container
            // icon for legacy rows that don't carry recipe_output_ref.
            const outputRef = metricsBreakdown.recipe_output_ref || '';
            const outputName = metricsBreakdown.recipe_output_name || '';
            if (outputRef || outputName) {
                recipeIconPath = resolveItemIcon({
                    itemRef: outputRef,
                    itemName: outputName,
                });
            }
            if (!recipeIconPath && row.chest_name) {
                const chestSlug = row.chest_name.toLowerCase()
                    .replace(/\s+/g, '_').replace(/'/g, '');
                recipeIconPath = `/assets/icons/items/containers/${chestSlug}.svg`;
            }
        }
        // Multi-location / service grouping (increment 4a): when several
        // locations (or services) yield the IDENTICAL optimal gearset, show
        // them together ("Azurazera or Frusenholm" / "Basic Kitchen (A, B, or
        // C)") instead of only the primary. Data comes from the worker's
        // same_set_locations (activities) and service_grouped_name /
        // service_alt_locations (chests_recipes). Text-only; no layout change.
        if (metricsBreakdown) {
            if (category === 'chests_recipes'
                    && metricsBreakdown.service_grouped_name
                    && Array.isArray(metricsBreakdown.service_alt_locations)
                    && metricsBreakdown.service_alt_locations.length > 1) {
                locName = metricsBreakdown.service_grouped_name;
            } else if (metricsBreakdown.primary_location) {
                // Activity multi-location: display the BEST location the
                // multi-loc pass picked (primary_location), not the activity's
                // first-listed location (firstLoc/row.location). Otherwise the
                // row shows the first location while the best one appears as an
                // "alternative", which reads as a duplicate (e.g. Sea fishing
                // Net showed Beach of Woes as both primary and alt while the
                // best was Granfiddich Shores). Append any same_set (tied)
                // locations. (2026-07-31)
                const primaryLoc = metricsBreakdown.primary_location;
                const otherLocs = (Array.isArray(metricsBreakdown.same_set_locations)
                    ? metricsBreakdown.same_set_locations.filter(l => l && l !== primaryLoc)
                    : []);
                locName = otherLocs.length
                    ? `${primaryLoc} or ${otherLocs.join(' or ')}`
                    : primaryLoc;
                const _pIcon = this._locationIconByName
                    ? this._locationIconByName.get(primaryLoc) : null;
                locIcon = _pIcon
                    ? `/assets/icons/locations/${_pIcon}`
                    : `/assets/icons/locations/${primaryLoc.toLowerCase().replace(/\s+/g, '_').replace(/'/g, '')}.svg`;
            }
        }

        // Primary service (i): full-stat popover next to the service pill,
        // rendered identically to column 3 via the shared service-stats-popover
        // module. Only for chests_recipes rows carrying a real service with stats
        // (service-less region rows have no service_stats -> no icon).
        let serviceIHtml = '';
        if (category === 'chests_recipes' && metricsBreakdown
                && metricsBreakdown.service_stats
                && serviceHasStats(metricsBreakdown.service_stats)) {
            const pop = buildServiceStatsPopoverHtml(metricsBreakdown.service_stats, {
                recipeSkill: metricsBreakdown.service_skill || '',
                contextLocation: metricsBreakdown.service_location_id || '' });
            if (pop) {
                const esc = pop.replace(/"/g, '&quot;');
                const title = (metricsBreakdown.service_name || 'Service').replace(/"/g, '&quot;');
                serviceIHtml = ` <span class="travel-info-icon service-info-icon" data-info-title="${title}" data-info-html="${esc}" role="button" aria-label="Show service stats" style="cursor:pointer">ⓘ</span>`;
            }
        }

        const displayIcon = recipeIconPath || actIcon;

        // Bug 2 (2026-07-29): when a recipe's same-set group spans multiple
        // SERVICE TYPES (e.g. Alight Kitchen + Basic Kitchen), or a service-less
        // recipe spans multiple REGIONS, render one line per type/region with
        // its OWN icon instead of jamming everything under the primary's name.
        let locRowsHtml = '';
        const _svcTypeGroups = (category === 'chests_recipes' && metricsBreakdown
            && Array.isArray(metricsBreakdown.service_type_groups))
            ? metricsBreakdown.service_type_groups : [];
        const _regionLines = (metricsBreakdown && metricsBreakdown.is_region
            && Array.isArray(metricsBreakdown.region_lines))
            ? metricsBreakdown.region_lines : [];
        if (_svcTypeGroups.length > 1) {
            locRowsHtml = _svcTypeGroups.map(g => {
                const gi = g.icon ? `<img src="${g.icon}" alt="" width="30" height="30" class="stats-report-loc-icon" onerror="this.style.display='none'">` : '';
                let iHtml = '';
                if (g.service_stats && serviceHasStats(g.service_stats)) {
                    const pop = buildServiceStatsPopoverHtml(g.service_stats, {
                        recipeSkill: (metricsBreakdown.service_skill || ''),
                        contextLocation: (g.location_id || '') });
                    if (pop) {
                        const esc = pop.replace(/"/g, '&quot;');
                        const title = (g.name || 'Service').replace(/"/g, '&quot;');
                        iHtml = ` <span class="travel-info-icon service-info-icon" data-info-title="${title}" data-info-html="${esc}" role="button" aria-label="Show service stats" style="cursor:pointer">ⓘ</span>`;
                    }
                }
                return `<span class="stats-report-loc-row">${gi}<span>${g.grouped_name}${iHtml}</span></span>`;
            }).join('');
        } else if (_regionLines.length > 1) {
            locRowsHtml = _regionLines.map(r => {
                const ri = r.icon ? `<img src="${r.icon}" alt="" width="30" height="30" class="stats-report-loc-icon" onerror="this.style.display='none'">` : '';
                return `<span class="stats-report-loc-row">${ri}<span>${r.display}</span></span>`;
            }).join('');
        }

        // Include-unavailable warning badges (orange "Requires X" style, matching
        // the existing missing_input badge). A row can only appear when its
        // gating dimension is enabled, so whatever reasons are present always
        // render. Gear-keyword requirements use "Required:" wording; everything
        // else uses "Requires". Built once and injected into both top-row layouts.
        const _warnSvg = `<svg viewBox="0 0 24 24" width="14" height="14" fill="none" aria-hidden="true" style="flex-shrink:0"><path d="M12 2 L1 22 L23 22 Z" stroke="#e8820c" stroke-width="2" stroke-linejoin="round" fill="rgba(232,130,12,0.15)"/><path d="M12 9 L12 14" stroke="#e8820c" stroke-width="2" stroke-linecap="round"/><circle cx="12" cy="17.5" r="1.2" fill="#e8820c"/></svg>`;
        const _mkWarn = (text, title) => `<span class="stats-report-unavail-badge" title="${String(title || text).replace(/"/g, '&quot;')}" style="display:inline-flex;align-items:center;gap:4px;color:#e8820c;font-size:0.85em;font-weight:600;margin-top:2px">${_warnSvg}${String(text).replace(/&/g, '&amp;').replace(/</g, '&lt;')}</span>`;
        const _warnParts = [];
        if (metricsBreakdown) {
            const mb = metricsBreakdown;
            if (mb.missing_level && mb.missing_level.skill) {
                _warnParts.push(_mkWarn(`Requires ${mb.missing_level.skill} level ${mb.missing_level.level}`,
                    `Your ${mb.missing_level.skill} level is too low to unlock this activity.`));
            }
            if (mb.missing_location && mb.missing_location.name) {
                const hint = mb.missing_location.hint ? ` (${mb.missing_location.hint})` : '';
                _warnParts.push(_mkWarn(`Requires access to ${mb.missing_location.name}${hint}`,
                    `This activity's location isn't accessible to your character yet.`));
            }
            if (mb.missing_tool && mb.missing_tool.keyword_display) {
                const lvl = mb.missing_tool.min_level > 0 ? ` (Lv.${mb.missing_tool.min_level}+)` : '';
                _warnParts.push(_mkWarn(`Requires ${mb.missing_tool.keyword_display}${lvl}`,
                    `You don't own a ${mb.missing_tool.keyword_display}${lvl} — the tool slot is left empty in the optimized gearset.`));
            }
            if (mb.missing_other && mb.missing_other.detail) {
                _warnParts.push(_mkWarn(`Requires ${mb.missing_other.detail}`,
                    `This activity has an unmet ${mb.missing_other.kind || 'other'} requirement.`));
            }
            if (mb.missing_input && mb.missing_input.keyword_display) {
                const lvl = mb.missing_input.min_level > 0 ? ` (Lv.${mb.missing_input.min_level}+)` : '';
                _warnParts.push(_mkWarn(`Requires ${mb.missing_input.keyword_display}${lvl}`,
                    `You don't own a ${mb.missing_input.keyword_display}${lvl} — required to perform this activity. The displayed metric assumes you have one.`));
            }
            if (mb.missing_gear && mb.missing_gear.keyword_display) {
                const own = (Number(mb.missing_gear.owned) > 0) ? ` (you own ${mb.missing_gear.owned})` : '';
                _warnParts.push(_mkWarn(`Required: ${mb.missing_gear.count}x ${mb.missing_gear.keyword_display}${own}`,
                    `This activity needs ${mb.missing_gear.count}x ${mb.missing_gear.keyword_display}. The optimizer runs over your OWNED gear only — it never assumes you own this gear.`));
            }
        }
        const warningsHtml = _warnParts.join('');

        return `
            <div class="stats-report-result-row"${category === 'target_items' ? ` data-metric-name="${(row.metric_name || '').replace(/"/g, '&quot;')}" data-activity-name="${(activityName || '').replace(/"/g, '&quot;')}" data-target-keywords="${((metricsBreakdown && metricsBreakdown.item_keywords) || []).join(',').replace(/"/g, '&quot;')}" data-target-category-label="${((metricsBreakdown && metricsBreakdown.target_category_label) || '').replace(/"/g, '&quot;')}"` : ''}>
                <!-- Floating rank circle in the top-left corner. Overhangs
                     the card by ~1/3 of its diameter on top and left so it
                     reads as a "floating badge" anchored to the corner.
                     For ranks 1-3 it carries the gold/silver/bronze glow
                     applied via .stats-report-rank-box-* classes. For 4+
                     it stays neutral (just the white border + flat bg). -->
                <span class="stats-report-rank stats-report-rank-floating ${rankBoxClass}" style="${suppressRank ? 'display:none' : ''}">${suppressRank ? '' : (idx + 1)}</span>
                <!-- Top row layout differs for new_items rows (per user
                     direction 2026-05-24). All other categories keep the
                     activity-icon-left layout. New layout for new_items:
                       [item icon 50x50]  item name (title)
                                          activity name
                                          location
                     The item icon + name double as drop-popover anchors
                     (wired in attachEvents → wireDropAnchor). -->
                ${(category === 'new_items') ? `
                <div class="stats-report-row-top stats-report-row-top-new-items"
                     style="display:flex;align-items:flex-start;gap:10px">
                    ${newItemIconPath ? `
                        <img src="${newItemIconPath}"
                             alt="${(newItemName || '').replace(/"/g, '&quot;')}"
                             width="50" height="50"
                             class="stats-report-new-item-icon stats-report-drop-anchor"
                             data-drop-name="${(newItemName || '').replace(/"/g, '&quot;')}"
                             data-drop-ref="${(newItemRef || '').replace(/"/g, '&quot;')}"
                             style="flex-shrink:0;cursor:pointer"
                             onerror="this.style.visibility='hidden'">
                    ` : ''}
                    <div style="flex:1;min-width:0;display:flex;flex-direction:column;gap:2px;text-align:left">
                        <span class="stats-report-new-item-name"
                              style="font-weight:600;font-size:1.05em"${newItemNameTitle ? ` title="${newItemNameTitle.replace(/"/g, '&quot;')}"` : ''}>
                            ${newItemName || '—'}
                        </span>
                        <span class="stats-report-activity-name" style="color:var(--text-secondary);font-size:0.9em">${activityName}</span>
                        ${locName ? `
                            <span class="stats-report-loc-row">
                                ${locIcon ? `<img src="${locIcon}" alt="" width="22" height="22" class="stats-report-loc-icon" onerror="this.style.display='none'">` : ''}
                                <span style="color:var(--text-muted);font-size:0.85em">${locName}</span>
                            </span>
                        ` : ''}
                        ${warningsHtml}
                    </div>
                </div>
                ` : `
                <!-- Top row: activity icon + name (allowed to wrap, no ellipsis)
                     + location. Pulled left because the rank used to sit here
                     and now floats over the corner instead. -->
                <div class="stats-report-row-top" style="display:flex;align-items:flex-start;gap:10px">
                    <img src="${displayIcon}" alt="${activityName}" width="50" height="50" class="stats-report-activity-icon" style="flex-shrink:0" onerror="this.style.visibility='hidden'">
                    <div style="flex:1;min-width:0;display:flex;flex-direction:column;gap:2px;text-align:left">
                        <span class="stats-report-activity-name">${activityName}${subLabel}</span>
                        ${locRowsHtml ? locRowsHtml : (locName ? `
                            <span class="stats-report-loc-row">
                                ${locIcon ? `<img src="${locIcon}" alt="" width="30" height="30" class="stats-report-loc-icon" onerror="this.style.display='none'">` : ''}
                                <span>${locName}${serviceIHtml}</span>
                            </span>
                        ` : '')}
                        ${warningsHtml}
                    </div>
                </div>
                `}
                ${newItemsListHtml}
                <!-- Metric strip below the activity row. The pill itself
                     sits left-aligned (was right) per user direction;
                     trimmed horizontal padding to make it visually
                     compact. Total XP / Steps-to-next / Secondary popover
                     sit to the right of the pill on the same line.
                     The action buttons (Gear, Equip, Save, Rerun) also
                     ride on this same row now (2026-05-21) — pushed to
                     the right via margin-left:auto on the first button.
                     They wrap to a second line when the row gets too
                     narrow, but the wrap is per-button, not a hard
                     break — keeps the metric and buttons together
                     on wide cards. -->
                <!-- Pill + buttons row. Buttons sit immediately right
                     of the pill (left-aligned, no margin-left:auto)
                     per user direction 2026-05-21. -->
                <div class="stats-report-metric-row" style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">
                    <span class="stats-report-metric-value" style="background:${color};color:#fff;padding:3px 8px;border-radius:4px;font-size:0.95em;text-align:center;font-weight:600">
                        ${metricVal} <span style="font-size:0.75em;opacity:0.8;font-weight:400">${metricLabel}</span>${alteredEntry && alteredEntry.metricValue != null ? `<sup class="stats-report-altered-asterisk travel-info-icon" data-info-title="Gearset altered" data-info-html="This row's gearset has been altered after optimization. The displayed value reflects your current selection, not the optimizer's pick. Other rows in this section keep their optimizer ranking." style="color:#fff;font-weight:700;font-size:0.85em;margin-left:2px">*</sup>` : ''}
                    </span>
                    ${hasGearset ? `
                        <button class="button button-secondary stats-report-gear-toggle-btn"
                            data-result-id="${row.id}"
                            data-expanded="0"
                            style="font-size:0.9em;padding:6px 12px"
                            title="Show optimized gear setup">
                            Gear <span class="stats-report-gear-toggle-arrow">▼</span>
                        </button>
                    ` : ''}
                    ${hasGearset ? `
                        <button class="button button-primary stats-report-equip-btn"
                            data-result-id="${row.id}"
                            data-category="${category}"
                            data-activity-name="${(activityName || '').replace(/"/g, '&quot;')}"
                            data-gearset-export="${row.gearset_export}"
                            data-optimized-pet="${metricsBreakdown && metricsBreakdown.optimized_pet ? encodeURIComponent(JSON.stringify(metricsBreakdown.optimized_pet)) : ''}"
                            data-optimized-consumable="${metricsBreakdown && metricsBreakdown.optimized_consumable ? encodeURIComponent(JSON.stringify(metricsBreakdown.optimized_consumable)) : ''}"
                            data-optimized-input="${metricsBreakdown && metricsBreakdown.optimized_input ? encodeURIComponent(JSON.stringify(metricsBreakdown.optimized_input)) : ''}"
                            data-optimized-service-name="${metricsBreakdown && metricsBreakdown.service_name ? (metricsBreakdown.service_name).replace(/"/g, '&quot;') : ''}"
                            data-optimized-service-location="${metricsBreakdown && metricsBreakdown.service_location ? (metricsBreakdown.service_location).replace(/"/g, '&quot;') : ''}"
                            data-optimized-location="${((metricsBreakdown && metricsBreakdown.region_location_id) ? metricsBreakdown.region_location_id : ((metricsBreakdown && metricsBreakdown.primary_location) ? String(metricsBreakdown.primary_location).toLowerCase().replace(/\s+/g, '_').replace(/'/g, '') : (row.location || ''))).replace(/"/g, '&quot;')}"
                            style="font-size:0.9em;padding:6px 14px"
                            title="Equip this gearset to column 2 and open the activity">
                            Equip
                        </button>
                    ` : ''}
                    ${hasGearset ? `
                        <button class="button button-secondary stats-report-export-btn"
                            data-gearset-export="${row.gearset_export}"
                            style="font-size:0.9em;padding:6px 12px"
                            title="Copy this gearset's export code to the clipboard (no need to equip first)">
                            Export
                        </button>
                    ` : ''}
                    ${hasGearset ? `
                        <button class="button button-secondary stats-report-save-btn"
                            data-result-id="${row.id}"
                            style="font-size:0.9em;padding:6px 12px;${isSaved ? 'opacity:0.5;cursor:default' : ''}"
                            ${isSaved ? 'disabled' : ''}>
                            ${isSaved ? '✓ Saved' : 'Save to Gear Sets'}
                        </button>
                    ` : ''}
                    ${(category === 'xp' || category === 'coins') && row.skill_name ? `
                        <button class="button button-secondary stats-report-run-skill-btn"
                            data-skill="${row.skill_name}" data-category="${category}"
                            style="font-size:0.9em;padding:6px 12px">
                            ↻ Rerun
                        </button>
                    ` : ''}
                    ${category === 'new_items' && newItemRef ? `
                        <button class="button button-secondary stats-report-hide-new-item-btn"
                            data-result-id="${row.id}"
                            data-item-ref="${(newItemRef || '').replace(/"/g, '&quot;')}"
                            data-item-name="${(newItemName || '').replace(/"/g, '&quot;')}"
                            style="font-size:0.9em;padding:6px 12px;margin-left:auto;display:inline-flex;align-items:center;gap:5px"
                            title="Hide this item from the optimizer (click twice to confirm)">
                            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" width="14" height="14" style="flex-shrink:0" aria-hidden="true">
                                <path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"/>
                                <circle cx="12" cy="12" r="3"/>
                            </svg>
                            <span class="stats-report-hide-label">Hide</span>
                        </button>
                    ` : ''}
                    ${SINGLE_COMPLETION_ACTIVITY_STAT[activityName] ? `
                        <button class="button button-secondary stats-report-already-done-btn"
                            data-result-id="${row.id}"
                            data-activity-name="${(activityName || '').replace(/"/g, '&quot;')}"
                            data-stat-id="${SINGLE_COMPLETION_ACTIVITY_STAT[activityName]}"
                            style="font-size:0.9em;padding:6px 12px;margin-left:auto;display:inline-flex;align-items:center;gap:5px"
                            title="Mark this one-time activity as already completed and remove it from the goals report (click twice to confirm)">
                            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" width="14" height="14" style="flex-shrink:0" aria-hidden="true">
                                <path d="M20 6 L9 17 L4 12"/>
                            </svg>
                            <span class="stats-report-already-done-label">Already done</span>
                        </button>
                    ` : ''}
                </div>
                <!-- Total XP/step + Steps-to-next + Secondary popover live
                     on their own row BELOW the pill+buttons (per user
                     direction 2026-05-21). totalXpHtml carries the
                     "Total: X XP/step ⓘ" line for multi-skill activities;
                     stepsToNextHtml shows "Next level: N steps".
                     2026-06-03 (jwbail): totalChestsHtml carries the
                     parallel "Total: X steps/all chests ⓘ" line for
                     chests / chests_recipes rows when the activity
                     drops 2+ chest types. -->
                ${(totalXpHtml || totalChestsHtml || stepsToNextHtml || secondaryHtml) ? `
                    <div class="stats-report-extra-row" style="display:flex;align-items:center;gap:10px;flex-wrap:wrap">
                        ${totalXpHtml || ''}
                        ${totalChestsHtml || ''}
                        ${stepsToNextHtml}${secondaryHtml}
                    </div>
                ` : ''}
                ${hasGearset ? `
                    <div class="stats-report-gear-preview-container"
                         data-result-id="${row.id}"
                         data-gearset-export="${row.gearset_export}"
                         data-optimized-pet="${metricsBreakdown && metricsBreakdown.optimized_pet ? encodeURIComponent(JSON.stringify(metricsBreakdown.optimized_pet)) : ''}"
                         data-optimized-consumable="${metricsBreakdown && metricsBreakdown.optimized_consumable ? encodeURIComponent(JSON.stringify(metricsBreakdown.optimized_consumable)) : ''}"
                         data-optimized-input="${metricsBreakdown && metricsBreakdown.optimized_input ? encodeURIComponent(JSON.stringify(metricsBreakdown.optimized_input)) : ''}"
                         style="display:none">
                        <!-- Lazily populated by _toggleGearPreview() on first expand. Spans the full card width — was margin-left:88px before the rank moved to a floating badge. -->
                    </div>
                ` : ''}
                ${this._renderAltLocations(row, category, metricsBreakdown, idx, total)}
            </div>
        `;
    }

    /**
     * Compute a green→yellow→red gradient color for a metric value.
     * idx=0 is best (green), idx=total-1 is worst (red).
     */
    _metricColor(idx, total, category) {
        if (total <= 1) return '#4caf50';
        // Normalize 0..1 where 0=best, 1=worst
        const t = idx / (total - 1);
        return this._colorForT(t);
    }

    /** Green(0)→yellow→red(1) gradient color for a normalized position t. */
    _colorForT(t) {
        t = Math.max(0, Math.min(1, t));
        // HSL: green=120, yellow=60, red=0
        const hue = Math.round(120 * (1 - t));
        return `hsl(${hue}, 70%, 38%)`;
    }

    // ========================================================================
    // SAVE GEARSET
    // ========================================================================

    async _saveGearset(resultId, $btn) {
        if (!resultId) return;
        try {
            $btn.prop('disabled', true).text('Saving…');
            const result = await api.saveStatsReportGearset(null, resultId);
            // After the async API call, the DOM may have been re-rendered
            // (stale poll or _loadInitialStatus). Re-find the button by
            // data-result-id to update the CURRENT element in the DOM.
            const $currentBtn = this._$el.find(`.stats-report-save-btn[data-result-id="${resultId}"]`);
            const $target = $currentBtn.length ? $currentBtn : $btn;
            if (result.success) {
                $target.text('✓ Saved').css('opacity', '0.5').prop('disabled', true);
                api.showSuccess(`Saved as "${result.name}"`);
            } else {
                $target.prop('disabled', false).text('Save to Gear Sets');
                api.showError(result.error || 'Failed to save gearset');
            }
        } catch (err) {
            const $currentBtn = this._$el.find(`.stats-report-save-btn[data-result-id="${resultId}"]`);
            const $target = $currentBtn.length ? $currentBtn : $btn;
            $target.prop('disabled', false).text('Save to Gear Sets');
            api.showError('Failed to save gearset');
        }
    }

    // ========================================================================
    // IN-PLACE GEAR-SLOT PICKER (2026-05-21)
    // ========================================================================
    //
    // When a row's gear preview is expanded, each .tree-gear-mini-slot
    // tile is clickable. We open the same item-selection-popup the col-2
    // and crafting-tree paths use, scoped to this row's activity. On
    // select we LOCALLY update the row's slots, recalc the metric via
    // /api/stats-report/recalc-row, and add an asterisk to the metric
    // pill — without re-running the optimizer or reordering the row.
    //
    // ========================================================================

    /**
     * Find a row by its DB id across this._results buckets.
     * Returns { row, category } or null.
     */
    _findRow(resultId) {
        for (const cat of Object.keys(this._results || {})) {
            const arr = this._results[cat] || [];
            for (const r of arr) {
                if (String(r.id) === String(resultId)) {
                    return { row: r, category: cat };
                }
            }
        }
        // Synthetic alternative-location id "<baseId>::alt::<i>": resolve to a
        // lightweight read-only row carrying that alt's gearset_export, so the
        // slot popup can show what's equipped in each alt slot (user: "clicking a
        // gear slot [in the alt dropdown] does not have a slot popup"). Edits on
        // alts don't persist — see the guard in _applySlotEdit.
        const _m = String(resultId).match(/^(.+)::alt::(\d+)$/);
        if (_m) {
            for (const cat of Object.keys(this._results || {})) {
                for (const r of (this._results[cat] || [])) {
                    if (String(r.id) !== _m[1]) continue;
                    let mb = null;
                    try {
                        mb = r.metrics_json
                            ? (typeof r.metrics_json === 'string' ? JSON.parse(r.metrics_json) : r.metrics_json)
                            : null;
                    } catch (_) { mb = null; }
                    const list = (mb && (mb.service_alternatives
                        || (Array.isArray(mb.alt_locations) ? mb.alt_locations : []))) || [];
                    const alt = list[parseInt(_m[2], 10)];
                    const exp = alt && (alt.gearset_export || alt.export);
                    if (!exp) return null;
                    return {
                        row: {
                            id: String(resultId),
                            gearset_export: exp,
                            activity_name: r.activity_name,
                            recipe_name: r.recipe_name,
                            skill_name: r.skill_name,
                            metrics_json: r.metrics_json,
                        },
                        category: cat,
                        isAlt: true,
                    };
                }
            }
        }
        return null;
    }

    /**
     * Resolve the "current" slots map for a row: prefer any local edits
     * the user made via the slot picker (this._alteredRows), otherwise
     * fall back to the optimizer's gearset_export decoded once.
     * Returns the slots dict {slot: {itemId, quality, is_fine, ...}} or
     * {} if decode fails / the row has no gearset.
     */
    _getCurrentSlots(resultId) {
        const altered = this._alteredRows.get(String(resultId));
        if (altered && altered.slots) return { ...altered.slots };
        // Decode from the row's gearset_export
        const found = this._findRow(resultId);
        if (!found) return {};
        const exportStr = found.row && found.row.gearset_export;
        if (!exportStr) return {};
        let slots = {};
        try {
            slots = decodeGearsetSlots(exportStr) || {};
        } catch (_) {
            return {};
        }
        // 2026-06-02 (jwbail): merge optimizer's chosen pet / consumable /
        // input items into the slots dict so the slot popup's "currently
        // equipped" lookup hits them. Without this, clicking the pet or
        // consumable tile in the gear preview opens a popup that says
        // "No item equipped" even though the gear preview shows the
        // optimizer's pick. Mirrors the effectiveOverlay merge in
        // components/tree-node-card.js _renderGearPreview.
        const row = found.row;
        let mb = null;
        try {
            mb = row.metrics_json
                ? (typeof row.metrics_json === 'string'
                    ? JSON.parse(row.metrics_json)
                    : row.metrics_json)
                : null;
        } catch (_) { mb = null; }
        if (mb) {
            const optPet = mb.optimized_pet;
            const optCons = mb.optimized_consumable;
            const optInput = mb.optimized_input;
            if (optPet && !slots.pet) {
                slots.pet = { ...optPet, type: 'pet' };
            }
            if (optCons && !slots.consumable) {
                slots.consumable = { ...optCons, type: 'consumable' };
            }
            if (optInput && !slots.input) {
                slots.input = { ...optInput, type: 'input' };
            }
        }
        return slots;
    }

    /**
     * 2026-06-04 (jwbail): re-anchor slot-alternative old/new values onto
     * the row's actual displayed metric.
     *
     * The /api/stats-report/slot-alternatives endpoint scores the current
     * gearset and each candidate swap, but in an environment that doesn't
     * perfectly match the worker that produced the row (no selected
     * location/service; can't always reproduce the optimizer's exact
     * pet/consumable pick). Its absolute old_value therefore never equals
     * the row's metric (e.g. a chests_recipes row shows 1,924 steps/chest
     * but the endpoint's old_value was 4,316). The RELATIVE improvement
     * (new/old in the scored metric) is sound, though — the user confirmed
     * the right items surface as upgrades.
     *
     * So we keep only the ratio and re-anchor it onto the row's true
     * metric_value, converting into the row's display units:
     *   - xp (XP/step, higher better; scored metric also higher better):
     *       newDisp = rowVal * (new/old)
     *   - chests / chests_recipes (Steps/chest, lower better; scored metric
     *       steps, lower better): newDisp = rowVal * (new/old)
     *   - coins (Coins/1k steps, higher better; scored metric steps/coin,
     *       LOWER better): inverse → newDisp = rowVal * (old/new)
     *
     * Mutates the alternatives map in place. old_value becomes exactly the
     * row's metric; new_value is the consistent projection; delta/delta_pct
     * are recomputed; primary_display is set to the row's metric name so
     * the popup labels it the same as the row.
     */
    /**
     * Worker-computed slot alternatives stored on the row
     * (metrics_json._slot_alternatives), produced in the optimizer's
     * exact environment so the baseline == the row metric and the
     * ranking matches the normal optimizer. Returns null when the row
     * has been edited (stored alts are then stale — caller falls back to
     * the on-demand endpoint) or when none are stored.
     */
    _storedRowAlternatives(resultId, row, category) {
        if (this._alteredRows && this._alteredRows.has(String(resultId))) return null;
        let mj = null;
        try {
            mj = row.metrics_json
                ? (typeof row.metrics_json === 'string' ? JSON.parse(row.metrics_json) : row.metrics_json)
                : null;
        } catch (_) { mj = null; }
        if (!mj) return null;
        const alts = mj._slot_alternatives;
        const locked = mj._slot_locked_alternatives;
        const hidden = mj._slot_hidden_alternatives;
        const hasAlts = alts && Object.keys(alts).length > 0;
        const hasLocked = locked && Object.keys(locked).length > 0;
        const hasHidden = hidden && Object.keys(hidden).length > 0;
        if (!hasAlts && !hasLocked && !hasHidden) return null;
        // Clone before anchoring — _anchorAlternativesToRow mutates in
        // place and mj is the live (cached) row object.
        let a = {}, l = {}, h = {};
        try { a = JSON.parse(JSON.stringify(alts || {})); } catch (_) { a = {}; }
        try { l = JSON.parse(JSON.stringify(locked || {})); } catch (_) { l = {}; }
        try { h = JSON.parse(JSON.stringify(hidden || {})); } catch (_) { h = {}; }
        this._anchorAlternativesToRow(a, row, category);
        this._anchorAlternativesToRow(l, row, category);
        this._anchorAlternativesToRow(h, row, category);
        return { alternatives: a, lockedAlternatives: l, hiddenAlternatives: h };
    }

    /**
     * Resolve the scoring target item for a row's slot-alternatives.
     * new_items rows farm a specific drop; the worker scored them on
     * steps_per_reward_roll::<best_drop> (find_collectibles-aware for
     * collectibles). Parse it from metrics_json.best_drop.item_name,
     * falling back to metric_name (the worker sets metric_name =
     * best_drop_name for new_items). Returns null for categories that
     * use chest_name instead.
     */
    _rowTargetItem(row, category) {
        if (!row || category !== 'new_items') return null;
        try {
            const mj = typeof row.metrics_json === 'string'
                ? JSON.parse(row.metrics_json) : row.metrics_json;
            if (mj && mj.best_drop && mj.best_drop.item_name) return mj.best_drop.item_name;
        } catch (_) { /* fall through to metric_name */ }
        return row.metric_name || null;
    }

    // The location the worker scored a multi-location row at; null for
    // single-location rows, which the server resolves itself.
    _rowPrimaryLocation(row) {
        try {
            const mj = typeof row.metrics_json === 'string'
                ? JSON.parse(row.metrics_json) : row.metrics_json;
            return (mj && mj.primary_location) || null;
        } catch (_) {
            return null;
        }
    }

    _anchorAlternativesToRow(altsBySlot, row, category) {
        if (!altsBySlot || !row) return;
        const rowVal = Number(row.metric_value);
        if (!isFinite(rowVal) || rowVal <= 0) return;
        // coins is the only category whose display metric runs opposite to
        // the optimizer's scored metric (coins/1k vs steps/coin).
        const inverse = (category === 'coins');
        // Label the alt's old/new with the ROW's display-unit label
        // (CATEGORY_METRIC_LABELS — what the row pill shows), since the
        // values below are projected into the row's display units. The
        // worker's metric_name is the SCORED-axis name (e.g. coins are
        // scored on steps_per_reward_roll::cat:coins -> "Steps/Target
        // Item"), which doesn't match the displayed coins/1k value.
        // User-reported: coins popup said "Steps/Target Item" instead of
        // "Coins/1k steps". Fall back to metric_name only if the category
        // has no display label.
        const label = CATEGORY_METRIC_LABELS[category] || row.metric_name || null;
        for (const slot of Object.keys(altsBySlot)) {
            const list = altsBySlot[slot];
            if (!Array.isArray(list)) continue;
            for (const alt of list) {
                const o = Number(alt.old_value);
                const n = Number(alt.new_value);
                if (!isFinite(o) || !isFinite(n) || o === 0 || n === 0) {
                    // Can't derive a ratio — at least show the row value as
                    // the baseline so it doesn't contradict the row.
                    alt.old_value = Number(rowVal.toFixed(4));
                    if (label) alt.primary_display = label;
                    continue;
                }
                const factor = inverse ? (o / n) : (n / o);
                const newDisp = rowVal * factor;
                alt.old_value = Number(rowVal.toFixed(4));
                alt.new_value = Number(newDisp.toFixed(4));
                alt.delta = Number((newDisp - rowVal).toFixed(4));
                alt.delta_pct = rowVal !== 0
                    ? Number((((newDisp - rowVal) / Math.abs(rowVal)) * 100).toFixed(2))
                    : null;
                if (label) alt.primary_display = label;
            }
        }
    }

    /**
     * Open the item selection popup for the given (row, slot). On
     * select, store the modified slot in this._alteredRows[resultId],
     * call the recalc endpoint, update the metric pill in place, and
     * re-render just that row's tile so the new icon shows.
     */
    async _handleSlotClick(resultId, slot) {
        const found = this._findRow(resultId);
        if (!found || !found.row) return;
        const row = found.row;
        const category = found.category;
        // Catalog must be loaded for the popup to render item details.
        try {
            if (api && typeof api.getCatalog === 'function') await api.getCatalog();
        } catch (_) { /* non-fatal — popup will degrade gracefully */ }

        const equippedSlots = this._getCurrentSlots(resultId);
        // Skill the popup uses for stat-applicability filtering. For XP
        // rows, prefer the section's skill (so the user sees swaps that
        // boost THIS section's XP). For other rows, fall back to the
        // activity's primary skill via the catalog cache.
        let popupSkill = (row.skill_name || '').toLowerCase() || null;
        if (!popupSkill && this._activitiesByName) {
            const actRec = this._activitiesByName.get(row.activity_name);
            if (actRec && actRec.primary_skill) {
                popupSkill = String(actRec.primary_skill).toLowerCase();
            }
        }

        if (!window.itemSelectionPopup || typeof window.itemSelectionPopup.show !== 'function') {
            api.showError('Item selection popup not available');
            return;
        }

        // Fetch (or reuse) the row's slot-alternatives. Cache key is the
        // current gearset's slot fingerprint — once the user edits a
        // slot we invalidate so the next click recomputes against the
        // new baseline. On the first click the request is in-flight
        // while the popup opens; the `pendingAlternatives` promise lets
        // us swap in the data once it lands without re-rendering the
        // popup from scratch.
        const gearsetKey = JSON.stringify(equippedSlots);
        let alternativesEntry = this._alternativesCache.get(String(resultId));
        let needsFetch = !alternativesEntry || alternativesEntry.gearsetKey !== gearsetKey;
        if (needsFetch) {
            // 2026-06-05 (jwbail): prefer the worker-computed alternatives
            // stored on the row (metrics_json._slot_alternatives). They're
            // produced in the optimizer's exact environment, so their
            // baseline == the row metric and the ranking matches the
            // normal optimizer — no on-demand re-scoring (which couldn't
            // reproduce the worker env and surfaced false positives). Only
            // fall back to the endpoint when the user has EDITED a slot
            // (stored alts are then stale for the new gearset).
            const stored = this._storedRowAlternatives(resultId, row, category);
            if (stored) {
                alternativesEntry = {
                    alternatives: stored.alternatives,
                    lockedAlternatives: stored.lockedAlternatives,
                    hiddenAlternatives: stored.hiddenAlternatives,
                    gearsetKey,
                    pending: null,
                };
                this._alternativesCache.set(String(resultId), alternativesEntry);
            } else {
            const targetItem = this._rowTargetItem(row, category);
            alternativesEntry = {
                alternatives: {},
                lockedAlternatives: {},
                hiddenAlternatives: {},
                gearsetKey,
                pending: api.getStatsReportSlotAlternatives({
                    activity_name: row.activity_name,
                    skill_name: row.skill_name,
                    category,
                    chest_name: row.chest_name || null,
                    target_item: targetItem,
                    gearset_slots: equippedSlots,
                    location: this._rowPrimaryLocation(row),
                    result_id: resultId,
                }),
            };
            this._alternativesCache.set(String(resultId), alternativesEntry);
            // Resolve in the background — when it lands, update the
            // popup's tree-node-context if it's still open on this slot.
            alternativesEntry.pending.then((resp) => {
                if (resp && resp.success) {
                    alternativesEntry.alternatives = resp.alternatives || {};
                    alternativesEntry.lockedAlternatives = resp.locked_alternatives || {};
                    alternativesEntry.hiddenAlternatives = resp.hidden_alternatives || {};
                    // Mirror the server's DB cache-write into the in-memory
                    // row so a later reopen this session serves via
                    // _storedRowAlternatives (no re-fetch). Store the RAW
                    // endpoint values — _storedRowAlternatives re-anchors on
                    // read, matching how worker-stored alts were consumed.
                    if (found && found.row) {
                        let _mj = found.row.metrics_json;
                        try {
                            _mj = (typeof _mj === 'string') ? JSON.parse(_mj) : (_mj || {});
                        } catch (_) { _mj = {}; }
                        if (!_mj || typeof _mj !== 'object') _mj = {};
                        _mj._slot_alternatives = resp.alternatives || {};
                        _mj._slot_locked_alternatives = resp.locked_alternatives || {};
                        _mj._slot_hidden_alternatives = resp.hidden_alternatives || {};
                        found.row.metrics_json = _mj;
                    }
                    // 2026-06-04 (jwbail): anchor the alt old/new values to
                    // the ROW's displayed metric. The endpoint scores the
                    // current gearset in a slightly different environment
                    // than the worker (no location/service, and it can't
                    // perfectly reproduce the optimizer's pet/consumable
                    // pick), so its absolute old_value never matched the
                    // row (e.g. chests_recipes row=1924 but endpoint
                    // old=4316). Rather than replicate the worker's full
                    // env, we trust only the endpoint's RELATIVE ratio
                    // (new/old in the scored metric) and re-anchor it onto
                    // the row's true metric_value, converting into the
                    // row's display units. This makes "old" exactly match
                    // the row and "new" a consistent projection.
                    this._anchorAlternativesToRow(alternativesEntry.alternatives, found.row, category);
                    this._anchorAlternativesToRow(alternativesEntry.lockedAlternatives, found.row, category);
                    this._anchorAlternativesToRow(alternativesEntry.hiddenAlternatives, found.row, category);
                }
                alternativesEntry.pending = null;
                // Hot-swap into the live popup if it's still showing
                // this row's slot. The popup re-renders alternatives
                // from this._treeNodeContext on each _rerenderInPlace,
                // so mutating those refs + triggering a re-render is
                // enough.
                const popup = window.itemSelectionPopup;
                if (popup && popup.visible && popup._treeNodeContext
                    && popup._treeNodeContext.nodeId === `stats-report:${resultId}`) {
                    popup._treeNodeContext.alternatives = alternativesEntry.alternatives;
                    popup._treeNodeContext.lockedAlternatives = alternativesEntry.lockedAlternatives;
                    popup._treeNodeContext.hiddenAlternatives = alternativesEntry.hiddenAlternatives;
                    // Fetch resolved — drop the loading affordance so the
                    // section renders the list (or "No better alternatives").
                    popup._treeNodeContext.alternativesLoading = false;
                    // Auto-expand the "Non-owned / Locked Upgrades"
                    // section if any alternatives came back. Mirrors
                    // the column-2 path's gearsets.current subscription
                    // which sets _alternativesExpanded=true when alts
                    // first arrive — without this the user has to
                    // expand the section manually after every slot
                    // click. (User reported "doesn't populate" — turns
                    // out it does populate, just stays collapsed.)
                    const slotAlts = (alternativesEntry.alternatives || {})[slot] || [];
                    const slotLocked = (alternativesEntry.lockedAlternatives || {})[slot] || [];
                    const slotHidden = (alternativesEntry.hiddenAlternatives || {})[slot] || [];
                    // Respect the user's persisted collapse choice — don't
                    // re-expand if they explicitly hid the section (bug
                    // 019399d9: the group "routinely uncollapses itself").
                    const altPrefCollapsed = typeof popup._altCollapsedPref === 'function' && popup._altCollapsedPref();
                    if (!altPrefCollapsed && slotAlts.length + slotLocked.length + slotHidden.length > 0) {
                        popup._alternativesExpanded = true;
                    }
                    if (typeof popup._rerenderInPlace === 'function') {
                        try { popup._rerenderInPlace(); } catch (_) { /* non-fatal */ }
                    }
                }
            }).catch((_e) => {
                alternativesEntry.pending = null;
                // Drop the loading affordance on failure so the section
                // doesn't spin forever — falls back to "No better
                // alternatives" / optimizer button.
                const popup = window.itemSelectionPopup;
                if (popup && popup.visible && popup._treeNodeContext
                    && popup._treeNodeContext.nodeId === `stats-report:${resultId}`) {
                    popup._treeNodeContext.alternativesLoading = false;
                    if (typeof popup._rerenderInPlace === 'function') {
                        try { popup._rerenderInPlace(); } catch (_) { /* non-fatal */ }
                    }
                }
            });
            }
        }

        // Open the popup. Passing a treeNodeContext makes the popup
        // render its 3 visibility toggles (Show non-owned / Show
        // hidden / Show N/A) inline — the col-2 path already has them
        // outside the popup so it skips them, but for stats report we
        // want them present like the crafting tree does. The
        // alternatives + lockedAlternatives may still be {} when this
        // first opens (the fetch above populates them async); the
        // pending-promise hot-swap fills them in shortly after.
        window.itemSelectionPopup.show(slot, {
            treeNodeContext: {
                nodeId: `stats-report:${resultId}`,
                equippedSlots,
                alternatives: alternativesEntry.alternatives,
                lockedAlternatives: alternativesEntry.lockedAlternatives,
                hiddenAlternatives: alternativesEntry.hiddenAlternatives,
                // 2026-06-05 (jwbail): true while the fetch is still in
                // flight so the popup shows a "Finding upgrades…" spinner
                // instead of prematurely rendering "No better alternatives".
                // Cleared in the pending.then/.catch handlers above before
                // the re-render.
                alternativesLoading: !!alternativesEntry.pending,
                lockedSlots: {},
                skill: popupSkill,
                sourceType: 'activity',
                location: null,
            },
            onSelect: async (payload) => {
                if (!payload) return;
                // The tree-node-context popup invokes onSelect with a few
                // shapes depending on user action:
                //   { type: 'pick', slot, slotItem, locked, ... } — user
                //       picked an item from the list (this is what we
                //       care about — apply it to the local slot).
                //   { type: 'lock', slot, itemId, locked, ... } — user
                //       toggled the slot lock affordance. We never want
                //       to lock from the stats report — silently ignore
                //       so the popup just closes.
                if (payload.type === 'lock') return;
                const item = payload.slotItem || payload;
                if (!item || (!item.itemId && !item.name)) return;
                await this._applySlotEdit(resultId, slot, item);
            },
            onUnequip: async () => {
                await this._applySlotEdit(resultId, slot, null);
            },
        });
    }

    /**
     * Apply a slot edit locally. Updates this._alteredRows[resultId]
     * with the new slot, calls the backend to recalc the metric,
     * updates the pill display + asterisk, and patches the tile icon.
     */
    async _applySlotEdit(resultId, slot, item) {
        // Alternative-location previews are read-only: their slot popup exists
        // only to show what's equipped. Editing them has no result row to recalc
        // (and no persistence), so ignore selections rather than 404 the recalc.
        if (String(resultId).includes('::alt::')) return;
        const found = this._findRow(resultId);
        if (!found) return;
        const row = found.row;
        const category = found.category;

        // Build the modified slot map. item===null means "clear".
        const slots = this._getCurrentSlots(resultId);
        if (item) {
            slots[slot] = {
                itemId: item.itemId || item.id || null,
                quality: item.quality || null,
                is_fine: !!item.is_fine,
                name: item.name,
                icon_path: item.icon_path,
                rarity: item.rarity,
                // Pet level if the slot is 'pet'.
                level: item.level || undefined,
            };
        } else {
            delete slots[slot];
        }

        // Optimistically mark the row altered so the asterisk shows
        // even before the recalc returns. We'll fill in the actual
        // value once the API responds.
        const prev = this._alteredRows.get(String(resultId)) || {};
        this._alteredRows.set(String(resultId), {
            ...prev,
            slots,
        });
        // Invalidate the slot-alternatives cache for this row — the
        // baseline gearset has shifted, so the old alternatives list
        // is stale (it's keyed off the previous gearsetKey). Next slot
        // click will recompute against the new baseline.
        this._alternativesCache.delete(String(resultId));
        this._patchRowAfterEdit(resultId, slot, item);

        // Call the backend recalc.
        try {
            const resp = await api.recalcStatsReportRow({
                activity_name: row.activity_name,
                skill_name: row.skill_name,
                category,
                chest_name: row.chest_name || null,
                gearset_slots: slots,
                location: this._rowPrimaryLocation(row),
            });
            if (!resp || !resp.success) {
                api.showError('Failed to recalculate metric. The icon was swapped, but the value still reflects the previous gearset.');
                return;
            }
            // Persist the recalc result in the altered map and re-render
            // just the metric pill + asterisk for this row.
            this._alteredRows.set(String(resultId), {
                slots,
                metricValue: Number(resp.metric_value),
                metricsJson: resp.metrics_json || null,
            });
            this._refreshRowMetricDisplay(resultId);
        } catch (_) {
            api.showError('Recalc failed — icon swapped but metric is stale');
        }
    }

    /**
     * Patch the gear-preview tile for the modified slot so the user
     * sees the new icon immediately. Also re-runs renderMiniGearPreview
     * for the whole tile so multi-piece visuals (set-piece highlights,
     * etc.) stay consistent.
     */
    _patchRowAfterEdit(resultId, slot, item) {
        const $container = this._$el.find(
            `.stats-report-gear-preview-container[data-result-id="${resultId}"]`
        );
        if (!$container.length) return;
        // Easiest: re-run renderMiniGearPreview with the merged slots.
        // Re-parse the input attr from the container so the input tile
        // survives slot edits — it isn't stored in this._results-derived
        // slot maps. Worker sets optimized_input once per row and it
        // doesn't change when the user picks a different gear item.
        const slots = this._getCurrentSlots(resultId);
        const previewInputs = this._parsePreviewInputs($container);
        try {
            $container.html(renderMiniGearPreview(slots, { inputs: previewInputs }));
            $container.data('rendered', '1');
        } catch (_) { /* leave the existing markup */ }
    }

    /**
     * Read the optimizer's chosen input item(s) off the gear preview
     * container's data-optimized-input attribute and enrich each with
     * icon_path/rarity from the catalog. Returns an array suitable for
     * passing to renderMiniGearPreview's options.inputs. Worker only
     * carries name/itemId/rarity/keywords — input items live under
     * /assets/icons/items/equipment/ which the catalog knows about, so
     * we look them up by name/id to fill in the icon_path.
     */
    _parsePreviewInputs($container) {
        const inputAttr = $container.attr('data-optimized-input') || '';
        if (!inputAttr) return [];
        try {
            const inp = JSON.parse(decodeURIComponent(inputAttr));
            if (!inp || !inp.name) return [];
            let iconPath = inp.icon_path || '';
            let rarity = inp.rarity || 'common';
            try {
                const catalog = window.api?._catalogCache;
                const catalogItems = (catalog && catalog.items) || [];
                const fullItem = catalogItems.find(it =>
                    it.id === inp.itemId
                    || it.uuid === inp.itemId
                    || (it.name && inp.name && it.name.toLowerCase() === inp.name.toLowerCase()));
                if (fullItem) {
                    if (!iconPath) iconPath = fullItem.icon_path || '';
                    if (rarity === 'common' && fullItem.rarity) rarity = fullItem.rarity;
                }
            } catch (_) { /* non-fatal */ }
            return [{ ...inp, icon_path: iconPath, rarity }];
        } catch (_) {
            return [];
        }
    }

    /**
     * Re-render JUST the metric pill + altered asterisk for one row.
     * Avoids a full _renderResults() so the user's expanded gear
     * preview, scroll position, popovers, etc. all stay put.
     */
    _refreshRowMetricDisplay(resultId) {
        const altered = this._alteredRows.get(String(resultId));
        if (!altered || altered.metricValue == null) return;
        // Find the pill — we use a result-row root that contains a button
        // with data-result-id and walk up to find the metric strip.
        const $btn = this._$el.find(`.stats-report-gear-toggle-btn[data-result-id="${resultId}"]`);
        if (!$btn.length) return;
        const $row = $btn.closest('.stats-report-result-row');
        const $pill = $row.find('.stats-report-metric-value').first();
        if (!$pill.length) return;
        const newVal = formatFixed(Number(altered.metricValue), 2);
        // Preserve the metric-label suffix (the tiny <span> at the end).
        const labelHtml = $pill.find('span').last().prop('outerHTML') || '';
        // Build asterisk + popover. The asterisk is a small superscript
        // info-icon-style glyph; clicking shows a popover explaining
        // the gearset has been altered after optimization.
        const altPopover = (
            'This row\'s gearset has been altered after optimization. ' +
            'The displayed value reflects your current selection, not the optimizer\'s pick. ' +
            'Other rows in this section keep their optimizer ranking.'
        ).replace(/"/g, '&quot;');
        const asteriskHtml = ` <sup class="stats-report-altered-asterisk travel-info-icon" data-info-title="Gearset altered" data-info-html="${altPopover}" style="color:#fff;font-weight:700;font-size:0.85em">*</sup>`;
        $pill.html(`${newVal} ${labelHtml}${asteriskHtml}`);
        // Re-wire the popover hook so clicking the asterisk opens the
        // info popover (wireInfoIcons is idempotent — skips already-wired).
        try { wireInfoIcons($row[0]); } catch (_) { /* non-fatal */ }
    }

    // ========================================================================
    // GEAR PREVIEW TOGGLE — collapsed by default, lazy-decode on expand
    // ========================================================================

    /**
     * Show/hide the gear preview tile for a result row. On first expand,
     * ensures the catalog is loaded (await api.getCatalog()) before
     * attempting to decode the export string. If decode still fails,
     * shows a clear error message instead of leaving an empty grid.
     */
    async _toggleGearPreview(resultId, $btn, instant = false) {
        const $container = this._$el.find(
            `.stats-report-gear-preview-container[data-result-id="${resultId}"]`
        );
        if (!$container.length) return;

        const $arrow = $btn.find('.stats-report-gear-toggle-arrow');
        const isExpanded = $btn.attr('data-expanded') === '1';

        if (isExpanded) {
            if (instant) { $container.hide(); } else { $container.slideUp(150); }
            $btn.attr('data-expanded', '0').removeClass('open');
            // Persist collapsed so it stays collapsed across re-render /
            // leave-and-return (mirrors section collapse persistence).
            this._setExpanded(`gear:${resultId}`, false);
            return;
        }

        // First-time expand: ensure catalog is loaded, then decode + render.
        // Cache the rendered HTML on the container's data attribute so
        // subsequent expands are instant.
        if (!$container.data('rendered')) {
            // Read gearset_export from DOM data attribute (immune to
            // this._results being replaced by a stale poll or re-render).
            const gearsetExport = $container.attr('data-gearset-export') || '';
            if (!gearsetExport) {
                $container.html('<div style="color:var(--text-muted);font-size:0.85em;padding:6px 0">No gearset data for this result.</div>');
                $container.data('rendered', '1');
            } else {
                // Catalog must be present for decodeGearsetSlots to work
                // (it looks up items by uuid in window.api._catalogCache).
                // On a cold page open this can race with stats report
                // poll → catalog hadn't finished loading. Force-await.
                try {
                    if (api && typeof api.getCatalog === 'function') {
                        await api.getCatalog();
                    }
                } catch (e) {
                    console.warn('[StatsReportPage] getCatalog() failed', e);
                }

                const slots = decodeGearsetSlots(gearsetExport);
                const previewInputs = this._parsePreviewInputs($container);
                // If the user has already edited this row's slots via
                // the in-place picker, render their merged slots
                // instead of the optimizer's original. _getCurrentSlots
                // returns the altered map when present, otherwise the
                // freshly-decoded one.
                const liveSlots = this._getCurrentSlots($container.data('result-id') || $container.attr('data-result-id'));
                const finalSlots = (liveSlots && Object.keys(liveSlots).length > 0) ? liveSlots : slots;
                // Merge optimizer's chosen pet/consumable into finalSlots
                // — they aren't carried in the export string. Must happen
                // AFTER the liveSlots/slots pick because _getCurrentSlots
                // re-decodes the same export (which never has pet/
                // consumable), so liveSlots is always non-empty and would
                // otherwise discard a merge done on `slots`. Mirrors
                // components/tree-node-card.js _renderGearPreview (~line
                // 605): without this overlay the optimizer's pet/
                // consumable picks were invisible in the mini-slot tiles
                // even though they showed in column 2 after Equip.
                //
                // 2026-06-02 (jwbail v2): condition was `!finalSlots.pet`,
                // which silently broke after _getCurrentSlots started
                // pre-merging the bare pet/consumable (commit 2754027c
                // — fix for the popup "No item equipped" bug). With the
                // pre-merge, finalSlots.pet exists but lacks icon_path,
                // so the enrichment block was skipped and the tile
                // rendered blank. Now we run the block when EITHER the
                // tile is missing entirely OR exists without an icon
                // (so we always set a usable icon_path).
                if (finalSlots) {
                    try {
                        const petAttrPv = $container.attr('data-optimized-pet') || '';
                        const consAttrPv = $container.attr('data-optimized-consumable') || '';
                        if (petAttrPv) {
                            const pet = JSON.parse(decodeURIComponent(petAttrPv));
                            if (pet && pet.name) {
                                // Pet icon needs deriving — worker only
                                // sends name/level/variant. Without this,
                                // pet rendered as a blank colored tile
                                // (no <img> tag because icon_path was
                                // empty). Mirrors tree-node-card.js's
                                // getPetIconPath call (~line 658). We
                                // also enrich max_level from the catalog
                                // so adult-stage pets get the adult icon
                                // instead of the juvenile fallback.
                                // Always resolve the user's actual pet variant
                                // and (re)compute the icon. The worker runs
                                // pool-wide and emits the default 'normal'
                                // variant icon, so gating this on a MISSING
                                // icon (old behavior) left a user who owns a
                                // light/dark/rare variant seeing the normal
                                // color in the small preview while the slot
                                // popup showed the correct one (jwbail
                                // 2026-06-15). Resolving unconditionally and
                                // overriding the worker's default icon fixes
                                // the mismatch; if the user only owns the
                                // normal variant this resolves to the same icon.
                                let iconPath = pet.icon_path || '';
                                {
                                    let maxLevel = pet.max_level || 0;
                                    // 2026-06-02 (jwbail): worker hardcodes
                                    // 'normal' for variant because it
                                    // runs pool-wide. Look the pet up
                                    // in the user's owned pets to see
                                    // if they have a light / dark / rare
                                    // variant of the same species and
                                    // use that — user's bug report:
                                    // "It's not showing the correct pet
                                    // icon, just the normal pet color
                                    // instead of the one I have like
                                    // light/dark/rare". Falls back to
                                    // pet.variant from worker (which
                                    // is always 'normal' today, but
                                    // future-proof) if the user has no
                                    // matching pet.
                                    let resolvedVariant = pet.variant || 'normal';
                                    try {
                                        // Read the user's chosen variant from the SAME
                                        // source the slot popup uses (getItemState):
                                        // ui.user_overrides.items[petId].variant, then
                                        // base items[petId].variant. The earlier fix read
                                        // store.state.character.pets, which doesn't hold
                                        // the variant — so the preview kept showing the
                                        // worker's pool-wide 'normal' while the popup
                                        // (this source) showed the right color (jwbail
                                        // 2026-06-15). Keyed by the pet's item id — the
                                        // worker sets itemId = name lowercased, spaces ->
                                        // underscores.
                                        const petId = pet.itemId
                                            || String(pet.name || '').toLowerCase().replace(/\s+/g, '_');
                                        const st = (typeof store !== 'undefined' && store.state) ? store.state : {};
                                        const ov = (((st.ui || {}).user_overrides || {}).items || {})[petId] || {};
                                        const base = (st.items || {})[petId] || {};
                                        const v = ov.variant !== undefined ? ov.variant
                                            : (base.variant !== undefined ? base.variant : null);
                                        if (v) resolvedVariant = v;
                                    } catch (_) { /* non-fatal */ }
                                    try {
                                        const catalog = window.api?._catalogCache;
                                        const catalogItems = (catalog && catalog.items) || [];
                                        const fullItem = catalogItems.find(it =>
                                            (it.name && it.name.toLowerCase() === pet.name.toLowerCase())
                                            || it.id === pet.itemId
                                            || it.uuid === pet.itemId);
                                        if (fullItem && fullItem.max_level) {
                                            maxLevel = fullItem.max_level;
                                        }
                                    } catch (_) { /* non-fatal */ }
                                    iconPath = getPetIconPath(
                                        pet.name,
                                        pet.level !== undefined ? pet.level : 0,
                                        resolvedVariant,
                                        maxLevel);
                                    // Also reflect the resolved variant
                                    // back onto the merged pet object so
                                    // downstream popup paths see the
                                    // user's actual variant.
                                    pet.variant = resolvedVariant;
                                }
                                // Replace finalSlots.pet entirely so the
                                // pre-merged bare object is overwritten
                                // with the fully-enriched one.
                                finalSlots.pet = {
                                    ...(finalSlots.pet || {}),
                                    ...pet,
                                    icon_path: iconPath,
                                    type: 'pet',
                                };
                            }
                        }
                        const consNeedsIcon = !finalSlots.consumable || !finalSlots.consumable.icon_path;
                        if (consAttrPv && consNeedsIcon) {
                            const cons = JSON.parse(decodeURIComponent(consAttrPv));
                            if (cons && cons.name) {
                                // Consumable icon: catalog lookup by id
                                // (worker stores itemId stripped to
                                // catalog form). Mirror tree-node-card
                                // approach so Fine consumables and rarity
                                // tinting work identically.
                                let iconPath = cons.icon_path || '';
                                let rarity = cons.rarity || 'common';
                                try {
                                    const catalog = window.api?._catalogCache;
                                    const catalogItems = (catalog && catalog.items) || [];
                                    const fullItem = catalogItems.find(it =>
                                        it.id === cons.itemId
                                        || it.uuid === cons.itemId
                                        || (it.name && cons.name && it.name.toLowerCase() === cons.name.toLowerCase()));
                                    if (fullItem) {
                                        if (!iconPath) iconPath = fullItem.icon_path || '';
                                        if (rarity === 'common' && fullItem.rarity) rarity = fullItem.rarity;
                                    }
                                } catch (_) { /* non-fatal */ }
                                finalSlots.consumable = {
                                    ...(finalSlots.consumable || {}),
                                    ...cons,
                                    icon_path: iconPath,
                                    rarity,
                                    type: 'consumable',
                                };
                            }
                        }
                    } catch (e) {
                        console.warn('[StatsReportPage] gear preview overlay parse failed:', e);
                    }
                }
                if (!finalSlots) {
                    $container.html(
                        '<div style="color:var(--text-muted);font-size:0.85em;padding:6px 0">' +
                        'Gear preview unavailable (catalog not loaded or invalid export).' +
                        '</div>'
                    );
                } else if (Object.keys(finalSlots).length === 0) {
                    $container.html(
                        '<div style="color:var(--text-muted);font-size:0.85em;padding:6px 0">' +
                        'Optimizer returned an empty gearset for this activity.' +
                        '</div>'
                    );
                } else {
                    $container.html(renderMiniGearPreview(finalSlots, { inputs: previewInputs }));
                }
                $container.data('rendered', '1');
            }
        }

        if (instant) { $container.show(); } else { $container.slideDown(150); }
        $btn.attr('data-expanded', '1').addClass('open');
        // Persist expanded so it re-opens across re-render / leave-and-return.
        this._setExpanded(`gear:${resultId}`, true);
    }

    // ========================================================================
    // EQUIP — load gearset to col 2 + select activity in col 3
    // ========================================================================

    /**
     * Find a result row in the in-memory _results map by ID.
     */
    _findResultById(resultId) {
        for (const cat of Object.keys(this._results)) {
            const arr = this._results[cat] || [];
            const found = arr.find(r => r.id === resultId);
            if (found) return found;
        }
        return null;
    }

    /**
     * Equip a stats report result: load its gearset to column 2 and
     * select the corresponding activity in column 3, then close the
     * stats report page so the user lands on the main view with
     * everything wired up.
     */
    async _equipResult(resultId, $btn) {
        console.log('[StatsReportPage:Equip] _equipResult ENTER resultId=', resultId);
        // Read gearset_export and activity name from DOM data attributes
        // (immune to this._results being replaced by a stale poll).
        const gearsetExport = $btn.attr('data-gearset-export') || '';
        const activityName = $btn.attr('data-activity-name') || '';
        // 2026-05-23: extraSlots payload — without these, the worker's
        // chosen pet/consumable are dropped on Equip because
        // encode_gearset() only serializes gear/tools/rings. User saw
        // bog_fishing_net 3.20 XP/step in the report vs 3.039 XP/step
        // when equipped (a 5.3% pet-XP delta). The worker now persists
        // optimized_pet / optimized_consumable in metrics_json and the
        // template URI-encodes them onto the button.
        const petAttr = $btn.attr('data-optimized-pet') || '';
        const consAttr = $btn.attr('data-optimized-consumable') || '';
        const inputAttr = $btn.attr('data-optimized-input') || '';
        let extraSlots = null;
        let optInput = null;
        try {
            if (petAttr) {
                const pet = JSON.parse(decodeURIComponent(petAttr));
                if (pet && pet.name) {
                    // Bug 4 (2026-07-29): the worker emits variant:'normal'
                    // pool-wide, so equipping sent the col-2 pet slot to the
                    // adult default color even though the gear preview showed
                    // the user's real variant/age. Resolve the user's actual
                    // variant + age icon here the SAME way the preview does
                    // (user_overrides.items[petId].variant -> base
                    // items[petId].variant) and recompute the icon so the
                    // equipped pet matches the preview exactly.
                    try {
                        const petId = pet.itemId
                            || String(pet.name || '').toLowerCase().replace(/\s+/g, '_');
                        const st = (typeof store !== 'undefined' && store.state) ? store.state : {};
                        const ov = (((st.ui || {}).user_overrides || {}).items || {})[petId] || {};
                        const base = (st.items || {})[petId] || {};
                        const v = ov.variant !== undefined ? ov.variant
                            : (base.variant !== undefined ? base.variant : null);
                        if (v) pet.variant = v;
                        let maxLevel = pet.max_level || 0;
                        try {
                            const catalog = window.api?._catalogCache;
                            const catalogItems = (catalog && catalog.items) || [];
                            const fullItem = catalogItems.find(it =>
                                (it.name && it.name.toLowerCase() === pet.name.toLowerCase())
                                || it.id === pet.itemId || it.uuid === pet.itemId);
                            if (fullItem && fullItem.max_level) maxLevel = fullItem.max_level;
                        } catch (_) { /* non-fatal */ }
                        if (maxLevel) pet.max_level = maxLevel;
                        if (typeof getPetIconPath === 'function') {
                            pet.icon_path = getPetIconPath(
                                pet.name,
                                pet.level !== undefined ? pet.level : 0,
                                pet.variant || 'normal',
                                maxLevel);
                        }
                    } catch (_) { /* non-fatal — fall back to worker's pet meta */ }
                    extraSlots = extraSlots || {};
                    extraSlots.pet = { ...pet, type: 'pet' };
                }
            }
            if (consAttr) {
                const cons = JSON.parse(decodeURIComponent(consAttr));
                if (cons && cons.name) {
                    extraSlots = extraSlots || {};
                    extraSlots.consumable = { ...cons, type: 'consumable' };
                }
            }
            if (inputAttr) {
                const inp = JSON.parse(decodeURIComponent(inputAttr));
                if (inp && inp.name) {
                    optInput = inp;
                }
            }
        } catch (parseErr) {
            console.warn('[StatsReportPage] failed to parse extraSlots data:', parseErr);
            extraSlots = null;
            optInput = null;
        }

        if (!gearsetExport) {
            api.showError('No gearset to equip on this result');
            return;
        }

        try {
            $btn.prop('disabled', true).text('Equipping…');

            // Load the gearset to column 2. Mirrors how the crafting tree
            // does it (components/crafting-tree-view.js _equipNode):
            // store.loadGearSetFromExport(exportString, null, name, extraSlots).
            const gearsetName = activityName || 'Goals Report Gearset';
            await store.loadGearSetFromExport(gearsetExport, null, gearsetName, extraSlots);

            // 2026-06-05 (jwbail): #4 — pre-populate column-2 slot
            // alternatives for the equipped gearset so its slot popups show
            // upgrades immediately instead of an "Optimize Slot & Equip"
            // button. Reuse the row's cached (anchored) alternatives if the
            // user opened a slot popup in the report; otherwise fetch them.
            //
            // 2026-06-05 (jwbail) bug fix: selectRecipe/selectActivity below
            // SYNCHRONOUSLY null store.state.gearsets.alternatives (the
            // dropdown selectors clear stale alts). On the FIRST equip the
            // fetch await happened to defer our write past that clear, so it
            // worked; on a RE-equip the cache is warm so the old write ran
            // synchronously BEFORE the selectors and got clobbered ("alts
            // gone, only Optimize Slot & Equip"). Fix: resolve the alts into
            // a promise here but DON'T write the store yet — write AFTER the
            // selection block so it always wins, warm cache or not.
            const _equipAltsReady = (async () => {
                try {
                    const found = this._findRow(resultId);
                    if (!found || !found.row) return null;
                    const equippedSlots = this._getCurrentSlots(resultId);
                    const gearsetKey = JSON.stringify(equippedSlots);
                    let entry = this._alternativesCache.get(String(resultId));
                    if (!entry || entry.gearsetKey !== gearsetKey || entry.pending) {
                        // Prefer worker-stored alts (correct-axis); endpoint
                        // only when the row was edited / none stored.
                        const stored = this._storedRowAlternatives(resultId, found.row, found.category);
                        if (stored) {
                            entry = {
                                alternatives: stored.alternatives,
                                lockedAlternatives: stored.lockedAlternatives,
                                hiddenAlternatives: stored.hiddenAlternatives,
                                gearsetKey,
                            };
                            this._alternativesCache.set(String(resultId), entry);
                            return entry;
                        }
                        const resp = await api.getStatsReportSlotAlternatives({
                            activity_name: found.row.activity_name,
                            skill_name: found.row.skill_name,
                            category: found.category,
                            chest_name: found.row.chest_name || null,
                            target_item: this._rowTargetItem(found.row, found.category),
                            gearset_slots: equippedSlots,
                            location: this._rowPrimaryLocation(found.row),
                            result_id: resultId,
                        });
                        if (!resp || !resp.success) return null;
                        entry = {
                            alternatives: resp.alternatives || {},
                            lockedAlternatives: resp.locked_alternatives || {},
                            hiddenAlternatives: resp.hidden_alternatives || {},
                            gearsetKey,
                        };
                        this._anchorAlternativesToRow(entry.alternatives, found.row, found.category);
                        this._anchorAlternativesToRow(entry.lockedAlternatives, found.row, found.category);
                        this._anchorAlternativesToRow(entry.hiddenAlternatives, found.row, found.category);
                        this._alternativesCache.set(String(resultId), entry);
                    }
                    return entry;
                } catch (altErr) {
                    console.warn('[StatsReportPage:Equip] alt resolve failed:', altErr);
                    return null;
                }
            })();

            // Apply auto-picked input item BEFORE activity selection,
            // matching components/crafting-tree-view.js _equipNodeGearset
            // (~line 3010-3020). When activity-info-section's activity-
            // change handler fires, it resets _selectedInputItems = {}
            // and then *restores* from store.state.column3.selectedInputItems
            // — provided the item's keywords match the slot's reference.
            // It then synchronously hands the restored map to
            // combinedStatsSection.setActivityAndLocation, which filters
            // by `item.stats`. So we must:
            //   (a) set the store BEFORE selecting the activity, and
            //   (b) build slot0 with a real `stats` field (otherwise the
            //       css filter drops it and the metric is calculated
            //       without the input's bonus — user-reported "puts the
            //       input slot there but doesn't equip it for the stats").
            // The worker only sends name/itemId/rarity/keywords on
            // optimized_input; we enrich `stats` from the equipment
            // catalog (already loaded for the gear preview pet/cons
            // overlay) so the input contributes to the metric.
            if (optInput) {
                let stats = null;
                let catalogIcon = '';
                let catalogRarity = '';
                try {
                    const catalog = window.api?._catalogCache;
                    const catalogItems = (catalog && catalog.items) || [];
                    const fullItem = catalogItems.find(it =>
                        it.id === optInput.itemId
                        || it.uuid === optInput.itemId
                        || (it.name && optInput.name && it.name.toLowerCase() === optInput.name.toLowerCase()));
                    if (fullItem) {
                        // Fine variants have a different stat block.
                        // Mirror item-selection-popup.js:413 — when the
                        // worker tagged is_fine, prefer stats_fine.
                        stats = (optInput.is_fine && fullItem.stats_fine)
                            ? fullItem.stats_fine
                            : (fullItem.stats || null);
                        catalogIcon = fullItem.icon_path || '';
                        catalogRarity = fullItem.rarity || '';
                    }
                } catch (_) { /* non-fatal — fall through with stats=null */ }
                const slot0 = {
                    name: optInput.name,
                    itemId: optInput.itemId,
                    rarity: catalogRarity || optInput.rarity || 'common',
                    keywords: optInput.keywords || [],
                    is_fine: !!optInput.is_fine,
                    icon_path: optInput.icon_path
                        || catalogIcon
                        || `/assets/icons/items/materials/${(optInput.name || '').replace(' (Fine)', '').replace(/ /g, '_').toLowerCase()}.svg`,
                    input_type: 'keyword',
                    input_reference: (optInput.keywords && optInput.keywords[0])
                        ? optInput.keywords[0].toLowerCase().replace(/ /g, '_')
                        : '',
                    is_generic: false,
                    stats: stats || {},  // CRITICAL — without this combinedStatsSection.setActivityAndLocation drops the item silently (line ~543: `if (item && item.stats)`).
                };
                console.log('[StatsReportPage:Equip] applying optInput', slot0,
                    'stats keys:', Object.keys(slot0.stats || {}));
                if (!store.state.column3) store.state.column3 = {};
                store.state.column3.selectedInputItems = { 0: slot0 };
                store._notifySubscribers('column3.selectedInputItems');
                try { store._saveColumn3Selection(); } catch (_) {}
            }

            // Select the activity in column 3 if we have an activity
            // name (every category except chests carries one). Use the
            // same id-from-name algorithm as ui/app.py:get_activities.
            // The activity-change handler will read selectedInputItems
            // from the store (set above) and synchronously pass them to
            // combinedStatsSection.setActivityAndLocation, which is what
            // calculates the metric the user sees in column 2.
            //
            // 2026-05-28 (jwbail): chests_recipes rows carry a recipe
            // name (e.g. "Cut a birch plank") in data-activity-name —
            // not an activity. Recipe IDs are NOT slugs of the recipe
            // name (the auto-generated module uses attr names like
            // BIRCH_PLANK whose .lower() gives 'birch_plank', completely
            // unrelated to "Cut a birch plank"). Look up the recipe by
            // name in window.recipeSelector.recipesData (already loaded
            // for the dropdown) and call selectRecipe with its id.
            // Without this branch the equip button cleared selectedRecipe
            // and tried to set selectedActivity to a non-existent id —
            // user-reported "equipping a chest finding recipe doesn't
            // select the recipe. It's just blank."
            const category = $btn.attr('data-category') || '';
            if (category === 'chests_recipes' && activityName) {
                const recipeId = _findRecipeIdByName(activityName);
                if (recipeId) {
                    // 2026-06-05 (jwbail): pre-select the service the report
                    // suggested so column 2 scores with the SAME service the
                    // optimizer used for the row. onRecipeChange ->
                    // loadServicesForRecipe restores store.state.column3
                    // .selectedService when it matches a location's
                    // service_id, so we resolve the worker's service NAME
                    // (+ location) to that location-specific id BEFORE
                    // selectRecipe fires. Without this the recipe loads but
                    // auto-picks the first Basic service, ignoring the
                    // report's suggestion (user-reported).
                    const svcName = ($btn.attr('data-optimized-service-name') || '').trim();
                    const svcLoc = ($btn.attr('data-optimized-service-location') || '').trim();
                    if (svcName) {
                        try {
                            const resp = await $.get(`/api/services/for-recipe/${recipeId}`);
                            const svc = (resp.services || []).find(s =>
                                (s.name || '').toLowerCase() === svcName.toLowerCase());
                            if (svc && Array.isArray(svc.locations) && svc.locations.length) {
                                let loc = null;
                                if (svcLoc) {
                                    const locLower = svcLoc.toLowerCase();
                                    const locSlug = locLower.replace(/ /g, '_').replace(/'/g, '');
                                    loc = svc.locations.find(l =>
                                        ((l.location && l.location.name) || '').toLowerCase() === locLower
                                        || ((l.location && l.location.id) || '').toLowerCase() === locSlug);
                                }
                                loc = loc || svc.locations.find(l => l.is_unlocked) || svc.locations[0];
                                if (loc && loc.service_id) {
                                    if (!store.state.column3) store.state.column3 = {};
                                    store.state.column3.selectedService = loc.service_id;
                                    if (loc.location && loc.location.id) {
                                        store.state.column3.selectedLocation = loc.location.id;
                                    }
                                }
                            }
                        } catch (svcErr) {
                            console.warn('[StatsReportPage:Equip] failed to resolve suggested service:', svcErr);
                        }
                    } else {
                        // Service-less recipe (region row): no service to resolve,
                        // but pick a concrete location in the chosen region so
                        // column 2 scores at a real location instead of leaving
                        // the location blank (user: equip should select the first
                        // location in that region). region_location_id is the
                        // optimizer's chosen best_loc within the primary region.
                        try {
                            // Prefer the Equip button's own location: for an
                            // ALTERNATIVE region the button carries that region's
                            // concrete location id (data-optimized-location); only
                            // fall back to the primary row's region_location_id.
                            // Without this, an alt region equip used the primary's
                            // location (wrong region) or the region name (not a
                            // location). (#5, 2026-07-31)
                            const btnLoc = ($btn.attr('data-optimized-location') || '').trim();
                            if (btnLoc) {
                                if (!store.state.column3) store.state.column3 = {};
                                store.state.column3.selectedLocation = btnLoc;
                            } else {
                                const rf = this._findRow(resultId);
                                let rmb = null;
                                if (rf && rf.row && rf.row.metrics_json) {
                                    rmb = typeof rf.row.metrics_json === 'string'
                                        ? JSON.parse(rf.row.metrics_json) : rf.row.metrics_json;
                                }
                                if (rmb && rmb.is_region && rmb.region_location_id) {
                                    if (!store.state.column3) store.state.column3 = {};
                                    store.state.column3.selectedLocation = rmb.region_location_id;
                                }
                            }
                        } catch (_) { /* non-fatal */ }
                    }
                    if (window.recipeSelector && typeof window.recipeSelector.selectRecipe === 'function') {
                        window.recipeSelector.selectRecipe(recipeId);
                    } else {
                        if (!store.state.column3) store.state.column3 = {};
                        store.state.column3.selectedRecipe = recipeId;
                        store.state.column3.selectedActivity = null;
                        store._notifySubscribers('column3.selectedRecipe');
                        store._notifySubscribers('column3.selectedActivity');
                        if (typeof store._saveColumn3Selection === 'function') {
                            store._saveColumn3Selection();
                        }
                    }
                    // #6 (2026-07-30): when the recipe is ALREADY selected (e.g.
                    // equipping a different alt-service of the same recipe),
                    // selectRecipe is a re-select and onRecipeChange restores the
                    // service/location asynchronously — but the col-3 location
                    // dropdown keeps its OWN state and won't resync on a same-
                    // recipe re-select, so the dropdown showed the stale location.
                    // Explicitly notify selectedService + selectedLocation so
                    // recipe-info-section.onLocationChange fires and re-renders the
                    // dropdown to the equipped location. onRecipeChange reads the
                    // same store values, so this only ever re-asserts the correct
                    // location (the onLocationChange value-diff guard makes it a
                    // no-op when already applied).
                    if (store.state.column3 && store.state.column3.selectedService != null) {
                        store._notifySubscribers('column3.selectedService');
                    }
                    if (store.state.column3 && store.state.column3.selectedLocation != null) {
                        store._notifySubscribers('column3.selectedLocation');
                    }
                } else {
                    console.warn(
                        '[StatsReportPage:Equip] could not resolve recipe id for name=', activityName,
                        '— recipeSelector.recipesData may not be loaded yet'
                    );
                }
            } else if (activityName) {
                const activityId = activityIdFromName(activityName);
                if (activityId) {
                    // #D (2026-07-30): pre-set the equipped location so
                    // activity-info-section.onActivityChange restores it (it
                    // matches store.state.column3.selectedLocation to a location
                    // id, else defaults to locations[0]). Without this the
                    // activity opened at its FIRST location instead of the
                    // equipped one (the primary's best location, or the chosen
                    // alternative location).
                    const actLoc = ($btn.attr('data-optimized-location') || '').trim();
                    if (actLoc) {
                        if (!store.state.column3) store.state.column3 = {};
                        store.state.column3.selectedLocation = actLoc;
                    }
                    if (window.activitySelector && typeof window.activitySelector.selectActivity === 'function') {
                        window.activitySelector.selectActivity(activityId);
                    } else {
                        store.state.column3.selectedActivity = activityId;
                        store.state.column3.selectedRecipe = null;
                        store._notifySubscribers('column3.selectedActivity');
                        store._notifySubscribers('column3.selectedRecipe');
                        if (typeof store._saveColumn3Selection === 'function') {
                            store._saveColumn3Selection();
                        }
                    }
                    // Resync the location dropdown even on a same-activity
                    // re-equip (selectActivity is a re-select; the activity's
                    // location dropdown keeps its own state and won't resync
                    // without a selectedLocation notify). Mirrors the recipe fix.
                    if (actLoc) {
                        store._notifySubscribers('column3.selectedLocation');
                    }
                }
            }

            // Now that the dropdown selectors have run (they synchronously
            // null gearsets.alternatives), write the prepopulated alts LAST
            // so they survive into the column-2 popups on every equip,
            // including a re-equip of the same set (warm cache). NOT awaited
            // — the .then microtask runs after this synchronous tail (the
            // selectors already ran above), so it wins the last write
            // without blocking navigation on the cold-cache fetch. See the
            // _equipAltsReady comment above.
            //
            // 2026-09-08 (jwbail): set the computing flag HERE — after the
            // selectors ran (they synchronously null gearsets.alternatives and
            // would clobber an earlier flag) — and notify so column-2's
            // nonowned-upgrades-section flips to "⏳ Finding upgrades…"
            // immediately (the slot popup reads the same flag). Cleared in the
            // .then/.catch below.
            if (!store.state.gearsets) store.state.gearsets = {};
            store.state.gearsets.alternativesComputing = true;
            store._notifySubscribers('gearsets.alternativesComputing');
            _equipAltsReady.then((_alts) => {
                if (!store.state.gearsets) store.state.gearsets = {};
                // Fetch settled — drop the "Finding upgrades…" affordance
                // regardless of outcome.
                store.state.gearsets.alternativesComputing = false;
                store._notifySubscribers('gearsets.alternativesComputing');
                if (!_alts) {
                    // No alternatives (fetch failed / returned nothing) —
                    // notify so the section + popup re-render out of the
                    // spinner into their no-alternatives affordance.
                    store._notifySubscribers('gearsets.alternatives');
                    return;
                }
                store.state.gearsets.alternatives = _alts.alternatives || {};
                store.state.gearsets.lockedAlternatives = _alts.lockedAlternatives || {};
                store.state.gearsets.hiddenAlternatives = _alts.hiddenAlternatives || {};
                store._notifySubscribers('gearsets.alternatives');
                store._notifySubscribers('gearsets.lockedAlternatives');
                store._notifySubscribers('gearsets.hiddenAlternatives');
                // 2026-09-08 (jwbail): persist the equipped alternatives to
                // ui_config so they survive a reload — same as a normal
                // column-2 optimize (state.js loadGearSetFromExport syncs
                // ui.alternatives / ui.locked_alternatives /
                // ui.hidden_alternatives). Previously the goals-report equip
                // only set these in-memory; worse, the loadGearSetFromExport
                // call above (extraSlots has no _alternatives) had already
                // synced ui.alternatives=null, so a reload dropped them.
                // _syncToBackend is debounced per-path (last write within
                // 500ms wins), and this .then() microtask runs after that
                // null-sync, so the real alternatives are the value that
                // gets PATCHed.
                if (typeof store._syncToBackend === 'function') {
                    store._syncToBackend('ui.alternatives', store.state.gearsets.alternatives);
                    store._syncToBackend('ui.locked_alternatives', store.state.gearsets.lockedAlternatives);
                    store._syncToBackend('ui.hidden_alternatives', store.state.gearsets.hiddenAlternatives);
                }
            }).catch(() => { /* non-fatal */
                if (store.state.gearsets) {
                    store.state.gearsets.alternativesComputing = false;
                    store._notifySubscribers('gearsets.alternativesComputing');
                    store._notifySubscribers('gearsets.alternatives');
                }
            });

            api.showSuccess(`Equipped "${gearsetName}"`);
        } catch (err) {
            console.error('[StatsReportPage] Equip failed:', err);
            api.showError('Failed to equip gearset');
        } finally {
            $btn.prop('disabled', false).text('Equip');
            // Always close the stats report page so the user sees columns 2+3.
            // Hash routing in main.js handles the actual hide+show animation.
            window.location.hash = '';
        }
    }

    // ========================================================================
    // MERGE (add skills to existing run)
    // ========================================================================

    async _mergeSkill(skillName, category) {
        const uuid = store.state.session?.uuid;
        if (!uuid || !this._runId) return;
        try {
            const result = await api.mergeStatsReportJobs(uuid, this._runId, [category], [skillName]);
            if (result.success) {
                this._isRunning = true;
                this._totalJobs = result.total_jobs || this._totalJobs;
                this._lastProgressAt = Date.now();
                this._updateNavIconState('running');
                this._showProgressSection();
                this._startPolling();
            } else {
                api.showError(result.error || 'Failed to add skill to run');
            }
        } catch (err) {
            api.showError('Failed to add skill to run');
        }
    }

    // ========================================================================
    // NAV ICON STATE
    // ========================================================================

    _updateNavIconState(state) {
        this._navIconState = state;
        // 2026-06-02 (jwbail): keep the Optimize All button's running
        // visual in sync with the run state. When state goes 'running',
        // the button shows the rotating hourglass (matches the column-2
        // and crafting-tree optimize buttons). When 'idle' or 'unread',
        // it returns to the play-icon + 'Optimize All' label.
        try { this._updateOptimizeButtonRunningState(); } catch (_) {}
        const $btn = $('#stats-report-nav-btn');
        const $spinner = $btn.find('.stats-report-spinner');
        const $badge = $btn.find('.stats-report-badge');

        $spinner.hide();
        $badge.hide();
        // 2026-05-26 (jwbail): drop the running marker class regardless of
        // new state, then re-add only when entering 'running'. CSS hides
        // the topbar stale (!) badge while this class is present so even
        // if the stale annotator re-runs mid-run it can't surface the
        // badge over the spinner.
        $btn.removeClass('stats-report-nav-running');

        if (state === 'running') {
            $spinner.show();
            $btn.addClass('stats-report-nav-running');
        } else if (state === 'unread') {
            $badge.show();
            // 2026-06-02 (jwbail): persist so the badge survives page
            // reload until the user actually opens the goals report.
            // Without this, F5 / browser-restart silently dismissed the
            // "you have an unread completion" indicator the user asked
            // to keep visible across reloads.
            try { localStorage.setItem('stats_report_unread', '1'); } catch (_) {}
        }
        // Any non-'unread' state clears the persistence flag — 'idle'
        // means the user has acknowledged (opened the report), 'running'
        // means a fresh run is already replacing the prior result.
        if (state !== 'unread') {
            try { localStorage.removeItem('stats_report_unread'); } catch (_) {}
        }
    }

    /**
     * 2026-06-02 (jwbail): on construction, restore the unread badge if
     * a previous session left it set. _loadInitialStatus runs async via
     * onNavigatedTo and won't set 'unread' for a complete-but-unviewed
     * run (it only sets 'unread' on a running→complete transition). The
     * badge needs to be visible BEFORE the user navigates, so we hydrate
     * directly from localStorage at construction time.
     */
    _hydrateUnreadFromStorage() {
        try {
            if (localStorage.getItem('stats_report_unread') === '1') {
                this._navIconState = 'unread';
                const $badge = $('#stats-report-nav-btn').find('.stats-report-badge');
                $badge.show();
            }
        } catch (_) { /* localStorage unavailable */ }
    }

    /**
     * 2026-06-02 (jwbail): one-shot poll of /api/stats-report/status at
     * construction time so the nav header's spinner is visible on the
     * very first paint of a page reload while a run is in progress.
     *
     * Without this, neither _hydrateUnreadFromStorage nor the 10 s
     * background poll fires until the user opens the goals report
     * page (which calls _loadInitialStatus). The background poll
     * specifically guards against doing work when the page already
     * thinks no run is active — that's the case right after F5.
     *
     * Best-effort: any error (no session yet, network blip, etc.)
     * is silently swallowed because this is purely a UI hint —
     * the regular onNavigatedTo polling will still pick the state
     * up the moment the user opens the page.
     */
    async _hydrateRunningStateFromServer() {
        try {
            const uuid = store.state.session?.uuid;
            if (!uuid) return;
            const status = await api.getStatsReportStatus(uuid);
            if (!status || !status.success) return;
            if (status.status === 'running') {
                this._isRunning = true;
                // Don't let the server's FC-blind total_jobs clobber a live
                // local run's UI total (58 vs 64). Same gate as the poll loop.
                if (!this._localRunActive) this._totalJobs = status.total_jobs || 0;
                this._completedJobs = status.completed_jobs || 0;
                this._runId = status.run_id || null;
                this._startedAt = status.started_at || null;
                // _updateNavIconState transitively calls
                // _updateOptimizeButtonRunningState so the optimize
                // button also reflects the running state on first
                // paint (Issue 4 fix in same change).
                this._updateNavIconState('running');
            }
        } catch (_) { /* non-fatal — onNavigatedTo will catch up */ }
    }

    // ========================================================================
    // BACKGROUND POLL (for nav icon state when page is closed)
    // ========================================================================

    _startBackgroundPoll() {
        // Poll every 10s to keep nav icon in sync even when page is closed
        setInterval(async () => {
            if (this._isPageOpen) return; // Page handles its own polling
            if (!this._isRunning && this._navIconState !== 'running') return;

            const uuid = store.state.session?.uuid;
            if (!uuid) return;

            try {
                const status = await api.getStatsReportStatus(uuid);
                if (!status.success) return;

                if (status.status === 'running') {
                    this._isRunning = true;
                    this._updateNavIconState('running');
                } else if (status.status === 'complete' && this._isRunning) {
                    this._isRunning = false;
                    this._updateNavIconState('unread');
                    // 2026-06-02 (jwbail): mirror the page-open path —
                    // refresh stale annotations so the topbar (!) clears
                    // immediately when the run completes, instead of
                    // sticking around until the next navigation.
                    try { window.dispatchEvent(new CustomEvent('stats-report-stale-refresh')); } catch (_) {}
                    // Show toast
                    api.showSuccess('Goals report complete — your optimization report is ready to view', {
                        onClick: () => { window.location.hash = '#goals-report'; }
                    });
                } else if (status.status === 'failed' && this._isRunning) {
                    this._isRunning = false;
                    this._updateNavIconState('idle');
                    api.showError('Goals report failed. Check server logs and try again.');
                }
            } catch (err) {
                // Ignore background poll errors
            }
        }, 10000);
    }
}

installXpPerRecipe(StatsReportPage);

export default StatsReportPage;
