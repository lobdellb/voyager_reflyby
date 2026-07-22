# Voyager Saturn Flyby: Pipeline Architecture, Conventions, and Intentions

This document captures the conventions, intentions, and architecture of a Voyager Saturn Flyby image processing pipeline. The goal is to provide a clean, reproducible, and easily understandable codebase.

Cross-turn conventions (tooling, file layout, workflow) live in `AGENTS.md` / `CLAUDE.md` at the repo root. This file focuses on *what this turn is meant to build*, not on repo-wide conventions.

The task isn't completely specified, ie., I don't know yet how to clean up the images. I've taken a try at this several times now and it always gets tied up in knots and becomes difficult to work with, so I'm going to start fresh again.


## Intentions

I have downloaded a bunch of voyager imaging files which lives in source_files/. They need significant processing to be meaningful or beautiful to a human. My main interest here is in making something visually beautiful which carries with it some interesting implicit scientific and technical experiences.  My vision is that I take the images of Saturn taken by Voyager 1 as it flew toward then away from Saturn and stitch them into a timelapse video which gives a first-person view as if you were sitting in a chair on the spacecraft.

The raw image setup has the following issues which need to be overcome:

1. They come in wide and narrow angle versions. We need to pick the narrow-angle photos when far away and the wide angle ones when close-up.
2. The images are taken with different spectral filters. For now I am going to pretend they're all the same, though some day I may try to stack them to make a full color images or select just one type of image. But we are not doing that until the other problems are sorted-out.
3. The images in the source dataset have many targets. We just want to use the images of Saturn.
4. Some of the images are fubar and just need to be eliminated. I have manually made a list of those and we'll get to where that is..
5. The images have widely varying brighteness distributions and many have artifacts which make it non-trivial to normalize the image brightness. In my past tries we did a simple 1%-99% are the min/max brightness scaling thing, and then tried something more sophisticated once we had figured out where Saturn was in the photo.
6. Voyager(s) were 3 axis stablized but the field of view of the narrow angle camera is very small so from frame-to-frame the location of Saturn in the frame will bounce around quite a lot, and as you get closer it will bounce off the frame somewhat. In order to make a watchable video, we need to do some combination of registration with previous frames and/or detect the location of the frames. I'll come back to discuss everything we tried.
7. When voyager was in the vicinity of Saturn, Saturn was very large in view, and the camera swiveled a lot in order to photograph Titan and other objects. So the image centering and processing near Saturn may need special handling, possibly hand-work in the vicinity of Saturn. I haven't even tried to deal with this problem yet.

I plan to use this same kit on other planetary data as well, which I think will be interesting and beautiful in the same way.


## The reason I'm doing this again

The number of files exploded and the number of pipeline steps became interconnected and difficult to reason about, difficult to debug. I'm trying to figure out how to build this in a way where I can understand how things work, debug, and innovate with you (agent) about how to fix the problems with the images.

Guiding principles for this build (implemented by the architecture in the next section):

- Every processing step is a **stage** with a fixed name, a single output table (or a mutation of an existing table), and declared upstream dependencies.
- Every stage is **resumable** (skip work already done) and **per-product dirty-able** (redo one image without redoing all).
- Every stage's output lives in a **table named after the stage** so a reader can trace data → source without inspection.
- **No cross-stage parallelism.** Simplicity > throughput.
- Each stage gets a **diagnostic Marimo notebook** launchable via its own `invoke` task.
- **Never commit** — the user does all committing (see `CLAUDE.md`).


## Non-goals for this turn

Explicitly out of scope, called out here so we don't drift back into them:

- Hough circle detection for Saturn's disc.
- Frame-to-frame registration or Saturn-tracked centering (source-centered only in export).
- Color / multi-filter stacking; all filters are treated identically.
- Derived `cog_confidence` scalar (raw diagnostics only — see §4.5 Limitations).
- Manual per-frame intervention near closest approach.
- Cross-stage or intra-stage parallelism.
- Ad-hoc export flags (`--through-stage` etc.); each named recipe is a fixed pipeline.
- Schema migrations. When schemas need to change we drop tables and re-run.
- Any handling of non-ISS instruments — filtered at ingest Pass 1.


## Pipeline architecture

### Stages, tables, dependencies

| Stage       | Task            | Table(s)                                      | `depends_on`         |
| ----------- | --------------- | --------------------------------------------- | -------------------- |
| `ingest`    | `inv ingest`    | `image_metadata` + `data/cache/images/*.pkl`  | —                    |
| `qc`        | `inv qc`        | mutates `image_metadata` (adds QC columns)    | `ingest`             |
| `opus`      | `inv opus`      | `opus_geometry`                               | `ingest`             |
| `horizons`  | `inv horizons`  | `horizons_state`                              | `ingest`             |
| `normalize` | `inv normalize` | `histogram_norm`                              | `ingest`, `qc`       |
| `cog`       | `inv cog`       | `image_cog`                                   | `ingest`, `qc`       |

Every per-image table is keyed by `product_id` (from PVL `PRODUCT_ID`, e.g. `C1636936_GEOMED`). `product_id` is the join key across the whole database. `horizons_state` is the one exception — it's time-indexed (not per-product).

### Resumability mechanism

A single `pipeline_state` table tracks completion:

```sql
CREATE TABLE IF NOT EXISTS pipeline_state (
  stage        TEXT NOT NULL,
  product_id   TEXT NOT NULL,   -- '' (empty string) for stage-scoped state
  completed_at TIMESTAMP NOT NULL,
  PRIMARY KEY (stage, product_id)
);
```

Rules:

- Presence of `(stage, product_id)` means "done". Absence means "pending". No third state.
- A stage's runner:
    1. Computes its input set (typically: `image_metadata` rows with `is_used = 1`, plus stage-specific filters).
    2. Subtracts any `product_id` already in `pipeline_state` for its stage.
    3. Processes the difference.
    4. On success, inserts one `pipeline_state` row per processed `product_id` in the same transaction as its data write.
- `inv mark-dirty <stage> [--product <pid>] [--cascade]` deletes rows from `pipeline_state`.
    - No `--product`: delete all rows for that stage.
    - `--cascade`: also delete rows for every stage that transitively depends on `<stage>` (walking the `depends_on` graph).
- `horizons` is stage-scoped (single fetch): its `pipeline_state` row uses `product_id = ''`.
- QC mutates `image_metadata` in place. Its `pipeline_state` rows record which `product_id`s have been QC'd; on dirty, they're deleted and QC re-runs (setting the columns again).
- Absent data on disk overrides "done": if `pipeline_state` says ingest is done for a `product_id` but the pickle is missing, treat that `product_id` as pending. Same principle for OPUS raw JSON files.

### Storage

- Single SQLite file: `data/cache/voyager_cache.sqlite`. All tables live there.
- Schema: hand-written `CREATE TABLE IF NOT EXISTS` in each stage's setup. When a schema needs to change, drop the tables and re-run — no migration tool.
- Timestamps: SQLite `TIMESTAMP` column affinity + `detect_types=sqlite3.PARSE_DECLTYPES` on the connection. Written as Python `datetime.datetime` (UTC-aware), read back as `datetime.datetime`. No ISO strings in TEXT columns.
- Pickled numpy arrays: `data/cache/images/{product_id}.pkl` (pickle protocol 5, `numpy.ndarray[float32]` of shape `(1000, 1000)`).
- Raw external responses: `data/external/opus/{product_id}.json`, `data/external/horizons/state.txt`.

### Runtime config

All tunables live in `src/voyager_flyby/config.py` (a Python module, not TOML/YAML). Starter values below; grow as new needs surface. Rule: if it's tunable, it belongs here, not scattered across modules.

```python
# Paths
DB_PATH = "data/cache/voyager_cache.sqlite"
IMAGES_DIR = "data/cache/images"
EXTERNAL_DIR = "data/external"
SOURCE_FILES_DIR = "source_files"
SATURN_BAD_IMAGES_JSON = "data/inputs/saturn_bad_images.json"

# Instrument identifiers (PVL INSTRUMENT_NAME values)
INSTRUMENT_NA = "IMAGING SCIENCE SUBSYSTEM - NARROW ANGLE"
INSTRUMENT_WA = "IMAGING SCIENCE SUBSYSTEM - WIDE ANGLE"

# Normalizer
NORMALIZE_PERCENTILES = (1.0, 99.0)
NORMALIZE_BORDER_MARGIN_PX = 20

# Horizons fetch
HORIZONS_CADENCE_MINUTES = 10
HORIZONS_PAD_DAYS = 1
HORIZONS_TARGET_ID = -31   # Voyager 1
HORIZONS_CENTER_ID = 6     # Saturn barycenter

# Export
CAMERA_SWITCH_START = datetime(1980, 11, 1, tzinfo=UTC)
CAMERA_SWITCH_END = datetime(1980, 11, 25, tzinfo=UTC)
EXPORT_SOURCE_SIZE = 1000
EXPORT_CANVAS_SIZE = 2000
EXPORT_FRAMERATE = 30
EXPORT_FFMPEG_ARGS = ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "18"]
ANNOTATE_COLOR = (100, 180, 255)   # RGB
ANNOTATE_POS_XY = (10, 10)          # canvas pixels, top-left origin
ANNOTATE_FONT_NAME = "DejaVuSansMono.ttf"
ANNOTATE_FONT_SIZE = 14
```

Changing a config value that a stage's outputs depend on does **not** auto-dirty that stage. The operator dirties explicitly (`inv mark-dirty normalize` after editing `NORMALIZE_PERCENTILES`).

### Sub-package layout

```
src/voyager_flyby/
├── config.py           # all runtime tunables
├── db.py               # connection, CREATE TABLE IF NOT EXISTS,
│                       #   timestamp adapters, pipeline_state helpers,
│                       #   Horizons interpolation helper
├── pipeline.py         # Stage base class, dependency graph, dirty-tracking
├── stages/
│   ├── ingest.py
│   ├── qc.py
│   ├── opus.py
│   ├── horizons.py
│   ├── normalize.py
│   └── cog.py
├── export.py           # untracked "basic" export
└── io/
    ├── pvl.py
    └── vicar.py
```

`src/analysis/` holds the Marimo diagnostic notebooks (one per stage) per `CLAUDE.md`.


## Stages

### 4.1 Ingest

**Depends on:** —
**Produces:** `image_metadata` rows + `data/cache/images/{product_id}.pkl`

Processes each `.tar.gz` archive under `SOURCE_FILES_DIR` in two passes.

**Pass 1 — labels.** Extract every `.LBL` file (streamed from the archive; no full unpack). Parse each with `voyager_flyby.io.pvl`. **Skip** any label whose `INSTRUMENT_NAME` is neither `INSTRUMENT_NA` nor `INSTRUMENT_WA` — non-ISS products never enter the DB. Skip any product whose base name doesn't end in `_GEOMED` — GEOMED only. For accepted labels, upsert one row into `image_metadata`.

`image_metadata` schema — every column is populated at ingest time except the QC columns (populated by `qc`):

| Column                 | Type       | Source                                    | Notes                             |
| ---------------------- | ---------- | ----------------------------------------- | --------------------------------- |
| `product_id`           | TEXT PK    | PVL `PRODUCT_ID`                          | join key everywhere               |
| `image_id`             | TEXT       | PVL `IMAGE_ID`                            |                                   |
| `target_name`          | TEXT       | PVL `TARGET_NAME`                         |                                   |
| `instrument_name`      | TEXT       | PVL `INSTRUMENT_NAME`                     | one of `INSTRUMENT_NA`/`_WA`      |
| `filter_name`          | TEXT       | PVL `FILTER_NAME`                         |                                   |
| `image_time`           | TIMESTAMP  | PVL `IMAGE_TIME`, parsed to UTC datetime  |                                   |
| `exposure_duration`    | REAL       | PVL `EXPOSURE_DURATION` (seconds)         |                                   |
| `scan_mode_id`         | TEXT       | PVL `SCAN_MODE_ID`                        |                                   |
| `gain_mode_id`         | TEXT       | PVL `GAIN_MODE_ID`                        |                                   |
| `edit_mode_id`         | TEXT       | PVL `EDIT_MODE_ID`                        |                                   |
| `pvl_json`             | TEXT       | full PVL dict serialized as JSON          | preserves everything else         |
| `is_hand_flagged_bad`  | INTEGER    | populated by `qc`                         | NULL after ingest, 0/1 after QC   |
| `is_saturn_target`     | INTEGER    | populated by `qc`                         | NULL after ingest, 0/1 after QC   |
| `is_used`              | INTEGER    | populated by `qc` (computed)              | NULL after ingest, 0/1 after QC   |

**Pass 2 — images.** For every `product_id` already in `image_metadata`, extract the matching `.IMG` file. Decode VICAR to a `numpy.ndarray` and cast to `float32` via `voyager_flyby.io.vicar`. Assert shape `(EXPORT_SOURCE_SIZE, EXPORT_SOURCE_SIZE) == (1000, 1000)` and dtype `float32`. Any deviation fails the run. Pickle to `data/cache/images/{product_id}.pkl` (protocol 5).

**Error handling.** Any unrecoverable error — corrupt tarball, unparseable `.LBL`, undecodable `.IMG`, unexpected image shape/dtype — **fails the whole stage and stops the run**. No partial ingest, no `ingest_error` column. Fix the offending file (or exclude the archive upstream) and re-run.

**Resumability.** For each ingested `product_id`, insert a `pipeline_state('ingest', product_id, now)` row *in the same transaction* as the `image_metadata` upsert + pickle write. On restart, skip anything already recorded. If the pickle is missing on disk, treat that `product_id` as pending.


### 4.2 QC

**Depends on:** `ingest`
**Mutates:** `image_metadata` — sets `is_hand_flagged_bad`, `is_saturn_target`, `is_used`.

Reads `SATURN_BAD_IMAGES_JSON` (a JSON list of `product_id` strings) and, for every row in `image_metadata`, sets:

- `is_hand_flagged_bad = 1 if product_id in bad_list else 0`
- `is_saturn_target   = 1 if target_name == "SATURN" else 0` — strictly. No rings, moons, sky.
- `is_used            = 1 if (not is_hand_flagged_bad) and is_saturn_target else 0`

QC runs over every `image_metadata` row each time it's marked dirty — the whole table is cheap. Insert one `pipeline_state('qc', product_id, now)` row per processed row.

Downstream stages filter on `is_used = 1`.

There is no `is_iss_instrument` column: Pass 1 already dropped non-ISS rows.


### 4.3a OPUS geometry

**Depends on:** `ingest`
**Populates:** `opus_geometry` (fetch + parse-and-load split)

**Fetch step.** For each `product_id` in `image_metadata`, query the PDS Ring-Moon Systems Node OPUS metadata API and save the raw JSON to `data/external/opus/{product_id}.json`. Idempotent: skip fetch if the raw file already exists.

**Parse-and-load step.** Read each raw JSON. Upsert into `opus_geometry`:

| Column                          | Type    | Source (OPUS field, approximate)        |
| ------------------------------- | ------- | --------------------------------------- |
| `product_id`                    | TEXT PK |                                         |
| `phase_angle_deg`               | REAL    | `phase1`                                |
| `sub_spacecraft_latitude_deg`   | REAL    | `sub_observer_planetographic_latitude1` |
| `sub_spacecraft_longitude_deg`  | REAL    | `sub_observer_iau_longitude1`           |
| `ring_intercept_distance_km`    | REAL    | `ring_center_distance`                  |
| `opus_json`                     | TEXT    | full OPUS response as JSON              |

Curated column set is what the diagnostic notebook needs; the full response is preserved so we don't have to re-fetch to expose a new field. Exact OPUS field names will be verified against a real response during implementation; if OPUS uses different names, update the mapping in `stages/opus.py` and note it in the diagnostic notebook.

`pipeline_state` row per processed `product_id`.


### 4.3b Horizons state

**Depends on:** `ingest`
**Populates:** `horizons_state` (fetch + parse-and-load split, stage-scoped)

**Fetch step.** Query JPL Horizons for Voyager 1 (`HORIZONS_TARGET_ID = -31`) state vectors relative to Saturn barycenter (`HORIZONS_CENTER_ID = 6`), at `HORIZONS_CADENCE_MINUTES = 10` cadence, over `[min(image_time) − HORIZONS_PAD_DAYS, max(image_time) + HORIZONS_PAD_DAYS]`. Save the raw response to `data/external/horizons/state.txt`. Idempotent by file presence.

**Parse-and-load step.** Parse the Horizons vector table into `horizons_state`:

| Column       | Type         |
| ------------ | ------------ |
| `time`       | TIMESTAMP PK |
| `x_km`       | REAL         |
| `y_km`       | REAL         |
| `z_km`       | REAL         |
| `vx_km_s`    | REAL         |
| `vy_km_s`    | REAL         |
| `vz_km_s`    | REAL         |

**Coverage check.** After load, count `image_metadata.image_time` values outside `[min(time), max(time)]` in `horizons_state`. If nonzero, log the count and the out-of-range span. This does **not** fail the stage — the operator decides whether to widen the fetch window.

**Interpolation helper.** `voyager_flyby.db.horizons_state_at(t) -> (state | None, reason | None)` returns `(x, y, z, vx, vy, vz)` via linear interpolation between the two surrounding rows. If `t` is outside the fetched range, returns `(None, reason_string)`; callers decide.

No stage in this turn actually calls the helper — it exists for later turns (Saturn-size prediction for CoG confidence, camera-by-distance selection, etc.).

`pipeline_state` row: `('horizons', '', now)`.


### 4.4 Low-fi histogram normalizer

**Depends on:** `ingest`, `qc`
**Populates:** `histogram_norm(product_id TEXT PK, p01 REAL, p99 REAL)`

For each `image_metadata` row where `is_used = 1`:

1. Load `data/cache/images/{product_id}.pkl` → `image` (float32, 1000×1000).
2. Define ROI = the frame minus `NORMALIZE_BORDER_MARGIN_PX = 20` pixels on each side: `image[20:980, 20:980]`.
3. `p01, p99 = np.percentile(image[ROI], NORMALIZE_PERCENTILES)`.
4. Upsert into `histogram_norm`.
5. `pipeline_state` row.

Only thresholds are stored. Actual rescale application is on the fly wherever the image is displayed (export, notebooks, any future stage). No new pickle files.

Config values (percentiles, border margin) live in `config.py`. **Operator manually dirties this stage after editing them** (`inv mark-dirty normalize`).


### 4.5 Center of gravity

**Depends on:** `ingest`, `qc`
**Populates:** `image_cog`

Algorithm — **Option B: local-rescale, then intensity-weighted centroid**. Independent of stage 4.4 so this stage stays correct even if we change the normalizer's ROI.

For each `image_metadata` row where `is_used = 1`:

1. Load `image` (float32, 1000×1000).
2. Compute local `p01, p99` over the same border ROI used by 4.4 (`image[20:980, 20:980]`).
3. Build `v = np.clip((image - p01) / (p99 - p01), 0.0, 1.0)` over the **full frame** (border pixels included in the centroid math — only the percentile computation was ROI-masked).
4. `M = v.sum()`. If `M == 0` or the image failed to load, insert NULLs for all diagnostic columns and continue.
5. Centroid (row=0 at top, col=0 at left):
    - `r_c = (v * row_indices).sum() / M`
    - `c_c = (v * col_indices).sum() / M`
6. Spread (weighted RMS radius): mathematically `spread_px = sqrt( Σᵢ vᵢ · ((rᵢ − r_c)² + (cᵢ − c_c)²) / M )`.
    - Concretely: `spread_px = np.sqrt((((r - r_c)**2 + (c - c_c)**2) * v).sum() / M)` where `r`, `c` are meshgrids of pixel indices. (Note the outer parenthesization: `v` multiplies the *sum* of squared distances, not just the col term.)
7. Edge distance: `edge_dist_px = min(r_c, c_c, 999 - r_c, 999 - c_c)`.
8. Upsert into `image_cog`. `pipeline_state` row.

Table:

| Column              | Type    |
| ------------------- | ------- |
| `product_id`        | TEXT PK |
| `cog_row`           | REAL    |
| `cog_col`           | REAL    |
| `cog_spread_px`     | REAL    |
| `cog_edge_dist_px`  | REAL    |

**Limitations — read before trusting these numbers.** We compute both diagnostics but do *not* derive a single `cog_confidence` scalar in this turn:

- `cog_edge_dist_px` is not a "trust me less" signal. Many good close-approach frames have Saturn *legitimately* partially off-frame; a small edge distance there is expected, not a red flag. A truly diagnostic off-frame test needs to compare `cog_edge_dist_px` against Saturn's predicted apparent size (Horizons distance × plate scale), which we don't wire up this turn.
- `cog_spread_px` is not comparable across the dataset without Saturn's predicted size. Far away, small spread = tight bright dot (good). Near closest approach, Saturn fills the frame, so large spread is normal, not diffuse.

In a later turn, once Horizons-based Saturn-size prediction is available, we can derive a proper confidence (likely `cog_spread_px / predicted_saturn_radius_px` crossed with a real off-frame test). Keeping the raw diagnostics in the DB means that later derivation is a single `UPDATE`, no image re-scan.


### 4.6 Export & compilation

**`inv export --name basic [--annotate]`**

Not tracked in the DB. Not resumable. Overwrite-safe by output-path timestamping.

Output paths:

```
output/export_basic_{yyyyMMdd_hhmmss}/
├── images/
│   ├── image_00000.png
│   ├── image_00001.png
│   └── ...
└── video.mp4
```

`{yyyyMMdd_hhmmss}` is the wall-clock UTC instant `inv export` was invoked. Frame numbers are zero-padded to 5 digits, starting at `00000`.

**Recipe "basic":**

1. Query `image_metadata JOIN histogram_norm USING (product_id)` where `is_used = 1`.
2. Filter camera-by-date:
    - If `CAMERA_SWITCH_START <= image_time < CAMERA_SWITCH_END`: keep rows where `instrument_name = INSTRUMENT_WA`.
    - Otherwise: keep rows where `instrument_name = INSTRUMENT_NA`.
    - Any row whose `instrument_name` is neither: log a warning and skip.
3. Order by `(image_time ASC, product_id ASC)`.
4. All `filter_name` values pass through untouched. Expect visible brightness/color flicker; addressed in a later turn.
5. For each surviving row (index `i` starting at 0):
    - Load pickle → `image` (float32, 1000×1000).
    - Rescale: `v = np.clip((image - p01) / (p99 - p01), 0, 1) * 255` → `uint8`.
    - Create a black uint8 canvas of shape `(EXPORT_CANVAS_SIZE, EXPORT_CANVAS_SIZE) = (2000, 2000)`. Paste `v` at `[500:1500, 500:1500]` (source-centered).
    - If `--annotate`: draw at `ANNOTATE_POS_XY` in `ANNOTATE_COLOR` using `ANNOTATE_FONT_NAME` at `ANNOTATE_FONT_SIZE`, three lines:
        - `frame {i:05d}`
        - `time  {image_time.isoformat()}Z`
        - `pid   {product_id}`
    - Save `images/image_{i:05d}.png` (Pillow, RGB mode).
6. Stitch: `ffmpeg -y -framerate {EXPORT_FRAMERATE} -i images/image_%05d.png {EXPORT_FFMPEG_ARGS} video.mp4`.

**Not CoG-centered in this turn.** Every frame's source image lands at the same canvas coordinates. Saturn-tracked centering comes in a later turn. CoG values are computed and stored by 4.5 so the later turn can use them.

**Named recipes only.** No `--through-stage` flag; adding new export shapes means adding a new named recipe.


## Diagnostic notebooks

Each stage gets a Marimo notebook under `src/analysis/notebook_<stage>.py`, launched via `inv notebook-<stage>` (each task is its own entry in `tasks.py`, per `CLAUDE.md`).

### `notebook-ingest`
- Bar chart: image count by `target_name`.
- Bar chart: image count by `filter_name`.
- Bar chart: image count by `instrument_name` (sanity — should be entirely NA/WA).
- Timeline: image count per day (should show the approach → flyby → depart envelope).
- Thumbnail grid: 16 random images, `product_id` captions.
- Thumbnail grid: 16 images near closest approach.

### `notebook-qc`
- Table: counts by exclusion reason (`is_hand_flagged_bad`, `is_saturn_target = 0`).
- Timeline: stacked bar of `is_used` true/false per day.
- Thumbnail grid: N excluded images with their reason.

### `notebook-opus`
- One example `opus_geometry` row rendered as a table.
- Distribution plots: `phase_angle_deg`, `sub_spacecraft_latitude_deg`, `ring_intercept_distance_km`.
- Coverage check: count of `image_metadata` rows with vs without a matching `opus_geometry` row.

### `notebook-horizons`
- 3-D plot of Voyager 1 trajectory in Saturn-centered coordinates.
- Timeline of distance to Saturn (log y).
- Timeline of relative speed magnitude.
- Coverage overlay: image timestamps rug-plotted over the Horizons range, red for any that fall outside.

### `notebook-normalize`
- Scatter: `p99` vs `image_time`.
- Scatter: `p99 − p01` vs `image_time`.
- Side-by-side: raw vs rescaled thumbnails for a few frames, with their `(p01, p99)` captioned.

### `notebook-cog`
- Scatter: `cog_row` vs `cog_col` colored by `image_time`.
- Timelines of `cog_row` and `cog_col` vs `image_time`.
- Timelines of `cog_spread_px` and `cog_edge_dist_px` vs `image_time`.
- Thumbnail grid: N frames sampled across the timeline with a CoG dot overlay.


## Testing

`pytest` under `uv`. The full suite runs on every commit via `pre-commit` (per `CLAUDE.md`).

- **Parsers.** Unit tests for `io/pvl.py` and `io/vicar.py` against tiny fixture files under `tests/fixtures/`.
- **Ingest.** Smoke test with a `tests/fixtures/mini_volume.tar.gz` containing 2–3 GEOMED products plus one non-ISS product; assert the non-ISS row is dropped, GEOMED rows are populated, and pickles land with shape `(1000, 1000)` and dtype `float32`.
- **QC.** Unit tests with synthetic `image_metadata` rows: hand-flag list membership, target-name filter, `is_used` truth table.
- **Normalize.** Unit test against a synthetic image with known p01/p99.
- **CoG.** Unit tests against synthetic images with analytically-known centroids (single delta, uniform box, off-center Gaussian).
- **OPUS / Horizons parse-and-load.** Unit tests against committed raw-response fixtures. Fetch is exercised only by a `@pytest.mark.integration` test that hits the network; excluded from the pre-commit default.
- **Pipeline / resumability.** Unit tests using an in-memory SQLite DB: run a stage twice, assert the second run does no work; mark dirty (with and without `--cascade`), assert the third run redoes exactly the affected rows.


## Invoke tasks (`tasks.py`)

Each task declares and runs its dependencies (per `CLAUDE.md`).

- `inv ingest` — run the ingest stage.
- `inv qc` — run QC.
- `inv opus` — run OPUS fetch + parse-and-load.
- `inv horizons` — run Horizons fetch + parse-and-load.
- `inv normalize` — run the normalizer.
- `inv cog` — run the CoG stage.
- `inv run-all` — run everything through `cog` in dependency order.
- `inv export --name basic [--annotate]` — run the untracked export.
- `inv mark-dirty <stage> [--product <pid>] [--cascade]` — dirty control.
- `inv status` — per-stage counts of done vs pending.
- `inv notebook-ingest`, `inv notebook-qc`, `inv notebook-opus`, `inv notebook-horizons`, `inv notebook-normalize`, `inv notebook-cog` — launch the named Marimo notebook.


# claude --resume 6adbc061-e308-4528-8759-9fd559ad3e43
