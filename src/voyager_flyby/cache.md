# cache.py

This module manages the caching layer and database interactions for the Voyager image processing pipeline. It acts as an abstraction over SQLite to provide structured data persistence.

## Key Features

- **Database Initialization & Connection**: Sets up the SQLite database and directory structure using `init_cache` and provides connections via `get_db_connection`.
- **Metadata Management**: Handles fetching and inserting metadata records from PDS `.lbl` files using `record_metadata`, effectively converting flat or hierarchical PVL data to SQLite entries.
- **State Tracking**: Uses a collection of helper functions (e.g., `is_metadata_processed`, `get_wanted_images`, `has_missing_pickles`) to track the progress of files through the ingestion and analysis stages.
- **Image Analysis Updates**: Provides `upsert` style functions to store results from various processing stages, such as finding Saturn's center (`update_image_analysis`, `update_revised_image_analysis`), generating histograms (`insert_image_histograms`), contrast normalization (`update_normalization_parameters`), quality metrics (`update_quality_metrics`), and temporal stabilization (`update_temporal_centering`).
- **Data Retrieval**: Supplies various getters (e.g., `get_ordered_target_images`, `get_unprocessed_centering_images`) to feed different stages of the pipeline with images meeting specific criteria, controlled heavily by the `TARGET_FILTER_SQL` query constraint.
