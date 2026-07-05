# Voyager Saturn Flyby: Pipeline Architecture, Conventions, and Intentions (Turn 1 State)

This document captures the conventions, intentions, architecture, and updated state of the Voyager Saturn Flyby image processing pipeline after the Turn 1 restructuring. The goal is to provide a complete, reproducible technical reference that enables both human developers and agentic coding assistants to easily discover context, understand pipeline dependencies, and modify the codebase without breaking core assumptions.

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
7. **DAG Enforcement**: Guarantee pipeline integrity by checking predecessors dynamically before executing any stage, with self-healing auto-discovery to sync database state.

---

## 2. Directory & Module Architecture

### 2.1 File Layout
```text
voyager_flyby4/
├── source_files/               # Raw PDS archive volumes (VGISS_6101.tar.gz ... VGISS_6119.tar.gz)
├── data/
│   ├── cache/
│   │   ├── voyager_cache.sqlite # Centralized SQLite state database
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
│   │   ├── stages.py           # [NEW] Stage Definitions, Checkpoint Registry, and Dependency Validators
│   │   ├── pipeline.py         # Concrete stage implementations and execution loops
│   │   └── synthesis.py        # 3D renderer, objectives, and optimizer fitting paths
│   └── tools/                  # Helper CLI utilities and data importers
│       ├── voyager_geometry.py # Coordinates OPUS imports and JPL Horizons vector spline interpolation
│       ├── ingest_bad_image_list.py
│       ├── parse_opus.py
│       └── create_notebook.py
├── tests/                      # pytest test suite
│   ├── conftest.py             # Global test harness fixtures
│   ├── test_stages.py          # [NEW] Tests validation checking and pipeline checkpoints
│   └── ...                     # Other unit tests
├── tasks.py                    # Updated Invoke task runner entrypoint
├── pyproject.toml              # UV / Project dependency configuration
└── turns/
    ├── starting_state/
    │   └── build.md            # Initial state baseline documentation
    └── 1/
        ├── plan.md             # Turn 1 task plan
        └── build_out.md        # [This File] Revised architecture documentation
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
    pipeline.py --> stages.py[src/voyager_flyby/stages.py]
    voyager_geometry.py --> stages.py
    voyager_geometry.py --> cache.py
    stages.py --> cache.py
    cache.py --> schema.py[src/voyager_flyby/schema.py]
    synthesis.py --> config.py
```

---

## 3. Core Development Conventions

### 3.1 Task Execution (`tasks.py`)
All entrypoints are managed by `invoke` tasks. The pipeline is run using:
- `uv run inv <task>`

The main pipeline entrypoints are:
- `uv run inv pipeline-status`: Outputs the execution status of all stages.
- `uv run inv fetch-geometry`: Coordinates ingestion of OPUS and Horizons spacecraft geometry data.
- `uv run inv run-pipeline`: Runs ingestion, quality control, and exports hough-centered frames.
- `uv run inv export --source <source> [--objective <obj>]`: Unified export function supporting hough, cog, temporal, spring, or synthesis overlays.
- `uv run inv make-video --source <source> [--objective <obj>]`: Unified video compiler from exported frame folders.

### 3.2 State Persistence & Checkpoints
Rather than passing in-memory state, **all pipeline state lives in a single database**: `data/cache/voyager_cache.sqlite`.
- Image data is saved as **pickled NumPy arrays** (`data/cache/images/{filename}.pkl`) to avoid costly PVL/VICAR decompression on subsequent steps.
- The pipeline stages are **resumable**. A centralized table, `pipeline_checkpoints`, tracks the completion of each stage.
- Each stage asserts predecessor stages have run successfully before starting.
- Self-healing auto-discovery: If valid database data is already present, `get_pipeline_status` automatically registers checkpoints to prevent forcing redundant computation.

---

## 4. Pipeline Stages & Data Flow

```mermaid
flowchart TD
    subgraph IngestFetch [1. Ingest & Fetch]
        A1[source_files/*.tar.gz] -->|inv ingest| B1[(image_metadata)]
        B1 -->|process_archive| C1[data/cache/images/*.pkl]
        B1 -.->|fetch-geometry| D1[(image_geometry)]
    end

    subgraph QC [2. Quality Control]
        A2[data/saturn_bad_images.json] -->|inv flag-bad-images| B2[(image_analysis.flagged_bad = 1)]
    end

    subgraph Centering [3. Coarse Centering]
        C1 -->|inv cog-centering| B3[(image_analysis.cog_x, cog_y)]
        C1 -->|inv analyze-centering| C3[(image_analysis.saturn_center_x/y/radius)]
    end

    subgraph Registration [4. Temporal Registration]
        C1 -->|inv temporal-registration| B4[(temporal_offsets)]
    end

    subgraph Stabilization [5. Spring Stabilization]
        B4 & B3 -->|inv spring-stabilization| B5[(image_analysis.spring_center_x, spring_center_y)]
    end

    subgraph Synth [6. Analysis-by-Synthesis]
        B5 & C3 -->|inv analyze-by-synthesis| B6[(2D Fit image_analysis.synth_center_x...)]
        B5 & C3 & D1 -->|inv analyze-by-3d-synthesis| C6[(3D Fit image_analysis.synth3d_center_x...)]
    end

    subgraph Export [7. Export & Compile]
        C1 & B6 & C6 -->|inv export --source| B7[data/cache/stage_directories/*.jpg]
        B7 -->|inv make-video --source| C7[saturn_flyby_stage_timestamp.mp4]
    end

    IngestFetch -->|predecessor logic| QC
    QC -->|predecessor logic| Centering
    Centering -->|predecessor logic| Registration
    Registration -->|predecessor logic| Stabilization
    Stabilization -->|predecessor logic| Synth
    Synth -->|predecessor logic| Export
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

### 4.4 Temporal Offset Estimation (`inv temporal-registration`)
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
- Uses `ffmpeg` to stitch the JPG frames into `saturn_flyby_<source>_<timestamp>.mp4`.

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

#### 5.1.6 `pipeline_checkpoints` [NEW]
Persists successful execution status and metadata parameters for each pipeline stage.
- **Primary Key**: `stage_name` (TEXT)
- Columns: `completed_at` (TEXT timestamp), `parameters` (TEXT, JSON stringified parameters), `status` (TEXT, e.g., 'SUCCESS')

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

## 8. Replication & Execution Guide

### 8.1 Environment Setup
```bash
# Sync environment
uv sync
```

### 8.2 Inspecting Pipeline Status
```bash
# Run status checker
uv run inv pipeline-status
```

### 8.3 Executing the Ingestion & Geometry Steps
```bash
# Initialize DB
uv run inv init-db

# Fetch satellite and Horizons trajectory vectors
uv run inv fetch-geometry

# Extract raw labels and VICAR images
uv run inv ingest
```

### 8.4 Running Stabilization & Fitting
```bash
# Exclude bad images
uv run inv flag-bad-images

# Coarse centering
uv run inv analyze-centering
uv run inv cog-centering

# Frame-to-frame template tracking
uv run inv temporal-registration

# Path stabilization
uv run inv spring-stabilization

# 2D Analysis-by-Synthesis
uv run inv analyze-by-synthesis --step=1

# 3D Analysis-by-Synthesis
uv run inv analyze-by-3d-synthesis --step=1
```

### 8.5 Exporting Results & Rendering Videos
```bash
# Export Hough-centered frames
uv run inv export --source hough

# Compile to MP4
uv run inv make-video --source hough --fps=25

# Export Spring-stabilized frames
uv run inv export --source spring

# Compile to MP4
uv run inv make-video --source spring --fps=25
```
