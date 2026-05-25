# Voyager Flyby — Claude's Documentation

*Last updated: 2026-05-24, reflecting commits through d8a1e12.*

## What This Does

This is a Python pipeline that processes **raw Voyager 1 Saturn flyby imagery** from NASA's Planetary Data System (PDS) archives into a smooth, centered, contrast-normalized video.

**Inputs:** A set of `.tar.gz` archive volumes (`source_files/VGISS_6101.tar.gz` … `VGISS_6119.tar.gz`) containing thousands of Voyager ISS images in VICAR format with PVL label files.

**Outputs:**
- `data/cache/display_images_centered_normalized/frame_NNNNN.jpg` — processed frames
- `saturn_flyby_<timestamp>.mp4` — the final video (via `inv make-video`)

**The core problem being solved:** Voyager images are raw 8/16-bit sensor arrays stored in an archaic tape format, spread across 19 compressed archives. Saturn's apparent size changes by 30× across the dataset, images have wildly varying contrast, and individual frame jitter makes naive concatenation look terrible. This pipeline extracts the images, finds Saturn in each frame, normalizes contrast to physically meaningful levels, and stabilizes the centering across frames to produce a coherent flyby video.

---

## Pipeline Flowchart

```
[ source_files/*.tar.gz ]
         │
         ▼
 ┌────────────────────────────────────────────────────┐
 │  PHASE 1 — INGESTION  (inv ingest)                 │
 │                                                    │
 │  For each archive:                                 │
 │    Pass 1: Stream LBL files → SQLite metadata      │
 │    Pass 2: Stream IMG files → pickle files on disk │
 └────────────────────────┬───────────────────────────┘
                          │
                          ▼
 ┌────────────────────────────────────────────────────┐
 │  FLAG BAD IMAGES  (inv analyze-flag-bad-images)    │
 │  Read data/saturn_bad_images.json                  │
 │  → SET image_analysis.flagged_bad = 1              │
 └────────────────────────┬───────────────────────────┘
                          │
                          ▼
 ┌────────────────────────────────────────────────────┐
 │  STAGE 2.6 — CENTERING  (inv analyze-centering-   │
 │                           revised)                 │
 │  Radius-model-constrained Hough Circle Transform   │
 │  → Writes: revised_saturn_center_x/y/radius        │
 └────────────────────────┬───────────────────────────┘
 
   [inv analyze-centering — MANUAL / OFF-PIPELINE]
   Unconstrained Hough, run only when re-fitting the
   radius model. See: Radius Model Derivation section.
                          │
        ┌─────────────────┼──────────────────┐
        ▼                 ▼                  ▼
 ┌────────────┐  ┌─────────────────┐  ┌──────────────────────────────┐
 │ STAGE 2.7  │  │  STAGE 2.8      │  │  STAGE — TEMPORAL STAB.      │
 │ HISTOGRAMS │  │  NORMALIZATION  │  │  (inv analyze-temporal-       │
 │            │  │                 │  │   stabilization)              │
 │ 256-bin    │  │  Black point =  │  │                              │
 │ hists per  │  │  98th pct of    │  │  Rolling K=3 frame buffer    │
 │ region     │  │  background     │  │  Phase correlation           │
 │            │  │  White point =  │  │  → temporal_center_x/y       │
 │            │  │  99.5th pct of  │  │  → temporal_accepted         │
 │            │  │  Saturn disk    │  │                              │
 └────────────┘  └─────────────────┘  └──────────────┬───────────────┘
                                                      │
                                                      ▼
                                       ┌──────────────────────────────┐
                                       │  STAGE 2.9 — TEMPORAL NORM.  │
                                       │  (inv analyze-temporal-       │
                                       │   normalization)              │
                                       │                              │
                                       │  Re-run normalization using  │
                                       │  temporal_center_x/y for     │
                                       │  accepted frames             │
                                       │  → temporal_norm_black/      │
                                       │    white_point               │
                                       └──────────────┬───────────────┘
                                                      │
        └─────────────────┬──────────────────┘
                          ▼
 ┌────────────────────────────────────────────────────┐
 │  PHASE 3 — EXPORT  (inv export-centered-normalized)│
 │                                                    │
 │  For each frame (sorted by START_TIME):            │
 │    Skip if output file already exists (resumable)  │
 │    Load pickle → Apply normalization params        │
 │    Prefer temporal_norm params when available      │
 │    Expand canvas by EXPORT_PADDING_PX each side    │
 │    Place Saturn at center using temporal coords    │
 │    Optionally annotate frame number / date         │
 │    Save as frame_NNNNN.jpg                         │
 └────────────────────────┬───────────────────────────┘
                          │
                          ▼
 ┌────────────────────────────────────────────────────┐
 │  PHASE 4 — VIDEO  (inv make-video)                 │
 │                                                    │
 │  ffmpeg -framerate 25 frame_%05d.jpg               │
 │  → saturn_flyby_<timestamp>.mp4                    │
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
  │     └─► config.py        All tunable parameters and constants
  │
  ├─► temporal_centering.py  Phase correlation stabilization
  │     │  imports
  │     ├─► cache.py
  │     ├─► filters.py
  │     └─► config.py
  │
  └─► (directly) cache.py for mark_dirty, init_db

normalization.py  imports  config.py
flaw_detection.py imports  config.py   (module exists; not wired into tasks.py)

src/analysis/  (standalone Marimo notebooks — not part of the live pipeline)
  ├── analyze_radius.py       Fits radius model, outputs radius_vs_time.png
  ├── evaluate_centering.py   Notebook comparing centering quality; imports TARGET_FILTER_SQL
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
| `init-db` | — | `cache.init_cache()` |
| `ingest` | `init-db` | Runs `process_archive()` for each `.tar.gz` |
| `analyze-flag-bad-images` | `ingest` | `pipeline.flag_bad_images()` |
| `analyze-centering` | `analyze-flag-bad-images` | `pipeline.analyze_target_images_centering()` — **manual only**, not in main pipeline; used to collect data for radius model fitting |
| `analyze-centering-revised` | `analyze-flag-bad-images` | `pipeline.analyze_target_images_centering_revised()` |
| `analyze-histograms` | `analyze-centering-revised` | `pipeline.analyze_target_image_histograms()` |
| `analyze-normalization` | `analyze-centering-revised` | `pipeline.analyze_image_normalization()` |
| `analyze-temporal-stabilization` | `analyze-centering-revised` | `temporal_centering.run_temporal_stabilization_stage()` |
| `analyze-temporal-normalization` | `analyze-temporal-stabilization` | `pipeline.analyze_image_normalization_temporal()` |
| `analyze-all` | histograms + normalization + temporal-stab + temporal-norm | No-op; forces all analysis stages |
| `export-centered-normalized` | `analyze-all` | `pipeline.export_centered_normalized_images_for_display()` |
| `run-pipeline` | `export-centered-normalized` | Full pipeline in one command |
| `mark-dirty` | `init-db` | `cache.mark_stage_dirty(stage, image?)` |
| `make-video` | — | ffmpeg to mp4 with timestamped filename |

**`pipeline.py`**
| Function | Description |
|---|---|
| `pass_1_metadata(archive_path)` | Streams LBL files from tar, inserts to `image_metadata` |
| `pass_2_images(archive_path)` | Streams IMG files, pickles numpy arrays to disk |
| `process_archive(archive_path)` | Calls pass_1 then pass_2 |
| `should_skip_ingest(source)` | Returns True if DB has ≥`config.INGESTION_MIN_DB_SIZE` rows, all archives present, no missing pickles |
| `analyze_target_images_centering()` | Stage 2.5: unconstrained Hough |
| `analyze_target_images_centering_revised()` | Stage 2.6: radius-model-constrained Hough |
| `analyze_target_image_histograms()` | Stage 2.7: per-region 256-bin histograms |
| `analyze_image_normalization()` | Stage 2.8: black/white point from revised Hough center |
| `analyze_image_normalization_temporal()` | Stage 2.9: black/white point from temporal center |
| `flag_bad_images()` | Sets `flagged_bad=1` based on JSON list |
| `export_centered_normalized_images_for_display()` | Stage 3.6: the final export (resumable) |

**`cache.py`**
| Function | Description |
|---|---|
| `init_cache()` | Creates dirs + calls `sync_schema()` |
| `get_images(where, params, joins, order_by, select)` | Generic query; returns `sqlite3.Row` list; defaults to `_DEFAULT_SELECT` to avoid column collisions |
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
| `FILTER_TEMPORAL_CENTERING` | Temporal stabilization work queue |
| `FILTER_UNPROCESSED_TEMPORAL_NORMALIZATION` | Stage 2.9 work queue (temporal_accepted=1, no temporal norm yet) |
| `FILTER_ORDERED_TARGET_IMAGES` | Export / final ordered pass |

**`config.py`** — All tunable parameters in one place:
| Section | Constants |
|---|---|
| General | `ANNOTATE_IMAGE_NUMBER`, `ANNOTATE_IMAGE_DATE`, `ANNOTATE_TEXT_COLOR/POSITION`, `ANNOTATE_DATE_POSITION`, `EXPORT_PADDING_PX`, `INGESTION_MIN_DB_SIZE` |
| Temporal stabilization | `TEMPORAL_ROLLING_BUFFER_SIZE`, `TEMPORAL_CROP_WIDTH_FACTOR`, `TEMPORAL_MASK_INNER/OUTER_FACTOR`, `TEMPORAL_MAX_SHIFT_PX`, `TEMPORAL_MIN_SCORE` |
| Hough (stage 2.5) | `HOUGH_DP`, `HOUGH_MIN_DIST`, `HOUGH_PARAM1/2`, `HOUGH_MIN/MAX_RADIUS` |
| Hough (stage 2.6) | `HOUGH_REVISED_*`, `HOUGH_REVISED_RADIUS_PADDING` |
| Radius model | `RADIUS_MODEL_A/B/C`, `RADIUS_MODEL_T0_DAYS`, `RADIUS_MODEL_BASELINE_DATE` |
| Camera | `CAMERA_WIDE_ANGLE_SCALE`, `CAMERA_NARROW_ANGLE_SCALE` |
| Normalization | `NORM_SATURN_INNER_FACTOR`, `NORM_BG_OUTER_FACTOR`, `NORM_BLACK/WHITE_PERCENTILE`, `NORM_INVALID_VALUE`, `NORM_MIN_SPAN` |
| Flaw detection | `FLAW_K_SENSITIVE`, `FLAW_K_STRICT`, `FLAW_MASK_SCALE`, `FLAW_HIGH/LOW_CLIP`, `FLAW_BRIGHT` |

---

## Database Schema

### `image_metadata`
One row per image file discovered in the archives. Immutable after ingestion.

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
| `revised_saturn_center_x/y` | REAL | Stage 2.6 result (radius-constrained Hough) |
| `revised_saturn_radius` | REAL | Stage 2.6 result |
| `norm_black_point` | REAL | Stage 2.8: 98th pct of background pixels |
| `norm_white_point` | REAL | Stage 2.8: 99.5th pct of Saturn disk pixels |
| `temporal_center_x/y` | REAL | Phase-correlation refined center |
| `temporal_accepted` | INT | 1 if shift was within bounds and score > threshold |
| `temporal_norm_black_point` | REAL | Stage 2.9: normalization re-run at temporal center |
| `temporal_norm_white_point` | REAL | Stage 2.9: normalization re-run at temporal center |
| `flagged_bad` | INT | 1 = manually excluded |
| `dirty_centering` | INT | 1 = needs re-run of stage 2.5 |
| `dirty_centering_revised` | INT | 1 = needs re-run of stage 2.6 |
| `dirty_histograms` | INT | 1 = needs re-run of stage 2.7 |
| `dirty_normalization` | INT | 1 = needs re-run of stage 2.8 |
| `dirty_temporal_stabilization` | INT | 1 = needs re-run of temporal stage |
| `dirty_temporal_normalization` | INT | 1 = needs re-run of stage 2.9 |
| `quality_label` | TEXT | `"good"` or `"bad"` (from flaw_detection.py; not wired to tasks) |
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
Single row (replaced each time quality calibration runs). Stores baseline statistics from known-good frames. Currently written to by `cache.save_quality_baseline()` but no invoke task triggers it.

---

## The Dirty Flag Cascade

When stage N updates a result, it marks downstream stages dirty so they know to re-run:

```
Stage 2.5 (centering) completes
  → dirty_centering = 0
  → dirty_centering_revised = 1
  → dirty_histograms = 1
  → dirty_normalization = 1
  → dirty_temporal_stabilization = 1

Stage 2.6 (revised centering) completes
  → dirty_centering_revised = 0
  → dirty_histograms = 1
  → dirty_normalization = 1
  → dirty_temporal_stabilization = 1

Stages 2.7, 2.8: clear their own dirty flag only

Temporal stabilization completes (accepted)
  → dirty_temporal_stabilization = 0
  → dirty_temporal_normalization = 1   ← triggers stage 2.9

Stage 2.9 (temporal normalization) completes
  → dirty_temporal_normalization = 0
```

To force a re-run of a stage for all images:
```bash
uv run inv mark-dirty --stage analyze-centering-revised
```

**Important:** Temporal stabilization does not support partial re-runs. The rolling buffer is built sequentially from images in the current batch only — non-dirty images do not contribute. Always mark the entire stage dirty before re-running:
```bash
uv run inv mark-dirty --stage analyze-temporal-stabilization
```

---

## Radius Model

Saturn's apparent size grows as Voyager approaches, peaks at closest approach, then shrinks. Stage 2.6 uses a fitted model to constrain the Hough Circle search to a ±`HOUGH_REVISED_RADIUS_PADDING` px window around the predicted radius.

**Model:** `R(t) = A / sqrt((t - t0)² + B) + C`

**Parameters** (in `config.py`):
```
RADIUS_MODEL_A              = 6032.80
RADIUS_MODEL_T0_DAYS        = 81.48   (days since RADIUS_MODEL_BASELINE_DATE)
RADIUS_MODEL_B              = 24.86
RADIUS_MODEL_C              = -6.59
RADIUS_MODEL_BASELINE_DATE  = 1980-08-23 UTC
```

These were fit by running `src/analysis/analyze_radius.py` against the stage 2.5 results and then manually copied to `config.py`. If the model is re-fit, update these constants.

The Wide Angle Camera has a shorter focal length than the Narrow Angle Camera. The predicted radius is divided by `CAMERA_WIDE_ANGLE_SCALE / CAMERA_NARROW_ANGLE_SCALE` (~8.23×) for WAC images.

---

## Radius Model Derivation — How We Got Here and How to Redo It

### Why constrained Hough?

An unconstrained Hough Circle Transform with `minRadius=20, maxRadius=600` is unreliable on Voyager
images. The images contain scan-line artifacts, cosmic ray hits, rings, and moons — all of which
can produce false circle detections. Without a tight radius window, the algorithm frequently picks
the wrong circle. The solution is to predict how large Saturn *should* appear in each frame based
on the known geometry of the flyby, then restrict the search to a narrow band around that prediction.

### The model

Saturn's apparent radius in pixels follows a hyperbolic approach curve:

```
R(t) = A / sqrt((t - t0)² + B) + C
```

where `t` is days since a reference date. This is derived from the inverse-square relationship
between distance and apparent size: as the spacecraft approaches closest approach at `t0`, the
radius rises sharply, then falls symmetrically on departure.

### How the current parameters were derived

1. **Stage 2.5** (unconstrained Hough) was run across the full dataset. This produced rough but
   mostly correct radius measurements in `image_analysis.saturn_radius`, stored alongside the
   timestamps from `image_metadata.START_TIME`.

2. **`src/analysis/analyze_radius.py`** was run to fit the model. It:
   - Queries `saturn_radius` vs `start_time` for Narrow Angle Camera images only
     (WAC images appear much smaller and would skew the fit)
   - Applies a linear upper-envelope filter to exclude outlier detections (false circles
     detected as larger than expected)
   - Excludes the closest-approach window (1980-11-03 to 1980-11-23) where the unconstrained
     Hough is least reliable and where Saturn fills or exceeds the frame
   - Fits the model using `scipy.optimize.curve_fit` with the hyperbolic form above
   - Prints the fitted parameters and saves `radius_vs_time.png`

3. The printed parameters were manually copied into `config.py`:
   ```python
   RADIUS_MODEL_A             = 6032.80
   RADIUS_MODEL_T0_DAYS       = 81.48
   RADIUS_MODEL_B             = 24.86
   RADIUS_MODEL_C             = -6.59
   RADIUS_MODEL_BASELINE_DATE = datetime(1980, 8, 23, tzinfo=timezone.utc)
   ```

4. **Stage 2.6** uses these constants to compute a predicted radius per frame and constrains
   the Hough search to `predicted_r ± HOUGH_REVISED_RADIUS_PADDING` (default ±50px).

### WAC scaling

The Wide Angle Camera focal length (200mm) vs Narrow Angle Camera (1500mm) gives a linear scale
ratio of `200/1500 ≈ 0.133`. This is encoded in `config.py` as:
```python
CAMERA_WIDE_ANGLE_SCALE  = 0.0037      # WAC pixel angular size (radians)
CAMERA_NARROW_ANGLE_SCALE = 0.0004496  # NAC pixel angular size (radians)
```
The radius model is fit on NAC images, so the predicted radius is divided by
`CAMERA_WIDE_ANGLE_SCALE / CAMERA_NARROW_ANGLE_SCALE` (~8.23×) for WAC frames.

### How to re-derive the model (e.g. after changing the dataset or improving detections)

**Step 1 — Collect fresh unconstrained radius data**

Stage 2.5 is no longer part of the main pipeline, but can still be run manually:
```bash
uv run inv analyze-centering
```
This runs the unconstrained Hough Transform and populates `image_analysis.saturn_center_x/y`
and `saturn_radius`. It will only process images where `dirty_centering = 1` or
`saturn_center_x IS NULL`. If you need to re-run everything from scratch:
```bash
uv run inv mark-dirty --stage analyze-centering
uv run inv analyze-centering
```

**Step 2 — Fit the model**

```bash
uv run python src/analysis/analyze_radius.py
```
This prints the fitted parameters to stdout and saves `radius_vs_time.png`. Example output:
```
Fitted Model: R(t) = A / sqrt((t - t0)^2 + B) + C
Parameters:
  A  = 6032.80
  t0 = 81.48 (days since 1980-08-23)
  B  = 24.86
  C  = -6.59
```
Inspect `radius_vs_time.png` to sanity-check the fit:
- The red fitted curve should follow the bulk of the blue observed points
- Gray excluded points (above the linear envelope or in the closest-approach window) should
  look like genuine outliers, not good detections
- The peak of the curve should align with the closest-approach date (~1980-11-12)

**Step 3 — Update `config.py`**

Copy the printed parameters into `src/voyager_flyby/config.py`:
```python
RADIUS_MODEL_A             = <new A>
RADIUS_MODEL_T0_DAYS       = <new t0>
RADIUS_MODEL_B             = <new B>
RADIUS_MODEL_C             = <new C>
RADIUS_MODEL_BASELINE_DATE = datetime(<year>, <month>, <day>, tzinfo=timezone.utc)
```
Note: `t0_days` is relative to `RADIUS_MODEL_BASELINE_DATE`. The baseline date printed in the
script output is the date of the earliest image in the fitted dataset — check the script output
to confirm what date `t0` is measured from, and update `RADIUS_MODEL_BASELINE_DATE` accordingly
if it changes.

**Step 4 — Re-run stage 2.6 and downstream**

```bash
uv run inv mark-dirty --stage analyze-centering-revised
uv run inv mark-dirty --stage analyze-histograms
uv run inv mark-dirty --stage analyze-normalization
uv run inv mark-dirty --stage analyze-temporal-stabilization
uv run inv mark-dirty --stage analyze-temporal-normalization
uv run inv run-pipeline
```

Or just run the full pipeline — all dirty stages will be re-processed:
```bash
uv run inv run-pipeline
```

---

## Camera Selection Logic (`TARGET_FILTER_SQL` in `filters.py`)

```
1980-10-20 to 1980-12-01 → Wide Angle Camera only (closest approach window)
Before 1980-10-20         → Narrow Angle Camera only
After 1980-12-01          → Narrow Angle Camera only
```

VGISS_5102 is explicitly excluded from the ingest skip check (likely a different flyby or problematic archive).

---

## Normalization Algorithm (`normalization.py`)

Each frame is normalized using physically motivated reference regions. Parameters come from `config.py` but can be overridden per-call:

1. **Background mask:** pixels at distance ≥ `NORM_BG_OUTER_FACTOR` × r (deep space)
2. **Saturn mask:** pixels at distance ≤ `NORM_SATURN_INNER_FACTOR` × r (Saturn's disk)
3. **Black point:** `NORM_BLACK_PERCENTILE`th percentile of background pixels
4. **White point:** `NORM_WHITE_PERCENTILE`th percentile of Saturn disk pixels
5. **Stretch:** `clip((pixel - black) / (white - black), 0, 1) × 255`

**Stage 2.8** computes this using the Hough-detected `revised_saturn_center_x/y`.
**Stage 2.9** re-computes this using the phase-correlation refined `temporal_center_x/y`, storing in `temporal_norm_black/white_point`. The export stage prefers Stage 2.9 values when available.

---

## Temporal Stabilization Algorithm (`temporal_centering.py`)

The Hough Circle Transform gives a noisy center estimate. Phase correlation refines this using image content rather than geometric detection. The `preprocess_crop` function uses calibrated normalization (from Stage 2.8's `norm_black/white_point`) when available, falling back to per-crop median normalization otherwise — this keeps the reference and current crops in the same intensity scale space.

**Algorithm:**
1. Extract a crop of width `TEMPORAL_CROP_WIDTH_FACTOR × r` centered on the Hough-detected center
2. Build a soft mask tapering from `TEMPORAL_MASK_INNER_FACTOR × r` to `TEMPORAL_MASK_OUTER_FACTOR × r`
3. Apply Hanning window × soft mask; normalize using calibrated black/white point if available
4. Weighted average of the K=`TEMPORAL_ROLLING_BUFFER_SIZE` most recent accepted frames → reference
5. `cv2.phaseCorrelate(reference, current_crop)` → shift (dx, dy) and confidence score
6. Accept if: `total_shift ≤ TEMPORAL_MAX_SHIFT_PX` AND `score > TEMPORAL_MIN_SCORE`
7. If accepted: `temporal_center = hough_center + shift`; set `dirty_temporal_normalization = 1`
8. Append to rolling buffer (max K)

Diagnostics saved to `data/temporal_diagnostics/trajectory_plot.png` and `temporal_trajectory.json`.

---

## Export (`pipeline.export_centered_normalized_images_for_display`)

For each frame in `START_TIME` order:
- Skip if the output `.jpg` already exists (resumable across interruptions)
- Load the pickle array
- Apply normalization: prefer `temporal_norm_black/white_point` → fall back to `norm_black/white_point` → fall back to percentile clipping
- Use `temporal_center_x/y` for placement when `temporal_accepted = 1`; otherwise use `revised_saturn_center_x/y`
- Expand canvas by `EXPORT_PADDING_PX` on each side (default 1000px), place Saturn at center
- Optionally annotate with frame number (`ANNOTATE_IMAGE_NUMBER`) and observation date (`ANNOTATE_IMAGE_DATE`)

---

## Analysis Notebooks (`src/analysis/`)

Run with:
```bash
uv run marimo run src/analysis/<notebook>.py
# or for editing:
uv run marimo edit src/analysis/<notebook>.py
```

| Notebook | Purpose |
|---|---|
| `analyze_radius.py` | Script (not Marimo): fits the radius model, generates `radius_vs_time.png` |
| `evaluate_centering.py` | Plots radius error and position std-dev comparing raw/revised/temporal centering; imports `TARGET_FILTER_SQL` from `filters.py` |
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
uv run inv analyze-temporal-normalization
uv run inv export-centered-normalized
uv run inv make-video
```

### Force re-analysis of a stage:
```bash
# Mark all images dirty for a specific stage
uv run inv mark-dirty --stage analyze-centering-revised

# Mark one image dirty
uv run inv mark-dirty --stage analyze-normalization --image "VGISS_6105/DATA/C3252321_GEOMED.IMG"
```

Valid stage names for `mark-dirty`:
- `analyze-centering`
- `analyze-centering-revised`
- `analyze-histograms`
- `analyze-normalization`
- `analyze-temporal-stabilization`
- `analyze-temporal-normalization`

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
│   │   ├── config.py              All tunable parameters (edit this to tune pipeline)
│   │   ├── pipeline.py
│   │   ├── cache.py
│   │   ├── schema.py
│   │   ├── filters.py
│   │   ├── normalization.py
│   │   ├── temporal_centering.py
│   │   └── flaw_detection.py      (quality detection — not wired into tasks.py)
│   ├── analysis/                  Marimo analysis notebooks
│   └── tools/                     One-shot utility scripts
├── tests/                         pytest tests
├── tasks.py                       Invoke task definitions
├── make_video.sh                  Legacy shell script (superseded by inv make-video)
└── pyproject.toml
```

---

## Known Issues / TODOs (from todo.md)

- Filtering logic is duplicated in some places — goal is to consolidate all image filtering into `filters.py` (partially done)
- Schema updates defined inline with application code rather than as proper migrations
- Business logic for "which images to use" not fully centralized
- `image_metadata` is currently modified after ingestion (goal: make it immutable after ingestion phase)
- Consider versioning some DB table data
- `flaw_detection.py` is fully implemented but not wired into `tasks.py`

---

## Dependencies

| Package | Role |
|---|---|
| `pvl` | Parse PVL (Parameter Value Language) label files |
| `rms-vicar` | Read Voyager VICAR image format |
| `numpy` | Array math throughout |
| `pillow` | PNG/JPG export, annotation drawing |
| `opencv-python` | Hough circles, Gaussian blur, phase correlation |
| `scipy` | `curve_fit` for radius model fitting |
| `matplotlib` | Diagnostic plots |
| `tqdm` | Progress bars |
| `marimo` | Interactive analysis notebooks |
| `pandas` | Used in analysis notebooks |
| `invoke` | Task runner (`tasks.py`) |
