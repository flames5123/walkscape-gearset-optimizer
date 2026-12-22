-- Add fastest_craft_results.base_service_bitmap on EXISTING Postgres DBs.
-- 7775d3f9d added this column only to the SQLite init ALTER loop and to the
-- CREATE TABLE statements, so existing Postgres DBs never got it and the
-- service-unlock read path (get_fastest_craft_results / the FC detector pass)
-- raised UndefinedColumn, 500ing /api/stats-report/stale-check and blanking
-- every "what to optimize" pill. TEXT = hex-encoded reachable-service bitmap,
-- matching the SQLite column. One statement per file so a benign already-exists
-- on one backend never aborts the other's add.
ALTER TABLE fastest_craft_results ADD COLUMN base_service_bitmap TEXT;
