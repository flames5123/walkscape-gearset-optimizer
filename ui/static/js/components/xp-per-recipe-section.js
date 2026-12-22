/**
 * XP per Recipe — goals-report section (FAC xp_per_recipe_goals).
 * Spec: .kiro/specs/xp-per-recipe/design.md
 *
 * Installed onto StatsReportPage by installXpPerRecipe(). Rows are grouped by
 * artisan skill and ranked by XP/step for the selected metric (Total XP,
 * Only Artisan XP, Final artisan skill XP), optionally "with currently owned
 * materials". The solve runs server-side (/api/xp-per-recipe/*).
 */
import api from '../api.js';
import { formatFixed } from '../utils/number-format.js';
import { resolveItemIcon } from '../utils/resolve-item-icon.js';

const XP_METRIC_KEY = 'stats_report_xp_metric_v1';
const XP_OWNED_KEY = 'stats_report_xp_owned_v1';
const SECTION = 'xp_per_recipe';

export const XP_METRICS = [
    { key: 'total', label: 'Total of all XP', short: 'Total XP' },
    { key: 'artisan', label: 'Only Artisan XP', short: 'Artisan XP' },
    { key: 'final', label: 'Final artisan skill XP', short: 'Final skill XP' },
];
const OWNED_MODES = [
    { key: 'first', label: 'Until first runs out' },
    { key: 'all', label: 'Until all used' },
];

const esc = (s) => String(s == null ? '' : s)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
// Attribute-safe (works when nested inside another data-info-html).
const attr = (s) => String(s).replace(/&/g, '&amp;').replace(/"/g, '&quot;');
const cap = (s) => (s ? s.charAt(0).toUpperCase() + s.slice(1) : '');
const skillIcon = (sk) => `/assets/icons/text/skill_icons/${String(sk || '').toLowerCase()}.svg`;

function rankBoxHtml(rank) {
    if (rank == null) return '—';
    const cls = rank === 1 ? 'stats-report-rank-box-gold'
        : rank === 2 ? 'stats-report-rank-box-silver'
        : rank === 3 ? 'stats-report-rank-box-bronze' : '';
    return cls ? `<span class="${cls}">#${rank}</span>` : `#${rank}`;
}

const methods = {
    _xpEnabled() {
        return !!(window._featureFlags && window._featureFlags.xp_per_recipe_goals);
    },

    _xpState() {
        if (!this._xp) {
            let metric = 'total';
            let owned = { on: false, mode: 'first' };
            try { metric = localStorage.getItem(XP_METRIC_KEY) || 'total'; } catch (_) { /* default */ }
            try { owned = Object.assign(owned, JSON.parse(localStorage.getItem(XP_OWNED_KEY) || '{}')); } catch (_) { /* default */ }
            if (!XP_METRICS.some(m => m.key === metric)) metric = 'total';
            this._xp = { items: [], chips: [], task: null, metric, owned: !!owned.on,
                ownedMode: owned.mode === 'all' ? 'all' : 'first', ownedRequested: false,
                timer: null, loaded: false };
        }
        return this._xp;
    },

    _xpPersist() {
        const s = this._xpState();
        try {
            localStorage.setItem(XP_METRIC_KEY, s.metric);
            localStorage.setItem(XP_OWNED_KEY, JSON.stringify({ on: s.owned, mode: s.ownedMode }));
        } catch (_) { /* non-fatal */ }
    },

    _xpHasItems() {
        return this._xpEnabled() && this._xpState().items.length > 0;
    },

    _xpTaskRunning() {
        const t = this._xpState().task;
        return !!(t && t.status === 'running');
    },

    async _xpLoadResults(attempt = 0) {
        // Feature flags arrive async on first load; retry briefly.
        if (!window._featureFlags) {
            if (attempt < 20) setTimeout(() => this._xpLoadResults(attempt + 1), 500);
            return;
        }
        if (!this._xpEnabled()) return;
        const s = this._xpState();
        let resp = null;
        try {
            resp = await fetch('/api/xp-per-recipe/results').then(r => (r.ok ? r.json() : null));
        } catch (_) { resp = null; }
        if (!resp) return;
        s.items = Array.isArray(resp.items) ? resp.items : [];
        s.chips = Array.isArray(resp.chips) ? resp.chips : [];
        s.task = resp.task || null;
        s.loaded = true;
        // A run just finished: re-check the (!) badges on the skill chips.
        const running = this._xpTaskRunning();
        if (s.sawRunning && !running) {
            try { window.dispatchEvent(new CustomEvent('stats-report-stale-refresh')); } catch (_) { /* non-fatal */ }
        }
        s.sawRunning = running;
        if (this._xpTaskRunning()) this._xpPollSoon();
        else this._xpMaybeRequestOwned();
        if (this._isPageOpen) {
            try { this._renderResults(); } catch (_) { /* non-fatal */ }
        }
    },

    /** Start a server-side solve for the selected artisan skills. */
    async _xpStartRun(skills) {
        if (!this._xpEnabled()) return;
        const s = this._xpState();
        try {
            const r = await fetch('/api/xp-per-recipe/run', {
                method: 'POST', headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    skills: (skills || []).map(x => String(x).toLowerCase()),
                    include_pets: !!this._includePets,
                    include_consumables: !!this._includeConsumables,
                    use_pet_ability: this._usePetAbility !== false,
                }),
            }).then(x => (x.ok ? x.json() : null));
            if (r) s.task = r;
            s.sawRunning = true;
            s.ownedRequested = false;
        } catch (err) {
            console.warn('[xp-per-recipe] run start failed:', err);
        }
        this._xpPollSoon(500);
        try { this._renderResults(); } catch (_) { /* non-fatal */ }
    },

    /** Recompute owned metrics for rows whose owned counts changed. */
    async _xpRequestOwned() {
        const s = this._xpState();
        s.ownedRequested = true;
        try {
            const r = await fetch('/api/xp-per-recipe/owned', {
                method: 'POST', headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    include_pets: !!this._includePets,
                    include_consumables: !!this._includeConsumables,
                    use_pet_ability: this._usePetAbility !== false,
                }),
            }).then(x => (x.ok ? x.json() : null));
            if (r) s.task = r;
        } catch (err) {
            console.warn('[xp-per-recipe] owned start failed:', err);
        }
        this._xpPollSoon(500);
    },

    _xpMaybeRequestOwned() {
        const s = this._xpState();
        if (!s.owned || s.ownedRequested || this._xpTaskRunning()) return;
        const stale = s.items.some(it => Object.values(it.variants || {}).some(v => v.owned_stale));
        if (stale) this._xpRequestOwned();
    },

    _xpPollSoon(delay = 2500) {
        const s = this._xpState();
        clearTimeout(s.timer);
        s.timer = setTimeout(async () => {
            let st = null;
            try { st = await fetch('/api/xp-per-recipe/run-status').then(r => (r.ok ? r.json() : null)); } catch (_) { st = null; }
            if (st) s.task = st;
            // Rows land as each craft finishes, so refresh on every tick.
            await this._xpLoadResults();
        }, delay);
    },

    // ── values ────────────────────────────────────────────────────────────
    _xpEntry(it, v, metric, owned, mode) {
        const vv = (it.variants || {})[v];
        if (!vv) return null;
        if (owned) {
            const e = (((vv.owned || {})[metric]) || {})[mode];
            return (e && e.xp_per_step != null) ? e : null;
        }
        const e = (vv.metrics || {})[metric];
        return (e && e.xp_per_step != null) ? e : null;
    },

    /** Best variant for one metric: {variant, entry} (null entry = no data). */
    _xpBest(it, metric, owned, mode) {
        let best = { variant: Object.keys(it.variants || {})[0] || 'normal', entry: null };
        for (const v of Object.keys(it.variants || {})) {
            const e = this._xpEntry(it, v, metric, owned, mode);
            if (e && (!best.entry || e.xp_per_step > best.entry.xp_per_step)) best = { variant: v, entry: e };
        }
        return best;
    },

    /** id -> rank (1-based) within the group for one metric. */
    _xpRanks(group, metric, owned, mode) {
        const vals = group.map(it => ({ id: it.id, e: this._xpBest(it, metric, owned, mode).entry }))
            .filter(x => x.e)
            .sort((a, b) => b.e.xp_per_step - a.e.xp_per_step);
        const out = {};
        vals.forEach((x, i) => { out[x.id] = i + 1; });
        out.__n = vals.length;
        return out;
    },

    // ── render ────────────────────────────────────────────────────────────
    _xpSkillColor(sk) {
        const chip = (this._xpState().chips || []).find(c => c.id === `skill:${sk}`);
        return (chip && chip.color) || 'var(--text-secondary)';
    },

    _xpDropdownHtml(cls, current, options) {
        const cur = options.find(o => o.key === current) || options[0];
        const items = options.map(o =>
            `<div class="target-item" data-value="${esc(o.key)}"><span>${esc(o.label)}</span></div>`).join('');
        return `<div class="target-selector ${cls} sr-xp-ctrl" style="margin:0;display:inline-block;vertical-align:middle;width:auto;min-width:150px;max-width:220px">
            <div class="target-dropdown-button" style="width:100%;box-sizing:border-box">
                <div class="target-dropdown-value"><span>${esc(cur.label)}</span></div>
                <button class="target-dropdown-toggle" type="button"><span class="expand-arrow">▼</span></button>
            </div>
            <div class="target-dropdown sr-xp-panel" style="display:none;">${items}</div>
        </div>`;
    },

    _xpBreakdownIcon(entry, isOwned) {
        const xs = Object.entries((entry && entry.xp_by_skill) || {}).filter(([, v]) => Number(v) > 0)
            .sort(([, a], [, b]) => Number(b) - Number(a));
        if (xs.length < 2 || !entry.steps) return '';
        const total = xs.reduce((a, [, v]) => a + Number(v), 0);
        const rows = xs.map(([sk, v]) => `<tr><td style="padding:3px 10px 3px 6px"><img src="${skillIcon(sk)}" alt="" width="16" height="16" style="vertical-align:middle;margin-right:6px">${esc(cap(sk))}</td>`
            + `<td style="padding:3px 10px 3px 0;text-align:right">${formatFixed(Number(v) / entry.steps, 3)}</td>`
            + `<td style="padding:3px 6px 3px 0;text-align:right;color:var(--text-muted)">${formatFixed(Number(v), 1)}</td></tr>`).join('');
        const html = `<div style="font-size:0.9em"><table style="border-collapse:collapse;width:100%">`
            + `<thead><tr><th style="text-align:left;padding:0 10px 6px 6px">Skill</th><th style="text-align:right;padding:0 10px 6px 0">Per step</th>`
            + `<th style="text-align:right;padding:0 6px 6px 0">${isOwned ? 'Total' : 'Per craft'}</th></tr></thead>`
            + `<tbody>${rows}<tr style="border-top:1px solid var(--border-color)"><td style="padding:3px 10px 3px 6px;font-weight:600">Total</td>`
            + `<td style="padding:3px 10px 3px 0;text-align:right;font-weight:600">${formatFixed(total / entry.steps, 3)}</td><td></td></tr></tbody></table></div>`;
        return `<span class="travel-info-icon" role="button" tabindex="0" data-info-title="XP breakdown by skill" data-info-html="${attr(html)}" style="color:#fff;font-weight:600;margin-left:4px">ⓘ</span>`;
    },

    _xpPill(entry, color, isOwned) {
        if (!entry) return `<span class="stats-report-metric-value" style="background:var(--bg-secondary,#333);color:#fff;padding:3px 8px;border-radius:4px;font-weight:600">—</span>`;
        return `<span class="stats-report-metric-value" style="background:${color};color:#fff;padding:3px 8px;border-radius:4px;font-size:0.95em;text-align:center;font-weight:600;display:inline-flex;align-items:center">`
            + `${formatFixed(entry.xp_per_step, 3)} <span style="font-size:0.75em;opacity:0.8;font-weight:400;margin-left:4px">XP/step</span>${this._xpBreakdownIcon(entry, isOwned)}</span>`;
    },

    /** "290.9 steps · 295.9 XP" for one craft of the final item, or ''. */
    _xpPerCraftText(entry) {
        if (!entry || entry.steps_per_craft == null || entry.xp_per_craft == null) return '';
        return `${formatFixed(entry.steps_per_craft, 1)} steps · ${formatFixed(entry.xp_per_craft, 1)} XP`;
    },

    _xpPerCraftPill(entry) {
        const t = this._xpPerCraftText(entry);
        if (!t) return '';
        return `<span class="stats-report-metric-value" title="One craft of the final item, including its whole tree"
            style="background:var(--bg-secondary,#2a2a3a);color:var(--text,#ddd);padding:3px 8px;border-radius:4px;font-size:0.9em;font-weight:500;border:1px solid var(--border-color,#444)">Per craft: ${t}</span>`;
    },

    /** (i) with every metric, its value and rank in this skill group. */
    _xpOtherMetricsIcon(it, ranksAll) {
        const s = this._xpState();
        const hasOwned = Object.values(it.variants || {}).some(v => v.owned);
        const rowsHtml = [];
        for (const m of XP_METRICS) {
            const lines = [{ owned: false, label: `${m.short}:` }];
            if (hasOwned) lines.push({ owned: true, label: '&nbsp;&nbsp;with owned items:' });
            for (const ln of lines) {
                const best = this._xpBest(it, m.key, ln.owned, s.ownedMode);
                const rk = ranksAll[`${m.key}:${ln.owned ? 1 : 0}`] || {};
                const rank = rk[it.id];
                const n = rk.__n || 1;
                const color = this._colorForT(n <= 1 || !rank ? 0 : (rank - 1) / (n - 1));
                const sel = m.key === s.metric && ln.owned === s.owned;
                const style = sel ? 'outline:2px solid var(--accent,#4a90e2);outline-offset:-2px;background:rgba(74,144,226,0.12)' : '';
                rowsHtml.push(`<tr style="${style}"><td style="padding:4px 10px 4px 6px;white-space:nowrap">${ln.label}</td>`
                    + `<td style="padding:4px 10px 4px 0">${this._xpPill(best.entry, color, ln.owned)}</td>`
                    + `<td style="padding:4px 10px 4px 0;white-space:nowrap;color:var(--text-muted)">${this._xpPerCraftText(best.entry) || '—'}</td>`
                    + `<td style="padding:4px 6px 4px 0;text-align:right">${best.entry ? rankBoxHtml(rank) : '—'}</td></tr>`);
            }
        }
        const html = `<div style="font-size:0.9em"><table style="border-collapse:collapse">`
            + `<thead><tr><th style="text-align:left;padding:0 10px 6px 6px">Metric</th><th style="text-align:left;padding:0 10px 6px 0">Value</th>`
            + `<th style="text-align:left;padding:0 10px 6px 0">Per craft</th>`
            + `<th style="text-align:right;padding:0 6px 6px 0">Rank</th></tr></thead><tbody>${rowsHtml.join('')}</tbody></table>`
            + (hasOwned ? `<div style="margin-top:6px;color:var(--text-muted);font-size:0.85em">With owned items: ${s.ownedMode === 'all' ? 'until all owned materials are used' : 'until the first owned input runs out'}.</div>` : '')
            + `</div>`;
        return `<span class="travel-info-icon" role="button" tabindex="0" aria-label="Other metrics" data-info-title="Other metrics" data-info-html="${attr(html)}" style="color:var(--accent,#4a90e2);font-weight:600">ⓘ</span>`;
    },

    _xpOwnedIcon(it, variant) {
        const s = this._xpState();
        const vv = (it.variants || {})[variant] || {};
        const o = (((vv.owned || {})[s.metric]) || {})[s.ownedMode];
        const inv = vv.owned_inventory || {};
        const nm = (ref) => cap(String(ref).split('.').pop().replace(/_FINE$/, ' (fine)').replace(/_/g, ' ').toLowerCase());
        let body = '';
        if (!o) {
            const have = Object.entries(inv);
            body = have.length
                ? `<div>No owned tree material can be used for this craft yet.</div>`
                : `<div>You own none of this tree's materials.</div>`;
        } else {
            const used = Object.entries(o.used || {}).filter(([, q]) => q > 1e-9)
                .sort(([a], [b]) => nm(a).localeCompare(nm(b)));
            body = `<div style="margin-bottom:6px">${formatFixed(o.crafts, 1)} crafts · ${formatFixed(o.xp, 0)} XP · ${formatFixed(o.steps, 0)} steps</div>`
                + `<table style="border-collapse:collapse;width:100%"><thead><tr><th style="text-align:left;padding:0 10px 4px 0">Owned material</th>`
                + `<th style="text-align:right;padding:0 10px 4px 0">Used</th><th style="text-align:right;padding:0 0 4px 0">Owned</th></tr></thead><tbody>`
                + used.map(([ref, q]) => `<tr><td style="padding:2px 10px 2px 0">${esc(nm(ref))}</td><td style="padding:2px 10px 2px 0;text-align:right">${formatFixed(q, 1)}</td>`
                    + `<td style="padding:2px 0;text-align:right">${esc(inv[ref] != null ? inv[ref] : '—')}</td></tr>`).join('')
                + `</tbody></table>`;
        }
        if (vv.owned_stale) body += `<div style="margin-top:6px;color:var(--warning,#f0ad4e)">Your inventory changed. Recalculating…</div>`;
        const html = `<div style="font-size:0.88em">${body}</div>`;
        return `<span class="travel-info-icon" role="button" tabindex="0" aria-label="Owned materials" data-info-title="With owned materials" data-info-html="${attr(html)}" style="color:var(--accent,#4a90e2);font-weight:600">ⓘ</span>`;
    },

    _xpRow(it, idx, total, ranksAll, color) {
        const s = this._xpState();
        const best = this._xpBest(it, s.metric, s.owned, s.ownedMode);
        const fineOut = !it.merged && it.id.endsWith('#fine');
        // Fine has no own icon: use the base item's icon with the fine outline.
        const baseName = String(it.name || '').replace(/\s*\(Fine\)\s*$/i, '');
        const icon = resolveItemIcon({ itemRef: it.item_ref, itemName: baseName });
        const matFallback = `/assets/icons/items/materials/${baseName.toLowerCase().replace(/ /g, '_')}.svg`;
        const onErr = (icon && icon !== matFallback)
            ? `if(!this.dataset.fb){this.dataset.fb=1;this.src='${matFallback}'}else{this.style.visibility='hidden'}`
            : `this.style.visibility='hidden'`;
        const fineFilter = fineOut
            ? 'filter:drop-shadow(1px 0 0 var(--fine-color)) drop-shadow(-1px 0 0 var(--fine-color)) drop-shadow(0 1px 0 var(--fine-color)) drop-shadow(0 -1px 0 var(--fine-color));'
            : '';
        const fineNote = (it.merged && best.variant === 'fine' && best.entry)
            ? `<span style="font-style:italic;color:var(--fine-color,#22d3ee);font-size:0.8em">Using fine materials</span>` : '';
        const ownedIcon = s.owned ? this._xpOwnedIcon(it, best.variant) : '';
        // Preview stays open (from cache) across the report's re-renders.
        const prevKey = this._xpPreviewKey(it, best);
        const prevOpen = this._xpOpenPreviews().has(it.id);
        const prevHtml = (this._xpPreviewCache || {})[prevKey] || '';
        // Floating rank badge, same as the target items rows.
        const rank = best.entry ? (ranksAll[`${s.metric}:${s.owned ? 1 : 0}`] || {})[it.id] : null;
        const medal = rank === 1 ? 'stats-report-rank-box-gold'
            : rank === 2 ? 'stats-report-rank-box-silver'
            : rank === 3 ? 'stats-report-rank-box-bronze' : '';
        const rankHtml = rank ? `<span class="stats-report-rank stats-report-rank-floating ${medal}">${rank}</span>` : '';
        return `
            <div class="stats-report-result-row sr-xp-row" data-xp-id="${esc(it.id)}" data-item-name="${esc(it.name)}" style="border-left:6px solid ${color}">
                ${rankHtml}
                <div class="stats-report-row-top" style="display:flex;align-items:center;gap:10px;flex-wrap:wrap">
                    ${icon ? `<img src="${esc(icon)}" alt="" width="50" height="50" class="stats-report-activity-icon" style="flex-shrink:0;image-rendering:pixelated;${fineFilter}" onerror="${esc(onErr)}">` : ''}
                    <div style="flex:1 1 140px;min-width:130px;display:flex;flex-direction:column;gap:2px;text-align:left">
                        <span class="stats-report-activity-name" style="overflow:hidden;text-overflow:ellipsis">${esc(it.name)}</span>
                        ${fineNote}
                    </div>
                    <span style="display:flex;gap:6px;align-items:center;flex-shrink:0;justify-content:flex-end;margin-left:auto">
                        <button class="button button-secondary sr-xp-reset" data-xp-scope="row" data-item-ref="${esc(it.item_ref)}" data-label="${esc(it.name)}"
                            title="Delete this item's saved XP per Recipe result so it recomputes on the next Optimize."
                            style="margin:0;padding:1px 7px;font-size:0.72em;line-height:1.4;flex:0 0 auto">Reset</button>
                    </span>
                </div>
                <div class="stats-report-metric-row" style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">
                    ${this._xpPill(best.entry, color, s.owned)}
                    ${s.owned ? '' : this._xpPerCraftPill(best.entry)}
                    ${this._xpOtherMetricsIcon(it, ranksAll)}
                    ${ownedIcon}
                    <button class="button button-secondary sr-xp-preview-btn" data-xp-id="${esc(it.id)}" data-item-ref="${esc(it.item_ref)}" data-variant="${esc(best.variant)}"
                        style="font-size:0.9em;padding:6px 12px" title="Show a mini breakdown tree (steps/item and gear per node) for this metric">Preview <span class="expand-arrow${prevOpen ? ' expanded' : ''}" style="display:inline-block;transition:transform 0.15s ease">▼</span></button>
                    <button class="button button-secondary sr-xp-tree-btn" data-item-ref="${esc(it.item_ref)}" data-variant="${esc(best.variant)}"
                        style="font-size:0.9em;padding:6px 12px" title="Open this item in the crafting tree with this metric's gear">Crafting tree</button>
                </div>
                <div class="sr-fc-preview sr-xp-preview" data-xp-id="${esc(it.id)}" ${prevHtml ? `data-loaded="${attr(prevKey)}"` : ''}
                     style="display:${prevOpen && prevHtml ? 'block' : 'none'};margin-top:6px;padding:8px 10px;border:1px solid var(--border-color,#444);border-radius:6px;background:var(--bg-secondary,#1c1c2e);font-size:0.85em;overflow-x:auto">${prevOpen ? prevHtml : ''}</div>
            </div>`;
    },

    _xpOpenPreviews() {
        if (!this._xpPrevOpen) this._xpPrevOpen = new Set();
        return this._xpPrevOpen;
    },

    /** Cache key for one row's preview: changes when the metric, owned mode,
     *  variant or solved value change, so a re-solve rebuilds it. */
    _xpPreviewKey(it, best) {
        const s = this._xpState();
        const v = best && best.entry ? best.entry.xp_per_step : 'na';
        return `${it.id}::${s.metric}::${s.owned ? s.ownedMode : 'scratch'}::${best ? best.variant : 'normal'}::${v}`;
    },

    async _xpTogglePreview($btn) {
        const s = this._xpState();
        const id = $btn.attr('data-xp-id');
        const it = s.items.find(x => x.id === id);
        const $box = $btn.closest('.stats-report-result-row').find('.sr-xp-preview').first();
        if (!it || !$box.length) return;
        const $arrow = $btn.find('.expand-arrow');
        const open = this._xpOpenPreviews();
        if ($box.is(':visible')) {
            $box.slideUp(140); $arrow.removeClass('expanded'); open.delete(id);
            return;
        }
        open.add(id);
        const best = this._xpBest(it, s.metric, s.owned, s.ownedMode);
        const key = this._xpPreviewKey(it, best);
        this._xpPreviewCache = this._xpPreviewCache || {};
        $arrow.addClass('expanded');
        if ($box.attr('data-loaded') === key || this._xpPreviewCache[key]) {
            if ($box.attr('data-loaded') !== key) $box.html(this._xpPreviewCache[key]).attr('data-loaded', key);
            $box.slideDown(140);
            return;
        }
        $box.html('<span style="color:var(--text-muted,#9aa)">Building preview…</span>').slideDown(140);
        $btn.prop('disabled', true);
        try {
            const url = `/api/xp-per-recipe/tree?item_ref=${encodeURIComponent(it.item_ref)}`
                + `&variant=${encodeURIComponent(best.variant)}&metric=${encodeURIComponent(s.metric)}`
                + `&owned=${s.owned ? 1 : 0}`;
            const r = await fetch(url, { credentials: 'same-origin' });
            if (!r.ok) throw new Error(`HTTP ${r.status}`);
            const data = await r.json();
            const tree = data && data.tree;
            try { if (api && typeof api.getCatalog === 'function') await api.getCatalog(); } catch (_) { /* rarity falls back */ }
            // Same mini tree + per-node Gear toggles as Steps per Recipe.
            const canFine = !it.merged;
            const html = tree
                ? this._fcPreviewTreeHtml(tree, 0, best.variant === 'fine', 'Normal',
                    canFine && best.variant === 'fine', it.item_ref, best.variant, canFine)
                : '<span style="color:var(--text-muted,#9aa)">No preview available.</span>';
            if (tree) this._xpPreviewCache[key] = html;
            $box.html(html).attr('data-loaded', key);
        } catch (err) {
            console.warn('[xp-per-recipe] preview failed:', err);
            $box.html('<span style="color:#e57373">Preview failed to build.</span>');
            $arrow.removeClass('expanded');
            open.delete(id);
        } finally {
            $btn.prop('disabled', false);
        }
    },

    _xpSkillGroupHtml(skill, group) {
        const s = this._xpState();
        const sk = cap(skill);
        const ranksAll = {};
        for (const m of XP_METRICS) {
            for (const ow of [false, true]) ranksAll[`${m.key}:${ow ? 1 : 0}`] = this._xpRanks(group, m.key, ow, s.ownedMode);
        }
        const sorted = group.slice().sort((a, b) => {
            const ea = this._xpBest(a, s.metric, s.owned, s.ownedMode).entry;
            const eb = this._xpBest(b, s.metric, s.owned, s.ownedMode).entry;
            if (!ea && !eb) return String(a.name).localeCompare(String(b.name));
            if (!ea) return 1;
            if (!eb) return -1;
            return eb.xp_per_step - ea.xp_per_step;
        });
        const total = sorted.length;
        const color = (i) => (total <= 1 ? '#4caf50' : this._colorForT(i / (total - 1)));
        const top = this._xpBest(sorted[0], s.metric, s.owned, s.ownedMode).entry;
        const skillKey = `skill:${SECTION}:${sk}`;
        const expanded = this._isExpanded(skillKey);
        const showMore = this._showMoreExpanded.has(`${SECTION}::${sk}`);
        const chipColor = this._xpSkillColor(skill);
        const rest = sorted.slice(1);
        return `
            <div class="stats-report-skill-group ${expanded ? 'open' : ''}" data-section="${SECTION}" data-skill-group="${esc(sk)}"
                 style="--chip-color:${chipColor};--glow-color:${chipColor}">
                <div class="stats-report-side-collapse" data-target="skill-group" title="Collapse / expand"></div>
                <div class="stats-report-skill-header" data-section="${SECTION}" data-skill-group="${esc(sk)}">
                    <span class="stats-report-arrow">▼</span>
                    <img src="${skillIcon(skill)}" alt="${esc(sk)}" width="32" height="32" onerror="this.style.display='none'">
                    <span style="flex:1;text-align:left;font-weight:600">${esc(sk)}</span>
                    <span class="stats-report-group-meta">Top ${top ? formatFixed(top.xp_per_step, 3) : '—'} · ${total} results</span>
                    <button class="button button-secondary sr-xp-reset" data-xp-scope="skill" data-skill="${esc(skill)}" data-label="${esc(sk)}"
                        title="Delete this skill's saved XP per Recipe results so they recompute on the next Optimize."
                        style="margin:0 0 0 8px;padding:1px 7px;font-size:0.72em;line-height:1.4;flex:0 0 auto">Reset</button>
                </div>
                <div class="stats-report-skill-body" style="${expanded ? '' : 'display:none'}">
                    ${this._xpRow(sorted[0], 0, total, ranksAll, color(0))}
                    ${rest.length ? `
                        <div class="stats-report-show-more-wrap">
                            <button class="button button-secondary stats-report-show-more-btn ${showMore ? 'open' : ''}"
                                data-section="${SECTION}" data-skill-group="${esc(sk)}">
                                <span class="stats-report-show-more-arrow">▼</span>
                                <span class="stats-report-show-more-label">${showMore ? 'Show fewer' : `Show ${rest.length} more`}</span>
                            </button>
                        </div>
                        <div class="stats-report-skill-extras" data-section="${SECTION}" data-skill-group="${esc(sk)}" style="${showMore ? '' : 'display:none'}">
                            ${rest.map((it, i) => this._xpRow(it, i + 1, total, ranksAll, color(i + 1))).join('')}
                        </div>` : ''}
                </div>
            </div>`;
    },

    _xpStatusHtml() {
        const t = this._xpState().task;
        if (!t || t.status !== 'running') {
            if (t && t.status === 'error') return `<div style="padding:6px 12px;color:var(--danger,#e55);font-size:0.85em">Last XP per Recipe run failed: ${esc(t.error || 'error')}</div>`;
            return '';
        }
        const what = t.kind === 'owned' ? 'Calculating owned materials' : 'Solving crafts';
        const pct = t.total ? Math.round((100 * (t.done || 0)) / t.total) : 0;
        return `<div style="padding:6px 12px">
            <div style="font-size:0.85em;color:var(--text-muted);margin-bottom:4px">${what}… ${t.done || 0} / ${t.total || '?'}</div>
            <div style="height:6px;border-radius:3px;background:var(--bg-secondary,#333);overflow:hidden"><div style="height:100%;width:${pct}%;background:var(--accent,#4a90e2);transition:width .3s"></div></div>
        </div>`;
    },

    _xpRenderSection() {
        if (!this._xpEnabled()) return '';
        const s = this._xpState();
        if (!s.items.length && !this._xpTaskRunning()) return '';
        const groups = {};
        for (const it of s.items) {
            const sk = (it.category || 'other').toLowerCase();
            (groups[sk] = groups[sk] || []).push(it);
        }
        const expanded = this._isExpanded(`section:${SECTION}`);
        const ownedSel = s.owned ? `<span class="sr-xp-ctrl" style="display:inline-flex">${this._xpDropdownHtml('sr-xp-omsel', s.ownedMode, OWNED_MODES)}</span>` : '';
        const body = Object.keys(groups).sort().map(sk => this._xpSkillGroupHtml(sk, groups[sk])).join('');
        return `
            <div class="stats-report-section ${expanded ? 'open' : ''}" data-section="${SECTION}">
                <div class="stats-report-section-header" data-section="${SECTION}" style="flex-wrap:wrap;row-gap:6px">
                    <span class="stats-report-arrow">▼</span>
                    <h3 style="margin:0;flex:1;text-align:left">XP per Recipe</h3>
                    <span class="stats-report-section-meta" style="color:var(--text-muted);font-size:0.85em">${s.items.length} results</span>
                    <button class="button button-secondary sr-xp-reset sr-xp-ctrl" data-xp-scope="all" title="Delete all saved XP per Recipe results so they recompute on the next Optimize."
                        style="margin:0 0 0 10px;padding:2px 9px;font-size:0.78em;line-height:1.4">Reset</button>
                    <div class="sr-xp-ctrl" style="flex-basis:100%;display:flex;align-items:center;gap:8px;flex-wrap:wrap;cursor:default">
                        <span style="font-size:0.85em;color:var(--text-muted)">Metric selection</span>
                        ${this._xpDropdownHtml('sr-xp-msel', s.metric, XP_METRICS)}
                        <label style="display:flex;align-items:center;gap:6px;font-size:0.85em;cursor:pointer;user-select:none">
                            <input type="checkbox" class="sr-xp-owned-cb"${s.owned ? ' checked' : ''} style="margin:0;cursor:pointer">
                            <span>with currently owned materials</span>
                        </label>
                        ${ownedSel}
                    </div>
                    <div class="stats-report-ti-search">
                        <input type="text" id="stats-report-xp-search-input"
                            placeholder="Search recipes (item name)…"
                            value="${esc(this._xpSearchQuery || '')}"
                            style="width:100%;padding:6px 10px;border-radius:6px;border:1px solid var(--border-color,#444);background:var(--bg-secondary,#252540);color:var(--text-primary,#eee);font-size:0.9em;box-sizing:border-box" />
                    </div>
                </div>
                <div class="stats-report-section-body" style="${expanded ? '' : 'display:none'}">
                    ${this._xpStatusHtml()}
                    ${body}
                </div>
            </div>`;
    },

    /** Row name filter, same behavior as the Steps per Recipe search. While a
     *  query is active, matching skill groups and their "Show more" rows open
     *  for the moment only; clearing the query puts the saved layout back. */
    _xpApplySearch() {
        const root = this._$el && this._$el[0];
        const sec = root && root.querySelector(`.stats-report-section[data-section="${SECTION}"]`);
        if (!sec) return;
        const q = (this._xpSearchQuery || '').trim().toLowerCase();
        const setOpen = (el, open, sel) => {
            el.classList.toggle('open', open);
            const b = el.querySelector(':scope > ' + sel);
            if (b) b.style.display = open ? '' : 'none';
        };
        const groups = sec.querySelectorAll('.stats-report-skill-group');
        if (!q) {
            if (!this._xpSearchForced) return;   // DOM already shows the saved layout
            this._xpSearchForced = false;
            sec.querySelectorAll('.stats-report-result-row').forEach((r) => { r.style.display = ''; });
            groups.forEach((g) => {
                g.style.display = '';
                const sk = g.getAttribute('data-skill-group');
                setOpen(g, this._isExpanded(`skill:${SECTION}:${sk}`), '.stats-report-skill-body');
                const more = this._showMoreExpanded.has(`${SECTION}::${sk}`);
                const ex = g.querySelector('.stats-report-skill-extras');
                if (ex) ex.style.display = more ? '' : 'none';
                const wrap = g.querySelector('.stats-report-show-more-wrap');
                if (wrap) wrap.style.display = '';
            });
            setOpen(sec, this._isExpanded(`section:${SECTION}`), '.stats-report-section-body');
            return;
        }
        this._xpSearchForced = true;
        sec.querySelectorAll('.stats-report-result-row').forEach((r) => {
            r.style.display = (r.dataset.itemName || '').toLowerCase().includes(q) ? '' : 'none';
        });
        groups.forEach((g) => {
            const any = Array.from(g.querySelectorAll('.stats-report-result-row')).some(r => r.style.display !== 'none');
            g.style.display = any ? '' : 'none';
            if (!any) return;
            setOpen(g, true, '.stats-report-skill-body');
            const ex = g.querySelector('.stats-report-skill-extras');
            if (ex) ex.style.display = '';
            const wrap = g.querySelector('.stats-report-show-more-wrap');
            if (wrap) wrap.style.display = 'none';
        });
        setOpen(sec, true, '.stats-report-section-body');
    },

    /** Render guard: a bug here must never take down the rest of the report. */
    _xpRenderSectionSafe() {
        try {
            return this._xpRenderSection();
        } catch (e) {
            console.error('[goals-render-error] section=xp_per_recipe err=' + (e && (e.stack || e.message) || e));
            return '';
        }
    },

    // ── events ────────────────────────────────────────────────────────────
    _xpBindEvents($el) {
        const closePanels = ($except) => {
            $el.find('.sr-xp-panel:visible').not($except || $()).slideUp(150)
                .closest('.target-selector').find('.expand-arrow').removeClass('expanded');
        };
        // Header controls must not collapse the section.
        $el.on('click.statsReport mousedown.statsReport', '.sr-xp-ctrl', (e) => { e.stopPropagation(); });
        // Search box (the shared .stats-report-ti-search guard keeps clicks in
        // it from toggling the section).
        $el.on('input.statsReport', '#stats-report-xp-search-input', (e) => {
            this._xpSearchQuery = e.target.value || '';
            this._xpApplySearch();
        });
        $el.on('click.statsReport', '.sr-xp-msel .target-dropdown-button, .sr-xp-omsel .target-dropdown-button', (e) => {
            e.stopPropagation();
            const $sel = $(e.currentTarget).closest('.target-selector');
            const $panel = $sel.find('.sr-xp-panel');
            const open = $panel.is(':visible');
            closePanels($panel);
            if (open) {
                $panel.slideUp(150);
                $sel.find('.expand-arrow').removeClass('expanded');
            } else {
                if (typeof this._fcFloatPanel === 'function') this._fcFloatPanel($sel, $panel);
                $panel.stop(true, true).slideDown(180);
                $sel.find('.expand-arrow').addClass('expanded');
            }
        });
        $el.on('click.statsReport', '.sr-xp-msel .target-item, .sr-xp-omsel .target-item', (e) => {
            e.stopPropagation();
            const $item = $(e.currentTarget);
            const val = $item.attr('data-value');
            const s = this._xpState();
            if ($item.closest('.sr-xp-msel').length) s.metric = val;
            else s.ownedMode = val === 'all' ? 'all' : 'first';
            this._xpPersist();
            this._renderResults();
        });
        $el.on('change.statsReport', '.sr-xp-owned-cb', (e) => {
            const s = this._xpState();
            s.owned = !!e.currentTarget.checked;
            this._xpPersist();
            if (s.owned) this._xpMaybeRequestOwned();
            this._renderResults();
        });
        // Reset (section / skill / row), same confirm flow as Steps per Recipe.
        // Only XP per Recipe rows are deleted; Steps per Recipe is untouched.
        $el.on('click.statsReport', '.sr-xp-reset', async (e) => {
            e.stopPropagation();
            e.preventDefault();
            const $btn = $(e.currentTarget);
            const scope = $btn.attr('data-xp-scope') || 'all';
            const name = $btn.attr('data-label') || '';
            let refs = null;
            let label = 'all XP per Recipe results';
            if (scope === 'skill') {
                const sk = String($btn.attr('data-skill') || '').toLowerCase();
                refs = this._xpState().items
                    .filter(it => (it.category || 'other').toLowerCase() === sk).map(it => it.item_ref);
                label = `the "${name}" XP per Recipe results`;
            } else if (scope === 'row') {
                refs = [$btn.attr('data-item-ref')].filter(Boolean);
                label = `${name || 'this item'}'s XP per Recipe result`;
            }
            if (refs && !refs.length) return;
            if (!confirm(`Reset ${label}? This deletes the saved results for that scope so they recompute on the next Optimize run. Steps per Recipe, character and gear data are not affected.`)) {
                return;
            }
            $btn.prop('disabled', true);
            try {
                const resp = await fetch('/api/xp-per-recipe/reset', {
                    method: 'POST', headers: { 'Content-Type': 'application/json' },
                    credentials: 'same-origin', body: JSON.stringify(refs ? { item_refs: refs } : {}),
                });
                const result = resp.ok ? await resp.json() : null;
                if (result && result.ok) {
                    api.showSuccess('XP per Recipe reset. Re-run Optimize to rebuild.');
                } else {
                    api.showError('Reset failed');
                }
            } catch (err) {
                api.showError('Reset failed: ' + (err && err.message ? err.message : 'network error'));
            }
            try { window.dispatchEvent(new CustomEvent('stats-report-stale-refresh')); } catch (_) { /* non-fatal */ }
            await this._xpLoadResults();
            this._renderResults();
        });
        $el.on('click.statsReport', '.sr-xp-preview-btn', (e) => {
            e.stopPropagation();
            this._xpTogglePreview($(e.currentTarget));
        });
        $el.on('click.statsReport', '.sr-xp-tree-btn', async (e) => {
            e.stopPropagation();
            const $btn = $(e.currentTarget);
            const ref = $btn.attr('data-item-ref');
            const variant = $btn.attr('data-variant') || 'normal';
            if (!ref || $btn.prop('disabled') || typeof window._openCraftingTreeGlobal !== 'function') return;
            const s = this._xpState();
            const label = $btn.text();
            $btn.prop('disabled', true).text('Opening…');
            try {
                const r = await fetch('/api/xp-per-recipe/build-tree', {
                    method: 'POST', headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ item_ref: ref, variant, metric: s.metric, owned: s.owned }),
                }).then(x => (x.ok ? x.json() : null));
                if (r && r.ok && r.tree_data) {
                    window._fcPendingTreeData = { tree_data: r.tree_data, target_item_id: r.target_item_id || ref };
                }
            } catch (err) {
                console.warn('[xp-per-recipe] build-tree failed; opening plain tree:', err);
            } finally {
                $btn.prop('disabled', false).text(label);
            }
            window._openCraftingTreeGlobal(ref, { quality: 'Normal', useFine: variant === 'fine', useBanked: s.owned });
        });
        if (!this._xpOutsideBound) {
            this._xpOutsideBound = true;
            $(document).on('click.srXpSel', (e) => {
                if ($(e.target).closest('.sr-xp-msel, .sr-xp-omsel').length) return;
                if (this._$el && this._$el.find) closePanels();
            });
        }
    },
};

/** Mix the XP per Recipe section methods into StatsReportPage. */
export function installXpPerRecipe(PageClass) {
    for (const [k, fn] of Object.entries(methods)) {
        if (!(k in PageClass.prototype)) PageClass.prototype[k] = fn;
    }
}
