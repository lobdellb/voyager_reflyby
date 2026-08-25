# Flyover — how this thing works

Written to get you back up to speed after time away. Part 1 is the user manual:
what to type, what happens, what to do when it doesn't. Part 2 is the developer
explainer: modules, classes, the database, and the conventions that will bite you
if you guess at them.

Companion documents from the same audit:
`spec_drift.md` (SPEC vs code), `code_review.md` (defects — **CR-1/2/3/5 are
fixed; CR-4 down still stand**), `design_review.md` (structure).

---
---

# Part 1 — User manual

## 1.1 What the system does

It turns ~17,000 raw Voyager 1 PDS image products into a single first-person
timelapse of the Saturn flyby.

```
source_files/*.tar.gz          22 PDS archives, read-only
        │
        ▼  ingest              extract labels + images
   image_metadata (17,364 rows) + data/cache/images/*.pkl
        │
        ▼  qc                  which frames are usable  →  14,486 is_used
        │
        ├─▶ opus       external geometry (PDS Ring-Moon node)
        ├─▶ horizons   external trajectory (JPL)
        ├─▶ normalize  per-frame brightness thresholds
        ├─▶ cog        brightness centroid (diagnostic)
        └─▶ spice      WHERE IS SATURN IN THIS FRAME  ← the load-bearing one
                │
                ▼  saturn_centered_scaled
              per-frame zoom, rotation, and centre point
                │
                ▼  inv export
        9,186 source frames + 450 held dwell frames
        = 9,636 PNGs → video.mp4 (5:21 at 30 fps)
```

Everything up to `export` is a **stage**: resumable, tracked in SQLite, skipped
if already done. `export` is not a stage — it is untracked, not resumable, and
writes a fresh timestamped directory every run.

## 1.2 The state of things right now

| | |
|---|---|
| products ingested | 17,364 |
| Saturn-targeted | 14,572 |
| hand-flagged bad | 86 |
| **`is_used`** | **14,486** |
| in the film | 9,186 sources (6,384 narrow angle, 2,802 wide) |
| output frames | 9,636 → 5:21 |
| hand-reviewed | 245 frames of 17,364 (`KI-21`) |
| last render | `output/export_saturn_stabilized_20260824_062848/` |

All stages are complete. `inv run-all` today is a no-op that takes a few minutes
to conclude it has nothing to do.

## 1.3 Commands you will actually use

Everything goes through `uv`. `inv <task>` runs `tasks.py`; each stage task runs
its dependencies first (cheap no-ops if complete).

**Look around**

```bash
inv status                 # per-stage done/pending + SPICE pointing coverage
inv test                   # the suite (268 tests, ~30 s)
inv test --integration     # + the 34 tests needing network / kernels / the real DB
inv lint                   # ruff check + format --check
inv lint --fix             # apply safe fixes and format
```

**Run the pipeline**

```bash
inv run-all                # every stage in dependency order, each exactly once
inv spice                  # one stage (runs ingest + qc first)
```

**Make the video**

```bash
inv export --name saturn_stabilized          # the good one. ~2h PNGs + ~40min encode
inv export --name basic --limit 300          # quick look
inv export --compare                         # basic vs saturn_centered, same frame list
inv export --name saturn_stabilized --annotate   # burn in frame/time/product_id
```

Four recipes, differing **only** in where the source lands on the canvas:

| recipe | placement | speed |
|---|---|---|
| `basic` | source-centred; every frame at the same coordinates | fast |
| `saturn_centered` | SPICE-predicted Saturn centre → canvas centre | fast |
| `saturn_centered_scaled` | …plus per-frame zoom, so apparent size is continuous across the camera switch | slow |
| `saturn_stabilized` | …plus de-rotation, holding Saturn's tilt constant | slowest (~1.2 frames/s) |

`--limit`, `--since` and `--until` only include the dwell section when the frame
list straddles the dwell window; when it doesn't, the section is skipped and the
run says so. (Before turn 12 they broke it silently — `KI-23`.)

**Review images by eye**

All four write the same five-stretch contact sheet, grouped differently:

```bash
inv bad-image-triage       # output/bad_image_triage/{class}/  — the 245 candidates
inv excluded               # output/excluded/                  — the 86 rejects
inv dwell-options          # output/dwell-options/{selected,unselected}/ — the 109 candidates
inv dwell-window-review    # output/dwell-window-review/       — the 93 frames the dwell cut removes
```

Each sheet is one frame under five stretches chosen to fail differently
(`pipeline p1/p99`, `wide p0.5/p99.9`, `asinh`, `flat-fielded`, `equalized`) plus
its row/column mean profiles and measured statistics. A frame unreadable under
`pipeline` but readable under `flat` has good data and a broken brightness model;
a frame empty under all five is empty. Each run also writes an `index.csv` with a
blank `verdict` column to fill in.

**Diagnostic notebooks** (Marimo, one per stage — except
`saturn_centered_scaled`, which has none):

```bash
inv notebook-ingest  notebook-qc  notebook-opus  notebook-horizons
inv notebook-normalize  notebook-cog  notebook-spice
```

`notebook-spice` is the important one: it overlays predicted limb ellipses and
ring circles on real frames. Numbers can agree while a sign convention is
flipped; a ring ellipse landing on the actual rings cannot.

**Redo work**

```bash
inv mark-dirty normalize                    # forget the whole stage
inv mark-dirty spice --product C3492646_GEOMED
inv mark-dirty qc --cascade                 # ...and everything downstream of it
inv reset-derived                           # dry run: what would be dropped
inv reset-derived --yes                     # drop histogram_norm, image_cog,
                                            # spice_geometry, saturn_centered_scaled
```

**`mark-dirty` vs `reset-derived`:** dirty when a *value* changes (you edited
`NORMALIZE_PERCENTILES`). Reset when the *input set* changes (you edited the
labels file, so different products are `is_used`) — dirtying re-runs the stages
but leaves orphan rows for products that are no longer used.

## 1.4 The two files you hand-edit

Both are checked in, under `data/inputs/`. They are the only hand-curated inputs
in the system.

### `image_quality_labels.json` — the single quality input

245 reviewed products. Consumed by `qc` (flags `verdict == "bad"`), by `inv
excluded`, and by the dwell machinery.

```json
"C3492646_GEOMED": {
  "triage_class": "banded",
  "verdict": "good",              // "good" | "bad"  -> qc flags "bad"
  "note": "...",
  "dwell_candidate": true,        // eligible for the dwell section
  "image_time": "...", "instrument": "...", "filter": "..."
}
```

Two rules that are load-bearing:

- **Absent means "nobody looked", not "bad".** The file covers 245 of 17,364; the
  other rule would empty the film.
- **`verdict` describes the source, not renderability.** The 20 `KI-16` frames
  have pristine sources and broken pointing. They are `good`, they stay
  `is_used`, and they render blank. Broken geometry gets its own mechanism.

After editing: `inv reset-derived --yes && inv run-all`.

### `dwell_sequence.json` — which stills reach the film

109 entries, 5 currently `enabled`. Near closest approach the cadence collapses
and the scan platform swings, so those frames never read as motion. The timelapse
**stops** between 1980-11-12 09:55:46 and 1980-11-15 08:19:47 and plays held
stills instead.

```json
{"product_id": "C3494206_GEOMED", "enabled": true, "hold_seconds": 3.0,
 "stretch": "pipeline", "zoom": 2.0, "note": "1980-11-12 22:14 - WA CLEAR"}
```

- `stretch` — one of `pipeline`, `wide`, `asinh`, `flat`, `equalized` (the same
  five functions the review sheets use, so what you chose from is what you get).
- `zoom` — defaults to 2.0, which fills the 2000 px canvas from a 1000 px source
  exactly. A dwell still is **never rotated and ignores the scale schedule**: it
  is a picture being looked at, not a moment in a flyby.
- No fixed section duration — it is `hold_seconds` × however many are enabled.
- Every `product_id` must be flagged `dwell_candidate` in the labels file, and
  its pickle must exist. Both are checked before rendering starts.

No pipeline re-run needed after editing — the export reads it directly. Use `inv
dwell-options` to see all 109 sorted into `selected/` and `unselected/`.

## 1.5 Tuning dials (`src/voyager_flyby/config.py`)

Everything tunable lives there, nowhere else. **Changing a value never
auto-dirties a stage** — you dirty explicitly.

| dial | effect | after editing |
|---|---|---|
| `SCALE_Z_NA_CUT = 0.66` | the single scale-schedule dial: trades wide-angle softness against how much the approach is compressed | `mark-dirty saturn_centered_scaled` |
| `TILT_INBOUND_TARGET_PA_DEG = 47.5`, `TILT_OUTBOUND = 248.5` | Saturn's held tilt per leg — purely aesthetic | same |
| `NORMALIZE_PERCENTILES = (1.0, 99.0)` | brightness stretch | `mark-dirty normalize` |
| `EXPORT_EXCLUDED_FILTERS` | drops SODIUM, CH4_U, CH4_JS from every recipe | nothing — export reads it live |
| `DWELL_WINDOW_START/END`, `DWELL_HOLD_SECONDS` | the dwell cut | nothing |
| `CAMERA_SWITCH_START/END` | when the film switches narrow↔wide | nothing |
| `EXPORT_FRAMERATE = 30`, `EXPORT_CANVAS_SIZE = 2000` | output format | nothing |

## 1.6 Traps that have already cost time

From `AGENTS.md`, still true:

- **`inv export` is two hours plus forty minutes of encoding** for
  `saturn_stabilized`, and produces 4.6 GB of PNGs plus a 415 MB video. The
  unrotated recipes are several times faster.
- **ffmpeg** resolves from `PATH`, falling back to a pip `imageio_ffmpeg` build.
  If neither exists the render still completes and the PNGs are kept — only the
  encode fails. Nothing has to be re-rendered.
- **`pgrep -f "inv export"` matches its own command line.** A wait loop built on
  it never terminates. Poll a file count.
- **`tar ... | head -n` kills tar with SIGPIPE** and silently truncates a
  multi-archive extraction loop after the first archive.
- **Background `nohup` jobs outlive the task that launched them.** "Task
  completed" usually means the *launcher* returned. Check the artifact.
- **A schema change means dropping the table and re-running.** No migrations. A
  value-only change needs `mark-dirty`.
- **Flagging a product bad leaves orphan rows downstream.** They are never
  selected and are harmless, but assert *coverage*, not `rows == is_used`.

And from this audit:

- **The render in `output/export_saturn_stabilized_20260824_062848/` has grey,
  flickering margins** (`KI-22`, fixed in turn 12 but that render predates the
  fix). Do not tune the "blinky filters" work item against it — re-render first.
  It may be most of what you are seeing.

---
---

# Part 2 — Developer explainer

## 2.1 Module map

```
src/voyager_flyby/
├── config.py       every tunable, absolute paths from REPO_ROOT. 181 lines.
├── db.py           connect(), timestamp adapters, pipeline_state helpers.
├── pipeline.py     Stage base class, dependency graph, dirty-tracking. 114 lines.
├── stages/
│   ├── ingest.py               archives  -> image_metadata + pickles
│   ├── qc.py                   labels    -> is_used
│   ├── opus.py                 HTTP      -> opus_geometry
│   ├── horizons.py             HTTP      -> horizons_state
│   ├── normalize.py            pickles   -> histogram_norm
│   ├── cog.py                  pickles   -> image_cog
│   ├── spice.py                kernels   -> spice_geometry, spice_kernels
│   └── saturn_centered_scaled.py  geometry -> zoom / rotation / centre
├── spice_geom.py   pure geometry maths. numpy only, NO spiceypy. testable offline.
├── scale_schedule.py  scale/centre/rotation maths. numpy only, NO db/PIL/spice.
├── export.py       the renderer + recipes + ffmpeg. 804 lines. The messy one.
├── dwell.py        the held-stills list (not the rendering).
├── triage.py       five stretches + statistics + classifier + contact sheets.
└── io/
    ├── pvl.py      PDS3 label text -> dict (wraps the `pvl` PyPI package)
    └── vicar.py    VICAR binary -> numpy float32. Strict; raises on anything odd.

src/analysis/notebook_*.py   Marimo diagnostics, one per stage (7 of 8)
```

**The split that matters:** `spice_geom.py` and `scale_schedule.py` contain all
the hard maths and import only numpy. They unit-test with no fixtures, no
kernels, no database, and therefore run inside pre-commit. `stages/spice.py` is
the thin kernel-dependent shell around `spice_geom`. Preserve this split — it is
why the test suite is 30 seconds instead of unrunnable.

## 2.2 The stage abstraction

```python
class Stage:
    name: str = ""
    depends_on: tuple[str, ...] = ()
    def run(self, conn: sqlite3.Connection) -> None: ...
```

That is the whole interface. `pipeline.registry()` returns the eight instances;
`dependency_order()` topologically sorts; `run_with_deps()` runs upstream first;
`dependents_of()` + `mark_dirty()` handle cascading.

Every `run()` follows the same five-line shape:

```python
conn.execute(SCHEMA); conn.commit()                  # CREATE TABLE IF NOT EXISTS
done = db.done_ids(conn, self.name)                  # what's finished
rows = conn.execute("... WHERE is_used = 1")         # the input set
pending = [r for r in rows if r["product_id"] not in done]
for i, row in enumerate(pending):
    ... compute ...
    conn.execute("INSERT OR REPLACE INTO <table> ...")
    db.mark_done(conn, self.name, row["product_id"])
    if (i + 1) % COMMIT_EVERY == 0: conn.commit()
conn.commit()
```

**Dependencies:**

```
ingest ──┬─▶ qc ──┬─▶ normalize
         │        ├─▶ cog
         │        └─▶ spice ──▶ saturn_centered_scaled
         ├─▶ opus
         └─▶ horizons
```

## 2.3 The database

One file: `data/cache/voyager_cache.sqlite`. One table per stage, named after the
stage. `product_id` (e.g. `C3492646_GEOMED`, from PVL `PRODUCT_ID`) is the join
key everywhere except `horizons_state`, which is time-indexed.

| table | rows | key columns |
|---|---|---|
| `image_metadata` | 17,364 | `product_id` PK, `image_time`, `instrument_name`, `filter_name`, `target_name`, `pvl_json` (the whole label), `source_archive`, and the three QC columns |
| `pipeline_state` | 111,443 | `(stage, product_id)` PK, `completed_at` |
| `histogram_norm` | 14,486 | `p01`, `p99` |
| `image_cog` | 14,486 | `cog_row/col`, `cog_spread_px`, `cog_edge_dist_px` |
| `spice_geometry` | 14,486 | `saturn_col/row`, `saturn_eq_radius_px`, `pole_pos_angle_deg`, `has_pointing`, `pointing_dt_s`, + raw `cmatrix_json` / `state_json` |
| `saturn_centered_scaled` | 14,486 | `zoom`, `rotation_deg`, `center_row/col`, `centering`, `regime` |
| `opus_geometry` | 17,364 | curated columns + full `opus_json` |
| `horizons_state` | 100,760 | `time` PK, `x/y/z_km`, `vx/vy/vz_km_s` |
| `spice_kernels` | 10 | filename, url, bytes, sha256, fetched_at |

### Resumability

`pipeline_state` is deliberately **two-state**: a row means done, no row means
pending. There is no third state, no error column, no partial flag. Eleven turns
in, this has not needed amending.

Three rules make it work:

1. Completion is written in the same transaction as the data (except ingest — see
   §2.4).
2. **Absent data on disk overrides "done".** `ingest` treats a `product_id` with a
   missing pickle as pending; `opus` and `spice` do the same for their cached
   responses.
3. `horizons` is stage-scoped: its row is `('horizons', '', now)`.

### Timestamps

`TIMESTAMP` column affinity plus `detect_types=PARSE_DECLTYPES | PARSE_COLNAMES`.
Written as UTC-aware `datetime`, read back as UTC-aware `datetime`. Naive
datetimes raise. `PARSE_COLNAMES` is there so aggregates can be annotated —
expressions have no declared type:

```sql
SELECT MIN(image_time) AS "lo [TIMESTAMP]" FROM image_metadata
```

### Pickles

`data/cache/images/{product_id}.pkl` — protocol 5, `numpy.ndarray[float32]`,
shape `(1000, 1000)`. Written to `.pkl.tmp` and renamed, so a crash never leaves
a half-file that `exists()` would call done.

## 2.4 Stage-by-stage

### `ingest`

Two passes per archive, because gzip has no random access and each pass streams
the whole tarball.

- **Pass 1** reads every `DATA/**/*.LBL`, keeps only ISS products (`INSTRUMENT_NA`
  / `_WA`) whose name ends `_GEOMED`, and upserts `image_metadata`.
- **Pass 2** reads every `DATA/**/*.IMG` for a known product, decodes VICAR to
  float32, pickles it, and marks done.

Fast path: `source_archive` (indexed) lets Pass 1 skip an archive entirely when
every product from it is already done. Without the index this was a full scan of
the fattest table, 22 times, before any real work.

Two behaviours worth knowing:

- **`image_time` may be NULL** — dark-current calibration frames carry `"UNK"`.
  Downstream code that assumes non-NULL should filter on `is_used`.
- **800×800 products are rejected, not failed.** Some GEOMED products are reduced
  readouts whose PDS label still claims 1000×1000; only the VICAR header tells the
  truth. Ingest warns, **deletes the Pass-1 row**, and continues. `SPEC.md` still
  says this fails the run (D-1).

### `qc`

Three columns on `image_metadata`, no table of its own:

```
is_hand_flagged_bad = labels[pid].verdict == "bad"     (absent -> not flagged)
is_saturn_target    = target_name == "SATURN"          (strictly; no rings/moons)
is_used             = not flagged AND saturn target
```

Logs how many labelled products matched a row, so a mis-keyed file shows up in
the log instead of silently flagging nothing.

### `normalize` / `cog`

Both load the pickle and compute percentiles over the frame minus a 20 px border.
`normalize` stores only the two thresholds — the rescale is applied on the fly
wherever the image is displayed, so there are no second-generation pickles.
`cog` recomputes its own local percentiles rather than reading `histogram_norm`,
so it stays correct if the normalizer's ROI changes.

**`cog`'s outputs are raw diagnostics on purpose.** No derived `cog_confidence`
scalar: `cog_edge_dist_px` is not a "trust me less" signal (close-approach frames
legitimately have Saturn part-way off frame) and `cog_spread_px` is not comparable
across the dataset without Saturn's predicted size (`KI-6`).

### `spice` — the one that makes the film possible

The PDS archives contain **no camera pointing**. `INDEX.TAB` carries only
identification and instrument state. Voyager's scan platform swivelled
independently of the spacecraft, so trajectory alone cannot say where the camera
looked. Pointing must come from NAIF kernels.

~40 MB of kernels are downloaded once to `data/external/spice/`, each recorded in
`spice_kernels` with a sha256. The two doing the real work are the **C-kernels**
`vg1_sat_qmw_na.bc` / `vg1_sat_qmw_wa.bc` — reconstructed camera pointing, one
record per shutter event.

Per image, evaluated at **shutter close** (`image_time` = PVL `STOP_TIME`, which
is how the C-kernel was sampled):

```
utc2et → sce2c → spacecraft clock
ckgp(-31001 or -31002, sclk, tol)  →  the 3×3 C-matrix   ← the only source of twist
spkezr(699, et, J2000, "LT+S", -31) →  Saturn's state relative to us
project:  col = 499.5 + degrees(atan2(x, z)) / plate_scale
          row = 499.5 + degrees(atan2(y, z)) / plate_scale
```

Gotchas, all previously paid for:

- **C-kernel ids are `-31001`/`-31002`.** The *instrument* kernels use
  `-31101`/`-31102` and do not work with `ckgp`.
- **`SPICE_TARGET_ID = 699`** (Saturn body centre), not barycenter 6.
- **Pixel positions are unbounded.** Near closest approach Saturn's centre
  legitimately lands thousands of pixels outside the frame with a radius of tens
  of thousands. That is correct output.
- **`SPICE_CK_TOLERANCE_SEC = 800` is deliberately wide** so nothing is discarded;
  `pointing_dt_s` records the signed offset actually used. Filter on
  `ABS(pointing_dt_s)` in a query rather than re-running with a tighter tolerance
  (`KI-7`). ~96.6% of images have a record at their own shutter close.
- **The pointing is a strong prior, not truth**: ~30 px absolute, ~11 px
  frame-to-frame, inherited from the un-navigated SEDR (`KI-5`). And ~20 frames
  have records that are *fresh but wrong* by thousands of pixels — they render
  blank (`KI-16`).
- **Deliberately no derived flags.** No `saturn_in_frame`, no "pointing is good"
  boolean. Both are one comparison away from stored columns and a threshold chosen
  now would be wrong later.

### `saturn_centered_scaled` — the schedule

The two cameras' plate scales differ by `R = s_WA / s_NA = 7.4956`, so a hard
camera switch pops Saturn's apparent size by that factor.

**The fix is to schedule the output scale, not the zoom.** The scheduled quantity
is `σ`, degrees per *canvas* pixel. Saturn's displayed diameter is

```
D = θ / σ          θ = true angular diameter
```

which contains **no camera term**, so a pop at a camera change is structurally
impossible rather than something the schedule arranges. Each frame derives its
own magnification `z = plate_scale / σ`; the familiar `z_WA = R · z_NA` falls out.

Four regimes, three anchors, one dial (`SCALE_Z_NA_CUT = 0.66`):

| regime | camera | σ | z |
|---|---|---|---|
| A approach | NA | `s_NA` → `σ_cut` | 1.00 → 0.66 |
| B closing | WA | `σ_cut` → `s_WA` | 4.95 → 1.00 |
| C receding | WA | `s_WA` → `σ_cut` | 1.00 → 4.95 |
| D departure | NA | `σ_cut` → `s_NA` | 0.66 → 1.00 |

**Interpolation is geometric in `log θ`, not in time.** Load-bearing: displayed
size is monotonic exactly when Saturn grows faster than σ coarsens. Interpolating
on time lets Saturn shrink while the spacecraft is closing.

The stage also stores two things the export just obeys:

- **`center_row` / `center_col`** — the source pixel that lands at the canvas
  centre. Saturn's predicted position normally; the **frame centre** inside a
  degraded-pointing window. Because it is one free point, nothing downstream needs
  a centring-mode branch.
- **`rotation_deg = tilt_target(t) − pole_pos_angle_deg`** — holds Saturn's pole
  at a constant angle per leg (47.5° inbound, 248.5° outbound). The distinction
  is **tilt versus wobble**: a constant tilt is wanted, the frame-to-frame
  variation is not. Zero inside degraded windows — if the pointing is untrusted
  enough to stop centring on it, it is untrusted enough not to rotate by it.

**Degraded-pointing windows** (`1980-10-29..11-01`): the C-kernel has a three-day
hole where pointing is borrowed from *unrelated* observations up to 12.8 minutes
away. There, the stage records `centering = 'source'` and the export selects wide
angle — not because WA's error is smaller (canvas error is `e/σ`, identical for
both) but because its field covers 253% of the canvas against NA's 34%, so Saturn
stays whole instead of being truncated while it drifts.

## 2.5 The export path

`export.py` is the least tidy module and the one you are most likely to touch.
Read `design_review.md` before extending it.

### Selection — `select_frames()`

```sql
SELECT ... FROM image_metadata
JOIN histogram_norm USING (product_id)
LEFT JOIN spice_geometry USING (product_id)
LEFT JOIN saturn_centered_scaled USING (product_id)
WHERE is_used = 1 ORDER BY image_time ASC, product_id ASC
```

then in Python: camera-by-date (`select_camera`), drop
`EXPORT_EXCLUDED_FILTERS` (a NULL filter is **kept** — unknown must not mean
excluded), apply `--since`/`--until`, drop anything strictly inside the dwell
window, truncate to `--limit`.

One frame list, built once, shared by every recipe in the run. That is what makes
`--compare` honest.

### Placement — `RECIPES`

Each recipe is a function `row → Placement | None`:

```python
class Placement(NamedTuple):
    zoom: float
    rotation_deg: float
    center_row: float    # source pixel that lands at the canvas centre
    center_col: float
```

`None` means "no usable geometry" → source-centred fallback, counted in the run
summary.

### Rendering — the part with the sharp edge

```python
if placement.zoom == 1.0 and not placement.rotation_deg:
    canvas = paste_on_canvas(rescale(image, p01, p99), offset)   # quantize → paste
else:
    placed = place_on_canvas(image, zoom, rotation, center_row, center_col)
    canvas = rescale(placed, p01, p99)                           # paste → quantize
```

**This fork was `KI-22`.** The second branch built a float canvas of *zeros* and
rescaled it afterwards; `p01` is negative on 89% of frames, so the uncovered area
came out grey and flickering rather than black. It now passes `fill=row["p01"]`,
which rescales to exactly 0. The fork itself is still there, and is still the
underlying fault — see `design_review.md` §3.3 before you extend anything here.

Two deliberate details in the slow path:

- **Two resampling steps, not one.** A Lanczos `resize` for the scale, then an
  affine rotation at 1:1. A single affine would be nicer, but PIL's `transform`
  offers only NEAREST/BILINEAR/BICUBIC and samples pointwise — using it to
  *reduce* (regime A runs at zoom 0.66) would alias, because unlike `resize` it
  does not widen the filter support. Rotating at 1:1 cannot alias. When
  `rotation_deg == 0` step 2 is skipped entirely.
- **Resampling happens in float32, before the percentile rescale**, because
  resampling models a linear-radiance process while the rescale clips. One
  quantization, at the end. The crop carries a filter margin that is deliberately
  *not* trimmed — pasted at the returned offset it falls outside the canvas,
  keeping the resampling artifacts off-screen.

### The dwell splice

```python
for position, row in enumerate(frames):
    if position == dwell_at:                 # dwell_at = split_at_dwell(frames)
        index = _render_dwell_section(...)   # advances index by sum(repeat)
    index += 1
    ... render row ...
```

Two counters advancing at different rates: `position` into the source list,
`index` into output frames. A still is rendered **once** and its PNG copied for
the rest of its hold, so ffmpeg still sees one gapless numbered sequence at a
fixed frame rate — no concat demuxer, no variable frame rate. That copy mechanism
is the primitive future work item 7 (time warping) will generalise.

### Output

```
output/export_{recipe}_{yyyyMMdd_hhmmss}/
├── images/image_00000.png ...
├── frames.csv
└── video.mp4
```

`frames.csv` has one row per **output** frame:

```
frame,product_id,image_time,instrument,filter_name,kind,centering,stretch,hold_index
```

It exists because a frame number stops resolving the moment the database moves
on — `is_used` changes and the index→`product_id` mapping is void. A render has
to carry its own index. Rows are flushed as frames are written, so a run that
dies part-way still leaves a usable record.

## 2.6 Conventions that will bite you

- **Pixel coordinates:** `(row, col)`, row 0 at top, col 0 at left. Optical axis
  assumed at `(499.5, 499.5)` — an **untested assumption**; GEOMED is a resampled
  product and nothing guarantees the axis landed at grid centre. Any offset is
  buried inside the ~30 px SEDR error, which is also why it cannot be measured.
- **Position angles:** counter-clockwise from image-right, with the row axis
  flipped so 90° is visually up: `degrees(atan2(-(Δrow), Δcol)) mod 360`. Measured
  with a short arm that scales with range (`arm_km = distance × 1e-4`) so the value
  does not depend on how large Saturn appears — a fixed-length arm made
  `ring_pos_angle` and `pole_pos_angle` drift up to 3° from their exact 90°
  separation on the biggest frames.
- **`rotation_deg` is applied CCW.** Verified: `place_on_canvas(..., +30°)` moves
  a feature from PA 90° to PA 118.7°, so `rotation_deg = target − pole_pa` lands
  the pole on `target`.
- **`ring_opening_deg` is positive when the northern ring face is visible**, and
  equals `sub_sc_lat_deg` exactly (the rings lie in Saturn's equatorial plane).
- **Saturn is stored with two radii** — it is ~10% oblate and it is plainly
  visible. Semi-minor of the projected limb is
  `sqrt(polar²cos²B + equatorial²sin²B)`, oriented along the projected pole.
- **Plate scales:** use `PLATE_SCALE_NA/WA` from config (the resampled 1000×1000
  GEOMED values, 0.0004496 / 0.00337 deg/px). These differ from the instrument
  kernels' nominal raw-frame FOVs — per-image code should read the value from
  `pvl_json["IMAGE"]["HORIZONTAL_PIXEL_FOV"]`.

## 2.7 Testing

`uv run pytest` — 258 tests, ~30 s, run on every commit by pre-commit alongside
`ruff`. `-m ""` includes the 34 `@pytest.mark.integration` tests that need the
network, the 40 MB kernel set, or the populated cache DB.

Fixtures are **byte-exact captured artifacts**: `real_vicar_header.bin` must be
exactly 2000 bytes to match its own `LBLSIZE=2000`; the Horizons response is
fixed width. `tests/fixtures/` is excluded from the `end-of-file-fixer` and
`trailing-whitespace` hooks, which would rewrite them in place.

`tests/conftest.py` gives you `conn` (in-memory DB), `source_dir` (a
`source_files`-like directory holding a generated 2–3 product mini volume), and
`images_dir`.

**Gap that `KI-22` came through, now partly closed:** every test in
`test_export.py` used to exercise a placement *function*, and none rendered a
frame through `run_export` and asserted a pixel value.
`test_uncovered_canvas_is_black_on_every_render_path` now does, across all four
(recipe, zoom, rotation) combinations. Extend that one rather than adding more
function-level tests — *test the path, not just the data* (`KI-10`).

## 2.8 Where to look for what

| question | file |
|---|---|
| "why is this frame excluded?" | `stages/qc.py`, `data/inputs/image_quality_labels.json` |
| "why is Saturn here and not there?" | `stages/spice.py`, `spice_geom.py`, `notebook_spice.py` |
| "why is it this big?" | `scale_schedule.py`, `stages/saturn_centered_scaled.py` |
| "why is it turned that way?" | `scale_schedule.rotation_for`, `config.TILT_*` |
| "why is this frame dark / washed out?" | `stages/normalize.py`, `triage.py` stretches |
| "which frames are in the film?" | `export.select_frames` |
| "which output frame is which source?" | `frames.csv` in the export directory |
| "what's broken and known?" | `KNOWN_ISSUES.md` — 21 entries, `KI-N` ids are stable |
| "how does it work now?" | `SPEC.md` — living, present tense |
| "what changed in turn N?" | `turns/N/brief.md` + `plan.md` — frozen |

## 2.9 Suggested next moves

1. **Re-render.** `KI-22`, `KI-23` and `KI-24` are fixed in the code, but the
   only full render on disk still has the flickering margins. Nothing about the
   film can be judged until a clean one exists.
2. **Correct D-1 and D-2 in `spec_drift.md`** — those two would each cause a real
   failure for anyone rebuilding from the spec, and are a fifteen-minute edit.
3. Then item 4 (registration), which is where the visible quality gain is —
   ideally after the `timeline`/`render` extraction in `design_review.md` §4,
   which is mostly deletion and makes item 4 a producer of two floats instead of
   another branch in the zoom fork.
