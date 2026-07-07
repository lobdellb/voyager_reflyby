# voyager_flyby package

Core implementation of the Voyager flyby image processing pipeline.

## Files

- **`pipeline.py`**: Stage implementations — ingestion (pass 1 & 2), bad image flagging, and export.
- **`cache.py`**: SQLite access layer. All DB reads and writes go through here.
- **`schema.py`**: Table definitions and `sync_schema`, which creates, migrates, and cleans up the database schema on each `inv init-db`.
- **`filters.py`**: Named SQL WHERE clause constants used as work queues for each pipeline stage.
- **`config.py`**: All tunable parameters — padding, annotation flags, ingestion thresholds.
- **`__init__.py`**: Package initialization; defines `__version__`.
