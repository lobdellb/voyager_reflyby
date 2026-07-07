# Voyager Saturn Flyby: Pipeline Architecture, Conventions, and Intentions (Pared-Down State)

This document captures the conventions, intentions, architecture, and current state of the simplified Voyager Saturn Flyby image processing pipeline after paring down retired features. The goal is to provide a clean, reproducible, and easily understandable codebase reference.

---

## 1. Executive Summary & Core Intentions

The pared-down **Voyager Saturn Flyby Pipeline** focuses on raw data ingestion, quality control, metadata/geometry integration, and raw frame visualization. All heuristic tracking, stabilization, and model-fitting stages have been retired to allow rebuilding the pipeline from clean foundations.

### Core Objectives
1. **Archive Ingestion**: Read tape archive files (`.tar.gz` volumes containing `.IMG` image binaries and `.LBL` text labels) and extract raw image data and PVL metadata.
2. **Quality Control**: Filter out corrupted, empty, or mis-targeted frames using manual lists and sanity thresholds.
3. **Geometry Aggregation**: Import observation geometry from the PDS Ring-Moon Systems Node OPUS database and spacecraft trajectory vectors from JPL Horizons.
4. **Display Export**: Generate contrast-stretched, annotated frames centered at image center, and compile them into a raw video flyby sequence using `ffmpeg`.

---

## 2. Directory & Module Architecture

### 2.1 File Layout
```text
voyager_flyby4/
├── source_files/               # Raw PDS archive volumes (VGISS_6101.tar.gz ... VGISS_6119.tar.gz)
├── data/
│   ├── cache/
│   │   ├── voyager_cache.sqlite # The centralized SQLite state database
│   │   ├── images/             # Pickled NumPy arrays (.pkl), one per successfully ingested image
│   │   └── display_images_centered_normalized/ # Rendered JPG frames for final video compilation
│   ├── saturn_bad_images.json  # Curated list of known corrupt/empty frame filenames
│   ├── voyager_1_trajectory.csv# Spacecraft hourly state vectors (JPL Horizons)
│   ├── images.csv              # Manifest of all PDS product and observation time associations
│   └── image_geometry.csv      # CSV export of OPUS metadata and interpolated trajectory data
├── src/
│   ├── voyager_flyby/          # Core pipeline package
│   │   ├── __init__.py
│   │   ├── config.py           # Tunable hyper-parameters, thresholds, and camera settings
│   │   ├── cache.py            # SQLite database access layer and I/O utility wrappers
│   │   ├── schema.py           # SQLite database table definitions & migration logic
│   │   ├── filters.py          # Centralized SQL WHERE clauses defining frame subsets
│   │   ├── pipeline.py         # Concrete stage implementations and execution loops
│   │   └── stages.py           # Pipeline checkpointing, validation, and dependency rules
│   └── tools/                  # Helper CLI utilities and data importers
│       ├── voyager_geometry.py # Coordinates OPUS imports and JPL Horizons vector spline interpolation
│       └── ingest_bad_image_list.py
├── retired/                    # Archive of retired features (Hough, COG, spring stabilization, 3D/2D synthesis)
│   ├── coarse_centering.md
│   ├── temporal_registration.md
│   ├── spring_stabilization.md
│   └── analysis_by_synthesis.md
├── tests/                      # pytest test suite
├── tasks.py                    # Invoke task runner entrypoint
├── pyproject.toml              # UV / Project dependency configuration
└── turns/
    ├── starting_state/
    │   └── build.md            # Baseline system state and conventions before edits
    └── 1/
        └── build_out.md        # [This File] Simplified pipeline state and conventions after edits
```

### 2.2 Module Dependency Graph

```mermaid
graph TD
    tasks.py[tasks.py] --> pipeline.py[src/voyager_flyby/pipeline.py]
    tasks.py --> voyager_geometry.py[src/tools/voyager_geometry.py]
    pipeline.py --> cache.py[src/voyager_flyby/cache.py]
    pipeline.py --> filters.py[src/voyager_flyby/filters.py]
    pipeline.py --> config.py[src/voyager_flyby/config.py]
    pipeline.py --> stages.py[src/voyager_flyby/stages.py]
    cache.py --> schema.py[src/voyager_flyby/schema.py]
    voyager_geometry.py --> schema.py
    voyager_geometry.py --> cache.py
```

---

## 3. Core Development Conventions

### 3.1 Task Execution (`tasks.py`)
All entrypoints are managed by `invoke` tasks. The pipeline is run using:
- `uv run inv <task>`

The main pipeline tasks are:
- `uv run inv init-db`: Initializes the cache directory and schema.
- `uv run inv ingest`: Reads tape archives, extracts metadata and raw images.
- `uv run inv flag-bad-images`: Flags bad images in the database.
- `uv run inv export`: Exports contrast-stretched, annotated JPG frames.
- `uv run inv make-video`: Compiles the exported frames into an MP4 video sequence.
- `uv run inv fetch-geometry`: Fetches OPUS geometry and Horizons trajectories.
- `uv run inv pipeline-status`: Prints completion status of all pipeline stages.

### 3.2 State Persistence (SQLite + Pickles)
- All metadata and processing states live in: `data/cache/voyager_cache.sqlite`.
- Image pixel data is saved as **pickled NumPy arrays** (`data/cache/images/{filename}.pkl`) to avoid costly decompression on subsequent steps.
- The pipeline stages are **resumable**. Each stage checks the database for completed status via `pipeline_checkpoints` and skips completed stages unless forced.

---

## 4. Pipeline Stages & Data Flow

```mermaid
flowchart TD
    subgraph Ingestion [1. Ingestion]
        A[source_files/*.tar.gz] -->|Pass 1: parse labels| B[(image_metadata)]
        A -->|Pass 2: extract VICAR| C[data/cache/images/*.pkl]
    end

    subgraph QC [2. Quality Control]
        D[data/saturn_bad_images.json] -->|flag-bad-images| E[(image_analysis.flagged_bad = 1)]
    end

    subgraph Geometry [3. External Geometry]
        F[OPUS API] -->|fetch-geometry| G[(image_geometry)]
        H[Horizons API] -->|fetch-geometry| G
    end

    subgraph Export [4. Export & Compile]
        C -->|Contrast Stretch + Center + Annotation| I[data/cache/display_images_centered_normalized/*.jpg]
        I -->|ffmpeg| J[saturn_flyby_*.mp4]
    end

    B -.-> E
    E --> Export
```

### 4.1 Ingestion (`inv ingest`)
Processes each tarball in two passes:
- **Pass 1**: Scans the text label files (`.LBL`), parses the Parameter Value Language (PVL) parameters, and populates `image_metadata`.
- **Pass 2**: Extracts the binary image files (`.IMG`), converts the VICAR format lines into a 2D float NumPy array, and writes a `.pkl` file.

### 4.2 Quality Control (`inv flag-bad-images`)
Reads `data/saturn_bad_images.json` and updates `image_analysis.flagged_bad = 1` for the specified files. This marks them to be ignored by all subsequent computations.

### 4.3 External Geometry (`inv fetch-geometry`)
- Queries the PDS Ring-Moon Systems Node OPUS database and inserts trajectory vectors.
- Queries JPL Horizons for Voyager 1 trajectory state vectors, interpolates them onto local image timestamps, and writes them to `image_geometry`.

### 4.4 Export & Compilation (`inv export` & `inv make-video`)
- Normalizes pixel values via 1st-to-99th percentile clipping.
- Centers frames on the default image midpoint.
- Annotates the frame index and observation time.
- Uses `ffmpeg` to stitch the JPG frames into `saturn_flyby_<timestamp>.mp4`.

---

## 5. Database Schema & Migration Architecture

The schema is defined in `src/voyager_flyby/schema.py` and managed dynamically via `sync_schema()`.

### 5.1 Tables & Columns

#### 5.1.1 `image_metadata`
Stores raw metadata flat-fields parsed from PVL labels. Immutable after ingest.
- **Primary Key**: `img_member` (TEXT, e.g., `"VGISS_6101/DATA/C3252321_GEOMED.IMG"`)
- Key columns: `archive`, `pickle_path`, `is_target`, `instrument_name`, `START_TIME`.
- Flat columns: Flat key-value parameters extracted from the label.

#### 5.1.2 `image_analysis`
Stores processing results, bad image flags, and frame display indices.
- **Primary Key**: `img_member` (TEXT, Foreign Key to `image_metadata.img_member`)
- Columns: `flagged_bad` (BOOL), `display_frame_index` (INTEGER), `version` (INTEGER).

#### 5.1.3 `images`
A clean manifest table mapping products to files.
- **Primary Key**: `image_id` (INTEGER AUTOINCREMENT)
- Columns: `file_path`, `product_id`, `opus_id`, `observation_time_utc`, `instrument`, `filter_name`.

#### 5.1.4 `image_geometry`
Stores SPICE-derived parameters fetched from external databases.
- **Primary Key**: `id` (INTEGER AUTOINCREMENT)
- Columns: `image_id` (INTEGER), `observation_time_utc` (TEXT), `phase_angle_deg`, `observer_ring_elevation_deg`, `spacecraft_distance_km`, `resolution_km_per_px`, `spacecraft_saturn_radius_rs`, etc.

### 5.2 Bidirectional Schema Migrations
The `schema.sync_schema()` utility runs on every database initialization:
1. It queries SQLite system tables for column layouts.
2. It lists obsolete tables in `OBSOLETE_TABLES` (e.g., `temporal_registration`) and drops them automatically.
3. If columns are missing, it adds them via `ALTER TABLE ADD COLUMN`.
4. If a schema change requires dropping columns, it automates a **create-copy-drop-rename** sequence to safely rebuild the table structure.

---
Commit Hash: 4474287c1b54f9a5e5bc1b9614a7447291265e14
