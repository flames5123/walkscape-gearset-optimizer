-- Migration: admin console list performance indexes.
--
-- Prod (Postgres) gets these from pg_schema.sql on startup; this file keeps the
-- SQLite (dev/local) schema in parity so a pg_schema.sql regenerate (which reads
-- indexes out of sqlite_master) re-emits them.
--
-- sessions list  : ORDER BY last_updated DESC LIMIT 20 (was full scan + sort).
-- bug-report list: ORDER BY timestamp DESC, reviewed filter, and the batched
--                  snapshot_session_uuid IN(...) "debug session" lookup.

CREATE INDEX IF NOT EXISTS idx_sessions_last_updated ON sessions(last_updated DESC);
CREATE INDEX IF NOT EXISTS idx_bug_reports_timestamp ON bug_reports(timestamp DESC);
CREATE INDEX IF NOT EXISTS idx_bug_reports_reviewed ON bug_reports(reviewed);
CREATE INDEX IF NOT EXISTS idx_bug_reports_snapshot ON bug_reports(snapshot_session_uuid);
