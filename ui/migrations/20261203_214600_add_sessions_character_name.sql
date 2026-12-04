-- Migration: denormalized sessions.character_name for the admin sessions list.
--
-- Lets the list filter/search on a plain indexed column instead of json-casting
-- every row's full character_config blob (that cast was the slow list load and
-- the 10s+ search). Prod (Postgres) gets the column + backfill + index from
-- pg_schema.sql on startup; this keeps SQLite (dev/local) in parity.
--
-- On a fresh dev DB the column is created inline in _init_db_with_conn, so this
-- ALTER hits "duplicate column" and the migration runner records it as a benign
-- no-op.

ALTER TABLE sessions ADD COLUMN character_name TEXT;
UPDATE sessions SET character_name = json_extract(character_config, '$.name')
    WHERE character_name IS NULL AND character_config IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_sessions_character_name ON sessions(character_name);
