# Voyager Flyby — Claude's Documentation

## What This Does

This is a Python pipeline that processes **raw Voyager 1 Saturn flyby imagery** from NASA's Planetary Data System (PDS) archives into a smooth, centered, contrast-normalized video.

**Inputs:** A set of `.tar.gz` archive volumes (`source_files/VGISS_6101.tar.gz` … `VGISS_6119.tar.gz`) containing thousands of Voyager ISS images in VICAR format with PVL label files.

**Outputs:**
- `data/cache/display_images_centered_normalized/frame_NNNNN.jpg` — processed frames
- `saturn_flyby_normalized_stablized_wa.mp4` — the final video

**The core problem being solved:** Voyager images are raw 8/16-bit sensor arrays stored in an archaic tape format, spread across 19 compressed archives. Saturn's apparent size changes by 30× across the dataset, images have wildly varying contrast, and individual frame jitter makes naive concatenation look terrible. This pipeline extracts the images, finds Saturn in each frame, normalizes contrast to physically meaningful levels, and stabilizes the centering across frames to produce a coherent flyby video.

---

## Pipeline Flowchart

```
[ source_files/*.tar.gz ]
         │
         ▼
 ┌────────────────────────────────────────────────────┐
 │  PHASE 1 — INGESTION  (invoke ingest)              │
 │                                                    │
 │  For each archive:                                 │
 │    Pass 1: Stream LBL files → SQLite metadata      │
 │    Pass 2: Stream IMG files → pickle files on disk │
 └────────────────────────┬───────────────────────────┘
                          │
                          ▼
 ┌────────────────────────────────────────────────────┐
 │  PHASE 2a — FLAG BAD IMAGES                        │
 │  (invoke analyze-flag-bad-images)                  │
 │                                                    │
 │  Read data/saturn_bad_images.json                  │
 │  → SET image_analysis.flagged_bad = 1              │
 └────────────────────────┬───────────────────────────┘
                          │
                          ▼
 ┌────────────────────────────────────────────────────┐
 │  PHASE 2b — CENTERING  (invoke analyze-centering)  │
 │  Stage 2.5: Unconstrained Hough Circle Transform   │
 │  → Writes: saturn_center_x/y, saturn_radius        │
 │                                                    │
 │  Stage 2.6: Constrained Hough (invoke              │
 │             analyze-centering-revised)             │
 │  → Uses radius model R(t) to narrow the search     │
 │  → Writes: revised_saturn_center_x/y/radius        │
 └────────────────────────┬───────────────────────────┘
                          │
              ┌───────────┴───────────┐
              ▼                       ▼
 ┌────────────────────┐   ┌───────────────────────────┐
 │  PHASE 2c          │   │  PHASE 2d                 │
 │  HISTOGRAMS        │   │  NORMALIZATION             │
 │  Stage 2.7         │   │  Stage 2.8                │
 │                    │   │                           │
 │  256-bin hists for │   │  Black point = 98th pct   │
 │  Saturn region and │   │  of background pixels     │
 │  non-Saturn region │   │  White point = 99.5th pct │
 │                    │   │  of Saturn disk pixels    │
 └────────────────────┘   └───────────────────────────┘
              │                       │
              └───────────┬───────────┘
                          ▼
 ┌────────────────────────────────────────────────────┐
 │  PHASE 2e — TEMPORAL STABILIZATION                 │
 │  (invoke analyze-temporal-stabilization)           │
 │                                                    │
 │  Rolling K=3 frame buffer                          │
 │  Phase correlation (phaseCorrelate) vs avg buffer  │
 │  → Writes: temporal_center_x/y, temporal_accepted  │
 └────────────────────────┬───────────────────────────┘
                          │
                          ▼
 ┌────────────────────────────────────────────────────┐
 │  PHASE 3 — EXPORT                                  │
 │  (invoke export-centered-normalized)               │
 │                                                    │
 │  For each frame (sorted by START_TIME):            │
 │    Load pickle → Apply normalization params        │
 │    Expand canvas +1000px each side                 │
 │    Place Saturn at center using temporal coords    │
 │    Save as frame_NNNNN.jpg                         │
 └────────────────────────┬───────────────────────────┘
                          │
                          ▼
 ┌────────────────────────────────────────────────────┐
 │  PHASE 4 — VIDEO  (make_video.sh)                  │
 │                                                    │
 │  ffmpeg -framerate 25 frame_%05d.jpg               │
 │  → saturn_flyby_normalized_stablized_wa.mp4        │
 └────────────────────────────────────────────────────┘
```

---

## Module / Class Diagram

```
tasks.py  (invoke task runner — entry point for all pipeline stages)
  │  imports
  ├─► pipeline.py            Core stage implementations
  │     │  imports
  │     ├─► cache.py         SQLite DB + file cache access layer
  │     ├─► filters.py       Centralized SQL WHERE clauses
  │     ├─► normalization.py Masked linear contrast stretch
  │     └─► flaw_detection.py Quality metrics + flaw classification
  │
  └─► temporal_centering.py  Phase correlation stabilization
        │  imports
        ├─► cache.py
        └─► filters.py

src/analysis/  (standalone Marimo notebooks — not part of the live pipeline)
  ├── analyze_radius.py       Fits radius model, outputs radius_vs_time.png
  ├── evaluate_centering.py   Notebook comparing centering quality methods
  ├── histogram_analysis.py   Notebook visualizing Saturn/BG histograms
  └── quality_analysis.py     Notebook for quality metric distributions

src/tools/
  └── ingest_bad_image_list.py  One-shot script: scans a dir of bad JPGs,
                                 writes data/saturn_bad_images.json

schema.py  (imported by cache.py at init time)
  └── sync_schema()            Additive-only SQLite migrations
```

### Key callables by module

**`tasks.py`**
| Task | Pre-requisite | What it does |
|---|---|---|
| `init_db` | — | `cache.init_cache()` |
| `ingest` | `init_db` | Runs `process_archive()` for each `.tar.gz` |
| `analyze-flag-bad-images` | `ingest` | `pipeline.flag_bad_images()` |
| `analyze-centering` | `analyze-flag-bad-images` | `pipeline.analyze_target_images_centering()` |
| `analyze-centering-revised` | `analyze-centering` | `pipeline.analyze_target_images_centering_revised()` |
| `analyze-histograms` | `analyze-centering-revised` | `pipeline.analyze_target_image_histograms()` |
| `analyze-normalization` | `analyze-centering-revised` | `pipeline.analyze_image_normalization()` |
| `analyze-temporal-stabilization` | `analyze-centering-revised` | `temporal_centering.run_temporal_stabilization_stage()` |
| `analyze-all` | all three above | No-op; forces all analysis stages |
| `export-centered-normalized` | `analyze-all` | `pipeline.export_centered_normalized_images_for_display()` |
| `run-pipeline` | `export-centered-normalized` | Full pipeline in one command |
| `mark-dirty` | `init_db` | `cache.mark_stage_dirty(stage, image?)` |

**`pipeline.py`**
| Function | Description |
|---|---|
| `pass_1_metadata(archive_path)` | Streams LBL files from tar, inserts to `image_metadata` |
| `pass_2_images(archive_path)` | Streams IMG files, pickles numpy arrays to disk |
| `process_archive(archive_path)` | Calls pass_1 then pass_2 |
| `should_skip_ingest(source)` | Returns True if DB has ≥14k rows, all archives present, no missing pickles |
| `analyze_target_images_centering()` | Stage 2.5: unconstrained Hough |
| `analyze_target_images_centering_revised()` | Stage 2.6: radius-model-constrained Hough |
| `analyze_target_image_histograms()` | Stage 2.7: per-region 256-bin histograms |
| `analyze_image_normalization()` | Stage 2.8: black/white point calculation |
| `flag_bad_images()` | Sets `flagged_bad=1` based on JSON list |
| `export_centered_normalized_images_for_display()` | Stage 3.6: the final export |

**`cache.py`**
| Function | Description |
|---|---|
| `init_cache()` | Creates dirs + calls `sync_schema()` |
| `get_images(where, params, joins, order_by, select)` | Generic query; returns `sqlite3.Row` list |
| `record_metadata(...)` | INSERT to `image_metadata` |
| `update_pickle_path(img_member, path)` | UPDATE after pickle written |
| `update_image_analysis_fields(img_member, **kwargs)` | Upsert to `image_analysis` |
| `insert_image_histograms(...)` | INSERT two rows to `image_histograms` |
| `mark_stage_dirty(stage, image?)` | Set `dirty_X = 1` for given stage |
| `save_quality_baseline(data)` / `get_quality_baseline()` | Persist quality calibration |

**`filters.py`** — Named SQL WHERE clause constants:
| Constant | Used for |
|---|---|
| `FILTER_WANTED_IMAGES` | Pass 2: which images to extract from each archive |
| `FILTER_MISSING_PICKLES` | Skip-ingest check |
| `FILTER_UNPROCESSED_CENTERING` | Stage 2.5 work queue |
| `FILTER_UNPROCESSED_REVISED_CENTERING` | Stage 2.6 work queue |
| `FILTER_UNPROCESSED_HISTOGRAMS` | Stage 2.7 work queue |
| `FILTER_UNPROCESSED_NORMALIZATION` | Stage 2.8 work queue |
| `FILTER_TEMPORAL_CENTERING` | Temporal stage work queue |
| `FILTER_ORDERED_TARGET_IMAGES` | Export / final ordered pass |

---

## Database Schema

### `image_metadata`
One row per image file discovered in the archives.

| Column | Type | Notes |
|---|---|---|
| `img_member` | TEXT UNIQUE | Path inside the tar, e.g. `VGISS_6101/DATA/C3252321_GEOMED.IMG` |
| `archive` | TEXT | Filename of the `.tar.gz` |
| `pickle_path` | TEXT | Path to the `.pkl` file on disk (NULL until extracted) |
| `is_target` | BOOL | True = Saturn + ISS instrument |
| `instrument_name` | TEXT | e.g. `ISSNA` (Narrow Angle), `ISSWA` (Wide Angle) |
| `START_TIME` | TEXT | ISO 8601 observation timestamp |
| *(~40 more PVL fields)* | TEXT | Flattened from PVL label, e.g. `image_lines`, `exposure_duration` |

### `image_analysis`
One row per image (upserted by each analysis stage).

| Column | Type | Notes |
|---|---|---|
| `saturn_center_x/y` | REAL | Stage 2.5 result; -1 if not detected |
| `saturn_radius` | REAL | Stage 2.5 result |
| `revised_saturn_center_x/y` | REAL | Stage 2.6 result (radius-constrained) |
| `revised_saturn_radius` | REAL | Stage 2.6 result |
| `norm_black_point` | REAL | 98th pct of background pixels |
| `norm_white_point` | REAL | 99.5th pct of Saturn disk pixels |
| `temporal_center_x/y` | REAL | Phase-correlation refined center |
| `temporal_accepted` | INT | 1 if the shift was within bounds and score > 0.01 |
| `flagged_bad` | INT | 1 = manually excluded |
| `dirty_centering` | INT | 1 = needs re-run of stage 2.5 |
| `dirty_centering_revised` | INT | 1 = needs re-run of stage 2.6 |
| `dirty_histograms` | INT | 1 = needs re-run of stage 2.7 |
| `dirty_normalization` | INT | 1 = needs re-run of stage 2.8 |
| `dirty_temporal_stabilization` | INT | 1 = needs re-run of temporal stage |
| `quality_label` | TEXT | `"good"` or `"bad"` |
| `quality_*` | REAL | Various flaw-detection metrics |

### `image_histograms`
Two rows per image (one `region='saturn'`, one `region='not_saturn'`).

| Column | Type | Notes |
|---|---|---|
| `img_member` | TEXT | FK to `image_metadata` |
| `region` | TEXT | `'saturn'` or `'not_saturn'` |
| `histogram` | JSON | 256-element list of bin counts |
| `is_saturn_detected` | BOOL | Whether Saturn was found in this frame |

### `quality_baseline`
Single row (replaced each time quality calibration runs). Stores the baseline statistics computed from known-good frames.

---

## The Dirty Flag Cascade

When stage N updates a result, it marks downstream stages dirty so they know to re-run with the new input:

```
Stage 2.5 (centering) completes
  → dirty_centering = 0
  → dirty_centering_revised = 1  ← stage 2.6 needs re-run
  → dirty_histograms = 1         ← stage 2.7 needs re-run
  → dirty_normalization = 1      ← stage 2.8 needs re-run
  → dirty_temporal_stabilization = 1

Stage 2.6 (revised centering) completes
  → dirty_centering_revised = 0
  → dirty_histograms = 1
  → dirty_normalization = 1
  → dirty_temporal_stabilization = 1

Stages 2.7, 2.8, temporal: clear their own dirty flag only
```

To force a re-run of a stage for all images:
```bash
uv run inv mark-dirty --stage analyze-centering-revised
```

---

## Radius Model

Saturn's apparent size grows as Voyager approaches, peaks at closest approach, then shrinks. Stage 2.6 uses a fitted model to constrain the Hough Circle search to a ±50px window around the predicted radius, dramatically reducing false detections.

**Model:** `R(t) = A / sqrt((t - t0)² + B) + C`

**Fitted parameters** (hardcoded in `pipeline.py:514`):
```
A  = 6032.80
t0 = 81.48 days since 1980-08-23
B  = 24.86
C  = -6.59
```

The Wide Angle Camera has a ~8.2× shorter focal length than the Narrow Angle Camera, so the predicted radius is divided by `0.0037 / 0.0004496 ≈ 8.23` for WAC images.

---

## Camera Selection Logic (`TARGET_FILTER_SQL` in `filters.py`)

The Voyager 1 Saturn flyby used two ISS cameras:
- **Narrow Angle Camera (NAC):** 1500mm focal length — used for most of the approach and departure
- **Wide Angle Camera (WAC):** 200mm focal length — used during closest approach when Saturn fills the NAC frame

The filter switches to WAC images during the closest-approach window:
```
1980-10-20 to 1980-12-01 → Wide Angle Camera only
Before 1980-10-20         → Narrow Angle Camera only
After 1980-12-01          → Narrow Angle Camera only
```

VGISS_5102 is explicitly excluded from ingest (likely a different flyby or problematic archive).

---

## Normalization Algorithm (`normalization.py`)

Each frame is normalized using physically motivated reference regions:

1. **Background mask:** pixels at distance ≥ 2.0× Saturn's radius → deep space
2. **Saturn mask:** pixels at distance ≤ 0.85× Saturn's radius → Saturn's disk
3. **Black point:** 98th percentile of background pixel values (space is black; we clip the tail)
4. **White point:** 99.5th percentile of Saturn disk pixels (the bright limb sets the ceiling)
5. **Stretch:** `pixel_out = clip((pixel_in - black_point) / (white_point - black_point), 0, 1) × 255`

This gives a stable, physically anchored contrast regardless of how the automatic gain control varied frame-to-frame.

---

## Temporal Stabilization Algorithm (`temporal_centering.py`)

The Hough Circle Transform gives a noisy center estimate (~1–5px jitter per frame). Phase correlation refines this using image content rather than geometric detection.

**Algorithm:**
1. Extract a crop of width `6 × r` centered on the Hough-detected center
2. Build a soft mask tapering from 1.2× to 2.0× the Saturn radius (attenuates the background)
3. Apply Hanning window × soft mask, normalize by median/robust-range
4. Weighted average of the K=3 most recent accepted frames → reference crop
5. `cv2.phaseCorrelate(reference, current_crop)` → shift (dx, dy) and confidence score
6. Accept if: `sqrt(dx² + dy²) ≤ 1000px` AND `score > 0.01`
7. If accepted: `temporal_center = hough_center + shift`
8. Append to rolling buffer (max K=3)

Diagnostics saved to `data/temporal_diagnostics/trajectory_plot.png` and `temporal_trajectory.json`.

---

## Analysis Notebooks (`src/analysis/`)

These are **Marimo** interactive notebooks, not part of the automated pipeline. Run with:
```bash
uv run marimo run src/analysis/<notebook>.py
# or for editing:
uv run marimo edit src/analysis/<notebook>.py
```

| Notebook | Purpose |
|---|---|
| `analyze_radius.py` | Script (not Marimo): fits the radius model, generates `radius_vs_time.png` |
| `evaluate_centering.py` | Plots radius error and position std-dev comparing raw/revised/temporal centering |
| `histogram_analysis.py` | Visualizes average Saturn vs background pixel histograms |
| `quality_analysis.py` | Distributions of quality metrics, good vs bad frame comparison |

---

## How to Run

### Full pipeline (from scratch):
```bash
uv run inv run-pipeline
```

### Individual stages:
```bash
uv run inv init-db
uv run inv ingest
uv run inv analyze-flag-bad-images
uv run inv analyze-centering
uv run inv analyze-centering-revised
uv run inv analyze-histograms
uv run inv analyze-normalization
uv run inv analyze-temporal-stabilization
uv run inv export-centered-normalized
bash make_video.sh
```

### Force re-analysis of a stage:
```bash
# Mark all images dirty for a specific stage
uv run inv mark-dirty --stage analyze-centering-revised

# Mark one image dirty
uv run inv mark-dirty --stage analyze-normalization --image "VGISS_6105/DATA/C3252321_GEOMED.IMG"
```

### Tests:
```bash
uv run inv test
# or
uv run pytest tests/
```

---

## File Layout

```
voyager_flyby4/
├── source_files/           Raw .tar.gz PDS archives (VGISS_6101 … VGISS_6119)
├── data/
│   ├── cache/
│   │   ├── voyager_cache.sqlite      The SQLite database
│   │   ├── images/                   Pickled numpy arrays (.pkl), one per image
│   │   └── display_images_centered_normalized/  Final JPG frames for ffmpeg
│   ├── saturn_bad_images.json        Manually curated bad image list
│   └── temporal_diagnostics/         Diagnostic plots from temporal stabilization
├── src/
│   ├── voyager_flyby/
│   │   ├── pipeline.py
│   │   ├── cache.py
│   │   ├── schema.py
│   │   ├── filters.py
│   │   ├── normalization.py
│   │   ├── temporal_centering.py
│   │   └── flaw_detection.py
│   ├── analysis/                     Marimo analysis notebooks
│   └── tools/                        One-shot utility scripts
├── tests/                            pytest tests
├── tasks.py                          Invoke task definitions
├── make_video.sh                     ffmpeg rendering script
└── pyproject.toml
```

---

## Known Issues / TODOs (from todo.md)

- Filtering logic is duplicated in some places — goal is to consolidate all image filtering into `filters.py` (partially done)
- Schema updates are defined inline with application code — could be better organized
- Business logic for "which images to use" is not fully centralized
- `image_metadata` is currently modified after ingestion (goal: make it immutable after ingestion phase)
- Ingestion / analysis / image-gen phases could be more cleanly split
- Some data in DB tables could be versioned with default = latest
- Consider putting all commands in invoke (partially done)

---

## Dependencies

| Package | Role |
|---|---|
| `pvl` | Parse PVL (Parameter Value Language) label files |
| `rms-vicar` | Read Voyager VICAR image format |
| `numpy` | Array math throughout |
| `pillow` | PNG/JPG export |
| `opencv-python` | Hough circles, Gaussian blur, phase correlation |
| `scipy` | `curve_fit` for radius model |
| `matplotlib` | Diagnostic plots |
| `tqdm` | Progress bars |
| `marimo` | Interactive analysis notebooks |
| `pandas` | Used in analysis notebooks |
| `invoke` | Task runner (`tasks.py`) |
