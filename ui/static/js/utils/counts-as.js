// Keywords an equipped item counts as (e.g. Bubble berries counts as all
// three diving gear tiers). Saved gear can predate counts_as_keywords, so
// fall back to the consumable catalog when the field is missing.

function _baseKey(s) {
    return String(s || '')
        .replace(/^generic::item::/, '')
        .replace(/_fine$/, '')
        .replace(/ \(fine\)$/i, '')
        .toLowerCase();
}

let _cacheRef = null;
let _byKey = null;

function _catalogIndex(catalog) {
    if (!catalog) return null;
    if (catalog === _cacheRef && _byKey) return _byKey;
    const map = new Map();
    const bySkill = catalog.categories?.consumables || {};
    for (const list of Object.values(bySkill)) {
        for (const ci of list || []) {
            if (!ci || !(ci.counts_as_keywords || []).length) continue;
            if (ci.id) map.set(_baseKey(ci.id), ci);
            if (ci.name) map.set(_baseKey(ci.name), ci);
        }
    }
    _cacheRef = catalog;
    _byKey = map;
    return map;
}

export function countsAsKeywords(item, catalog) {
    if (!item) return [];
    if (Array.isArray(item.counts_as_keywords) && item.counts_as_keywords.length) {
        return item.counts_as_keywords;
    }
    const idx = _catalogIndex(catalog);
    if (!idx) return [];
    const hit = idx.get(_baseKey(item.itemId || item.id)) || idx.get(_baseKey(item.name));
    return hit ? hit.counts_as_keywords : [];
}

export function effectiveKeywords(item, catalog) {
    if (!item) return [];
    return (item.keywords || []).concat(countsAsKeywords(item, catalog));
}
