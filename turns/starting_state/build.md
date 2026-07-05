# Voyager Saturn Flyby: Pipeline Architecture, Conventions, and Intentions

This document captures the conventions, intentions, architecture, and current state of the Voyager Saturn Flyby image processing pipeline. The goal is to provide a complete, reproducible technical reference that enables both human developers and agentic coding assistants to easily discover context, understand pipeline dependencies, and modify the codebase without breaking core assumptions.

---

## 1. Executive Summary & Core Intentions

The **Voyager Saturn Flyby Pipeline** processes raw Voyager 1 Saturn encounter imagery from NASA's Planetary Data System (PDS) archive into a stable, centered, and physically-aligned video sequence. 

### Core Objectives
1. **Archive Ingestion**: Read tape archive files (`.tar.gz` volumes containing `.IMG` image binaries and `.LBL` text labels) and extract raw image data and PVL metadata.
2. **Quality Control**: Filter out corrupted, empty, or mis-targeted frames using manual lists and sanity thresholds.
3. **Coarse Stabilization**: Locate the planet's Center of Gravity (COG) and estimate coarse radius/center parameters.
4. **Temporal Alignment**: Measure frame-to-frame shifts using template cross-correlation, then model spacecraft pointing slews to stabilize the camera path using a spring-mass smoothing analogy.
5. **Physical Parametric Modeling**: Fit an 11-parameter geometric model of Saturn and its rings to the raw data using optimization (Analysis-by-Synthesis). This recovers the physical orientation of the planet, rings, and sun relative to the camera.
6. **High-Quality Export**: Generate contrast-stretched, labeled, and annotated frames, and compile them into a stabilized high-definition video using `ffmpeg`.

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
│   │   └── synthesis.py        # 3D renderer, objectives, and optimizer fitting paths
│   └── tools/                  # Helper CLI utilities and data importers
│       ├── voyager_geometry.py # Coordinates OPUS imports and JPL Horizons vector spline interpolation
│       ├── ingest_bad_image_list.py
│       ├── parse_opus.py
│       └── create_notebook.py
├── tests/                      # pytest test suite
├── tasks.py                    # Invoke task runner entrypoint
├── pyproject.toml              # UV / Project dependency configuration
└── turns/
    └── starting_state/
        └── build.md            # [This File] Baseline system state and conventions
```

### 2.2 Module Dependency Graph

```mermaid
graph TD
    tasks.py[tasks.py] --> pipeline.py[src/voyager_flyby/pipeline.py]
    tasks.py --> voyager_geometry.py[src/tools/voyager_geometry.py]
    pipeline.py --> cache.py[src/voyager_flyby/cache.py]
    pipeline.py --> synthesis.py[src/voyager_flyby/synthesis.py]
    pipeline.py --> filters.py[src/voyager_flyby/filters.py]
    pipeline.py --> config.py[src/voyager_flyby/config.py]
    cache.py --> schema.py[src/voyager_flyby/schema.py]
    synthesis.py --> config.py
    voyager_geometry.py --> schema.py
    voyager_geometry.py --> cache.py
```

---

## 3. Core Development Conventions

### 3.1 Task Execution (`tasks.py`)
All entrypoints are managed by `invoke` tasks. The pipeline is run using:
- `uv run inv <task>`

The main pipeline entrypoint is `uv run inv run-pipeline`, which sequentially triggers `init-db`, `ingest`, `flag-bad-images`, and `export`.

### 3.2 State Persistence (SQLite + Pickles)
Rather than passing in-memory state or writing unstructured text files, **all pipeline state lives in a single database**: `data/cache/voyager_cache.sqlite`.
- Image data is saved as **pickled NumPy arrays** (`data/cache/images/{filename}.pkl`) to avoid costly PVL/VICAR decompression on subsequent steps.
- The pipeline stages are **resumable**. Each stage checks the database for completed rows and skips them unless run with a `--recompute` or `--force` flag.
- Dirty flags (`dirty_synthesis`, `dirty_synthesis_3d`) track intermediate or failed computations, allowing selective re-execution.

### 3.3 DB Connection Management
- The SQLite DB is accessed using standard Python `sqlite3`.
- Row results are returned as `sqlite3.Row` objects, allowing dictionary-like column access.
- **Gotcha**: Currently, functions like `update_synthesis_results` open and close a fresh connection for every write. When writing thousands of rows in parallel, this incurs significant connection overhead.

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

    subgraph Centering [3. Coarse Centering]
        C -->|Intensity Moments| F[image_analysis.cog_x, cog_y]
        C -->|Hough Circle| G[image_analysis.saturn_center_x/y/radius]
    end

    subgraph Registration [4. Temporal Registration]
        C -->|Pairwise ZNCC Template Match| H[(temporal_offsets)]
    end

    subgraph Stabilization [5. Spring Stabilization]
        H & F -->|Accumulated Offsets + Elastic Anchor| I[image_analysis.spring_center_x, spring_center_y]
    end

    subgraph Synth [6. Analysis-by-Synthesis]
        I & G -->|Powell 11D Optimization| J[image_analysis.synth_center_x/y/radius...]
        I & G -->|Decoupled 3D Powell + Phase Correlation| K[image_analysis.synth3d_center_x/y/radius...]
    end

    subgraph Export [7. Export & Compile]
        C & J & K -->|Contrast Stretch + Center + Annotation| L[data/cache/display_images_centered_normalized/*.jpg]
        L -->|ffmpeg| M[saturn_flyby_*.mp4]
    end

    B -.-> E
    E --> F
    E --> G
    F & G --> H
    I --> Synth
```

### 4.1 Ingestion (`inv ingest`)
Processes each tarball in two passes:
- **Pass 1**: Scans the text label files (`.LBL`), parses the Parameter Value Language (PVL) parameters, and populates `image_metadata`.
- **Pass 2**: Extracts the binary image files (`.IMG`), converts the VICAR format lines into a 2D float NumPy array, and writes a `.pkl` file.

### 4.2 Quality Control (`inv flag-bad-images`)
Reads `data/saturn_bad_images.json` and updates `image_analysis.flagged_bad = 1` for the specified files. This marks them to be ignored by all subsequent computations.

### 4.3 Coarse Centering (`inv analyze-centering` / COG)
1. **Center of Gravity (COG)**: Computes the intensity-weighted centroid and the intensity RMS spread (`cog_std`) to localize the planet.
2. **Hough Circles**: Runs a Hough transform (`cv2.HoughCircles`) to locate Saturn's disk. This stage is noisy and primarily used as a secondary fallback for radius priors.

### 4.4 Temporal Offset Estimation (`inv temporal-centering`)
Correlates adjacent frames using Normalised Cross Correlation (`cv2.matchTemplate`).
- Extracts a template ROI around frame $N$'s COG.
- Searches a padded window around frame $N+1$'s COG.
- Stores the relative shift `dx, dy` and discrimination metrics (`score_gap`, `is_best_on_boundary`) in `temporal_offsets`.

### 4.5 Spring Stabilization (`inv spring-stabilization`)
Accumulates relative offsets frame-to-frame while applying a virtual "spring" that pulls the coordinates back to the absolute COG. This prevents accumulation drift and handles isolated tracking dropouts by smoothing out camera pointing adjustments. Writes `spring_center_x/y`.

### 4.6 Analysis-by-Synthesis (`inv analyze-by-synthesis` or `inv analyze-by-3d-synthesis`)
Optimizes a 3D physical model of Saturn and its rings to fit the raw pixels. Two approaches are implemented:
- **Original 2-Pass (2D)**: Grids `(inc, roll)`, fits all 11 parameters, applies a rolling temporal median to smooth the angles, and re-fits center and radius with angles fixed.
- **Decoupled 3D (3D)**: Fixed on OPUS geometry priors. Solves translation using phase correlation of gradient magnitudes, and Powell-optimizes the shape parameters (`R`, `roll`, `azimuth`, and `truncation`).

### 4.7 Export & Compilation (`inv export` & `inv make-video`)
- Normalizes pixel values via 1st-to-99th percentile clipping.
- Centers Saturn at the middle of a padded black canvas based on the best available center estimate.
- Annotates the frame index and observation time.
- Renders optional green (Saturn disk) and cyan (rings) vectors.
- Uses `ffmpeg` to stitch the JPG frames into `saturn_flyby_<timestamp>.mp4`.

---

## 5. Database Schema & Migration Architecture

The schema is defined in `src/voyager_flyby/schema.py` and managed dynamically via `sync_schema()`.

### 5.1 Tables & Columns

#### 5.1.1 `image_metadata`
Stores raw metadata flat-fields parsed from PVL labels. Immutable after ingest.
- **Primary Key**: `img_member` (TEXT, e.g., `"VGISS_6101/DATA/C3252321_GEOMED.IMG"`)
- Key columns: `archive`, `pickle_path`, `is_target`, `instrument_name`, `START_TIME`.
- Flat columns: Flat key-value parameters extracted from the label (e.g., `target_name`, `exposure_duration`, `filter_name`).

#### 5.1.2 `image_analysis`
Stores processing results, bounding boxes, albedos, and centering coordinates.
- **Primary Key**: `img_member` (TEXT, Foreign Key to `image_metadata.img_member`)
- Centering columns: `cog_x`, `cog_y`, `cog_std`, `saturn_center_x`, `saturn_center_y`, `saturn_radius`.
- Spring columns: `spring_center_x`, `spring_center_y`, `spring_radius`.
- 2D Synthesis columns: `synth_center_x`, `synth_center_y`, `synth_radius`, `synth_ring_inclination`, `synth_ring_roll`, `synth_illum_azimuth`, `synth_illum_phase`, `synth_trunc_left/right/top/bottom`.
- 3D Synthesis columns: `synth3d_center_x`, `synth3d_center_y`, `synth3d_radius`, `synth3d_ring_inclination`, `synth3d_ring_roll`, `synth3d_illum_azimuth`, `synth3d_illum_phase`, `synth3d_trunc_left/right/top/bottom`, `score_3d`.
- Control columns: `flagged_bad` (BOOL), `dirty_centering`, `dirty_synthesis`, `dirty_synthesis_3d`, `display_frame_index`.

#### 5.1.3 `temporal_offsets`
Stores frame-to-frame template matching displacement measurements.
- **Primary Key**: `pair_id` (TEXT, formatted as `"{frame_n_id}::{frame_n1_id}"`)
- Foreign Keys: `frame_n_id`, `frame_n1_id`
- Match columns: `dx`, `dy`, `zncc_score`, `second_best_score`, `score_gap`, `is_best_on_boundary`.

#### 5.1.4 `images`
A clean manifest table mapping products to files.
- **Primary Key**: `image_id` (INTEGER AUTOINCREMENT)
- Columns: `file_path`, `product_id`, `opus_id`, `observation_time_utc`, `instrument`, `filter_name`.

#### 5.1.5 `image_geometry`
Stores SPICE-derived parameters fetched from external databases.
- **Primary Key**: `image_id` (INTEGER, Foreign Key to `images.image_id`)
- Trajectory columns: `phase_angle_deg`, `incidence_angle_deg`, `emission_angle_deg`, `observer_ring_elevation_deg`, `solar_ring_elevation_deg`, `ring_pole_position_angle_deg`, `spacecraft_distance_km`, `resolution_km_per_px`.
- Horizons trajectory columns: `spacecraft_saturn_radius_rs`, `spacecraft_saturn_longitude_deg`, `spacecraft_saturn_latitude_deg`.

### 5.2 Bidirectional Schema Migrations
The `schema.sync_schema()` utility runs on every database initialization:
1. It queries SQLite system tables for column layouts.
2. It lists obsolete tables in `OBSOLETE_TABLES` (e.g., `image_histograms`) and drops them.
3. If columns are missing, it adds them via `ALTER TABLE ADD COLUMN`.
4. If a schema change requires dropping columns (which SQLite does not native support cleanly), it automates a **create-copy-drop-rename** sequence to safely rebuild the table structure.

---

## 6. Geometry Priors & External APIs

To avoid solving an under-determined 11-parameter fit on empty backgrounds, the 3D pipeline incorporates external physical geometry constraints.

### 6.1 OPUS API Integration
The tool `src/tools/voyager_geometry.py` queries the PDS Ring-Moon Systems Node OPUS database. 
- Midpoints of min/max values are computed (e.g. `phase_angle_deg` is stored as `(min + max) / 2`).
- **Critical Limitation**: OPUS does not have image-space centering data populated for Voyager ISS (these columns are returned as `"N/A"` or `NULL`). Hence, `ring_center_x_px`, `ring_center_y_px`, and `ring_pole_position_angle_deg` are completely null in the database.
- Consumed columns: `phase_angle_deg` (phase angle prior), `observer_ring_elevation_deg` (inclination prior), and `resolution_km_per_px` (apparent radius prior, computed as $60268 / \text{resolution}$).

### 6.2 JPL Horizons Integration
Hourly spacecraft state vectors are fetched via the JPL Horizons REST API and stored in `data/voyager_1_trajectory.csv`.
- The tool uses a cubic spline (`scipy.interpolate.CubicSpline`) to interpolate these 3D coordinates onto the exact UTC timestamps of local image observations.

---

## 7. The Forward Model & Loss Surface

### 7.1 Geometry Vector Math
The renderer (`render_saturn_model`) models a spherical Saturn body and an outer ring annulus:
- Ring normal vector:
  $$\hat{n}_{\text{ring}} = (\sin(\text{inc})\cos(\text{roll}),\, \sin(\text{inc})\sin(\text{roll}),\, \cos(\text{inc}))$$
- Solar illumination direction:
  $$\hat{L} = (\sin(\text{phase})\cos(\text{azimuth}),\, \sin(\text{phase})\sin(\text{azimuth}),\, -\cos(\text{phase}))$$

### 7.2 Objective Function
The optimizer minimizes:
$$\text{loss} = - \left[ w \cdot \text{ZNCC}(I_{\text{real}}, I_{\text{synth}}) + (1-w) \cdot \text{NGC}(\nabla I_{\text{real}}, \nabla I_{\text{synth}}) \right] + \lambda \cdot \text{Penalty}_{\text{truncation}}$$

- **ZNCC**: Zero-Normalized Cross Correlation, robust to albedo scale.
- **NGC**: Normalized Gradient Correlation, locks the model's limbs to real edges.
- **Truncation Penalty**: Quadratic penalty pulling the soft image boundaries back to the crop box boundaries, preventing the optimizer from shrinking the fit area to zero.

### 7.3 Decoupled 3D Fit (`evaluate_synthesis_fit_3d`)
1. Powell's optimizer proposes shape parameters (`R`, `roll`, `azimuth`, and `truncation`).
2. The model is rendered centered at $(W/2, H/2)$ and its gradient magnitude is computed.
3. **Translation Recovery**: `cv2.phaseCorrelate(synth_grad_mag, real_grad_mag)` determines the exact $(dx, dy)$ translation shift.
4. The model is shifted, evaluated, and the final scalar loss is returned to Powell.

---

## 8. Known Issues, Bugs, and Technical Debt

### 8.1 Critical Algorithmic Bugs

#### Bug 1: Low-Inclination Bounds Mismatch (Issue #19)
In `synthesis.py`, the 3D fit sets bounds of $\pm 5^\circ$ around the inclination prior:
```python
(max(0.0, prior_inc - wiggle), min(np.pi / 2, prior_inc + wiggle))
```
- **The Bug**: For observer elevation values below $-5^\circ$ (which occurs when Voyager transits the ring plane), `prior_inc` (computed as $\pi/2 - \text{elevation}$) becomes greater than $\pi/2 + 5^\circ$. This forces the lower bound to exceed the upper bound, causing `scipy.optimize.minimize` to fail or crash.
- **Fix**: Clamp `prior_inc` to $[0, \pi/2]$ before calculating bounds.

#### Bug 2: Unwrapped Rolling Median for Angles (Issue #14)
When applying rolling medians to angles (`ring_roll` and `illum_azimuth`), values wrapping around $\pm\pi$ generate artificial jumps in the median.
- **Fix**: `np.unwrap` must be applied before median computation, followed by a modulo wrap-back. (Partially mitigated but requires verification on edge cases).

#### Bug 3: Non-Smooth Loss in 3D Path (Issue #8)
`cv2.phaseCorrelate` returns discrete, integer-pixel coordinate peak offsets. Injecting this into the interior loop of the Powell optimizer introduces step discontinuities in the loss surface. The Powell optimizer struggles on this jagged terrain.
- **Mitigation**: Zero-meaning the gradient albedos improves the peak shape, but replacing `phaseCorrelate` with an analytic FFT-based gradient matching algorithm would provide a smoother landscape.

### 8.2 Architectural Technical Debt

#### Debt 1: `lbl_data` Column Overhead (Issue #1)
The JSON PVL column in `image_metadata` is completely unused. It takes up substantial disk space. Dropping it requires a table rebuild.
- **Remedy**: Schedule a one-time migration to remove it from database templates.

#### Debt 2: Leaky SQL in `get_images` (Issue #2)
`cache.get_images` accepts raw SQL query components for `where_clause` and `joins`. Callers are forced to know table internal structures.
- **Remedy**: Abstract this into functional queries like `get_target_images()` and `get_dirty_frames()`.

#### Debt 3: Pytest Suite Poisoning (Issue #10)
Ad-hoc scratch files named `test_*.py` live in the root package directory. When `pytest` runs, it collects these files, which crash because they require the live cache DB and absolute paths.
- **Remedy**: Move scratch scripts to a `scratch/` directory or add `collect_ignore` in `conftest.py`.

---

## 9. Replication & Execution Guide

### 9.1 Environment Setup
```bash
# Verify uv is installed
curl -LsSf https://astral.sh/uv/install.sh | sh

# Install dependencies and sync environment
uv sync
```

### 9.2 Running the Full 2D Pipeline
```bash
# Initialize DB
uv run inv init-db

# Run metadata and image extraction
uv run inv ingest

# Exclude bad frames
uv run inv flag-bad-images

# Center, stretch, and export JPGs
uv run inv export

# Render final MP4
uv run inv make-video
```

### 9.3 Running the 3D Geometry Pipeline
```bash
# Seed the manifest
uv run python src/tools/voyager_geometry.py import-opus

# Interpolate trajectory from JPL Horizons
uv run python src/tools/voyager_geometry.py import-spacecraft-trajectory
uv run python src/tools/voyager_geometry.py interpolate-spacecraft-trajectory

# Run the 3D Synthesis stage
uv run inv analyze-by-3d-synthesis --step=1
```

### 9.4 Debugging Dashboards
To launch interactive visualization panels (using Marimo):
```bash
# Launch 3D interactive debugger
uv run marimo edit src/analysis/synthesis_3d_interactive_debugger.py
```
