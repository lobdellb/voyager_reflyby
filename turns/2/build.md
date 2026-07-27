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

# PVL parsing
# Label values meaning "never recorded"; normalized to None by io/pvl.py.
# Matched case-insensitively after stripping quotes and whitespace.
PVL_UNKNOWN_SENTINELS = ("UNK", "UNKNOWN", "N/A", "NULL")
# Fields whose absence (or sentinel value) on a DATA/ GEOMED label fails ingest.
PVL_REQUIRED_FIELDS = ("PRODUCT_ID", "INSTRUMENT_NAME")

# Image geometry
# The shape every usable GEOMED frame must have. Ingest RECORDS deviations;
# QC excludes them (is_expected_shape). Deviation is never an ingest error.
INGEST_EXPECTED_SHAPE = (1000, 1000)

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
EXPORT_SOURCE_SIZE = 1000   # must equal INGEST_EXPECTED_SHAPE; QC guarantees it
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

**Pass 1 — labels.** Extract every `.LBL` file under the volume's `DATA/` subtree (streamed from the archive; no full unpack). Parse each with `voyager_flyby.io.pvl`. **Skip** any label whose `INSTRUMENT_NAME` is missing, or is neither `INSTRUMENT_NA` nor `INSTRUMENT_WA` — non-ISS products never enter the DB. Skip any product whose base name doesn't end in `_GEOMED` — GEOMED only. For accepted labels, upsert one row into `image_metadata`.

Note the `DATA/` restriction is load-bearing: each volume also carries a parallel `BROWSE/` tree whose files are named `{product}_GEOMED.LBL` but are JPG-preview document labels containing none of the imaging keywords (no `PRODUCT_ID`, `INSTRUMENT_NAME`, or `TARGET_NAME`). Only `DATA/` labels describe real products.

`image_metadata` schema. Columns sourced from PVL are populated in Pass 1; `image_lines` / `image_line_samples` come from the decoded array in Pass 2 (so they are `NULL` in the window between the two passes, which is invisible in practice because `pipeline_state('ingest', …)` is only written after Pass 2); the `is_*` / `has_*` columns are populated by `qc`:

| Column                 | Type       | Source                                    | Notes                             |
| ---------------------- | ---------- | ----------------------------------------- | --------------------------------- |
| `product_id`           | TEXT PK    | PVL `PRODUCT_ID`                          | join key everywhere; **required** |
| `image_id`             | TEXT       | PVL `IMAGE_ID`                            | nullable                          |
| `target_name`          | TEXT       | PVL `TARGET_NAME`                         | nullable                          |
| `instrument_name`      | TEXT       | PVL `INSTRUMENT_NAME`                     | one of `INSTRUMENT_NA`/`_WA`; **required** |
| `filter_name`          | TEXT       | PVL `FILTER_NAME`                         | nullable                          |
| `image_time`           | TIMESTAMP  | PVL `IMAGE_TIME`, parsed to UTC datetime  | nullable — see below              |
| `exposure_duration`    | REAL       | PVL `EXPOSURE_DURATION` (seconds)         | nullable                          |
| `scan_mode_id`         | TEXT       | PVL `SCAN_MODE_ID`                        | nullable                          |
| `gain_mode_id`         | TEXT       | PVL `GAIN_MODE_ID`                        | nullable                          |
| `edit_mode_id`         | TEXT       | PVL `EDIT_MODE_ID`                        | nullable                          |
| `pvl_json`             | TEXT       | full PVL dict serialized as JSON          | preserves everything else         |
| `image_lines`          | INTEGER    | VICAR header `NL` (Pass 2)                | actual decoded rows; see below    |
| `image_line_samples`   | INTEGER    | VICAR header `NS` (Pass 2)                | actual decoded cols; see below    |
| `is_hand_flagged_bad`  | INTEGER    | populated by `qc`                         | NULL after ingest, 0/1 after QC   |
| `is_saturn_target`     | INTEGER    | populated by `qc`                         | NULL after ingest, 0/1 after QC   |
| `has_image_time`       | INTEGER    | populated by `qc`                         | NULL after ingest, 0/1 after QC   |
| `is_expected_shape`    | INTEGER    | populated by `qc`                         | NULL after ingest, 0/1 after QC   |
| `is_used`              | INTEGER    | populated by `qc` (computed)              | NULL after ingest, 0/1 after QC   |

**Missing and unknown values.** PDS labels are not uniformly populated. A keyword may be absent entirely, or present with an *unknown sentinel* value — the literal strings `UNK`, `UNKNOWN`, `N/A`, or `NULL` (quoted or bare, case-insensitive) standing in for "this was never recorded". `io/pvl.py` normalizes both cases to Python `None`, which lands as SQL `NULL`. The raw text is still preserved verbatim in `pvl_json`, so nothing is lost.

Consequences:

- **Required fields** (`PRODUCT_ID`, `INSTRUMENT_NAME`): absent or sentinel on a `DATA/` GEOMED label is a genuine structural surprise and **fails the stage** per the error-handling rule below.
- **Nullable fields** (everything else in the table): a `None` is written as `NULL` and the row is still ingested. Ingest's job is to record what the archive says, including that it says nothing.
- Typed fields are only parsed when a value is actually present: `image_time` is parsed to a UTC `datetime` only for non-sentinel values, `exposure_duration` cast to `float` likewise. **Never coerce a sentinel into a value** — no epoch-zero timestamps, no `0.0` exposures, no empty strings. `NULL` is the only representation of "unknown".

This is the specific failure that motivated the rule: `VGISS_6101/DATA/C27830XX/C2783018_GEOMED.LBL` is a dark-current calibration frame carrying `IMAGE_TIME = "UNK"` (also `START_TIME` and `STOP_TIME`). Nine such labels exist in `VGISS_6101`, all with `TARGET_NAME = "DARK"`; the other volumes sampled are clean. Under the pre-fix spec, ingest raised `invalid IMAGE_TIME: 'UNK'` and killed the entire run on the first archive. These frames are calibration data that QC would discard anyway — they must not be allowed to abort the ingest of 20+ volumes.

**Pass 2 — images.** For every `product_id` already in `image_metadata`, extract the matching `.IMG` file. Decode VICAR to a `numpy.ndarray` and cast to `float32` via `voyager_flyby.io.vicar`. Record the decoded array's actual dimensions into `image_lines` / `image_line_samples`. Assert dtype `float32` — that's our own cast, so a violation is our bug and **fails the run**. Do **not** assert the shape. Pickle to `data/cache/images/{product_id}.pkl` (protocol 5) whatever shape came out.

**Image dimensions are data, not a precondition.** The PDS `.LBL` and the `.IMG`'s embedded VICAR header can disagree about image size, and **the VICAR header wins** — it describes the bytes actually present, and `io/vicar.py` must size its read from `NL`/`NS`/`RECSIZE`/`LBLSIZE` in that header and never from the PDS label's `LINES`/`LINE_SAMPLES`.

The motivating case: `VGISS_6113/DATA/C34976XX/C3497646_GEOMED.IMG` decodes to **800×800**. Its `.LBL` claims `LINES = 1000`, `LINE_SAMPLES = 1000`, `RECORD_BYTES = 2000`, `FILE_RECORDS = 1001` — i.e. a 2,002,000-byte file — while the file on disk is 1,283,200 bytes and its VICAR header reads `NL=800 NS=800 RECSIZE=1600 LBLSIZE=3200` (3200 + 800×1600 = 1,283,200 ✓). The label's `1000x1000` is boilerplate copied into every GEOMED label, including the ones where it isn't true. The product is `EDIT_MODE_ID = "1:2"` (half-resolution readout, VICAR `LAB04` confirms `1/ 2 FULL RES`), so 800×800 is the honest size of a genuinely lower-resolution product — not corruption.

Under the pre-fix spec this raised `expected float32 (1000, 1000), got float32 (800, 800)` and killed the run on the 13th archive. That is the same mistake as the `IMAGE_TIME = "UNK"` case: **a usability judgment made in the stage that has no business making it.** Ingest's job is to record what the archive contains; deciding that an 800×800 frame can't be used is QC's job, and QC has `is_expected_shape` for exactly that.

**Scope, measured.** Reading the true `NL`/`NS` from the VICAR header of every `DATA/*_GEOMED.IMG` in all 22 volumes: **17,364 products at 1000×1000 and exactly one at 800×800** — this file. So the fix is not defending against a widespread irregularity; it is defending against the fact that *a single frame out of 17,365, one we don't even want, could abort a multi-hour ingest of 34 GB.* That asymmetry is the entire argument. The cost of the deviation being data-in-a-column instead of an exception is one integer column and one QC predicate; the cost of it being an exception is the whole run.

Do **not** narrow this to a hard-coded exception for `C3497646_GEOMED`. The point isn't that we know about this one file — it's that ingest shouldn't be the stage that dies on an unusable-but-readable frame, whichever frame that turns out to be.

Note this frame would be discarded anyway — `TARGET_NAME = "IAPETUS"` (an optical-navigation frame; the VICAR `LAB05` says `IAPETUS` too, so label and data agree on target), so `is_saturn_target = 0`. It never reaches a downstream stage. It should never have been able to abort ingest.

> **On the previous workaround.** The earlier remedy was to add this product to the hand-curated exclude list. That cannot work in this architecture: `SATURN_BAD_IMAGES_JSON` is read by **QC (§4.2)**, which runs strictly after ingest Pass 2 — the crash happens before anything consults the list. Rather than teach ingest to read an exclude list too (which would split one concern across two stages and make the list load-bearing for crash-avoidance rather than for curation), ingest simply stops failing on shape. The exclude list stays what it is: a human's aesthetic/quality judgment, not a crash guard.

**Error handling.** Any unrecoverable error — corrupt tarball, structurally unparseable `.LBL`, a missing **required** field, an `.IMG` that cannot be decoded at all (unreadable VICAR header, truncated relative to what its *own* header declares), a post-cast dtype that isn't `float32` — **fails the whole stage and stops the run**. No partial ingest, no `ingest_error` column. Fix the offending file (or exclude the archive upstream) and re-run.

Explicitly **not** errors, because they are ordinary archive content rather than structural surprises:

- A missing or unknown-sentinel value in a **nullable** field → recorded as `NULL`, passed downstream for QC to judge.
- An image whose decoded dimensions aren't `INGEST_EXPECTED_SHAPE` → recorded in `image_lines` / `image_line_samples`, passed downstream for QC to judge.
- A `.LBL` whose `LINES`/`LINE_SAMPLES` disagree with the VICAR header → the VICAR header wins, silently; log at debug level if you like, but don't fail.

The dividing line: fail on things we *cannot read*, never on things we read successfully and simply don't want. The second category is QC's to adjudicate, and routing it through QC is what keeps one bad frame in volume 13 from costing a full re-ingest of volumes 1–12.

**Resumability.** For each ingested `product_id`, insert a `pipeline_state('ingest', product_id, now)` row *in the same transaction* as the `image_metadata` upsert + pickle write. On restart, skip anything already recorded. If the pickle is missing on disk, treat that `product_id` as pending.


### 4.2 QC

**Depends on:** `ingest`
**Mutates:** `image_metadata` — sets `is_hand_flagged_bad`, `is_saturn_target`, `has_image_time`, `is_expected_shape`, `is_used`.

Reads `SATURN_BAD_IMAGES_JSON` (a JSON list of `product_id` strings) and, for every row in `image_metadata`, sets:

- `is_hand_flagged_bad = 1 if product_id in bad_list else 0`
- `is_saturn_target   = 1 if target_name == "SATURN" else 0` — strictly. No rings, moons, sky. A `NULL` `target_name` is not `"SATURN"`, so it yields `0`.
- `has_image_time     = 1 if image_time is not NULL else 0`
- `is_expected_shape  = 1 if (image_lines, image_line_samples) == INGEST_EXPECTED_SHAPE else 0`
- `is_used            = 1 if (not is_hand_flagged_bad) and is_saturn_target and has_image_time and is_expected_shape else 0`

QC is where unknown or irregular values become *decisions*. Ingest records what it found; QC decides what disqualifies a frame. Both `has_image_time` and `is_expected_shape` get their own columns rather than being folded silently into `is_used` because both are load-bearing downstream:

- `image_time` — every consumer orders, windows, or filters by it (export ordering, camera-by-date selection, the Horizons fetch window). A frame without a timestamp cannot participate in a timelapse at all.
- image shape — `normalize` (§4.4) and `cog` (§4.5) both hard-code the `[20:980, 20:980]` ROI, and `export` (§4.6) pastes a 1000×1000 source at a fixed `[500:1500, 500:1500]` canvas offset. Every one of those breaks silently or loudly on an 800×800 array. **`is_used = 1` is the contract that lets those stages index without checking**, and this column is what makes the contract true.

Named columns also keep `notebook-qc`'s exclusion-reason table honest: off-target, untimed, and wrong-shape are three different reasons, and we want to see the breakdown rather than infer it from a single `is_used = 0`.

In practice both are belt-and-braces for the currently-known cases — the untimed frames are all `TARGET_NAME = "DARK"` and the single off-shape frame in the whole dataset is `TARGET_NAME = "IAPETUS"`, so all of them already fail `is_saturn_target`. Expect both columns to read `0` for a handful of rows and `1` for everything else; that is the correct, boring outcome. They're specified independently so that a future untimed or half-resolution *Saturn* frame is excluded on purpose rather than by luck. This is the whole point: we don't want correctness resting on a coincidence between two unrelated filters.

**Rescaling instead of excluding is deliberately out of scope.** An 800×800 GEOMED frame could in principle be resampled up to 1000×1000, but its plate scale, reseau grid, and noise characteristics differ from a full-resolution frame, and silently interpolating it into the timelapse would inject a frame that doesn't match its neighbours. If a future turn wants these frames, the resampling belongs in its own stage with its own table — not hidden inside ingest.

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

**Fetch step.** Query JPL Horizons for Voyager 1 (`HORIZONS_TARGET_ID = -31`) state vectors relative to Saturn barycenter (`HORIZONS_CENTER_ID = 6`), at `HORIZONS_CADENCE_MINUTES = 10` cadence, over `[min(image_time) − HORIZONS_PAD_DAYS, max(image_time) + HORIZONS_PAD_DAYS]`. Rows with a `NULL` `image_time` are excluded from the min/max (SQL aggregates already ignore `NULL`, but the query states `WHERE image_time IS NOT NULL` explicitly so the intent is readable). Save the raw response to `data/external/horizons/state.txt`. Idempotent by file presence.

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

**Coverage check.** After load, count non-`NULL` `image_metadata.image_time` values outside `[min(time), max(time)]` in `horizons_state`, and separately log the count of rows whose `image_time` is `NULL` (uncheckable, not out-of-range — don't conflate the two). If either is nonzero, log the count and the out-of-range span. This does **not** fail the stage — the operator decides whether to widen the fetch window.

**Interpolation helper.** `voyager_flyby.db.horizons_state_at(t) -> (state | None, reason | None)` returns `(x, y, z, vx, vy, vz)` via linear interpolation between the two surrounding rows. If `t` is outside the fetched range, returns `(None, reason_string)`; callers decide.

No stage in this turn actually calls the helper — it exists for later turns (Saturn-size prediction for CoG confidence, camera-by-distance selection, etc.).

`pipeline_state` row: `('horizons', '', now)`.


### 4.4 Low-fi histogram normalizer

**Depends on:** `ingest`, `qc`
**Populates:** `histogram_norm(product_id TEXT PK, p01 REAL, p99 REAL)`

For each `image_metadata` row where `is_used = 1` (which, per §4.2, guarantees the array is exactly `INGEST_EXPECTED_SHAPE` — the fixed slice below is safe without re-checking):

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

For each `image_metadata` row where `is_used = 1` (same shape guarantee as §4.4 — the `[20:980, 20:980]` slice and the `999 - r_c` edge arithmetic below both assume 1000×1000, and QC's `is_expected_shape` is what makes that assumption hold):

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
3. Order by `(image_time ASC, product_id ASC)`. Every row reaching this point has a non-`NULL` `image_time` — QC's `is_used` guarantees it — so the ordering is total and the `--annotate` timestamp line can never hit a `NULL`. Export does not re-check.
4. All `filter_name` values pass through untouched. Expect visible brightness/color flicker; addressed in a later turn.
5. For each surviving row (index `i` starting at 0):
    - Load pickle → `image` (float32, 1000×1000).
    - Rescale: `v = np.clip((image - p01) / (p99 - p01), 0, 1) * 255` → `uint8`.
    - Create a black uint8 canvas of shape `(EXPORT_CANVAS_SIZE, EXPORT_CANVAS_SIZE) = (2000, 2000)`. Paste `v` at `[500:1500, 500:1500]` (source-centered). The fixed paste window is safe because `is_used = 1` guarantees a 1000×1000 source; export does not re-check the shape any more than it re-checks `image_time`.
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
- Table: per-column `NULL` counts across `image_metadata` (which fields the archive left unrecorded, and how often).
- Table: counts by `(image_lines, image_line_samples)`, plus the `product_id`s of any row not at `INGEST_EXPECTED_SHAPE`, alongside that row's PDS-label `LINES`/`LINE_SAMPLES` from `pvl_json` so label-vs-data disagreements are visible at a glance.
- Timeline: image count per day (should show the approach → flyby → depart envelope).
- Thumbnail grid: 16 random images, `product_id` captions.
- Thumbnail grid: 16 images near closest approach.

### `notebook-qc`
- Table: counts by exclusion reason (`is_hand_flagged_bad`, `is_saturn_target = 0`, `has_image_time = 0`, `is_expected_shape = 0`), including how many rows fail on more than one reason at once.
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

- **Parsers.** Unit tests for `io/pvl.py` and `io/vicar.py` against tiny fixture files under `tests/fixtures/`. For `vicar.py` specifically: dimensions come from the VICAR header's `NL`/`NS` and the data offset from `LBLSIZE`/`RECSIZE`, so a fixture whose PDS label disagrees with its VICAR header decodes to the **VICAR** shape. For `pvl.py` specifically: every sentinel in `PVL_UNKNOWN_SENTINELS` normalizes to `None` in both quoted and bare form and regardless of case; an absent keyword also yields `None`; a legitimate value that merely *contains* a sentinel substring (e.g. `TARGET_NAME = "UNKNOWN_MOON"`) is **not** nulled.
- **Ingest.** Smoke test with a `tests/fixtures/mini_volume.tar.gz` containing 2–3 full-size GEOMED products plus one non-ISS product, one `BROWSE/` preview label, one product carrying `IMAGE_TIME = "UNK"` (copied from the real `C2783018_GEOMED.LBL`), and one **800×800** product whose `.LBL` claims `LINES = 1000` (mirroring `C3497646_GEOMED`). Assert: the run **completes without raising**; the non-ISS and `BROWSE/` rows are dropped; the `UNK` product is ingested with `image_time IS NULL` while its siblings get real datetimes; the raw `"UNK"` text survives in `pvl_json`; the 800×800 product is ingested with `image_lines = 800`, `image_line_samples = 800` — **taken from the VICAR header, not the mendacious label** — and its pickle round-trips at `(800, 800)`; and the full-size pickles land at `(1000, 1000)`, all `float32`. Separate tests assert that a label missing a **required** field, and an `.IMG` truncated relative to its own VICAR header, each *do* raise.
- **QC.** Unit tests with synthetic `image_metadata` rows: hand-flag list membership, target-name filter (including `target_name IS NULL` → `is_saturn_target = 0`), `has_image_time` from a `NULL` `image_time`, `is_expected_shape` from off-shape dimensions, and the `is_used` truth table across all four inputs. The two cases that matter most, because they're the ones a coincidence currently hides: a Saturn-targeted, un-flagged, *correctly-timed* row with `(800, 800)` dimensions must land on `is_used = 0`, and likewise one with `image_time IS NULL` at full size.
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