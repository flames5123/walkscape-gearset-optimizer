/**
 * Wiki link helper.
 *
 * Centralizes the `?usedarkmode=1` query suffix appended to wiki.walkscape.app
 * links so it can be toggled from a single user setting ("Use wiki dark mode"
 * in Settings > Misc. UI Settings). When enabled (the default), wiki links open
 * the wiki in its dark theme; when disabled, the suffix is omitted so the wiki
 * uses its own default theme.
 *
 * The setting is persisted in localStorage under the same key the settings
 * modal reads/writes via loadBoolSetting (default ON: only an explicit 'false'
 * disables it).
 */

const STORAGE_KEY = 'useWikiDarkMode';

/**
 * Whether wiki links should request the wiki's dark mode.
 * Defaults to true (enabled) when the preference has never been set.
 * @returns {boolean}
 */
export function isWikiDarkModeEnabled() {
    try {
        return localStorage.getItem(STORAGE_KEY) !== 'false';
    } catch (_e) {
        // localStorage may throw in privacy modes — default to enabled.
        return true;
    }
}

/**
 * The query-string suffix to append to a wiki URL (between the path and any
 * `#fragment`). Returns `'?usedarkmode=1'` when enabled, otherwise `''`.
 * @returns {string}
 */
export function wikiDarkModeSuffix() {
    return isWikiDarkModeEnabled() ? '?usedarkmode=1' : '';
}

// ── WalkPedia (in-game) links ───────────────────────────────────────────
// https://walkscape.app/game/walkpedia/<type>/<name> opens the game's WalkPedia
// page on a phone with the game. Name rule: lower case, spaces/hyphens to _,
// plain letters, a-z0-9_ only. Crafted items end in _common.

const _craftedNames = new Set();

/** Remember which item names are crafted (called with the catalog items). */
export function registerWalkpediaCatalog(items) {
    for (const it of items || []) {
        if (it && it.name && it.type === 'crafted_item') _craftedNames.add(it.name.toLowerCase());
    }
}

export function walkpediaSlug(name) {
    return String(name || '').normalize('NFKD').replace(/[\u0300-\u036f]/g, '').toLowerCase()
        .replace(/[\s-]+/g, '_').replace(/[^a-z0-9_]/g, '').replace(/_+/g, '_').replace(/^_|_$/g, '');
}

/**
 * @param {string} name game display name (a trailing " (Fine)" is dropped)
 * @param {{type?: string, crafted?: boolean}} [opts] type defaults to 'item';
 *   crafted defaults to a catalog lookup by name.
 */
export function walkpediaUrl(name, opts = {}) {
    const type = opts.type || 'item';
    const base = String(name || '').replace(/\s*\(Fine\)\s*$/i, '');
    let slug = walkpediaSlug(base);
    const crafted = opts.crafted ?? (type === 'item' && _craftedNames.has(base.toLowerCase()));
    if (crafted) slug += '_common';
    return `https://walkscape.app/game/walkpedia/${type}/${slug}`;
}

const _OPEN_IN_SVG = '<svg class="walkpedia-link-icon" viewBox="0 0 24 24" width="12" height="12" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M11 4H7a3 3 0 0 0-3 3v10a3 3 0 0 0 3 3h10a3 3 0 0 0 3-3v-4"/><path d="M14 4h6v6"/><path d="M20 4l-9 9"/></svg>';

/** "WalkPedia ↗" button, styled like the Wiki button. */
export function walkpediaLinkHtml(name, opts = {}) {
    if (!name) return '';
    const url = walkpediaUrl(name, opts);
    return `<a href="${url}" target="_blank" rel="noopener noreferrer" class="wiki-link walkpedia-link" onclick="event.stopPropagation()" title="Open in the WalkScape app">WalkPedia${_OPEN_IN_SVG}</a>`;
}

export default { isWikiDarkModeEnabled, wikiDarkModeSuffix, walkpediaUrl, walkpediaLinkHtml, registerWalkpediaCatalog };
