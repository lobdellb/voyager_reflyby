# Voyager Flyby — Claude's Documentation

*Last updated: 2026-05-31, reflecting the post-refactor state of the pipeline.*

## What This Does

This is a Python pipeline that processes **raw Voyager 1 Saturn flyby imagery** from NASA's Planetary Data System (PDS) archives into a video. It ingests raw images from tape archives, flags known-bad frames, and exports centered JPEG frames for ffmpeg.

**Inputs:** `.tar.gz` archive volumes (`source_files/VGISS_6101.tar.gz` … `VGISS_6119.tar.gz`) containing Voyager ISS images in VICAR format with PVL label files.

**Outputs:**
- `data/cache/display_images_centered_normalized/frame_NNNNN.jpg` — exported frames
- `saturn_flyby_<timestamp>.mp4` — final video (via `inv make-video`)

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
 │  FLAG BAD IMAGES  (inv flag-bad-images)            │
 │  Read data/saturn_bad_images.json                  │
 │  → SET image_analysis.flagged_bad = 1              │
 └────────────────────────┬───────────────────────────┘
                          │
                          ▼
 ┌────────────────────────────────────────────────────┐
 │  EXPORT  (inv export)                              │
 │                                                    │
 │  For each frame (sorted by START_TIME):            │
 │    Skip if output file already exists (resumable)  │
 │    Load pickle → percentile contrast stretch       │
 │    Expand canvas by EXPORT_PADDING_PX each side    │
 │    Place Saturn at center (saturn_center_x/y       │
 │      if available, else image center)              │
 │    Optionally annotate frame number / date         │
 │    Save as frame_NNNNN.jpg                         │
 └────────────────────────┬───────────────────────────┘
                          │
                          ▼
 ┌────────────────────────────────────────────────────┐
 │  VIDEO  (inv make-video)                           │
 │                                                    │
 │  ffmpeg -framerate 25 frame_%05d.jpg               │
 │  → saturn_flyby_<timestamp>.mp4                    │
 └────────────────────────────────────────────────────┘

 [inv analyze-centering — MANUAL / OFF-PIPELINE]
 Unconstrained Hough Circle Transform across all target
 images. Used when re-fitting the Saturn radius model.
 Writes saturn_center_x/y/radius to image_analysis.
 Does NOT feed into run-pipeline automatically.
```

---

## Module Diagram

```
tasks.py  (invoke task runner — entry point for all pipeline stages)
  │  imports
  └─► pipeline.py            Core stage implementations
        │  imports
        ├─► cache.py         SQLite DB + file cache access layer
        ├─► filters.py       Centralized SQL WHERE clauses
        └─► config.py        All tunable parameters and constants

schema.py  (imported by cache.py at init time)
  └── sync_schema()   Creates/migrates tables; drops obsolete tables
                      and stale columns on each run of init-db

src/tools/
  └── ingest_bad_image_list.py  One-shot script: scans a dir of bad JPGs,
                                 writes data/saturn_bad_images.json
```

---

## Key Callables

**`tasks.py`**
| Task | Pre-requisite | What it does |
|---|---|---|
| `init-db` | — | `cache.init_cache()` — creates dirs and syncs schema |
| `ingest` | `init-db` | Runs `process_archive()` for each `.tar.gz` |
| `flag-bad-images` | `ingest` | `pipeline.flag_bad_images()` |
| `analyze-centering` | `flag-bad-images` | Manual only — unconstrained Hough, populates `saturn_center_x/y/radius` |
| `export` | `flag-bad-images` | `pipeline.export_centered_normalized_images_for_display()` |
| `run-pipeline` | `export` | Full pipeline in one command |
| `make-video` | — | ffmpeg to mp4 with timestamped filename |

**`pipeline.py`**
| Function | Description |
|---|---|
| `pass_1_metadata(archive_path)` | Streams LBL files from tar, inserts to `image_metadata` |
| `pass_2_images(archive_path)` | Streams IMG files, pickles numpy arrays to disk |
| `process_archive(archive_path)` | Calls pass_1 then pass_2 |
| `should_skip_ingest(source)` | Returns True if DB has ≥`INGESTION_MIN_DB_SIZE` rows, all archives present, no missing pickles |
| `flag_bad_images()` | Sets `flagged_bad=1` based on `data/saturn_bad_images.json` |
| `analyze_target_images_centering()` | Unconstrained Hough — manual use only |
| `export_centered_normalized_images_for_display()` | Export loop: percentile normalization, centering, padding, annotation |

**`cache.py`**
| Function | Description |
|---|---|
| `init_cache()` | Creates dirs + calls `sync_schema()` |
| `get_images(where, params, joins, order_by, select)` | Generic query; returns `sqlite3.Row` list; defaults to `_DEFAULT_SELECT` |
| `record_metadata(...)` | INSERT to `image_metadata` |
| `update_pickle_path(img_member, path)` | UPDATE after pickle written |
| `update_image_analysis_fields(img_member, **kwargs)` | Upsert to `image_analysis` |
| `update_flagged_bad_images(filenames)` | Bulk upsert setting `flagged_bad=1` |
| `mark_stage_dirty(stage, image?)` | Set `dirty_centering=1` for `analyze-centering` |

**`filters.py`** — Named SQL WHERE clause constants:
| Constant | Used for |
|---|---|
| `TARGET_FILTER_SQL` | Camera/date window selection (WAC in approach window, NAC otherwise) |
| `FILTER_WANTED_IMAGES` | Pass 2: which images to extract from each archive |
| `FILTER_MISSING_PICKLES` | Skip-ingest check |
| `FILTER_UNPROCESSED_CENTERING` | `analyze-centering` work queue |
| `FILTER_ORDERED_TARGET_IMAGES` | Export: all valid target images in START_TIME order |

**`config.py`**
| Section | Constants |
|---|---|
| Pipeline | `INGESTION_MIN_DB_SIZE`, `EXPORT_PADDING_PX` |
| Annotation | `ANNOTATE_IMAGE_NUMBER`, `ANNOTATE_IMAGE_DATE`, `ANNOTATE_TEXT_COLOR/POSITION`, `ANNOTATE_DATE_POSITION` |
| Hough (manual) | `HOUGH_DP`, `HOUGH_MIN_DIST`, `HOUGH_PARAM1/2`, `HOUGH_MIN/MAX_RADIUS` |

---

## Database Schema

### `image_metadata`
One row per target image file. Immutable after ingestion.

| Column | Type | Notes |
|---|---|---|
| `img_member` | TEXT UNIQUE | Path inside the tar, e.g. `VGISS_6101/DATA/C3252321_GEOMED.IMG` |
| `archive` | TEXT | Filename of the `.tar.gz` |
| `pickle_path` | TEXT | Path to the `.pkl` file on disk (NULL until extracted) |
| `is_target` | BOOL | True = Saturn + ISS instrument |
| `instrument_name` | TEXT | e.g. `ISSNA` (Narrow Angle), `ISSWA` (Wide Angle) |
| `START_TIME` | TEXT | ISO 8601 observation timestamp |
| `lbl_data` | JSON | Full PVL label (never queried; kept for archival reference) |
| *(~40 more PVL fields)* | TEXT | Flattened from PVL label |

### `image_analysis`
One row per image (upserted by analysis stages).

| Column | Type | Notes |
|---|---|---|
| `img_member` | TEXT UNIQUE | FK to `image_metadata` |
| `version` | INTEGER | Reserved for future use |
| `saturn_center_x/y` | REAL | Hough result (`analyze-centering`, manual only); -1 if not detected |
| `saturn_radius` | REAL | Hough result |
| `flagged_bad` | INTEGER | 1 = manually excluded via `saturn_bad_images.json` |
| `dirty_centering` | INTEGER | 1 = needs re-run of `analyze-centering` |
| `display_frame_index` | INTEGER | Frame number assigned during export |

---

## Camera Selection Logic (`TARGET_FILTER_SQL` in `filters.py`)

```
1980-10-20 to 1980-12-01 → Wide Angle Camera only (closest approach window)
Before 1980-10-20         → Narrow Angle Camera only
After 1980-12-01          → Narrow Angle Camera only
```

VGISS_5102 is explicitly excluded from the ingest skip check.

---

## Export (`pipeline.export_centered_normalized_images_for_display`)

For each frame in `START_TIME` order:
- Skip if output `.jpg` already exists (resumable across interruptions)
- Load pickle array
- Normalize with percentile clipping: `p1=1st`, `p99=99th` on a subsampled grid
- Expand canvas by `EXPORT_PADDING_PX` on each side (default 1000px)
- Center: use `saturn_center_x/y` if valid (≥ 0), otherwise image center
- Optionally annotate with frame number and observation date

---

## Schema Migration

`sync_schema` (called by `inv init-db`) is fully bidirectional:
- **Creates** missing tables
- **Drops** obsolete tables listed in `OBSOLETE_TABLES` (`image_histograms`, `quality_baseline`)
- **Rebuilds** tables that have stale columns via CREATE/INSERT/DROP/RENAME
- **Adds** new columns to existing tables

Running `inv init-db` against an existing database is always safe and will clean up stale schema.

---

## How to Run

### Full pipeline:
```bash
uv run inv run-pipeline
```

### Individual stages:
```bash
uv run inv init-db
uv run inv ingest
uv run inv flag-bad-images
uv run inv export
uv run inv make-video
```

### Manual Hough centering (for radius model fitting):
```bash
uv run inv analyze-centering
# or force re-run:
uv run inv mark-dirty --stage analyze-centering
uv run inv analyze-centering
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
│   │   └── display_images_centered_normalized/  Exported JPG frames
│   └── saturn_bad_images.json        Manually curated bad image list
├── src/
│   ├── voyager_flyby/
│   │   ├── config.py      All tunable parameters
│   │   ├── pipeline.py    Stage implementations
│   │   ├── cache.py       SQLite access layer
│   │   ├── schema.py      Table definitions + sync_schema
│   │   └── filters.py     Centralized SQL WHERE clauses
│   └── tools/
│       └── ingest_bad_image_list.py  One-shot bad-image list builder
├── tests/                 pytest tests
├── tasks.py               Invoke task definitions
└── pyproject.toml
```

---

## Dependencies

| Package | Role |
|---|---|
| `pvl` | Parse PVL (Parameter Value Language) label files |
| `rms-vicar` | Read Voyager VICAR image format |
| `numpy` | Array math throughout |
| `pillow` | JPG export, annotation drawing |
| `opencv-python` | Hough circles, Gaussian blur (`analyze-centering` only) |
| `tqdm` | Progress bars |
| `invoke` | Task runner (`tasks.py`) |
