/**
 * "Run locally" core-usage (i) tooltip + deep-link.
 *
 * Powers the ⓘ next to the "Run optimization locally" toggle (column-3
 * optimizer, goals report, crafting tree). The popover explains local mode,
 * shows how many of this device's cores it will use at the chosen percentage,
 * and offers a link that opens Settings > Optimization scrolled to the
 * "Percentage of cores to use" dropdown.
 *
 * Mirrors utils/consumable-options-info.js: document-level delegation so the
 * icon works regardless of which surface rendered it. Any element with class
 * `local-cores-info-icon` becomes the anchor; any click on a
 * `local-cores-change-link` (rendered inside the popover) opens the deep-link.
 */
import { showInfoPopover } from '../info-popover.js';

const RUN_LOCAL_BLURB =
    "Runs the optimizer in your browser instead of on the server. On a modern " +
    "phone or computer this is usually faster and reduces server load. Results " +
    "are identical to a server run and are saved to the server when finished.";

function _isTouch() {
    try {
        return ('ontouchstart' in window) || (navigator.maxTouchPoints > 0);
    } catch (_) {
        return false;
    }
}

/** This device's logical core count (same fallback the compute path uses). */
function _cores() {
    return (typeof navigator !== 'undefined' && navigator.hardwareConcurrency) || 4;
}

/** The chosen core percentage: settings modal first, then localStorage, else 50. */
function _pct() {
    let pct = 50;
    try {
        const sm = (typeof window !== 'undefined') ? window.settingsModal : null;
        if (sm && Number.isFinite(sm.localCoresPct)) pct = sm.localCoresPct;
        else {
            const v = parseInt(localStorage.getItem('localCoresPct') || '50', 10);
            if (Number.isFinite(v) && v > 0) pct = v;
        }
    } catch (_) { /* non-fatal */ }
    return Math.min(100, Math.max(1, pct));
}

/** cores × pct, rounded, clamped to [1, cores] — identical to the compute path. */
function _workers(pct, cores) {
    return Math.max(1, Math.min(cores, Math.round(cores * pct / 100)));
}

/** Popover HTML: blurb + "uses X% (N of M cores)" + change link. */
export function getLocalCoresSummaryHtml() {
    const cores = _cores();
    const pct = _pct();
    const used = _workers(pct, cores);
    return `
        <div style="margin-bottom:6px;">${RUN_LOCAL_BLURB}</div>
        <div style="margin-bottom:6px;">Uses <strong>${pct}%</strong> of this device's cores (<strong>${used}</strong> of ${cores}).</div>
        <div style="margin-top:2px;">
            <a href="#" class="local-cores-change-link"
               style="color: var(--accent-color, #4ea1ff); text-decoration: underline; cursor: pointer;">Change cores in settings →</a>
        </div>
    `;
}

/**
 * Open Settings > Optimization scrolled to the "Percentage of cores to use"
 * dropdown. If the modal is already open, just scroll/flash in place.
 */
export function openLocalCoresSettings() {
    const sm = (typeof window !== 'undefined') ? window.settingsModal : null;
    if (!sm) return;
    const scrollToSelect = () => {
        try {
            const root = (sm.$element && sm.$element[0]) || document;
            const sel = root.querySelector('.local-cores-pct-select');
            const target = sel || root.querySelector('.run-local-optimization-checkbox');
            if (target && typeof target.scrollIntoView === 'function') {
                target.scrollIntoView({ behavior: 'smooth', block: 'center' });
            }
            if (sel) {
                try { sel.focus({ preventScroll: true }); } catch (_) { sel.focus(); }
            }
        } catch (_) { /* non-fatal */ }
    };
    if (sm.visible) {
        scrollToSelect();
        return;
    }
    try { sm.activeTab = 'optimization'; } catch (_) { /* non-fatal */ }
    try { sm.show(); } catch (_) { /* non-fatal */ }
    setTimeout(scrollToSelect, 200);
}

let _installed = false;

/** Install document-level delegation once. Safe to call repeatedly. */
export function installLocalCoresInfo() {
    if (_installed || typeof document === 'undefined') return;
    _installed = true;

    document.addEventListener('mouseover', (e) => {
        if (_isTouch()) return;
        const icon = e.target && e.target.closest && e.target.closest('.local-cores-info-icon');
        if (!icon) return;
        showInfoPopover(icon, '', false, 'Run optimization locally', getLocalCoresSummaryHtml());
    });

    document.addEventListener('click', (e) => {
        const link = e.target && e.target.closest && e.target.closest('.local-cores-change-link');
        if (link) {
            e.preventDefault();
            e.stopPropagation();
            openLocalCoresSettings();
            return;
        }
        const icon = e.target && e.target.closest && e.target.closest('.local-cores-info-icon');
        if (icon) {
            e.preventDefault();
            e.stopPropagation();
            showInfoPopover(icon, '', true, 'Run optimization locally', getLocalCoresSummaryHtml());
        }
    });
}

// Self-install on import.
installLocalCoresInfo();

/** The icon markup to drop next to a "Run locally" toggle. */
export const CORE_USAGE_INFO_ICON_HTML =
    '<span class="travel-info-icon local-cores-info-icon" role="button" tabindex="0" ' +
    'aria-label="About running locally and core usage">ⓘ</span>';
