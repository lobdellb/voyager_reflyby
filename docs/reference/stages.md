# Reference: the pipeline stages

What each stage reads, computes and stores, in enough detail to rebuild it. For
the idea behind the stages read `docs/how-it-works.md` first; for the machinery
every stage shares (completion rows, fingerprints, the expensive gate, the
geometry model) see `docs/code-structure.md`. How long each stage takes is in
`docs/building-the-film.md`.

## Overview

| Stage | Task | Table(s) | `depends_on` | Expensive |
| ----- | ---- | -------- | ------------ | --------- |
| `ingest`    | `inv ingest`    | `image_metadata` + `data/cache/images/*.pkl`  | —                    | yes |
| `qc`        | `inv qc`        | mutates `image_metadata` (adds QC columns)    | `ingest`             | |
| `opus`      | `inv opus`      | `opus_geometry`                               | `ingest`             | yes (network) |
| `horizons`  | `inv horizons`  | `horizons_state`                              | `ingest`             | yes (network) |
| `normalize` | `inv normalize` | `histogram_norm`                              | `ingest`, `qc`, `spice` | yes |
| `cog`       | `inv cog`       | `image_cog`                                   | `ingest`, `qc`       | yes |
| `spice`     | `inv spice`     | `spice_geometry`, `spice_kernels`             | `ingest`, `qc`       | |
| `saturn_centered_scaled` | `inv saturn-centered-scaled` | `saturn_centered_scaled` | `ingest`, `qc`, `spice` | yes |
| `orb_features` | `inv orb-features` | `orb_features`                       | `ingest`, `qc`, `normalize`, `saturn_centered_scaled` | yes |
| `orb_blemishes` | `inv orb-blemishes` | `orb_blemishes`, `orb_blemish_map`   | `orb_features`       | |
| `orb_matches` | `inv orb-matches` | `orb_matches`                          | `orb_blemishes`      | yes |
| `rotation_fix` | `inv rotation-fix` | `rotation_fix`, `rotation_fix_episodes` | `orb_matches`, `normalize`, `cog` | |
| `orb_links` | `inv orb-links` | `orb_links`                                | `rotation_fix`       | |
| `orb_solve` | `inv orb-solve` | `orb_solve`                                | `orb_links`, `cog`   | |
| `repair_mask` | `inv repair-mask` | `repair_mask` + `data/cache/repair_masks/{WAC,NAC}.npy` | `ingest` | |

The six ORB stages place the film. `repair_mask` serves only the colour film.
Three tables from retired stages (`register`, `register_jump` and `image_limb`)
are still in the database; nothing reads them.

Every per-image table is keyed by `product_id` (from PVL `PRODUCT_ID`, e.g.
`C1636936_GEOMED`), the join key across the whole database. `horizons_state` is
the one exception: it is indexed by time.

One fact about the source data shapes several stages: **the PDS archives contain
no camera pointing.** `INDEX.TAB` / `CUMINDEX.TAB` carry only identification and
instrument-state columns, so where Saturn is in a frame has to come from OPUS or
from the NAIF SPICE kernels.

## Ingest (`ingest`)

**Depends on:** —
**Produces:** `image_metadata` rows + `data/cache/images/{product_id}.pkl`

Processes each `.tar.gz` archive under `SOURCE_FILES_DIR` in two passes.

**Pass 1 — labels.** Extract every `.LBL` file (streamed from the archive; no
full unpack). Parse each with `voyager_flyby.io.pvl`. **Skip** any label whose
`INSTRUMENT_NAME` is neither `INSTRUMENT_NA` nor `INSTRUMENT_WA` — non-ISS
products never enter the DB. Skip any product whose base name doesn't end in
`_GEOMED` — GEOMED only. For accepted labels, upsert one row into
`image_metadata`.

`image_metadata` schema — every column is populated at ingest time except the QC
columns (populated by `qc`):

| Column                 | Type       | Source                                    | Notes                             |
| ---------------------- | ---------- | ----------------------------------------- | --------------------------------- |
| `product_id`           | TEXT PK    | PVL `PRODUCT_ID`                          | join key everywhere               |
| `image_id`             | TEXT       | PVL `IMAGE_ID`                            |                                   |
| `target_name`          | TEXT       | PVL `TARGET_NAME`                         |                                   |
| `instrument_name`      | TEXT       | PVL `INSTRUMENT_NAME`                     | one of `INSTRUMENT_NA`/`_WA`      |
| `filter_name`          | TEXT       | PVL `FILTER_NAME`                         |                                   |
| `image_time`           | TIMESTAMP  | PVL `IMAGE_TIME`, parsed to UTC datetime  | equals shutter close (`STOP_TIME`)|
| `exposure_duration`    | REAL       | PVL `EXPOSURE_DURATION` (seconds)         |                                   |
| `scan_mode_id`         | TEXT       | PVL `SCAN_MODE_ID`                        |                                   |
| `gain_mode_id`         | TEXT       | PVL `GAIN_MODE_ID`                        |                                   |
| `edit_mode_id`         | TEXT       | PVL `EDIT_MODE_ID`                        |                                   |
| `pvl_json`             | TEXT       | full PVL dict serialized as JSON          | preserves everything else         |
| `source_archive`       | TEXT       | name of the `.tar.gz` the product came from | see below                       |
| `is_hand_flagged_bad`  | INTEGER    | populated by `qc`                         | NULL after ingest, 0/1 after QC   |
| `is_saturn_target`     | INTEGER    | populated by `qc`                         | NULL after ingest, 0/1 after QC   |
| `is_used`              | INTEGER    | populated by `qc` (computed)              | NULL after ingest, 0/1 after QC   |

`source_archive` is load-bearing, not merely informational: Pass 2 uses it to
decide whether an archive still has outstanding work without reopening it.
Streaming a 2.5 GB tarball to discover there is nothing to do is the cost it
avoids. It carries an index (`idx_image_metadata_source_archive`) because that
check runs once per archive on every pipeline run, and `image_metadata` rows are
fat — `pvl_json` holds the whole label — so the unindexed version scanned the
largest table in the database twenty-two times before any stage did real work.

**Pass 2 — images.** For every `product_id` already in `image_metadata`, extract
the matching `.IMG` file. Decode VICAR to a `numpy.ndarray` and cast to `float32`
via `voyager_flyby.io.vicar`. Assert shape `(EXPORT_SOURCE_SIZE, EXPORT_SOURCE_SIZE)
== (1000, 1000)` and dtype `float32`. Any deviation fails the run. Pickle to
`data/cache/images/{product_id}.pkl` (protocol 5).

**Error handling.** Any unrecoverable error — corrupt tarball, unparseable
`.LBL`, undecodable `.IMG`, unexpected image shape/dtype — **fails the whole
stage and stops the run**. No partial ingest, no `ingest_error` column. Fix the
offending file (or exclude the archive upstream) and re-run.

**Resumability.** For each ingested `product_id`, insert a
`pipeline_state('ingest', product_id, now)` row *in the same transaction* as the
`image_metadata` upsert + pickle write. On restart, skip anything already
recorded. If the pickle is missing on disk, treat that `product_id` as pending.


## QC (`qc`)

**Depends on:** `ingest`
**Mutates:** `image_metadata` — sets `is_hand_flagged_bad`, `is_saturn_target`,
`is_used`.

Reads `IMAGE_QUALITY_LABELS_JSON` — the hand review, keyed by `product_id` —
and `MARKED_BAD_JSON` — the frames marked bad in the annotation tool, keyed the
same way; a missing file means no marks — and, for every row in `image_metadata`,
sets:

- `is_hand_flagged_bad = 1 if labels[product_id].verdict == "bad" or product_id in marks else 0`
- `is_saturn_target   = 1 if target_name == "SATURN" else 0` — strictly. No
  rings, moons, sky.
- `is_used            = 1 if (not is_hand_flagged_bad) and is_saturn_target else 0`

Two rules about the labels are load-bearing:

- **A product absent from the file is not flagged.** Absence means "nobody has
  looked", not "it is bad". The file covers 264 products of 17,364; the other
  rule would empty the film.
- **`verdict` describes the source, not renderability.** The frames whose camera
  pointing record is fresh but wrong have pristine sources: they are labelled
  `good` and stay `is_used`, and the pointing check in `saturn_centered_scaled`
  (*Pointing the pixels contradict*, below) deals with their geometry. Broken
  geometry gets its own mechanism rather than borrowing this field; an earlier
  bare list of bad ids, with no reasons, mixed the two up.

The run prints how many labelled products matched a row in `image_metadata`, so a
mis-keyed file is visible in the log instead of silently flagging nothing.

QC runs over every `image_metadata` row each time it is marked dirty — the whole
table is cheap. Inserts one `pipeline_state('qc', product_id, now)` row per
processed row. Its config fingerprint is `__VERSION__` alone: it reads no other
config key, and the labels file's path is excluded as a location, so **an edit
to the labels file is not detected** — run `inv mark-dirty qc` after one.

Counts as of December 2026: 17,364 products, of which 14,572 are Saturn-targeted and 138 are
flagged bad (105 by the labels file, 33 by `marked_bad.json`), leaving **14,434
`is_used`**. The labels file covers 264 products (159 good, 105 bad).

19 rejections are `triage_class: "archive_half_scale"` — frames
whose `_CALIB` product in the PDS archive renders the scene at half scale while
the `_RAW` image is correct. They are excluded rather than recovered:
the raw data is intact, but reconstructing them means writing our own
calibration path.

Flagging a product bad leaves orphan rows in downstream stage tables. They are
never selected, so no re-run is required after a QC-only change — but queries
must assert coverage, not `rows == is_used`.

Downstream stages filter on `is_used = 1`.

There is no `is_iss_instrument` column: Pass 1 already dropped non-ISS rows.


## OPUS geometry (`opus`)

**Depends on:** `ingest`
**Populates:** `opus_geometry` (fetch + parse-and-load split)

**Fetch step.** For each `product_id` in `image_metadata`, query the PDS
Ring-Moon Systems Node OPUS metadata API
(`https://opus.pds-rings.seti.org/opus/api/metadata/{opus_id}.json`) and save the
raw JSON to `data/external/opus/{product_id}.json`. Idempotent: skip fetch if the
raw file already exists. The `opus_id` is derived from the label's
`INSTRUMENT_HOST_NAME` + `MISSION_PHASE_NAME` + the product's C-number, e.g.
`vg-iss-1-s-c3250013`. Connection-level failures retry with backoff; HTTP error
statuses fail the run.

**Parse-and-load step.** Read each raw JSON, flatten all sections into one
namespace, and upsert into `opus_geometry`. The curated column set is what
`notebook-opus` needs; the full response is preserved in `opus_json` so exposing
a new field never requires a re-fetch.

| Column                          | Type    | OPUS field slug                                        |
| ------------------------------- | ------- | ------------------------------------------------------ |
| `product_id`                    | TEXT PK |                                                        |
| `phase_angle_deg`               | REAL    | `SURFACEGEOsaturn_centerphaseangle1`                   |
| `sub_spacecraft_latitude_deg`   | REAL    | `SURFACEGEOsaturn_subobserverplanetographiclatitude1`  |
| `sub_spacecraft_longitude_deg`  | REAL    | `SURFACEGEOsaturn_subobserverIAUlongitude1`            |
| `ring_intercept_distance_km`    | REAL    | `RINGGEOringcenterdistance1`                           |
| `opus_json`                     | TEXT    | full OPUS response as JSON                             |

`pipeline_state` row per processed `product_id`.

**Coverage.** OPUS geometry is populated for only 8,096 of 14,434 `is_used`
images (56%). It is entirely absent for December 1980 — the whole departure leg.
The mission/instrument metadata sections are present for 100%; the ring and
Saturn-surface geometry sections are the ones that are missing.

**The `1` and `2` suffixes are bounds, not values.** OPUS reports most geometry
as a range over the image footprint: `…1` is the lower bound and `…2` the upper.
Phase angle is therefore read from the disc-centre field, `centerphaseangle1`;
the two sub-spacecraft fields are true scalars (`…1 == …2`).


## Horizons state (`horizons`)

**Depends on:** `ingest`
**Populates:** `horizons_state` (fetch + parse-and-load split, stage-scoped)

**Fetch step.** Query JPL Horizons for Voyager 1 (`HORIZONS_TARGET_ID = -31`)
state vectors relative to Saturn barycenter (`HORIZONS_CENTER_ID = 6`), at
`HORIZONS_CADENCE_MINUTES = 10` cadence, over
`[min(image_time) − HORIZONS_PAD_DAYS, max(image_time) + HORIZONS_PAD_DAYS]`.
Save the raw response to `data/external/horizons/state.txt`. Idempotent by file
presence. The reference frame is **Ecliptic of J2000.0** (not equatorial), and
the trajectory solution is `Voyager_1_ST+refit2022_m`.

**Parse-and-load step.** Parse the `$$SOE..$$EOE` CSV block into `horizons_state`:

| Column       | Type         |
| ------------ | ------------ |
| `time`       | TIMESTAMP PK |
| `x_km`       | REAL         |
| `y_km`       | REAL         |
| `z_km`       | REAL         |
| `vx_km_s`    | REAL         |
| `vy_km_s`    | REAL         |
| `vz_km_s`    | REAL         |

**Coverage check.** After load, count `image_metadata.image_time` values outside
`[min(time), max(time)]` in `horizons_state`. If nonzero, log the count and the
out-of-range span. This does **not** fail the stage — the operator decides
whether to widen the fetch window.

**Interpolation helper.** `voyager_flyby.db.horizons_state_at(conn, t) -> (state | None, reason | None)`
returns `(x, y, z, vx, vy, vz)` via linear interpolation between the two
surrounding rows. If `t` is outside the fetched range, returns `(None, reason_string)`;
callers decide. No stage currently calls it.

`pipeline_state` row: `('horizons', '', now)`.


## Low-fi histogram normalizer (`normalize`)

**Depends on:** `ingest`, `qc`, `spice`
**Populates:** `histogram_norm(product_id TEXT PK, p01 REAL, p99 REAL)`

For each `image_metadata` row where `is_used = 1`:

1. Load `data/cache/images/{product_id}.pkl` → `image` (float32, 1000×1000).
2. Define ROI = the frame minus `NORMALIZE_BORDER_MARGIN_PX = 20` pixels on each
   side: `image[20:980, 20:980]`.
3. Drop ROI pixels at or below `NORMALIZE_PEDESTAL_FLOOR_DN = -40.0`.
4. `p01, p99 = np.percentile(surviving_pixels, NORMALIZE_PERCENTILES)`.
5. Replace `p99` with the percentile taken **inside Saturn's predicted disc and
   rings**, if that is higher.
6. Upsert into `histogram_norm`.
7. `pipeline_state` row.

Only thresholds are stored. The rescale is applied on the fly wherever the image
is displayed (export, notebooks, any downstream stage). No new pickle files.

**The floor at step 3 is what keeps one absent region from relevelling the whole
frame.** Four diagnosed artifact classes — the telemetry dropout band, a
playback that lost the start of the frame, many thin line losses, and vidicon
read-out editing — all reach GEOMED as a dark-current frame subtracted
from zeros, so they carry a negative pedestal 40–500 DN below sky. Being far the
darkest thing in the frame, such a region captured `p01`, and the other
4,000,000 pixels were then stretched against a threshold describing a region
that was never imaged: the sky rendered at 40–243/255 instead of 0–11/255, and
flickered, because affected and clean frames interleave.

The floor is **absolute, not relative to the frame's own level** — where Saturn
covers most of the frame, the frame's own level *is the planet*, which is the
mistake `bands.py` documents. Calibration removes the dark current, so healthy
sky sits within a few DN of zero while measured pedestals run −42 to −512;
`-40.0` sits in that gap.

Two properties are load-bearing:

- **It needs no classifier and no label.** The pedestal is excluded without being
  located, so the dropout-band detector (which misclassifies in both directions)
  is off this path entirely, and the frames whose `EDIT_MODE_ID` label is wrong
  cannot mislead it.
- **It is one-sided.** Discarding the lowest pixels can only raise `p01`, so it
  can darken a frame and never brighten one. Measured on 400 random healthy
  frames the median change is zero on every statistic.

It falls back to the unfloored percentiles in two cases, both of which restore
exactly the previous behaviour rather than inventing a new one: when fewer than
`NORMALIZE_MIN_ROI_FRACTION = 0.05` of ROI pixels survive (the 25 whole-frame
`dc_offset` frames — whether they belong in the film is `qc`'s question), and
when the survivors are uniform so `p99 == p01` (`export.rescale` renders
degenerate thresholds as a black frame, so without this the floor could remove a
frame from the film).

**The white point at step 5 is what keeps a small subject from clipping.** A
whole-frame percentile only means something while the subject occupies enough of
the frame. At `CAMERA_SWITCH_START` the plate scale changes 7.5x between one
frame and the next, so Saturn drops from **45% of the frame to 0.8%**, `p99`
stops landing on the planet and lands on empty sky, and the entire disc clips to
flat white until Voyager closes enough for it to grow back. The same thing
happens in reverse at `CAMERA_SWITCH_END`. Twenty percent of `is_used` frames
have the predicted disc under 1% of the frame.

So the upper threshold is taken inside a mask of the predicted subject -- the
disc out to `NORMALIZE_SUBJECT_RADII = 2.27` equatorial radii, which is the
A-ring outer edge. The level is **calibrated, not chosen**: over 78 frames where
the ring system already covers 15-85% of the frame,
`NORMALIZE_SUBJECT_PERCENTILE = 98` inside the mask reproduces the whole-frame
`p99` to a median ratio of 1.00.

Like the floor at the other end, it is **one-sided**: the result is never below
the whole-frame `p99`, so it can only darken a frame, never brighten one. That is
what makes it safe to apply to every frame without reviewing them. Measured over
the archive after the change: `p01` unchanged on 100% of frames, `p99` lowered on
**0**, and the effect concentrated exactly where it was aimed --

| predicted disc covers | frames | median `p99` change | unchanged |
|---|---|---|---|
| > 20% of the frame | 4,336 | x1.00 | 100% |
| 5-20% | 3,801 | x1.00 | 67% |
| 1-5% | 3,448 | x1.14 | 2% |
| **0.1-1%** | **2,816** | **x41.2** | 1% |
| < 0.1% (mask too small; falls back) | 67 | x1.00 | 97% |

It falls back to the whole-frame `p99` where there is no geometry, or where too
little of the predicted subject lands inside the frame to take a percentile over.

The maths lives in `voyager_flyby.stretch` (numpy only, no DB, Pillow or SPICE),
shared with `triage.stretch_pipeline` so the stage and the panel claiming to
show what the stage does cannot drift.

Config values (percentiles, border margin, floor, minimum fraction) live in
`config.py`. Editing one dirties this stage automatically, and the cascade
reaches the ORB stages, which declare `normalize` because the film's frame list
refuses unnormalized frames — so a threshold edit also queues an ORB re-run,
although only `orb_features` reads the thresholds' stretch. The export reads the new thresholds once they are recomputed, and
refuses while `normalize` has pending work.


## Center of gravity (`cog`)

**Depends on:** `ingest`, `qc`
**Populates:** `image_cog`

The centre of brightness of each frame. Two later stages use it: `orb_solve`
pulls every frame weakly toward it, which is what sets where the film sits
overall, and `rotation_fix` centres frames on it for its ring-axis check.

Algorithm — local-rescale, then intensity-weighted centroid. Independent of the
normalizer stage so this stage stays correct even if the normalizer's ROI changes.

For each `image_metadata` row where `is_used = 1`:

1. Load `image` (float32, 1000×1000).
2. Compute local `p01, p99` over the same border ROI used by the normalizer
   (`image[20:980, 20:980]`).
3. Build `v = np.clip((image - p01) / (p99 - p01), 0.0, 1.0)` over the **full
   frame** (border pixels included in the centroid math — only the percentile
   computation was ROI-masked).
4. `M = v.sum()`. If `M == 0` or the image failed to load, insert NULLs for all
   diagnostic columns and continue.
5. Centroid (row=0 at top, col=0 at left):
    - `r_c = (v * row_indices).sum() / M`
    - `c_c = (v * col_indices).sum() / M`
6. Spread (weighted RMS radius):
   `spread_px = sqrt( Σᵢ vᵢ · ((rᵢ − r_c)² + (cᵢ − c_c)²) / M )`.
   Concretely `np.sqrt((((r - r_c)**2 + (c - c_c)**2) * v).sum() / M)` where `r`,
   `c` are meshgrids of pixel indices. Note the outer parenthesization: `v`
   multiplies the *sum* of squared distances, not just the col term.
7. Edge distance: `edge_dist_px = min(r_c, c_c, 999 - r_c, 999 - c_c)`.
8. Upsert into `image_cog`. `pipeline_state` row.

| Column              | Type    |
| ------------------- | ------- |
| `product_id`        | TEXT PK |
| `cog_row`           | REAL    |
| `cog_col`           | REAL    |
| `cog_spread_px`     | REAL    |
| `cog_edge_dist_px`  | REAL    |

**Limitations — read before trusting these numbers.** Both diagnostics are
stored raw; no single `cog_confidence` scalar is derived.

- `cog_edge_dist_px` is not a "trust me less" signal. Many good close-approach
  frames have Saturn *legitimately* partially off-frame; a small edge distance
  there is expected, not a red flag. A truly diagnostic off-frame test needs to
  compare `cog_edge_dist_px` against Saturn's predicted apparent size.
- `cog_spread_px` is not comparable across the dataset without Saturn's predicted
  size. Far away, small spread = tight bright dot (good). Near closest approach,
  Saturn fills the frame, so large spread is normal, not diffuse.

Keeping the raw diagnostics in the DB means a later derivation is a single
`UPDATE`, no image re-scan.


## SPICE geometry (`spice`)

**Depends on:** `ingest`, `qc`
**Populates:** `spice_geometry` (per image), `spice_kernels` (provenance)

Answers *where is Saturn in this frame, and how is it oriented* — the question
nothing else in the pipeline can answer, because neither the PDS archives nor
Horizons carry the camera's pointing. Voyager's scan platform swivelled
independently of the spacecraft's motion, so trajectory alone is not enough.

**Kernel capture.** ~40 MB of NAIF kernels are downloaded once to
`data/external/spice/` (list in `config.SPICE_KERNELS`). Idempotent by file
presence. Each kernel gets a `spice_kernels` row — filename, URL, bytes, sha256,
fetched_at — so a result is traceable to its inputs. Kernels are versioned files
that NAIF can supersede; if one changes on disk the stage warns and points at
`inv mark-dirty spice`, but does not auto-dirty: a file's contents are not
fingerprinted. Editing the `SPICE_KERNELS` list itself is a config
change and does auto-dirty.

The two that do the real work are the **C-kernels** `vg1_sat_qmw_na.bc` and
`vg1_sat_qmw_wa.bc`: reconstructed camera pointing, one record per shutter
event, covering 1980-08-23 → 1980-12-15 (narrow angle) and 1980-10-25 →
1980-12-15 (wide angle).

**Computation.** For each `is_used` image, evaluated at **shutter close**
(`image_time`, which is PVL `STOP_TIME` and matches how the C-kernel was
sampled):

1. `utc2et` → `sce2c` → spacecraft clock.
2. `ckgp` on the camera's C-kernel id (`-31001` NA / `-31002` WA) → the 3×3
   **C-matrix**, which rotates J2000 sky coordinates into camera coordinates
   where +Z is the boresight. This is the only source of camera *twist*.
3. `spkezr` → Saturn's position and velocity relative to the spacecraft, body
   centre 699, aberration `LT+S` (what the camera actually recorded).
4. Project: `col = 499.5 + degrees(atan2(x, z))/plate_scale`, likewise `row`
   with `y`. Plate scale comes from PVL `IMAGE.HORIZONTAL_PIXEL_FOV`.

Pixel positions are **unbounded** — near closest approach Saturn's centre
legitimately lands thousands of pixels outside the frame with a radius of tens
of thousands. That is correct output, not an error.

`spice_geometry` columns: `has_pointing`, `pointing_dt_s`, `saturn_col/row`,
`saturn_eq_radius_px`, `saturn_polar_radius_px`, `distance_km`, `speed_km_s`,
`phase_angle_deg`, `sub_sc_lat_deg`, `sub_sc_lon_deg`, `ring_opening_deg`,
`solar_ring_opening_deg`, `ring_pos_angle_deg`, `pole_pos_angle_deg`,
`sun_pos_angle_deg`, `velocity_col/row`, `boresight_ra_deg`,
`boresight_dec_deg`, `plate_scale_deg_px`, plus the raw `cmatrix_json` and
`state_json`. Storing the raw C-matrix and state vectors means a new derived
field is a query, never a re-run against kernels.

**Conventions, all of which are load-bearing:**

- Position angles are counter-clockwise from image-right, with the row axis
  flipped so 90° is visually up: `degrees(atan2(-(Δrow), Δcol)) mod 360`. They
  are measured with a short arm that scales with range, so the value does not
  depend on how large Saturn appears.
- `ring_opening_deg` is **positive when the northern ring face is visible**. It
  equals `sub_sc_lat_deg` exactly, since the rings lie in Saturn's equatorial
  plane.
- Saturn is stored with **two radii**. It is ~10% oblate (60268 × 60268 × 54364
  km, read from the PCK), plainly visible in the frames. With both radii plus
  `sub_sc_lat_deg` and `pole_pos_angle_deg`, the exact projected limb ellipse is
  recoverable: semi-major = equatorial radius, semi-minor =
  `sqrt(polar²cos²B + equatorial²sin²B)`, oriented along the projected pole.

**No derived flags.** There is deliberately no `saturn_in_frame` or
"pointing is good" boolean. Both are one comparison away from stored columns,
and a threshold chosen now would be wrong later — the same reasoning that keeps
`cog` from baking in a confidence scalar.

**Pointing freshness.** `SPICE_CK_TOLERANCE_SEC = 800` is deliberately wide, so
essentially every image gets geometry; `pointing_dt_s` records the signed offset
to the record actually used (negative = the record precedes the image). About
97% of images have a record at their own shutter close (`inv status` reports
the current split); the rest borrow one
from a neighbouring observation, which is roughly 6× less accurate but still
usable. Filter on `ABS(pointing_dt_s)` rather than re-running with a
tighter tolerance.

**Accuracy.** The pointing is a ballpark, not truth, and not even a tight
ballpark: ~38 px absolute error, and frame to frame a median of 9.6 px but a p90
of 40.6 and a max of 80.9 — one pair in five off by more than 20 px. All of it
inherited from the un-navigated SEDR. Centring on it reduces
frame-to-frame movement about 6× versus not centring at all, which is why it is
still what seeds the film's placement; the residual is what the ORB stages exist
to remove. Quote the distribution, not the median: a design built around the
median alone treats a fifth of the real motion as detector failure.

**Untested assumption:** the GEOMED optical axis is taken to be at pixel
(499.5, 499.5). GEOMED is a resampled product and nothing guarantees the optical
axis landed exactly at grid centre; any offset is buried inside the SEDR error,
which is also why it cannot currently be measured.


## Scale continuity (`saturn_centered_scaled`)

**Depends on:** `ingest`, `qc`, `spice`
**Populates:** `saturn_centered_scaled` (one row per `is_used` image)

The two ISS cameras' plate scales differ by `R = s_WA / s_NA = 7.4956`, so a
hard camera switch pops Saturn's apparent size by that factor — measured at 7.5×
and 7.1× at the two boundaries. This stage computes a rescaling that removes it.

**Schedule the output scale, not the zoom.** The scheduled quantity is `σ`,
degrees per *canvas* pixel. Saturn's displayed diameter is then

```
D = θ / σ
```

which contains **no camera term**, so continuity of `σ` makes a pop at a camera
change structurally impossible rather than something the schedule arranges. Each
frame derives its own magnification `z = plate_scale / σ`; the familiar no-pop
condition `z_WA = R · z_NA` falls out automatically.

Three anchors, all derived from the single dial `SCALE_Z_NA_CUT = 0.66`:
`σ_start = s_NA` (narrow-angle native), `σ_cut = s_NA / 0.66` (both cutovers),
`σ_closest = s_WA` (wide-angle native at closest approach). Four regimes:

| regime | camera | `σ` | `z` |
|---|---|---|---|
| A approach | NA | `s_NA` → `σ_cut` | 1.00 → 0.66 |
| B closing | WA | `σ_cut` → `s_WA` | 4.95 → 1.00 |
| C receding | WA | `s_WA` → `σ_cut` | 1.00 → 4.95 |
| D departure | NA | `σ_cut` → `s_NA` | 0.66 → 1.00 |

**Interpolation is geometric in `log θ`, not in time.** This is load-bearing:
`d(log D)/d(log θ) = 1 − d(log σ)/d(log θ)`, so displayed size is monotonic
exactly when Saturn grows faster than `σ` coarsens. Interpolating on time lets
Saturn shrink while the spacecraft is closing.

Measured in August 2026 over the 14,468 rows then scheduled and the 9,168 of
them the export then rendered: `σ` continuous at every boundary to machine precision — evaluated
on both branches at the same `θ`, Δσ = 0.00e+00 at both cuts and 4.34e-19 at
closest approach — and displayed diameter monotonic on 5,419/5,419 approach steps
and 3,765/3,765 departure steps, spanning 143 → 3,903 px. The scheduled peak of
~11,345 px at closest approach is never rendered, because the frames around it
fall inside the dwell window and are cut from the video; what plays there is a
held still, placed by identity.

The second cutover is `CAMERA_SWITCH_END = 1980-12-01 21:00`, where Saturn is
0.273° across against the narrow-angle field of 0.4496°. In the greyscale film
it lands at output frame 7,633 — video 12:43 at 10 fps.

**Costs, stated so they are choices.** The approach is compressed — `θ` grows
6.9× but displayed size only 4.6×. The wide-angle period is soft, bottoming at
20% of native resolution at cut 1. Both are unavoidable: matching scale across a
7.5× plate-scale gap means enlarging the wide-angle frame. `SCALE_Z_NA_CUT`
trades one against the other (0.50 → 27% resolution but 2.0× compression).

**Degraded-pointing windows.** The C-kernel has a three-day hole over
1980-10-29..31 where 87% of narrow-angle and 97% of wide-angle frames get
pointing borrowed from an unrelated observation, up to 12.8 minutes away — the
prediction is not degraded but *unrelated*. Inside a window listed in
`DEGRADED_POINTING_WINDOWS` the stage records `centering = 'source'` and puts the
**frame centre**, not Saturn's predicted position, at the canvas centre. The
export independently selects the wide-angle camera there.

Neither choice is a fallback. The scan platform *was* aimed at Saturn, so the
frame centre is the better estimator: measured over all 122 wide-angle frames in
the gap, Saturn sits a median 49 px from the frame centre and is inside the
visible window on **100%** of them. And wide angle helps not because its error is
smaller — canvas error is `e / σ`, identical for both cameras, since the zoom
exactly cancels the plate-scale advantage — but because its field covers 253% of
the canvas against narrow angle's 34%, so Saturn stays whole instead of being
truncated by the frame edge while it drifts.

Swapping cameras mid-regime introduces no size pop, because displayed diameter is
`θ / σ` and σ has no camera term. That property was not designed for this, but it
is what makes the swap safe.

**De-rotation.** Saturn's roll about the camera→Saturn axis sweeps 341° across
the encounter, with steps up to 15° between adjacent rendered frames — visible as
the scene spinning. Unlike position, the roll is **accurate**: it comes from the
C-matrix's twist component, and predicted ring ellipses align with the real rings
across the full range of orientations. So it needs no detection, only applying.

The stage stores `rotation_deg = tilt_target(t) − pole_pos_angle_deg`, which
holds Saturn's pole at a **constant angle per leg** of the flyby:

| leg | span | target pole angle | tilt from vertical |
|---|---|---|---|
| inbound | start → closest approach | 47.5° | +42.5° |
| outbound | closest approach → end | 248.5° | −158.5° |

The distinction that matters is **tilt versus wobble**. A constant tilt is
wanted — it is part of how the flyby looks — while the frame-to-frame variation
is not. Targeting a fixed non-vertical angle keeps the first and cancels the
second; an earlier version targeted 90° (pole vertical), which removed the wobble
but flattened the tilt along with it.

The two targets are ~201° apart because Saturn is close to inverted on the way
out: the spacecraft flew past and is looking back. Both are taken from the
opening frames of their leg, where the pole angle is stable to better than a
quarter of a degree, and both are config dials.

Verified from the stored geometry: the pole lands on its target to machine
precision, and inbound frame-to-frame rotation change falls from a p99 of 10.5°
to 0.00°.

`rotation_for` itself still computes exactly **0.0 whenever the pointing is
refused** — inside a degraded-pointing window and on a contradicted frame
alike: if the pointing is untrusted enough to stop centring on it, it is
untrusted enough not to rotate by it, and rotating by a broken record would
turn a slow drift into noise. The test is `centering != "saturn"`, so this
holds for any future reason to distrust the prediction without the rule being
edited.

**But the stage does not store that zero**
(`config.SCALE_ROTATION_CARRY_FORWARD`, on by default). Applying it directly
makes refused frames visibly *snap* from the held target angle down to 0° and
back, seen as a tilt and, across the three-day degraded window, as a continuous
wobble. The stage carries the **last trusted
rotation forward** across refused frames instead of resetting it, the same
"don't reset what was already trusted" pattern — computed over *every* `is_used` image in time order
(both cameras, whether or not the export selects them), since Saturn's true
tilt does not depend on which camera happened to observe it. `rotation_for`
is unchanged and still returns 0.0 for these rows; the override lives in the
stage's own loop, seeded from the database on a resumed run so it never
starts blind.

This is enough for the short clusters of contradicted frames. In the three-day
degraded window it only holds the level roughly right: the raw predicted twist
there is off by ~9° from the trusted values either side, so there is no
trustworthy record to track. The rotation that the film uses inside that window
is measured from the pixels instead, by `rotation_fix` (*ORB alignment*).

**Pointing the pixels contradict.** Some C-kernel records are *fresh* — a record
at the image's own shutter close, so the staleness measure (`pointing_dt_s`)
does not catch them — and still wrong by thousands of pixels. Centring on one
would put the crop window off the source entirely, and the frame would render as
a blank canvas.

The stage refuses such a solution, on a test of the disagreement itself rather
than of its symptom. A frame is **contradicted** when all three hold:

1. the predicted Saturn disc does not intersect the frame at all, so SPICE
   claims no part of Saturn is visible;
2. the frame nonetheless holds a bright subject covering at least
   `POINTING_CONTRADICTION_MIN_BRIGHT_FRACTION` of the ROI, measured against a
   robust median/MAD baseline so a dropout band cannot move it;
3. that subject's centroid lies at least `POINTING_CONTRADICTION_MIN_RADII` = 5
   predicted radii from the predicted centre.

Threshold 5 is ring geometry, not tuning: Saturn's A-ring outer edge is 2.27
equatorial radii, so nothing beyond ~3 radii can be the planet or its main
rings. Measured over the 36 `saturn`-centred frames whose disc misses the frame,
the broken ones sit at **9.3–66.2** radii and the sound ones at **1.2–2.9** — a
3.2× gap, with 5 in the middle of it.

Gate 1 is what makes this cheap and safe. It is arithmetic on stored columns, so
it rules frames out before a pixel is read (all but 65 of 14,468 when measured
in August 2026), and it confines the
test to the case it can prove: where the prediction says the disc *is* in frame,
a disagreement is a matter of degree (the ordinary pointing error) and the stage declines to have an
opinion. A predicted centre thousands of pixels off-frame is **normal** near
closest approach, which is why "did the crop come back empty" is not the test.

The verdict's two measurements are stored per row —
`pointing_bright_fraction`, `pointing_offset_radii`, NULL unless gate 1 fired —
so *why was this frame not centred on Saturn?* is a query. Same reasoning as
storing `pointing_dt_s` rather than a `pointing_is_fresh` boolean.

The maths is in `voyager_flyby.pointing_check` (numpy only). It fires on 25
frames: 20 found by watching a render, in three clumps on 1980-09-27, 09-28
and 09-30, plus a fourth clump
of five on 1980-09-17 that the sweep found and nobody had noticed, because they
render badly centred rather than blank.

**Every `is_used` frame is on the schedule.** There is no exemption mechanism:
`centering` takes three values — `saturn` (13,940 rows), `source` (521, inside
degraded-pointing windows, decided by *time*) and `contradicted` (25, decided by
*this frame's pixels*). The two refusals are kept distinct because they rest on
different evidence. Everything that consumes the decision tests `!= "saturn"`
rather than naming a mode, so both the centre point and the rotation follow from
the single fact that the prediction is not being used — and a future reason to
distrust it inherits the behaviour. Inside a degraded window the window wins,
since the pointing there is already refused for a reason covering the whole span.

The camera rule is untouched: `placement.select_camera` (re-exported as
`export.select_camera`) keys on the time window and
never reads `centering`. The two rules are kept apart on purpose: reusing `DEGRADED_POINTING_WINDOWS` would have forced wide angle on
narrow-angle frames with no wide-angle counterpart and dropped them rather than
fixed them.

**What lands at the canvas centre** is stored explicitly as `center_row` /
`center_col` — Saturn's predicted position normally, the frame centre whenever
the prediction is refused (inside a degraded window, or on a contradicted
frame). Everything downstream (paste offset, crop window, the export's resample)
reads that one point and needs no centring-mode branch. That is why adding the
third centring value required no change to the export at all.

Rows are written for **every** `is_used` image, including those the export's
camera selection will not use — `σ` has no camera term, so `z` is well
defined for either camera at any instant, and the counterfactual makes "what if
we switched on a different date" answerable from a query. No derived flags are
stored; export selection stays a query.

| column | meaning |
|---|---|
| `regime` | `A`–`D`, by time (the table above) |
| `theta_deg` | Saturn's apparent equatorial diameter, `θ` (degrees) |
| `output_scale_deg_px` | the scheduled output scale, `σ` (degrees per canvas px) |
| `zoom` | `z = plate_scale / σ` |
| `displayed_diameter_px` | `θ / σ` |
| `scaled_saturn_col`, `scaled_saturn_row` | Saturn's predicted position × `zoom` |
| `centering` | `saturn`, `source` or `contradicted` |
| `rotation_deg` | the scheduled rotation (*De-rotation*, with the carry-forward) |
| `center_row`, `center_col` | the source point that lands at the canvas centre |
| `paste_row`, `paste_col` | the canvas position source pixel (0, 0) lands on after scaling |
| `crop_window_px` | the longer side of the source window that needs resampling |
| `pointing_bright_fraction`, `pointing_offset_radii` | the contradiction check's measurements; NULL unless gate 1 fired |

A frame with no Saturn prediction gets a fallback row instead: regime `A`,
`zoom` 1, `centering = 'source'`, rotation 0, centred on the frame, and NULL
scale columns.

The pure maths lives in `voyager_flyby.scale_schedule` (numpy only, no DB,
Pillow or SPICE), so it unit-tests without fixtures.


## ORB alignment (`orb_*`, `rotation_fix`)

Six stages that place the film: keypoints, a blemish map, matches between
neighbouring frames, a correction to the scheduled rotation, one shift per pair,
and one least-squares fit over every frame with the hand pins inside it. They
set the film's position layer (`docs/code-structure.md`, *Geometry model*).
Every setting is the one the keypoint trials were judged on, with a blurred
preparation so that sky noise does not take every keypoint on the colour-filter
frames. The maths is in `orb.py` and `align.py` (no DB); the stages are in
`stages/orb_*.py` and `stages/rotation_fix.py`. All of it is stored in the
pipeline database; arrays are **binary columns**: an array's raw little-endian
bytes in the column's fixed type (`orb.to_blob`/`from_blob`), never pickles.

**Run order and placement order differ.** The stages run features → blemishes →
matches → rotation fix → links → solve, but the rotation correction is applied
directly on the scheduled rotation, before the position (`docs/code-structure.md`,
*Geometry model*). It has
to be measured after matching, because it is measured from the matches; nothing
before `orb_links` uses a rotation. ORB describes each keypoint relative to its own
orientation, so a few degrees between frames do not stop a match, and keypoints
are found on the frame's own unrotated view.

**`orb_features`** (per film frame; expensive; `ORB_WORKERS` processes).
Each frame is prepared (`orb.build_view`): padding is only exact zeros joined
(4-connected) to the border, so the scattered exact-zero pixels of a clear-filter
sky stay scene; dropouts are only runs of at least `ORB_DROPOUT_MIN_RUN_PX` (9)
sub-floor pixels along a row; the image is clamped to `NORMALIZE_PEDESTAL_FLOOR_DN`
and blurred by a Gaussian of `ORB_BLUR_SIGMA_SOURCE_PX` (1 source px), then
square-root stretched between the 1st and 99.8th percentiles of its own scene
pixels, resampled by the frame's zoom without rotation, reaching
`ORB_VIEW_REACH_PX` (1100) canvas px from the base centre. Keypoints are not taken
within `ORB_EDGE_ERODE_SOURCE_PX` (15) source px of padding or a dropout. ORB:
`ORB_MAX_FEATURES` (4000) strongest, `ORB_FAST_THRESHOLD` 3, OpenCV's 8 levels at
1.2. Workers read only the image pickles; the main process writes each row with
its completion row.

| column | meaning |
|---|---|
| `n_keypoints`, `mask_fraction` | how many; the share of the view they were allowed in |
| `source_rc` | float32 (row, col) pairs, source px |
| `response`, `octave` | float32, int16 |
| `descriptors` | 32 uint8 per keypoint |
| `features_digest` | a hash of the keypoints, which `orb_blemishes` digests |
| `in_base_zoom`, `in_base_center_row`, `in_base_center_col` | stamps against `saturn_centered_scaled` |

A view position is not stored: `v = (source − c0) · zoom` (`orb.view_positions`).

**`orb_blemishes`** (whole film). Per camera, the number of frames with a keypoint
in each 4-source-px bin; a bin is a blemish when it is in at least 1% of frames and
at least 3× its 15-bin neighbourhood's median (relative, because Saturn sits in
much the same place all mission). `orb_blemish_map` holds, per camera,
`n_frames`, `n_bins` (the grid is `n_bins` × `n_bins`), `counts` (int32) and
`flagged` (uint8); `orb_blemishes` holds per frame its `camera`, `kept` (one
packed bit per keypoint, `numpy.packbits`), `n_kept`, `n_removed` and
`kept_digest` (the features digest and the kept bits).

**`orb_matches`** (per film frame, a frame owning the pairs that start at it;
expensive). Every frame against the frames `ORB_MATCH_OFFSETS` (1-8, 10,
13, 16) later in the film list, over surviving keypoints: Hamming brute force,
Lowe's ratio 0.8, the `ORB_MAX_MATCHES` (800) closest. Each pair row is keyed
by `product_id` (frame a) and `product_id_b` (the frame `offset` later), and
stores `n_matches`, the matches as `ia`, `ib` (uint16 keypoint indices into `orb_features`) and `dist`
(uint16), the stamps `kept_digest_a/b`, and a RANSAC rotation + scale + shift fit
(`fit_inliers`, `fit_rot_deg` as θ in `v_b = s R(θ) v_a + t`, `fit_scale`,
`fit_spread_px`), which assumes no rotation. The workers never touch the
database: the main process hands each block of 200 frames its keypoints and
writes the results.

**`rotation_fix`** (whole film). Each believed fit (≥15 inliers spread ≥60 px, scale
within 3% of 1) measures `delta_a − delta_b = θ − (rot_a − rot_b)`. Two robust
solves (`align.solve_rotation`, on the position solver with one axis): a strong
pull toward the schedule (0.1) detects episodes, a weak one (0.001) measures their
size. Both are median-smoothed over 5 frames **within each filter**, since the
roll differs between the filters of a colour sequence. An episode is a run of
supported frames with a smoothed error ≥0.75°, merged across gaps of 15, of at
least 5 frames. **The ring-axis gate** (decided 2026-11-08): each frame of the
episode, centred on its CoG, is rendered at film brightness at its scheduled and
its corrected rotation, and the long axis of its bright pixels is measured from
second moments (frames touching the pane edge or less elongated than 1.5 are not
used); the episode is applied only if the scatter of that axis inside it, about
the median corrected axis of the episode and 40 frames either side, falls by at
least `ROTFIX_AXIS_MIN_CUT` (25%). Hand pin rotations are not used.

`rotation_fix`, one row per film frame:

| column | meaning |
|---|---|
| `frame_index` | position in the film's frame list |
| `raw_delta_deg` | the weak-pull solve, unsmoothed |
| `n_measurements` | believed fits that survived the robust weights |
| `supported` | whether the frame has any |
| `detect_delta_deg` | the strong-pull solve, smoothed per filter |
| `smoothed_delta_deg` | the weak-pull solve, smoothed per filter |
| `episode_first_index` | the detected episode the frame is in, if any |
| `applied_delta_deg` | the rotation layer: added to the scheduled rotation in the film (0 outside accepted episodes) |
| `pin_delta_deg` | a hand pin's rotation delta, for comparison only |

`rotation_fix_episodes`, one row per detected episode: `first_index`,
`last_index`, `first_product_id`, `last_product_id`, `n_frames`,
`peak_delta_deg`, `axis_frames` (the frames usable for the ring-axis gate),
`axis_before_deg` and `axis_after_deg` (the long-axis scatter at the scheduled
and the corrected rotation) and `accepted`.

**`orb_links`** (whole film). For the pairs `ALIGN_LINK_OFFSETS` (1, 2, 3, 5, 8)
apart, each match becomes a candidate shift `R_b v_b − R_a v_a` at each frame's
effective rotation, and the largest group within a tolerance of
`max(3, 1.5 · zoom)` canvas px wins (`orb.vote`, deterministic), tightened once
about its mean; the largest group well away from it is the runner-up. A row whose
kept digests, rotations and zooms are unchanged is carried over, so a pin that
changes one frame's rotation re-votes only that frame's pairs.

| column | meaning |
|---|---|
| `product_id`, `product_id_b`, `offset` | the pair: frame a, and frame b `offset` film frames later (the key) |
| `n_matches`, `n_inliers`, `n_runner_up` | matches voted; the winning group; the runner-up group |
| `d_row`, `d_col` | the shift `y_b − y_a`, rotated canvas px (NULL with no winner) |
| `tol_px` | the vote's tolerance for this pair |
| `kept_digest_a`, `kept_digest_b`, `rot_a_deg`, `rot_b_deg`, `zoom_a`, `zoom_b` | what the vote used, so an unchanged pair is carried over |

**`orb_solve`** (whole film, under two seconds). A link is usable with ≥8 inliers
and at least 1.5× its runner-up; its weight is `min(inliers, 50)/50`. The solve
(`align.solve`) has one unknown per frame in rotated canvas px: links, pins at
weight 10⁴ (each pin's centre as a `y` at its frame's effective rotation), a pull
of 10⁻³ toward the CoG target, a ridge of 10⁻⁸, Cauchy reweighting tightening from
200 to 6 px. The row stores the solution and **the pinning review**
(`align.review`):

| column | meaning |
|---|---|
| `frame_index` | position in the film's frame list |
| `y_row`, `y_col` | the solved position, rotated canvas px |
| `canvas_drow`, `canvas_dcol` | the position layer, `R⁻¹ y`: canvas px at base zoom, unrotated |
| `drow`, `dcol` | the same in source px |
| `rotation_deg` | the effective rotation the frame was solved, and is rendered, at |
| `pinned` | whether a hand pin anchors the frame |
| `n_links`, `good_links` | usable links touching the frame; of those, final robust weight > 0.5 |
| `component`, `component_size`, `component_pinned` | the group joined by good links |
| `pin_link_px` | a pinned frame: the median final residual of its usable links |
| `review_kind`, `review_note` | first that applies: `pin_conflict` (a pinned frame where the film breaks: at least two of its usable links, and at least half, are off by >25 px in the final solve -- the pin wins the fit, so either it or the frames around it are wrong), `no_links`, `loose_group` (the middle frame of a group of ≥2 not joined to the largest and holding no pin), `few_links` (1-2 good links) |

## Repair mask (`repair_mask`)

Where the archive painted over each camera's reseau marks and fixed blemishes,
in GEOMED pixels, for the colour film. The archive's CLEANED step
repaints ~9 RAW px around each of a camera's reseau marks and ~5x5 RAW px over a
dozen fixed blemishes; GEOMED carries those smooth patches, and in a colour
composite each shows as a spot coloured by the one channel it falls in.

For each camera the stage reads two products (`REPAIR_MASK_PRODUCTS`: wide angle
`C3465900`, `C3478653`; narrow angle `C3432745`, `C3561825`), streaming each
archive and reading in memory only the exactly-named `_RAW.IMG`, `_CLEANED.IMG`,
`_RESLOC.TAB` and `_GEOMA.TAB` members under `DATA/` (archive contents are
untrusted):

- **Reseau marks.** GEOMA's tie points carry each RESLOC mark (RAW line, sample)
  to a fixed nominal GEOMED position, the same in every frame of a camera.
  Despite the label, GEOMA's output positions are already in the 1000 px
  GEOMED's units (the centre mark maps to 500, 500). A disc of
  `REPAIR_RESEAU_RADIUS_PX` (7) is drawn at each: 201 per camera.
- **Blemishes.** Connected regions where RAW and CLEANED differ, of at least
  `REPAIR_BLEMISH_MIN_AREA_RAW_PX` (9) and further than
  `REPAIR_BLEMISH_MIN_MARK_DIST_RAW_PX` (8) from every mark, found in both
  products within `REPAIR_BLEMISH_MATCH_RAW_PX` (3): a repair seen in both is the
  camera's. Each is carried to GEOMED by linear interpolation of the tie points,
  and gets a disc of `REPAIR_BLEMISH_RADIUS_PX` (6): 11 on the wide angle, 12 on
  the narrow angle.

It writes `REPAIR_MASK_DIR/{WAC,NAC}.npy` (bool, 1000x1000; 31,168 and 31,305
px) and the discs to `repair_mask` (`camera`, `kind` reseau|blemish, `row`,
`col` 0-based GEOMED px, `radius`). It is a whole-film stage whose input digest
is the four products and their archive names; a missing mask file also makes it
pending. A full run is quick, so it is not gated.
