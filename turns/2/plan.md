# Implementation Plan - Turn 2: Pipeline Core & Stage Rebuild

This plan outlines the fresh rebuild of the Voyager Saturn Flyby image-processing pipeline. The goal is to build a robust, resumable, and easy-to-debug SQLite-backed pipeline running stages from raw PVL/VICAR ingest to CoG centering and basic video export, accompanied by Marimo diagnostic notebooks and standard tests.

## User Review Required

> [!IMPORTANT]
> **Blank Slate Assumption**: Since this is a fresh restart, we will create all directories (`src/voyager_flyby`, `src/analysis`, `tests`, `output`) and files from scratch.
> 
> **No Parallelism**: In alignment with guiding principles, the pipeline will process images sequentially without any cross-stage or intra-stage threading/multiprocessing.

## Open Questions

> [!WARNING]
> **OPUS API Endpoint Resolution**: We plan to query the PDS Ring-Moon Systems Node metadata API. The standard endpoint layout is:
> `https://tools.pds-rings.seti.org/opus/api/metadata/[product_id].json`
> If OPUS identifies products using a different schema (e.g. Ring Observation ID), we will fall back to search queries by filename:
> `https://tools.pds-rings.seti.org/opus/api/metadata.json?primaryfilespec=*[product_id]*`
> We will verify the API response format during the first execution and map keys accordingly.
> 
> **JPL Horizons Vector Format**: We will fetch from `https://ssd-api.jpl.nasa.gov/horizons.api` using `EPHEM_TYPE='VECTORS'`. The returned raw text will be parsed for lines containing `X, Y, Z` and `VX, VY, VZ` values between the standard `$$SOE` and `$$EOE` markers.
> 
> **VICAR Decoding Details**: We assume the `.IMG` files in `source_files/` are standard VICAR files (typically 8-bit unsigned bytes representing 1000x1000 pixels). Our decoder in [vicar.py](file:///home/lobdellb/repos/voyager_flyby4_2_gemini/src/voyager_flyby/io/vicar.py) will dynamically read `FORMAT`, `NL`, `NS`, and `NBB` (line prefix bytes) from the VICAR header to remain robust.

---

## Proposed Changes

### Component 1: Project Setup & Config

#### [NEW] [pyproject.toml](file:///home/lobdellb/repos/voyager_flyby4_2_gemini/pyproject.toml)
Configure dependencies for the project using `uv` standards:
- Python version `>=3.12`.
- Main dependencies: `numpy`, `pillow`, `requests`, `marimo`, `invoke`.
- Dev/Test dependencies: `pytest`, `pytest-cov`, `ruff`.
- `tool.ruff` configurations for styling and formatting.

#### [NEW] [config.py](file:///home/lobdellb/repos/voyager_flyby4_2_gemini/src/voyager_flyby/config.py)
Expose all runtime variables as standard Python variables:
- Paths: `DB_PATH`, `IMAGES_DIR`, `EXTERNAL_DIR`, `SOURCE_FILES_DIR`, `SATURN_BAD_IMAGES_JSON`.
- Instrument constants: `INSTRUMENT_NA`, `INSTRUMENT_WA`.
- Normalizer thresholds and border margins.
- Horizons Cadence and Target/Center IDs.
- Camera switch datetime envelopes.
- Export details and Pillow annotation configurations (colors, fonts).

---

### Component 2: DB & Pipeline Infrastructure

#### [NEW] [db.py](file:///home/lobdellb/repos/voyager_flyby4_2_gemini/src/voyager_flyby/db.py)
Provide core SQLite connections and table schema initializations:
- Connection setup with UTC datetime adapters and `detect_types=sqlite3.PARSE_DECLTYPES` so database timestamps are read as UTC-aware Python `datetime.datetime` objects.
- Creation of tables if they do not exist:
  - `pipeline_state`
  - `image_metadata`
  - `opus_geometry`
  - `horizons_state`
  - `histogram_norm`
  - `image_cog`
- Helper functions:
  - `is_stage_completed(conn, stage, product_id)`
  - `mark_stage_completed(conn, stage, product_id)`
  - `clear_pipeline_state(conn, stage, product_id)`
- Horizons linear interpolation helper:
  - `horizons_state_at(conn, t) -> (state | None, reason | None)` interpolating coordinates and velocities.

#### [NEW] [pipeline.py](file:///home/lobdellb/repos/voyager_flyby4_2_gemini/src/voyager_flyby/pipeline.py)
Define base classes and dirty-tracking mechanics:
- `Stage` abstract base class with standard `name`, `depends_on`, and `run(conn)` interface.
- Graph traversal engine for `mark-dirty` cascading:
  - Form the stage dependency graph:
    - `ingest` -> `[]`
    - `qc` -> `['ingest']`
    - `opus` -> `['ingest']`
    - `horizons` -> `['ingest']`
    - `normalize` -> `['ingest', 'qc']`
    - `cog` -> `['ingest', 'qc']`
  - Walk the graph in reverse to find all downstream stages that transitively depend on a dirtied stage and clear their pipeline states.

---

### Component 3: IO Parsers

#### [NEW] [pvl.py](file:///home/lobdellb/repos/voyager_flyby4_2_gemini/src/voyager_flyby/io/pvl.py)
A lightweight parameter value language text label parser:
- Reads Voyager `.LBL` stream/text.
- Parses basic parameter assignments `KEY = VALUE`.
- Handles objects/groups blocks (`OBJECT = NAME` and `END_OBJECT = NAME`) recursively into nested dictionaries.
- Parses datetimes (e.g. `YYYY-MM-DDTHH:MM:SS.SSSZ`), numeric integers/floats (stripping trailing unit tags like `<SEC>`), and strings.

#### [NEW] [vicar.py](file:///home/lobdellb/repos/voyager_flyby4_2_gemini/src/voyager_flyby/io/vicar.py)
A binary VICAR image decoder:
- Reads the initial bytes of a `.IMG` file to parse the header length (`LBLSIZE`).
- Reads the complete ASCII header and extracts metadata: `FORMAT` (e.g., `'BYTE'`), `NL` (lines), `NS` (samples), `NBB` (line prefix bytes).
- Seeks to `LBLSIZE` and decodes the raster grid line-by-line (skipping `NBB` bytes per line).
- Casts to `float32`, asserts shape is `(1000, 1000)`, and returns the array.

---

### Component 4: Pipeline Stages

#### [NEW] [ingest.py](file:///home/lobdellb/repos/voyager_flyby4_2_gemini/src/voyager_flyby/stages/ingest.py)
Processes input archives in two passes:
- **Pass 1**: Stream `.LBL` files from `source_files/*.tar.gz`. Filter for GEOMED narrow/wide ISS products, and upsert records into `image_metadata`.
- **Pass 2**: Extract and decode VICAR image data for ingested records. Assert shape `(1000, 1000)` and `float32`. Save as pickled arrays under `data/cache/images/{product_id}.pkl` and write to `pipeline_state` in the same transaction.
- If a pickle file is missing on disk, treat the product as pending even if marked complete in the DB.

#### [NEW] [qc.py](file:///home/lobdellb/repos/voyager_flyby4_2_gemini/src/voyager_flyby/stages/qc.py)
Performs basic quality control:
- Reads bad product list from `data/inputs/saturn_bad_images.json`.
- Populates `image_metadata` with:
  - `is_hand_flagged_bad = 1` if `product_id` matches.
  - `is_saturn_target = 1` if `target_name == "SATURN"`.
  - `is_used = 1` if it is not bad and targeting Saturn.

#### [NEW] [opus.py](file:///home/lobdellb/repos/voyager_flyby4_2_gemini/src/voyager_flyby/stages/opus.py)
Downloads and loads OPUS external geometry:
- Fetch step: downloads the JSON response from OPUS for each `is_used = 1` product and stores it under `data/external/opus/{product_id}.json`.
- Parse step: extracts geometry values (phase angle, spacecraft latitude/longitude, ring intercept distance) and stores them in `opus_geometry`.

#### [NEW] [horizons.py](file:///home/lobdellb/repos/voyager_flyby4_2_gemini/src/voyager_flyby/stages/horizons.py)
Downloads and loads JPL Horizons vectors:
- Fetch step: Queries the JPL Horizons REST API for state vectors of Voyager 1 relative to Saturn barycenter at 10-minute cadence padded by 1 day. Saves output to `data/external/horizons/state.txt`.
- Parse step: Parses vector table between `$$SOE` and `$$EOE`, loads entries into `horizons_state`.
- Performs coverage checks for any image times falling outside the fetched range.

#### [NEW] [normalize.py](file:///home/lobdellb/repos/voyager_flyby4_2_gemini/src/voyager_flyby/stages/normalize.py)
Computes image normalization thresholds:
- Loads float32 images for `is_used = 1` products.
- Masks out border pixels (`[20:980, 20:980]`).
- Computes `p01` and `p99` percentiles and stores them in `histogram_norm`.

#### [NEW] [cog.py](file:///home/lobdellb/repos/voyager_flyby4_2_gemini/src/voyager_flyby/stages/cog.py)
Calculates image center-of-gravity (CoG) parameters:
- Local-rescales each image to `[0.0, 1.0]` using its local ROI-derived `p01`/`p99`.
- Computes intensity-weighted centroid (`cog_row`, `cog_col`), weighted RMS radius (`cog_spread_px`), and minimum distance to the edge (`cog_edge_dist_px`) over the full frame. Stores results in `image_cog`.

---

### Component 5: Exporting & Tasks

#### [NEW] [export.py](file:///home/lobdellb/repos/voyager_flyby4_2_gemini/src/voyager_flyby/export.py)
Untracked basic export script:
- Selects `is_used = 1` frames, applying a temporal filter for instrument selection (Wide-Angle only during closest approach envelope, Narrow-Angle otherwise).
- Normalizes and casts to uint8.
- Pastes each frame in the center of a black 2000x2000 canvas.
- Optionally draws frame numbers, timestamps, and product ID annotations.
- Saves frames sequentially and invokes `ffmpeg` to stitch them into `video.mp4` under `output/export_basic_{timestamp}/`.

#### [NEW] [tasks.py](file:///home/lobdellb/repos/voyager_flyby4_2_gemini/tasks.py)
The CLI task runner replacing the Makefile:
- Define tasks: `ingest`, `qc`, `opus`, `horizons`, `normalize`, `cog`, `run-all`, `export`, `mark-dirty`, `status`.
- Automatically chain tasks using standard dependency wrappers (e.g. `qc` triggering `ingest`).
- Notebook invocation tasks: `notebook-ingest`, `notebook-qc`, `notebook-opus`, `notebook-horizons`, `notebook-normalize`, `notebook-cog` to launch individual Marimo files.

---

### Component 6: Diagnostic Notebooks

#### [NEW] [notebook_ingest.py](file:///home/lobdellb/repos/voyager_flyby4_2_gemini/src/analysis/notebook_ingest.py)
#### [NEW] [notebook_qc.py](file:///home/lobdellb/repos/voyager_flyby4_2_gemini/src/analysis/notebook_qc.py)
#### [NEW] [notebook_opus.py](file:///home/lobdellb/repos/voyager_flyby4_2_gemini/src/analysis/notebook_opus.py)
#### [NEW] [notebook_horizons.py](file:///home/lobdellb/repos/voyager_flyby4_2_gemini/src/analysis/notebook_horizons.py)
#### [NEW] [notebook_normalize.py](file:///home/lobdellb/repos/voyager_flyby4_2_gemini/src/analysis/notebook_normalize.py)
#### [NEW] [notebook_cog.py](file:///home/lobdellb/repos/voyager_flyby4_2_gemini/src/analysis/notebook_cog.py)
Individual Marimo diagnostic notebooks rendering charts, timelines, grids of processed/excluded frames, trajectories, and overlays as specified in the stage diagnostics instructions.

---

## Verification Plan

### Automated Tests
We will write comprehensive pytest tests inside the `tests/` directory:
- [test_io.py](file:///home/lobdellb/repos/voyager_flyby4_2_gemini/tests/test_io.py): Test the PVL and VICAR parsers against synthetic label and byte fragments.
- [test_pipeline.py](file:///home/lobdellb/repos/voyager_flyby4_2_gemini/tests/test_pipeline.py): Test resumability, graph dependency, dirty cascades, and database configurations using in-memory databases.
- [test_stages.py](file:///home/lobdellb/repos/voyager_flyby4_2_gemini/tests/test_stages.py): Test individual stages (Ingest, QC, Normalize, CoG) with mock images, mock bad lists, and mock external API responses.

To run:
```bash
uv run pytest
```

### Manual Verification
- Launch Marimo notebooks:
  ```bash
  uv run inv notebook-ingest
  ```
- Run the basic export recipe:
  ```bash
  uv run inv export --name basic --annotate
  ```
- Manually inspect the generated frames and output video under the `output/` directory.
