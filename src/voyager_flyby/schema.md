# schema.py

This file defines the centralized database schemas and handles schema synchronization for the SQLite database.

## Key Components

- **Schema Dictionaries**: Defines the schema for various tables (`IMAGE_METADATA_COLUMNS`, `IMAGE_ANALYSIS_COLUMNS`, `IMAGE_HISTOGRAMS_COLUMNS`, `QUALITY_BASELINE_COLUMNS`). These dictionaries map column names to their SQLite data types.
- **`TABLES`**: A master dictionary consolidating all individual table schemas.
- **`sync_schema(db_path)`**: A non-destructive utility function that synchronizes the current SQLite database with the defined schemas. It creates any missing tables and appends any missing columns, allowing the schema to evolve over time without breaking existing data.
