/**
 * Steps For You — shared helper for the "Steps for you" section that sits at
 * the top of every Sources dropdown (div.source-dropdown-container).
 *
 * Phase 1 scope: materials/consumables gathered from Fastest Target Item
 * activities. It reads the loaded optimized goals report (target_items), picks
 * the top activity + steps per quality (Normal, and Fine when the item has a
 * fine variant), and renders one quality-tinted row each.
 *
 * Reuse contract (no new navigation/run code needed):
 *   - A row WITH a value is a `.source-item` activity_drop row, so the host's
 *     existing `.source-item` click handler selects the activity in column 3
 *     and the optimizer equips the winning gearset in column 2.
 *   - A row with NO value is a `.btn-find-best-source` button, so the host's
 *     existing handler runs the scoped goals report (one run covers Normal +
 *     Fine).
 */

// Loading dots — same markup/animation as the Job Board (.ws-loading-dots).
const LOADING_DOTS = '<span class="ws-loading-dots" role="status" aria-label="Loading">'
    + '<span class="ws-loading-dot"></span><span class="ws-loading-dot"></span>'
    + '<span class="ws-loading-dot"></span></span>';

// Quality -> row background color (same palette as the item rarity rows).
const QUALITY_COLOR = {
    Normal: 'var(--rarity-common)',
    Fine: 'var(--rarity-fine)',
    Good: 'var(--rarity-uncommon)',
    Great: 'var(--rarity-rare)',
    Excellent: 'var(--rarity-epic)',
    Perfect: 'var(--rarity-legendary)',
    Eternal: 'var(--rarity-ethereal)',
};

const RESULTS_TTL_MS = 15000;  // refetch after this long so a finished run shows

let _index = null;      // { item_slug -> { steps, activityName } } from target_items
let _indexAt = 0;
let _inflight = null;

function _esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, (c) =>
        ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

// Canonical leaf slug for a display name — delegate to the report's own mirror
// so our lookup key is byte-identical to the slug stored on each report row.
function normSlug(name) {
    const sp = window._statsReportPage;
    if (sp && typeof sp._normalizeItemId === 'function') return sp._normalizeItemId(name);
    // Fallback mirror (should rarely run): matches _normalizeItemId.
    let s = String(name || '').toLowerCase().replace(/['\u2019]/g, '').replace(/[ \-/]/g, '_');
    while (s.indexOf('__') !== -1) s = s.split('__').join('_');
    return s.replace(/^_+|_+$/g, '');
}

function _flatten(v, out) {
    if (!v) return;
    if (Array.isArray(v)) out.push(...v);
    else if (typeof v === 'object') Object.values(v).forEach((x) => _flatten(x, out));
}

function _parseMj(row) {
    const mj = row.metrics_json;
    if (typeof mj === 'string') { try { return JSON.parse(mj || '{}'); } catch (_) { return {}; } }
    return mj || {};
}

// Build item_slug -> {steps, activityName} from the report's target_items rows,
// keeping the lowest-steps (fastest) activity per slug.
function _buildIndex(json) {
    const out = {};
    const results = (json && json.results) || {};
    const rows = [];
    _flatten(results.target_items, rows);
    for (const r of rows) {
        if (!r) continue;
        const mv = (r.metric_value != null) ? Number(r.metric_value) : NaN;
        if (!Number.isFinite(mv) || mv <= 0 || mv >= 9e8) continue;  // drop penalty/empty
        const mj = _parseMj(r);
        const slug = mj.item_slug || r.item_slug || r.slug || normSlug(r.metric_name);
        if (!slug) continue;
        const act = r.activity_name || r.recipe_name || '';
        if (!out[slug] || mv < out[slug].steps) out[slug] = { steps: mv, activityName: act, row: r };
    }
    return out;
}

// Build the data-attributes the report's Equip path (_equipResult) reads off a
// button: gearset export + the optimized pet/consumable/input/service/location.
// Returns '' when the row has no gearset (then we fall back to activity select).
function _equipAttrs(row) {
    if (!row || !row.gearset_export) return '';
    const mb = _parseMj(row);
    const enc = (v) => (v ? encodeURIComponent(JSON.stringify(v)) : '');
    const loc = (mb.region_location_id != null) ? mb.region_location_id
        : (mb.primary_location ? String(mb.primary_location).toLowerCase().replace(/\s+/g, '_').replace(/'/g, '') : (row.location || ''));
    return ` data-result-id="${_esc(row.id)}"`
        + ` data-gearset-export="${_esc(row.gearset_export)}"`
        + ` data-activity-name="${_esc(row.activity_name || '')}"`
        + ` data-optimized-pet="${enc(mb.optimized_pet)}"`
        + ` data-optimized-consumable="${enc(mb.optimized_consumable)}"`
        + ` data-optimized-input="${enc(mb.optimized_input)}"`
        + ` data-optimized-service-name="${_esc(mb.service_name || '')}"`
        + ` data-optimized-service-location="${_esc(mb.service_location || '')}"`
        + ` data-optimized-location="${_esc(loc)}"`;
}

/**
 * Load (and cache) the report index. Refetches when older than the TTL so a
 * row that showed "Find" picks up the value after a run finishes.
 * @param {boolean} force - bypass the cache
 * @returns {Promise<Object>} the item_slug -> {steps, activityName} index
 */
export function ensureReportIndex(force = false) {
    const fresh = _index && (Date.now() - _indexAt < RESULTS_TTL_MS);
    if (_index && fresh && !force) return Promise.resolve(_index);
    if (_inflight) return _inflight;
    _inflight = fetch('/api/stats-report/results')
        .then((r) => (r.ok ? r.json() : null))
        .then((json) => { _index = _buildIndex(json); _indexAt = Date.now(); _inflight = null; return _index; })
        .catch(() => { _inflight = null; _index = _index || {}; return _index; });
    return _inflight;
}

/**
 * Phase 1 gate: show the section only for materials/consumables that can come
 * from a Fastest Target Item activity (activity drop or item-finding). Craft-
 * and chest-only items are Phase 2; shop/faction/achievement items never show.
 * @param {Object} item - the item object (needs .type)
 * @param {Array} sources - the item's sources array (from getItemSources)
 */
export function showsStepsForYou(item, sources) {
    if (!item) return false;
    const type = String(item.type || '').toLowerCase();
    if (type !== 'material' && type !== 'consumable') return false;
    if (!Array.isArray(sources)) return false;
    return sources.some((s) => s && (s.type === 'activity_drop' || s.type === 'item_finding'));
}

// The quality rows this item should show: Normal always, Fine when it has a
// fine variant. (Crafted-item 6-quality rows are Phase 2.)
function _qualityRows(item) {
    const base = normSlug(item.name);
    const rows = [{ label: 'Normal', slug: base }];
    if (item.has_fine) rows.push({ label: 'Fine', slug: `${base}_(fine)` });
    return rows;
}

// Resolve a report activity name to a clickable activity_drop source id so the
// row can reuse the host's `.source-item` navigation. null when not matchable.
function _activityIdFor(activityName, sources) {
    if (!activityName || !Array.isArray(sources)) return null;
    const want = String(activityName).toLowerCase().trim();
    const hit = sources.find((s) => s && s.type === 'activity_drop'
        && String(s.name || '').toLowerCase().trim() === want);
    return hit ? hit.id : null;
}

// A loading row (dots) for a quality while the report index loads. Rows look
// like any other source row; only the steps chip is quality-colored.
function _loadingRowHtml(q) {
    return `<div class="steps-for-you-row source-item source-item-no-click">
        <div class="source-item-main"><span class="source-name">${q.label}</span>
        <span class="source-badge steps-for-you-badge">${LOADING_DOTS}</span></div></div>`;
}

// A value row for a quality that has a report result. Clicking equips the
// optimizer's gearset (column 2) and selects the activity (column 3) via the
// report's own _equipResult; when the row has no gearset, fall back to the
// host's activity_drop source-item navigation.
function _valueRowHtml(q, top, sources) {
    const color = QUALITY_COLOR[q.label] || 'var(--rarity-common)';
    const steps = Math.ceil(top.steps).toLocaleString();
    const actName = _esc(top.activityName || '');
    const label = `${q.label}${actName ? `: ${actName}` : ''}`;
    // Only the steps chip is quality-colored (like the Activity/Input badges).
    const badge = `<span class="source-badge steps-for-you-badge" style="background:${color};color:#fff">${steps} steps</span>`;
    const equipAttrs = _equipAttrs(top.row);
    if (equipAttrs) {
        return `<div class="steps-for-you-row steps-for-you-equip source-item"${equipAttrs}
            title="Equip this gearset in column 2 and open the activity in column 3">
            <div class="source-item-main"><span class="source-name">${label}</span>${badge}</div></div>`;
    }
    // No gearset -> reuse the activity_drop source-item click (select only).
    const actId = _activityIdFor(top.activityName, sources);
    const clickAttrs = (actId != null)
        ? ` data-source-type="activity_drop" data-source-id="${_esc(actId)}" title="Open this activity in column 3"`
        : '';
    const noClick = (actId != null) ? '' : ' source-item-no-click';
    return `<div class="steps-for-you-row source-item${noClick}"${clickAttrs}>
        <div class="source-item-main"><span class="source-name">${label}</span>${badge}</div></div>`;
}

// Render the whole section for a given index snapshot (null => loading dots).
// Qualities WITH a value each get a row; if ANY quality has no value, they are
// NOT split per quality — a single centered Find button covers the run (one
// run computes Normal + Fine).
function _sectionHtml(item, sources, index) {
    const header = `<div class="source-group-header steps-for-you-header">Steps for you</div>`;
    const qualities = _qualityRows(item);
    if (index == null) {
        return header + qualities.map((q) => _loadingRowHtml(q)).join('');
    }
    let rows = '';
    let anyMissing = false;
    for (const q of qualities) {
        const top = index[q.slug];
        if (top) rows += _valueRowHtml(q, top, sources);
        else anyMissing = true;
    }
    if (anyMissing) {
        rows += `<div class="steps-for-you-find-row">
            <button class="btn-find-best-source steps-for-you-find" data-item-name="${_esc(item.name || '')}"
                title="Run the goals report for this item">Find</button></div>`;
    }
    return header + rows;
}

/**
 * Fill a `.steps-for-you-slot` element with the section: dots first, then the
 * real rows once the report index loads. The host must already own the
 * `.source-item` and `.btn-find-best-source` click handlers.
 * @param {jQuery} $slot - the slot element to fill
 * @param {Object} item - item object (.name, .type, .has_fine)
 * @param {Array} sources - the item's sources array
 */
export function fillStepsForYou($slot, item, sources) {
    if (!$slot || !$slot.length) return;
    $slot.html(_sectionHtml(item, sources, null));  // dots while loading
    ensureReportIndex().then((index) => {
        $slot.html(_sectionHtml(item, sources, index));
    });
}
