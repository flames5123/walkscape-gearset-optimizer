-- Service-unlock stale detection precompute tables.
--
-- build_services creates these at precompute time too, but only on SQLite:
-- on Postgres the base schema comes from pg_schema.sql / migrations, and the
-- builder's inline CREATEs previously used SQLite-only DDL (AUTOINCREMENT /
-- BLOB) that errored on PG, so the whole service precompute aborted and the
-- tables stayed empty / absent. This creates them with PORTABLE types (plain
-- INTEGER PRIMARY KEY with explicit ids assigned by the builder, BYTEA blobs
-- -- accepted by both PG and SQLite) so the existing testing/prod PG DBs get
-- them without a fresh-DB rebuild. Idempotent (IF NOT EXISTS).

CREATE TABLE IF NOT EXISTS service_ids (
    service_id INTEGER PRIMARY KEY,
    service_name TEXT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS service_applicability (
    service_key TEXT PRIMARY KEY,
    bitmap BYTEA NOT NULL
);

CREATE TABLE IF NOT EXISTS services_requiring_runtime_eval (
    service_id INTEGER PRIMARY KEY
);

CREATE TABLE IF NOT EXISTS service_static_dominators (
    service_id INTEGER PRIMARY KEY,
    dominated_bitmap BYTEA NOT NULL
);
