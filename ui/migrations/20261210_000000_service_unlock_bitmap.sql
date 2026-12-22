-- Service-unlock stale detection. Per chests_recipes result row, store the
-- bitmap of services the character could REACH for that recipe when it ran
-- (unlocked + location-accessible + gear-keyword met). The row is flagged
-- stale when that set changes -- a new service becomes reachable via a
-- reputation, level, or gear-keyword unlock (e.g. saw-in-half mill at
-- halfling_rebels 5, or the underwater sawmill with 3 diving-gear pieces).
-- NULL on rows written before this migration and on rows with no service.

-- BYTEA, not BLOB: BLOB is not a Postgres type, so this migration errored on
-- every PG boot and the column was never added (the SQLite->PG dialect shim
-- rewrites functions, not type names). BYTEA is valid on PG and accepted by
-- SQLite's flexible typing, so one file works on both backends.
ALTER TABLE stats_report_results ADD COLUMN service_bitmap BYTEA;
