# schema.py

Centralized database table definitions and schema migration.

## Tables

- **`image_metadata`**: One row per target image. Populated during ingestion and never modified afterward. Holds the PVL label fields flattened to columns plus `pickle_path`.
- **`image_analysis`**: One row per image. Current columns: `flagged_bad`, `display_frame_index`.

## `sync_schema(db_path)`

Called by `cache.init_cache()` on every `inv init-db`. Fully bidirectional:

- **Drops** tables listed in `OBSOLETE_TABLES` if they exist.
- **Creates** tables in `TABLES` that are missing.
- **Rebuilds** existing tables that have stale columns (columns present in the DB but absent from the definition) via CREATE/INSERT/DROP/RENAME — preserving all data in columns that survive.
- **Adds** columns present in the definition but missing from the live table.

Running `inv init-db` against an existing database is always safe.
