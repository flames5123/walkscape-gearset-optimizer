/**
 * Trade-off (Pareto) curve panel for the recipe optimizer.
 *
 * data = { a: {label, maximize}, b: {label, maximize},
 *          points: [{a, b, weight, current?}] }
 * Points come sorted best-A first. The chart puts "better" up and right
 * no matter which way each goal is scored.
 */

const W = 300;
const H = 170;
const PAD_L = 14;
const PAD_R = 14;
const PAD_T = 12;
const PAD_B = 22;

function esc(s) {
    return String(s ?? '').replace(/[&<>"']/g, c => ({
        '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
    }[c]));
}

export function formatParetoValue(v) {
    if (typeof v !== 'number' || !Number.isFinite(v)) return '—';
    const a = Math.abs(v);
    if (a >= 1000) return Math.round(v).toLocaleString();
    if (a >= 100) return v.toFixed(0);
    if (a >= 10) return v.toFixed(1);
    if (a >= 1) return v.toFixed(2);
    return v.toPrecision(3);
}

/** 0..1 position where 1 is the better end. */
export function paretoAxisPos(v, lo, hi, maximize) {
    const span = hi - lo;
    const t = span > 0 ? (v - lo) / span : 0.5;
    return maximize ? t : 1 - t;
}

export function paretoChartCoords(data) {
    const pts = data.points || [];
    const as = pts.map(p => p.a);
    const bs = pts.map(p => p.b);
    const aLo = Math.min(...as), aHi = Math.max(...as);
    const bLo = Math.min(...bs), bHi = Math.max(...bs);
    const iw = W - PAD_L - PAD_R;
    const ih = H - PAD_T - PAD_B;
    return pts.map(p => ({
        x: PAD_L + paretoAxisPos(p.a, aLo, aHi, !!data.a.maximize) * iw,
        y: PAD_T + (1 - paretoAxisPos(p.b, bLo, bHi, !!data.b.maximize)) * ih,
    }));
}

export function renderParetoPanelHtml(data, selected = null) {
    const pts = data.points || [];
    if (!pts.length) return '';
    const xy = paretoChartCoords(data);
    const line = xy.map(c => `${c.x.toFixed(1)},${c.y.toFixed(1)}`).join(' ');
    const dots = xy.map((c, i) => {
        const p = pts[i];
        const on = selected === i;
        const fill = on ? 'var(--accent-primary, #6f8fb8)' : (p.current ? '#DBA463' : 'var(--text-secondary, #aaa)');
        return `<g class="pareto-dot" data-pareto-idx="${i}" style="cursor:pointer">
            <circle cx="${c.x.toFixed(1)}" cy="${c.y.toFixed(1)}" r="11" fill="transparent"></circle>
            <circle cx="${c.x.toFixed(1)}" cy="${c.y.toFixed(1)}" r="${on ? 6 : 4.5}" fill="${fill}"></circle>
            <text x="${c.x.toFixed(1)}" y="${(c.y - 8).toFixed(1)}" font-size="9" text-anchor="middle" fill="var(--text-secondary, #aaa)">${i + 1}</text>
        </g>`;
    }).join('');
    const aLabel = esc(data.a.label);
    const bLabel = esc(data.b.label);
    const rows = pts.map((p, i) => {
        const on = selected === i;
        return `<div class="pareto-row" data-pareto-idx="${i}" role="button" tabindex="0"
            style="display:flex;gap:8px;align-items:center;padding:4px 6px;border-radius:4px;cursor:pointer;${on ? 'background:var(--bg-hover);' : ''}">
            <span style="min-width:1.6em;color:var(--text-muted)">${i + 1}${p.current ? '★' : ''}</span>
            <span style="flex:1">${formatParetoValue(p.a)}</span>
            <span style="flex:1">${formatParetoValue(p.b)}</span>
            <span style="color:var(--accent-primary)">Equip</span>
        </div>`;
    }).join('');
    return `
        <div class="pareto-panel" style="margin-top:var(--spacing-sm,8px);padding:var(--spacing-sm,8px);border:1px solid var(--border-color);border-radius:6px;background:var(--bg-secondary)">
            <div style="font-weight:600;margin-bottom:4px">Trade-off curve</div>
            <svg viewBox="0 0 ${W} ${H}" width="100%" style="display:block;max-width:420px" role="img" aria-label="Trade-off between ${aLabel} and ${bLabel}">
                <line x1="${PAD_L}" y1="${H - PAD_B}" x2="${W - PAD_R}" y2="${H - PAD_B}" stroke="var(--border-color,#555)"></line>
                <line x1="${PAD_L}" y1="${PAD_T}" x2="${PAD_L}" y2="${H - PAD_B}" stroke="var(--border-color,#555)"></line>
                <text x="${W - PAD_R}" y="${H - 6}" font-size="10" text-anchor="end" fill="var(--text-secondary,#aaa)">${aLabel} →</text>
                <text x="${PAD_L + 4}" y="${PAD_T + 2}" font-size="10" fill="var(--text-secondary,#aaa)">↑ ${bLabel}</text>
                <polyline points="${line}" fill="none" stroke="var(--text-muted,#777)" stroke-dasharray="3 3"></polyline>
                ${dots}
            </svg>
            <div style="font-size:var(--font-size-sm,12px);color:var(--text-muted);margin:2px 0 4px">Up and right is better. ★ = your normal result. Tap a point to equip it.</div>
            <div style="display:flex;gap:8px;padding:0 6px;font-size:var(--font-size-sm,12px);color:var(--text-muted)">
                <span style="min-width:1.6em">#</span>
                <span style="flex:1">${aLabel}</span>
                <span style="flex:1">${bLabel}</span>
                <span style="visibility:hidden">Equip</span>
            </div>
            ${rows}
        </div>`;
}
