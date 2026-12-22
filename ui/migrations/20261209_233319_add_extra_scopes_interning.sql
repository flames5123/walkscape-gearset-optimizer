-- Migration: extra-scope interning for the tool-slot staleness check.
--
-- Adds stats_report_extra_scopes: one row per distinct optimize-time
-- extra-scope tuple (currently just character_level). stats_report_results and
-- fastest_craft_results each get a small extra_scopes_id pointing here, so the
-- hot result tables carry a 2-byte id, not the level. detect_stale_scopes joins
-- this table, reads the stored level, and flags a row stale when
-- tool_slots_for_level(stored) != tool_slots_for_level(current).
--
-- The two ADD COLUMNs are no-ops on a DB that already has the column (fresh PG
-- gets it from pg_schema.sql); the migration runner records a duplicate-column
-- error as a benign no-op. AUTOINCREMENT is translated to IDENTITY by the PG
-- dialect shim.

CREATE TABLE IF NOT EXISTS stats_report_extra_scopes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    character_level INTEGER NOT NULL,
    UNIQUE (character_level)
);

ALTER TABLE stats_report_results ADD COLUMN extra_scopes_id INTEGER;
ALTER TABLE fastest_craft_results ADD COLUMN extra_scopes_id INTEGER;
