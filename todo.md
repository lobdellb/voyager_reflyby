# Todo

## Done
- All commands wired into invoke (`tasks.py`)
- Filtering logic consolidated into `filters.py`
- Schema sync moved to `schema.py`; `sync_schema` now bidirectional (drops stale tables/columns)

## Open

- **`lbl_data` column**: `image_metadata.lbl_data` stores the full JSON-encoded PVL label but is never queried. Dead storage. Needs a manual table rebuild to remove from existing databases (sync_schema handles new DBs).
- **`get_images` abstraction**: Still accepts raw SQL strings for `where_clause`, `joins`, `order_by`. Leaky — callers must know the table aliases. Consider named query functions per use case.
- **`image_metadata` mutability**: `pickle_path` is set after ingestion, technically mutating the metadata table. Low priority but worth noting.
- **Centering**: Hough-based centering (stage 2.5) was stripped from the main pipeline. A better centering approach needs to be designed and implemented.
- **Normalization**: `normalization.py` was deleted. Export currently uses simple percentile clipping. A physically motivated normalization approach needs to be rebuilt.
