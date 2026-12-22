/**
 * GlobalSettingsPanel — Crafting tree global settings controls.
 *
 * Two render modes:
 *   - Chip panel (default): the SettingsPanel/Toggle framework, sharing the
 *     goals-report chip factory for consumables / pets / run-locally and adding
 *     crafting-tree-only chips (spoiler, fine materials, skip shops/chests,
 *     banked, exact). Numeric inputs + Calculate button stay as an HTML row
 *     above the chips.
 *   - Legacy checkboxes: the original flat checkbox list, kept as a fallback.
 *
 * Both modes read/write the same `store 'ui.crafting_tree.global_settings'`
 * object and call props.onChange(settings) — unchanged downstream contract.
 */

import Component from './base.js';
import store from '../state.js';
import { wireInfoIcons } from '../info-popover.js';
import { CONSUMABLE_OPTIONS_INFO_ICON_HTML } from '../utils/consumable-options-info.js';
import { CORE_USAGE_INFO_ICON_HTML } from '../utils/local-cores-info.js';
import { SettingsPanel, Toggle } from './settings-panel.js';
import { createStandardOptimizerChips } from './optimizer-chips.js';

const BUFFER_INFO = 'Crafts/gathers a percentage of extra items above your target as a safety margin against bad RNG. A 5% buffer plans for 5% over the target quantity, so unlucky quality rolls or drop variance are less likely to leave you short.';

const QUALITIES = ['Normal', 'Good', 'Great', 'Excellent', 'Perfect', 'Eternal'];
const QUALITY_BG = {
    'Normal': 'var(--rarity-common)', 'Good': 'var(--rarity-uncommon)',
    'Great': 'var(--rarity-rare)', 'Excellent': 'var(--rarity-epic)',
    'Perfect': 'var(--rarity-legendary)', 'Eternal': 'var(--rarity-ethereal)',
};
const QUALITY_BORDER = {
    'Normal': 'var(--rarity-common-border)', 'Good': 'var(--rarity-uncommon-border)',
    'Great': 'var(--rarity-rare-border)', 'Excellent': 'var(--rarity-epic-border)',
    'Perfect': 'var(--rarity-legendary-border)', 'Eternal': 'var(--rarity-ethereal-border)',
};

// 8 colors per palette — covers depth 0-7 (practical max for real recipes)
export const LINE_COLOR_PALETTES = {
    'Rainbow': ['#e05252', '#e07c3a', '#b8a832', '#3a9e6e', '#4a90c4', '#6a4fc4', '#9b3fa8', '#c43f7a'],
    'Uno Reverse': ['#3fc4c4', '#c43f9b', '#9b3fa8', '#6a4fc4', '#4a90c4', '#3a9e6e', '#b8a832', '#e07c3a'],
    'Pastel': ['#d4a0a0', '#d4b48a', '#d4cc9a', '#9ecfb0', '#a8b8d4', '#b8aed4', '#c8b8d4', '#a8d4cc'],
    'Mauve': ['#c084d4', '#b070c8', '#a060bc', '#9050b0', '#8040a4', '#7030a0', '#6020a0', '#5010a0'],
    'Electric': ['#00d4d4', '#20c4c4', '#40b4c4', '#60a4c4', '#8094c4', '#a084c4', '#c074c4', '#e064c4'],
    'Citrus': ['#22cc22', '#44bb22', '#88bb22', '#ccbb22', '#ee8822', '#ee6644', '#ee8822', '#ddcc22'],
    'Blush': ['#e0407a', '#d060a0', '#c080b0', '#d07060', '#e09040', '#e0b040', '#e09040', '#cc2020'],
    'Custom': ['#e05252', '#e07c3a', '#b8a832', '#3a9e6e', '#4a90c4', '#6a4fc4', '#9b3fa8', '#c43f7a'],
};

export const DEFAULT_PALETTE = 'Rainbow';

// Info blurbs reused verbatim from the legacy checkbox labels.
const INFO_USE_FINE_INPUTS = "When on, hunting activity nodes feed fine inputs (e.g. fine arrows), granting the in-game hunting bonus (+40% work efficiency, +10% double rewards, +100% bonus XP, +200% fine material finding). Off by default — leave off to never use fine inputs. Only affects Hunting activities that consume a keyword input; other skills are unchanged.";
const INFO_BANKED = "Subtracts materials and crafts you already own from every step below the final item, so the tree only plans the shortfall. Example: if a step needs 25 Fine stone and you have 20, it shows 5 needed and only counts steps for 5. The final (top) item is never reduced — set its quantity above. Owned counts come from your imported bank + inventory + gear, summed across qualities and matching the fine variant when Fine Materials is on.";
const INFO_SKIP_SHOPS = "When on, the auto optimizer won't buy raw materials from shops in the tree. If an item is ONLY available from shops (or chests), it falls back to that source and flags a ⚠️ on the node.";
const INFO_SKIP_CHESTS = "When on, the auto optimizer won't farm chest drops for raw materials in the tree — chest farming is almost never the fastest source. If an item is ONLY available from chests (or shops), it falls back to that source and flags a ⚠️ on the node; shops are preferred over chests when both are being skipped.";
const INFO_FAST_CHESTS = "Only shown when Skip Chests is off. Optimizes chest-source nodes with a fast greedy pass (max 1 gear swap) instead of the full deep search. Much faster on trees with many chest routes, but the chest gearset may not be optimal.";
const INFO_FINE_MATERIALS = "Uses the Fine variant of crafted/gathered materials throughout the tree (whole-tree fine), not just the hunting input slot. Different from the consumables 'Include Fine' option.";
const INFO_EXACT = "Solves each tree node's gear exactly with a bottom-up branch-and-bound solver (and re-resolves Best(auto) routes by exact cost) instead of the heuristic per-node + route-trial pass. Much faster on heavy trees (Eternal + fine + pets/consumables) that otherwise time out, and it accounts for downstream material cost. BETA — if you see wrong gear, or results worse than the default optimizer, please file a bug with the 'Report a Bug' button.";
const INFO_OPTIMIZE_FOR = "What the gear solve maximizes. Fastest craft (default) minimizes total steps for the whole tree. Total XP, Artisan XP and Final skill XP re-gear the tree for the most XP per step of that kind: Total counts every skill, Artisan counts artisan skills only, Final skill counts the target item's skill across the whole tree. Nodes that give no counted XP keep their fastest-craft gear. XP metrics always use the exact optimizer.";
// XP per Recipe tree metrics (FAC xp_per_recipe_goals). 'steps' = default.
const OPTIMIZE_METRICS = [
    { value: 'steps', label: 'Fastest craft' },
    { value: 'xp_total', label: 'Total XP' },
    { value: 'xp_artisan', label: 'Artisan XP' },
    { value: 'xp_final', label: 'Final skill XP' },
];
const _optimizeMetricLabel = (v) => (OPTIMIZE_METRICS.find(m => m.value === v) || OPTIMIZE_METRICS[0]).label;
const _xpTreeFacOn = () => !!(window._featureFlags && window._featureFlags.xp_per_recipe_goals);
const INFO_SPOILER = "Hides item names and icons deeper in the tree so you can plan a craft without seeing exactly what everything is. Turn off to reveal every node.";

// Chip icons / colors for the crafting-tree-only toggles.
const CT_ICONS = {
    spoiler: '/assets/icons/ui/spoiler_protection.svg',
    fineMaterials: '/assets/icons/keywords/fine_material.svg',
    skipShops: '/assets/icons/ui/skip_shops.svg',
    banked: '/assets/icons/ui/bank_icon.svg',
    skipChests: '/assets/icons/ui/skip_chests.svg',
    fastChests: '/assets/icons/ui/fast_mode.svg',
    exact: '/assets/icons/ui/checkbox.svg',
    fineInputs: '/assets/icons/keywords/arrows.svg',
};
const CT_COLORS = {
    spoiler: '#e06666',                  // redish
    fineMaterials: 'var(--fine-color,#B1F7ED)',
    skipShops: '#c9a06a',                // muted gold
    banked: '#9fb0c8',                   // grey (from the bank)
    skipChests: '#8A6A3F',               // chest brown
    fastChests: '#63AB3F',
    exact: '#63AB3F',                    // greenish
    fineInputs: '#22d3ee',
};

class GlobalSettingsPanel extends Component {
    constructor(element, props = {}) {
        super(element, props);
        this.qualityDropdownOpen = false;
        this._usePanel = true;  // released to all (FAC removed)
        this.render();
        this.attachEvents();
        // Keep the "Run optimization locally" control in sync with the same
        // global setting on other surfaces (settings modal, goals report,
        // quick-settings panel).
        this._syncRunLocal = () => {
            const enabled = !!(window.settingsModal && window.settingsModal.runLocalOptimization);
            if (this._usePanel) {
                if (this._panel) this._panel.syncState();
                return;
            }
            const $cb = this.$element && this.$element.find && this.$element.find('.ct-run-local');
            if ($cb && $cb.length) $cb.prop('checked', enabled);
        };
        window.addEventListener('runLocalOptimizationChanged', this._syncRunLocal);
        window.addEventListener('optimizationSettingsLoaded', this._syncRunLocal);
    }

    /** Seed a plain working-copy of all toggle values from the stored settings
     * (same defaults the legacy render used). The chip panel mutates this and
     * _emitChange serializes it back to the store. */
    _seedConfig(settings) {
        const usePetAbility = settings.use_pet_ability !== undefined
            ? !!settings.use_pet_ability
            : !!(window.isUsePetAbilityEnabled && window.isUsePetAbilityEnabled());
        let minOwned = parseInt(settings.consumable_min_owned, 10);
        if (!Number.isFinite(minOwned)) minOwned = 5;
        // Pets/consumables sub-option collapse state persists across tree opens
        // (localStorage). _seedConfig runs on every render, so without this the
        // flags reset to expanded every time the tree opens. Default = expanded.
        let consCollapsed = false, petsCollapsed = false;
        try { consCollapsed = localStorage.getItem('ct-collapse-consumables') === '1'; } catch (_) { /* noop */ }
        try { petsCollapsed = localStorage.getItem('ct-collapse-pets') === '1'; } catch (_) { /* noop */ }
        return {
            _consumablesCollapsed: consCollapsed,
            _petsCollapsed: petsCollapsed,
            spoiler_protection: settings.spoiler_protection !== false,
            use_fine: !!settings.use_fine,
            use_fine_inputs: !!settings.use_fine_inputs,
            skip_shops: settings.skip_shops !== false,
            use_owned_quantities: settings.use_owned_quantities !== false,
            skip_chests: settings.skip_chests !== false,
            fast_chests: !!settings.fast_chests,
            optimize_pets: !!settings.optimize_pets,
            use_pet_ability: usePetAbility,
            optimize_consumables: !!settings.optimize_consumables,
            exact_tree: !!settings.exact_tree,
            optimize_metric: (_xpTreeFacOn() && OPTIMIZE_METRICS.some(m => m.value === settings.optimize_metric))
                ? settings.optimize_metric : 'steps',
            // Consumable sub-options (new to the crafting tree).
            include_fine_consumables: settings.include_fine_consumables !== false,
            consumable_min_owned_enabled: !!settings.consumable_min_owned_enabled,
            consumable_min_owned: minOwned,
            consumable_min_owned_operator: (settings.consumable_min_owned_operator === 'lte') ? 'lte' : 'lt',
            consumable_use_hidden: !!settings.consumable_use_hidden,
        };
    }

    render() {
        const settings = store.get('ui.crafting_tree.global_settings') || {};
        const qty = settings.target_quantity || 1;
        const daily = settings.daily_steps || 10000;
        const _rarToQual = { common: 'Normal', uncommon: 'Good', rare: 'Great', epic: 'Excellent', legendary: 'Perfect', ethereal: 'Eternal' };
        const _rawQ = settings.target_quality || 'Perfect';
        const quality = _rarToQual[String(_rawQ).toLowerCase()] || _rawQ;   // map rarity token → crafted name
        const buffer = ((settings.buffer_percentage ?? 0.05) * 100).toFixed(0);
        this._cfg = this._seedConfig(settings);

        const isEquipment = this.props.isEquipment;
        const bg = QUALITY_BG[quality] || '';
        const border = QUALITY_BORDER[quality] || '';
        const btnStyle = bg ? `background: ${bg}; border: 2px solid ${border};` : '';
        const qualityItemsHtml = QUALITIES.map(q => {
            const qBg = QUALITY_BG[q];
            return `<div class="target-item quality-item" data-value="${q}" style="background: ${qBg};">
                <span>${q}</span>
            </div>`;
        }).join('');

        // "Optimize for" (XP per Recipe FAC): same custom dropdown as quality.
        const metric = this._cfg.optimize_metric || 'steps';
        const optimizeForHtml = _xpTreeFacOn() ? `
                    <div class="crafting-tree-settings-label">
                        <span>Optimize for <span class="travel-info-icon" data-info="${INFO_OPTIMIZE_FOR}" role="button" tabindex="0" aria-label="About optimize for" style="font-style:normal;">ⓘ</span></span>
                        <div class="target-selector ct-metric-selector" data-value="${metric}">
                            <div class="target-dropdown-button">
                                <div class="target-dropdown-value">
                                    <span>${_optimizeMetricLabel(metric)}</span>
                                </div>
                                <button class="target-dropdown-toggle" type="button">
                                    <span class="expand-arrow">▼</span>
                                </button>
                            </div>
                            <div class="target-dropdown ct-metric-panel" style="display: none;">
                                ${OPTIMIZE_METRICS.map(m => `<div class="target-item ct-metric-item${m.value === metric ? ' selected' : ''}" data-value="${m.value}"><span>${m.label}</span></div>`).join('')}
                            </div>
                        </div>
                    </div>` : '';

        const inputRowHtml = `
                    <label class="crafting-tree-settings-label">
                        Quantity
                        <input type="number" class="crafting-tree-input ct-qty"
                               value="${qty}" min="1" step="1">
                    </label>
                    <label class="crafting-tree-settings-label">
                        Daily Steps
                        <input type="number" class="crafting-tree-input ct-daily"
                               value="${daily}" min="1000" step="1000">
                    </label>
                    ${isEquipment ? `
                    <div class="crafting-tree-settings-label">
                        <span>Target Quality</span>
                        <div class="target-selector ct-quality-selector">
                            <div class="target-dropdown-button" style="${btnStyle}">
                                <div class="target-dropdown-value">
                                    <span>${quality}</span>
                                </div>
                                <button class="target-dropdown-toggle" type="button">
                                    <span class="expand-arrow">▼</span>
                                </button>
                            </div>
                            <div class="target-dropdown ct-quality-panel" style="display: none;">
                                ${qualityItemsHtml}
                            </div>
                        </div>
                    </div>
                    ` : ''}
                    ${optimizeForHtml}
                    <label class="crafting-tree-settings-label">
                        <span>Buffer % <span class="travel-info-icon" data-info="${BUFFER_INFO}" role="button" tabindex="0" aria-label="Buffer percentage info" style="font-style:normal;">ⓘ</span></span>
                        <input type="number" class="crafting-tree-input ct-buffer"
                               value="${buffer}" min="0" max="100" step="1">
                    </label>`;

        if (this._usePanel) {
            const html = `
            <div class="crafting-tree-settings">
                <div class="crafting-tree-settings-row">
                    ${inputRowHtml}
                    <div class="ct-chip-panel-slot" style="flex-basis:100%; width:100%;"></div>
                    <button class="button button-primary crafting-tree-calc-btn" style="width:100%">Calculate &amp; Optimize All</button>
                </div>
            </div>`;
            this.$element.html(html);
            try { wireInfoIcons(this.$element[0]); } catch (e) { /* ignore */ }
            this._buildChipPanel();
            return html;
        }

        return this._renderLegacy(settings, inputRowHtml);
    }

    _renderLegacy(settings, inputRowHtml) {
        const spoiler = settings.spoiler_protection !== false;
        const useFine = settings.use_fine || false;
        const useFineInputs = settings.use_fine_inputs || false;
        const skipShops = settings.skip_shops !== false;
        const useOwned = settings.use_owned_quantities !== false;
        const skipChests = settings.skip_chests !== false;
        const fastChests = !!settings.fast_chests;
        const exactTree = !!settings.exact_tree;
        const optimizePets = !!settings.optimize_pets;
        const optimizeConsumables = !!settings.optimize_consumables;
        const usePetAbility = settings.use_pet_ability !== undefined
            ? !!settings.use_pet_ability
            : !!(window.isUsePetAbilityEnabled && window.isUsePetAbilityEnabled());
        const localFacOn = !!(window._featureFlags && window._featureFlags.local_optimization);
        const runLocal = !!(window.settingsModal && window.settingsModal.runLocalOptimization);
        const runLocalCheckboxHtml = localFacOn ? `
                    <label class="crafting-tree-settings-label crafting-tree-toggle">
                        <input type="checkbox" class="ct-run-local" ${runLocal ? 'checked' : ''}>
                        Run optimization locally
                        ${CORE_USAGE_INFO_ICON_HTML}
                    </label>` : '';

        const html = `
            <div class="crafting-tree-settings">
                <div class="crafting-tree-settings-row">
                    ${inputRowHtml}
                    <label class="crafting-tree-settings-label crafting-tree-toggle" style="flex-basis:100%">
                        <input type="checkbox" class="ct-spoiler" ${spoiler ? 'checked' : ''}>
                        Spoiler Protection
                    </label>
                    <label class="crafting-tree-settings-label crafting-tree-toggle">
                        <input type="checkbox" class="ct-fine" ${useFine ? 'checked' : ''}>
                        Fine Materials
                    </label>
                    <label class="crafting-tree-settings-label crafting-tree-toggle">
                        <input type="checkbox" class="ct-use-fine-inputs" ${useFineInputs ? 'checked' : ''}>
                        Use fine inputs
                        <span class="travel-info-icon" data-info="${INFO_USE_FINE_INPUTS}" role="button" tabindex="0" aria-label="About using fine inputs" style="font-style:normal;">ⓘ</span>
                    </label>
                    <label class="crafting-tree-settings-label crafting-tree-toggle">
                        <input type="checkbox" class="ct-skip-shops" ${skipShops ? 'checked' : ''}>
                        Skip Shops (auto)
                    </label>
                    <label class="crafting-tree-settings-label crafting-tree-toggle">
                        <input type="checkbox" class="ct-use-owned" ${useOwned ? 'checked' : ''}>
                        Use Banked Materials
                        <span class="travel-info-icon" data-info="${INFO_BANKED}" role="button" tabindex="0" aria-label="About using banked materials" style="font-style:normal;">ⓘ</span>
                    </label>
                    <label class="crafting-tree-settings-label crafting-tree-toggle">
                        <input type="checkbox" class="ct-skip-chests" ${skipChests ? 'checked' : ''}>
                        Skip Chests (auto)
                        <span class="travel-info-icon" data-info="${INFO_SKIP_CHESTS}" role="button" tabindex="0" aria-label="About Skip Chests" style="font-style:normal;">ⓘ</span>
                    </label>
                    <label class="crafting-tree-settings-label crafting-tree-toggle ct-fast-chests-wrap" style="${skipChests ? 'display:none;' : ''}">
                        <input type="checkbox" class="ct-fast-chests" ${fastChests ? 'checked' : ''}>
                        Use fast chests (greedy; not optimal)
                        <span class="travel-info-icon" data-info="${INFO_FAST_CHESTS}" role="button" tabindex="0" aria-label="About fast chests" style="font-style:normal;">ⓘ</span>
                    </label>
                    <label class="crafting-tree-settings-label crafting-tree-toggle">
                        <input type="checkbox" class="ct-optimize-pets" ${optimizePets ? 'checked' : ''}>
                        Optimize Pets
                    </label>
                    <label class="crafting-tree-settings-label crafting-tree-toggle">
                        <input type="checkbox" class="ct-use-pet-ability" ${usePetAbility ? 'checked' : ''}>
                        Use pet abilities
                        <span class="travel-info-icon" data-info="When optimizing pets, also apply each pet's active ability (e.g. the Golden Frog's Lucky Day = +20 Quality Outcome) to the solve — the same as the main optimizer. Applies to both the default and exact optimizers. Turn off to score pets on their passive stats only." role="button" tabindex="0" aria-label="About use pet abilities" style="font-style:normal;">ⓘ</span>
                    </label>
                    <label class="crafting-tree-settings-label crafting-tree-toggle">
                        <input type="checkbox" class="ct-optimize-consumables" ${optimizeConsumables ? 'checked' : ''}>
                        Optimize Consumables${CONSUMABLE_OPTIONS_INFO_ICON_HTML}
                    </label>
                    <label class="crafting-tree-settings-label crafting-tree-toggle">
                        <input type="checkbox" class="ct-exact-tree" ${exactTree ? 'checked' : ''}>
                        Exact optimizer (beta)
                        <span class="travel-info-icon" data-info="${INFO_EXACT}" role="button" tabindex="0" aria-label="About the exact optimizer" style="font-style:normal;">ⓘ</span>
                    </label>
                    ${runLocalCheckboxHtml}
                    <button class="button button-primary crafting-tree-calc-btn" style="width:100%">Calculate &amp; Optimize All</button>
                </div>
            </div>
        `;
        this.$element.html(html);
        try { wireInfoIcons(this.$element[0]); } catch (e) { /* ignore */ }
        return html;
    }

    /** Build the SettingsPanel of chips and mount it into the slot. Each chip
     * reads/writes this._cfg and calls _emitChange() on toggle. */
    _buildChipPanel() {
        const slot = this.$element.find('.ct-chip-panel-slot')[0];
        if (!slot) return;
        const cfg = this._cfg;
        const self = this;
        const persist = () => self._emitChange();
        const ST = 'crafting-tree';

        const panel = new SettingsPanel({
            settingType: ST,
            align: 'left',
            onCollapseChange: (key, collapsed) => {
                if (key === 'consumables') {
                    self._cfg._consumablesCollapsed = collapsed;
                    try { localStorage.setItem('ct-collapse-consumables', collapsed ? '1' : '0'); } catch (_) { /* noop */ }
                } else if (key === 'pets') {
                    self._cfg._petsCollapsed = collapsed;
                    try { localStorage.setItem('ct-collapse-pets', collapsed ? '1' : '0'); } catch (_) { /* noop */ }
                }
            },
        });
        this._panel = panel;

        // Build every chip first, then lay them out in the prod (main-branch)
        // order: Spoiler protection alone on the first row, everything else on
        // ONE flowing line so the chips pack and wrap to fill the width (no
        // forced short rows with whitespace on the right).
        const { consumables, pets, runLocal } = createStandardOptimizerChips({
            settingType: ST,
            consumables: {
                settingName: 'optimize_consumables',
                readOn: () => !!cfg.optimize_consumables,
                onToggle: (on) => { cfg.optimize_consumables = on; persist(); },
                collapsed: cfg._consumablesCollapsed,
                minOwned: { value: cfg.consumable_min_owned, operator: cfg.consumable_min_owned_operator },
                sub: {
                    fine: { settingName: 'include_fine_consumables', readOn: () => cfg.include_fine_consumables !== false, onToggle: (on) => { cfg.include_fine_consumables = on; persist(); } },
                    minOwned: { settingName: 'consumable_min_owned_enabled', readOn: () => !!cfg.consumable_min_owned_enabled, onToggle: (on) => { cfg.consumable_min_owned_enabled = on; persist(); } },
                    hidden: { settingName: 'consumable_use_hidden', readOn: () => !!cfg.consumable_use_hidden, onToggle: (on) => { cfg.consumable_use_hidden = on; persist(); } },
                },
            },
            pets: {
                settingName: 'optimize_pets',
                readOn: () => !!cfg.optimize_pets,
                onToggle: (on) => { cfg.optimize_pets = on; persist(); },
                collapsed: cfg._petsCollapsed,
                ability: { settingName: 'use_pet_ability', readOn: () => !!cfg.use_pet_ability, onToggle: (on) => { cfg.use_pet_ability = on; persist(); } },
            },
            runLocal: null,  // added at the end of the flow line (FAC-gated)
        });
        const fineMaterials = new Toggle(CT_ICONS.fineMaterials,
            `Fine materials <span class="travel-info-icon opt-simple-chip-info" role="button" tabindex="0" aria-label="About fine materials" data-info="${INFO_FINE_MATERIALS}">ⓘ</span>`,
            CT_COLORS.fineMaterials, ST, 'use_fine',
            { readOn: () => !!cfg.use_fine, onToggle: (on) => { cfg.use_fine = on; persist(); } });
        const fineInputs = new Toggle(CT_ICONS.fineInputs,
            `Use fine inputs <span class="travel-info-icon opt-simple-chip-info" role="button" tabindex="0" aria-label="About use fine inputs" data-info="${INFO_USE_FINE_INPUTS}">ⓘ</span>`,
            CT_COLORS.fineInputs, ST, 'use_fine_inputs',
            { readOn: () => !!cfg.use_fine_inputs, onToggle: (on) => { cfg.use_fine_inputs = on; persist(); } });
        const skipShops = new Toggle(CT_ICONS.skipShops,
            `Skip shops <span class="travel-info-icon opt-simple-chip-info" role="button" tabindex="0" aria-label="About skip shops" data-info="${INFO_SKIP_SHOPS}">ⓘ</span>`,
            CT_COLORS.skipShops, ST, 'skip_shops',
            { readOn: () => !!cfg.skip_shops, onToggle: (on) => { cfg.skip_shops = on; persist(); } });
        const banked = new Toggle(CT_ICONS.banked,
            `Use banked materials <span class="travel-info-icon opt-simple-chip-info" role="button" tabindex="0" aria-label="About banked materials" data-info="${INFO_BANKED}">ⓘ</span>`,
            CT_COLORS.banked, ST, 'use_owned_quantities',
            { readOn: () => !!cfg.use_owned_quantities, onToggle: (on) => { cfg.use_owned_quantities = on; persist(); } });
        const skipChests = new Toggle(CT_ICONS.skipChests,
            `Skip chests <span class="travel-info-icon opt-simple-chip-info" role="button" tabindex="0" aria-label="About skip chests" data-info="${INFO_SKIP_CHESTS}">ⓘ</span>`,
            CT_COLORS.skipChests, ST, 'skip_chests',
            { readOn: () => !!cfg.skip_chests, onToggle: (on) => { self._onSkipChestsToggle(on); } });
        const fastChests = new Toggle(CT_ICONS.fastChests,
            `Use fast chests <span class="travel-info-icon opt-simple-chip-info" role="button" tabindex="0" aria-label="About fast chests" data-info="${INFO_FAST_CHESTS}">ⓘ</span>`,
            CT_COLORS.fastChests, ST, 'fast_chests',
            { readOn: () => !!cfg.fast_chests, onToggle: (on) => { cfg.fast_chests = on; persist(); } });
        const exact = new Toggle(CT_ICONS.exact,
            `Exact optimizer (beta) <span class="travel-info-icon opt-simple-chip-info" role="button" tabindex="0" aria-label="About the exact optimizer" data-info="${INFO_EXACT}">ⓘ</span>`,
            CT_COLORS.exact, ST, 'exact_tree',
            { readOn: () => !!cfg.exact_tree, onToggle: (on) => { cfg.exact_tree = on; persist(); } });
        const spoiler = new Toggle(CT_ICONS.spoiler,
            `Spoiler protection <span class="travel-info-icon opt-simple-chip-info" role="button" tabindex="0" aria-label="About spoiler protection" data-info="${INFO_SPOILER}">ⓘ</span>`,
            CT_COLORS.spoiler, ST, 'spoiler_protection',
            { readOn: () => !!cfg.spoiler_protection, onToggle: (on) => { cfg.spoiler_protection = on; persist(); } });
        this._fastChestsToggle = fastChests;

        // Row 1 — Spoiler protection, by itself (matches prod).
        panel.addToggle(spoiler);
        // Flow line — everything else, prod order, wraps to fill width.
        panel.addNewLine();
        panel.addToggle(fineMaterials, fineInputs, skipShops, banked, skipChests, fastChests, pets, consumables, exact);
        if (runLocal === null && (window._featureFlags && window._featureFlags.local_optimization)) {
            const runLocalChip = new Toggle('/assets/icons/keywords/run_locally.svg',
                `Run locally ${CORE_USAGE_INFO_ICON_HTML}`, '#2189ff', ST, 'runLocalOptimization',
                { readOn: () => !!(window.settingsModal && window.settingsModal.runLocalOptimization),
                  onToggle: (on) => self._setRunLocal(on) });
            panel.addToggle(runLocalChip);
        }

        panel.mount(slot);
        panel.syncState();
        this._wireMinOwnedControls();
        this._applyFastChestsVisibility();
        try { wireInfoIcons(panel.element); } catch (_) { /* non-fatal */ }
    }

    /** Skip-chests chip: toggle fast-chests visibility (shown only when chests
     * are being optimized) and clear fast_chests when hidden. */
    _onSkipChestsToggle(on) {
        this._cfg.skip_chests = on;
        if (on) this._cfg.fast_chests = false;
        this._applyFastChestsVisibility();
        this._emitChange();
    }

    _applyFastChestsVisibility() {
        const t = this._fastChestsToggle;
        if (!t || !t.chip) return;
        const hide = !!this._cfg.skip_chests;
        t.chip.style.display = hide ? 'none' : '';
        if (this._panel) { try { this._panel.syncState(); } catch (_) { /* non-fatal */ } }
    }

    /** Wire the consumable min-owned inline <select>/<input> (op + value). */
    _wireMinOwnedControls() {
        if (!this._panel) return;
        const root = this._panel.element;
        const op = root.querySelector('.opt-consumable-minowned-op');
        const input = root.querySelector('.opt-consumable-minowned-input');
        const self = this;
        if (op) op.addEventListener('change', () => {
            self._cfg.consumable_min_owned_operator = (op.value === 'lte') ? 'lte' : 'lt';
            self._cfg.consumable_min_owned_enabled = true;
            self._emitChange();
        });
        if (input) {
            const commit = () => {
                const n = parseInt(input.value, 10);
                self._cfg.consumable_min_owned = Number.isFinite(n) ? n : 5;
                self._cfg.consumable_min_owned_enabled = true;
                self._emitChange();
            };
            input.addEventListener('change', commit);
            input.addEventListener('blur', commit);
        }
    }

    /** Run-locally is the SHARED global setting — mirror + broadcast. */
    _setRunLocal(on) {
        if (window.settingsModal) {
            window.settingsModal.runLocalOptimization = on;
            try { window.settingsModal.saveGlobalOptimizationSettings(); } catch (_) { /* non-fatal */ }
        }
        try { window.dispatchEvent(new CustomEvent('runLocalOptimizationChanged', { detail: { enabled: on } })); } catch (_) { /* non-fatal */ }
        if (this._panel) this._panel.syncState();
    }

    attachEvents() {
        const self = this;

        // Quality dropdown toggle
        this.$element.on('click', '.ct-quality-selector .target-dropdown-button', function (e) {
            e.stopPropagation();
            self.qualityDropdownOpen = !self.qualityDropdownOpen;
            const $panel = self.$element.find('.ct-quality-panel');
            const $arrow = $(this).find('.expand-arrow');
            if (self.qualityDropdownOpen) {
                $arrow.addClass('expanded');
                $panel.slideDown(200);
            } else {
                $arrow.removeClass('expanded');
                $panel.slideUp(150);
            }
        });

        // Quality item click
        this.$element.on('click', '.ct-quality-panel .target-item', function (e) {
            e.stopPropagation();
            const val = $(this).data('value');
            const bg = QUALITY_BG[val] || '';
            const border = QUALITY_BORDER[val] || '';
            const $btn = self.$element.find('.ct-quality-selector .target-dropdown-button');
            $btn.attr('style', bg ? `background: ${bg}; border: 2px solid ${border};` : '');
            $btn.find('.target-dropdown-value span').text(val);
            self.qualityDropdownOpen = false;
            self.$element.find('.ct-quality-panel').slideUp(150);
            self.$element.find('.ct-quality-selector .expand-arrow').removeClass('expanded');
            self._emitChange();
        });

        // Close quality / optimize-for dropdowns on outside click
        $(document).on('click.ct-quality', function (e) {
            if (self.qualityDropdownOpen && !$(e.target).closest('.ct-quality-selector').length) {
                self.qualityDropdownOpen = false;
                self.$element.find('.ct-quality-panel').slideUp(150);
                self.$element.find('.ct-quality-selector .expand-arrow').removeClass('expanded');
            }
            if (self.metricDropdownOpen && !$(e.target).closest('.ct-metric-selector').length) {
                self._closeMetricDropdown();
            }
        });

        // Optimize-for dropdown (XP per Recipe FAC): toggle + pick.
        this.$element.on('click', '.ct-metric-selector .target-dropdown-button', function (e) {
            e.stopPropagation();
            if (self.metricDropdownOpen) { self._closeMetricDropdown(); return; }
            self.metricDropdownOpen = true;
            $(this).find('.expand-arrow').addClass('expanded');
            self.$element.find('.ct-metric-panel').slideDown(200);
        });
        this.$element.on('click', '.ct-metric-panel .ct-metric-item', function (e) {
            e.stopPropagation();
            const val = String($(this).data('value') || 'steps');
            if (self._cfg) self._cfg.optimize_metric = val;
            const $sel = self.$element.find('.ct-metric-selector');
            $sel.attr('data-value', val);
            $sel.find('.target-dropdown-value span').text(_optimizeMetricLabel(val));
            $sel.find('.ct-metric-item').removeClass('selected');
            $(this).addClass('selected');
            self._closeMetricDropdown();
            self._emitChange();
        });

        // Numeric inputs fire a settings emit on change.
        this.$element.on('change input', '.ct-qty, .ct-daily, .ct-buffer', function () {
            self._emitChange();
        });

        // ---- Legacy checkbox handlers (no-ops in panel mode: those elements
        // don't exist, so the delegated selectors simply never match). ----
        this.$element.on('change input', '.ct-spoiler, .ct-fine, .ct-use-fine-inputs, .ct-skip-shops, .ct-use-owned, .ct-skip-chests, .ct-fast-chests, .ct-optimize-pets, .ct-use-pet-ability, .ct-optimize-consumables, .ct-exact-tree', function () {
            self._emitChange();
        });

        this.$element.on('change', '.ct-skip-chests', function () {
            const skipping = $(this).is(':checked');
            const $wrap = self.$element.find('.ct-fast-chests-wrap');
            if (skipping) {
                $wrap.hide();
                $wrap.find('.ct-fast-chests').prop('checked', false);
                self._emitChange();
            } else {
                $wrap.show();
            }
        });

        this.$element.on('change', '.ct-run-local', function () {
            const checked = $(this).is(':checked');
            if (window.settingsModal) {
                window.settingsModal.runLocalOptimization = checked;
                try { window.settingsModal.saveGlobalOptimizationSettings(); } catch (_) { /* non-fatal */ }
            }
            try {
                window.dispatchEvent(new CustomEvent('runLocalOptimizationChanged', { detail: { enabled: checked } }));
            } catch (_) { /* non-fatal */ }
        });
    }

    _closeMetricDropdown() {
        this.metricDropdownOpen = false;
        this.$element.find('.ct-metric-panel').slideUp(150);
        this.$element.find('.ct-metric-selector .expand-arrow').removeClass('expanded');
    }

    _emitChange() {
        const qualityVal = this.$element.find('.ct-quality-selector .target-dropdown-value span').text() || 'Perfect';
        const existingSettings = store.get('ui.crafting_tree.global_settings') || {};

        // Toggle values come from this._cfg (chip panel) or the legacy checkboxes.
        let toggles;
        if (this._usePanel) {
            const c = this._cfg;
            toggles = {
                spoiler_protection: !!c.spoiler_protection,
                use_fine: !!c.use_fine,
                use_fine_inputs: !!c.use_fine_inputs,
                skip_shops: !!c.skip_shops,
                use_owned_quantities: !!c.use_owned_quantities,
                skip_chests: !!c.skip_chests,
                fast_chests: !!c.skip_chests ? false : !!c.fast_chests,
                optimize_pets: !!c.optimize_pets,
                use_pet_ability: !!c.use_pet_ability,
                optimize_consumables: !!c.optimize_consumables,
                exact_tree: !!c.exact_tree,
                include_fine_consumables: c.include_fine_consumables !== false,
                consumable_min_owned_enabled: !!c.consumable_min_owned_enabled,
                consumable_min_owned: Number.isFinite(c.consumable_min_owned) ? c.consumable_min_owned : 5,
                consumable_min_owned_operator: (c.consumable_min_owned_operator === 'lte') ? 'lte' : 'lt',
                consumable_use_hidden: !!c.consumable_use_hidden,
            };
        } else {
            const f = (sel) => this.$element.find(sel).is(':checked');
            toggles = {
                spoiler_protection: f('.ct-spoiler'),
                use_fine: f('.ct-fine'),
                use_fine_inputs: f('.ct-use-fine-inputs'),
                skip_shops: f('.ct-skip-shops'),
                use_owned_quantities: f('.ct-use-owned'),
                skip_chests: f('.ct-skip-chests'),
                fast_chests: f('.ct-fast-chests'),
                optimize_pets: f('.ct-optimize-pets'),
                use_pet_ability: f('.ct-use-pet-ability'),
                optimize_consumables: f('.ct-optimize-consumables'),
                exact_tree: f('.ct-exact-tree'),
                // Legacy panel has no consumable sub-option controls — preserve stored.
                include_fine_consumables: existingSettings.include_fine_consumables !== false,
                consumable_min_owned_enabled: !!existingSettings.consumable_min_owned_enabled,
                consumable_min_owned: Number.isFinite(parseInt(existingSettings.consumable_min_owned, 10)) ? parseInt(existingSettings.consumable_min_owned, 10) : 5,
                consumable_min_owned_operator: (existingSettings.consumable_min_owned_operator === 'lte') ? 'lte' : 'lt',
                consumable_use_hidden: !!existingSettings.consumable_use_hidden,
            };
        }

        const settings = Object.assign({
            target_quantity: parseInt(this.$element.find('.ct-qty').val()) || 1,
            daily_steps: parseInt(this.$element.find('.ct-daily').val()) || 10000,
            target_quality: qualityVal,
            buffer_percentage: (parseInt(this.$element.find('.ct-buffer').val()) || 0) / 100,
            line_colors: existingSettings.line_colors || DEFAULT_PALETTE,
            custom_colors: existingSettings.custom_colors || LINE_COLOR_PALETTES['Custom'],
        }, toggles);
        // Optimize-for metric (XP per Recipe FAC). Without the FAC the key is
        // left off entirely so the server runs the default fastest-craft solve.
        if (_xpTreeFacOn()) {
            const m = (this._cfg && this._cfg.optimize_metric) || 'steps';
            settings.optimize_metric = OPTIMIZE_METRICS.some(o => o.value === m) ? m : 'steps';
        }

        store.update('ui.crafting_tree.global_settings', settings);
        if (this.props.onChange) {
            this.props.onChange(settings);
        }
    }

    destroy() {
        $(document).off('click.ct-quality');
        this.$element.off('change input click');
        window.removeEventListener('runLocalOptimizationChanged', this._syncRunLocal);
        window.removeEventListener('optimizationSettingsLoaded', this._syncRunLocal);
        super.destroy();
    }
}

export default GlobalSettingsPanel;
