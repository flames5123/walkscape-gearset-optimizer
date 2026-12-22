-- Fastest Craft per-ROUTE results storage.
--
-- One row per distinct way to make an item: every producing recipe AND every
-- gather route. A material that several skills can make (e.g. Ectoplasm via
-- Cook / Smelt / Cut / Weave) stores each route's own solved subtree +
-- steps/craft, not just the winner. The report renders the is_selected route
-- and lists the rest in a steps/craft-sorted dropdown; each route carries its
-- own scope/bitmap so a gear change for one route's skill marks only that route
-- is_stale (shows a reoptimize badge). Columns mirror fastest_craft_results so
-- any route renders/opens exactly like the winner cell.
--
-- Also created inline in database.py::_init_db_with_conn via the same
-- idempotent DDL, so it exists for in-memory/test DBs that don't run this
-- migration file. This file is the authoritative registration.

CREATE TABLE IF NOT EXISTS fastest_craft_routes (
    session_uuid TEXT NOT NULL,
    item_ref TEXT NOT NULL,
    variant TEXT NOT NULL,                -- 'normal' | 'fine'
    quality TEXT NOT NULL,                -- Normal..Eternal
    route_key TEXT NOT NULL,              -- stable id, e.g. 'recipe:Smelt into ectoplasm'
    route_type TEXT,                      -- 'recipe' | 'activity' | 'chest' | ...
    source_id TEXT,                       -- recipe/activity name
    skill TEXT,                           -- skill that makes it (display + stale scoping)
    label TEXT,                           -- dropdown label
    steps_per_craft REAL,                 -- sort key; shown on the dropdown row
    is_selected INTEGER NOT NULL DEFAULT 0,
    is_stale INTEGER NOT NULL DEFAULT 0,  -- a losing-skill gear change flagged this route
    base_gearset_export TEXT,
    with_banked_steps REAL,
    root_self_steps REAL,
    child_quantities_json TEXT,
    material_offsets_json TEXT,
    needed_owned_counts_json TEXT,
    subtree_scope_keys_json TEXT,
    base_dominance_bitmap TEXT,
    base_scope_json TEXT,
    node_services_json TEXT,
    slot_alternatives_json TEXT,
    extra_scopes_id INTEGER,
    base_service_bitmap TEXT,
    optimization_version INTEGER DEFAULT 1,
    last_computed_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (session_uuid, item_ref, variant, quality, route_key)
);
