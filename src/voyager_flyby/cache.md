# cache.py

SQLite access layer for the Voyager pipeline. All database reads and writes go through this module.

## Key Functions

- **`init_cache()`**: Creates `data/cache/images/` and `data/cache/`, then calls `sync_schema` to create or migrate the database.
- **`get_db_connection()`**: Returns a `sqlite3.Connection` with `row_factory = sqlite3.Row` set.
- **`get_images(where_clause, params, joins, order_by, select)`**: Generic query over `image_metadata m LEFT JOIN image_analysis a`. Defaults to `_DEFAULT_SELECT` — an explicit column list that avoids silent name collisions between the two tables.
- **`record_metadata(...)`**: Inserts a row into `image_metadata`, including all flattened PVL fields that match the schema.
- **`is_metadata_processed(img_member)`**: Returns True if the image is already in `image_metadata`.
- **`update_pickle_path(img_member, path)`**: Sets `pickle_path` on an `image_metadata` row after extraction.
- **`update_image_analysis_fields(img_member, **kwargs)`**: Generic upsert into `image_analysis` for any column set.
- **`update_flagged_bad_images(filenames)`**: Bulk upsert setting `flagged_bad=1` for images matching the given filenames.
- **`get_processed_images_count()`**: Returns the total row count of `image_metadata`.
- **`get_unique_archives()`**: Returns the set of distinct archive names in `image_metadata`.
- **`mark_stage_dirty(stage, image?)`**: Sets `dirty_centering=1` for all images (or one image) for the `analyze-centering` stage.
