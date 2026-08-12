# Turn 3 Plan: SPICE Geometry Stage

Implementation plan for `turns/3/brief.md`. Background evidence lives in
`turns/3/about_spice.md`; this file is *how to build it*.

The pipeline currently has six stages (`ingest`, `qc`, `opus`, `horizons`,
`normalize`, `cog`) and a populated DB. This turn adds a seventh and fixes one
line in `opus`.


## 0. Ground truth from the proof-of-concept

Established by running against the real data; these shape the implementation and
should not be re-derived.

1. **The C-kernel is the only source of camera twist.** Nothing in the PDS
   volumes carries pointing (`INDEX.TAB` checked). OPUS's RA/Dec footprint gives
   a boresight but no roll.
2. **Axis convention: `col = 499.5 + x/scale`, `row = 499.5 + y/scale`** where
   `(x, y, z)` is the target in camera coordinates. Beat all seven alternatives
   by ~3× on measured disc centres.
3. **CK ids are `-31001` (NA) / `-31002` (WA)**; the *instrument* kernels use
   `-31101` / `-31102` and will fail in `ckgp`. Verified with `ckobj`.
4. **The CK is discrete, not interpolating.** A 0.5 s tolerance returns 0%
   coverage. `ckgp` returns the nearest record within tolerance or raises.
5. **PVL `STOP_TIME` is rounded to whole seconds**, so ~2 s of tolerance is
   absorbing label quantization, not staleness. Coverage plateaus at 96.69% from
   2 s to 15 s, reaches 99.27% at 240 s, ~100% at ~800 s.
6. **Do not match on `SPACECRAFT_CLOCK_STOP_COUNT`.** Tested: 71% coverage, and
   `scencd(label)` differs from `sce2c(utc2et(image_time))` with a std of ~150 s.
7. **Plate scale from PVL**, not from the IK: 0.0004496 deg/px (NA),
   0.00337 (WA). These are GEOMED grid values; the IK's nominal FOVs differ.
8. **`ckgp` at mid-exposure vs shutter close** differs by a median of 0.0004 px,
   and in 8 of 694 frames snaps to a different record (73–159 px). Use shutter
   close.
9. **Saturn radii come from the PCK** as `(60268, 60268, 54364)` km — read them
   with `bodvrd`, don't hardcode.
10. **Expected sanity values:** phase angle 14° → 137° (closest approach) → 118°;
    ring opening angle changes sign at the Nov 12/13 ring-plane crossing;
    `ring_pos_angle_deg` and `pole_pos_angle_deg` differ by exactly 90°.


## 1. Decisions taken (small spec gaps, resolved here)

- **Module split for testability.** Pure geometry maths goes in
  `src/voyager_flyby/spice_geom.py` and imports **only numpy** — projection,
  position angles, the oblate-ellipse formula. The stage
  (`src/voyager_flyby/stages/spice.py`) owns kernel fetching, `furnsh`, and the
  per-image loop. This is what lets the unit tests run with no kernels present,
  keeping `pre-commit` fast and offline-safe.
- **Tolerance is configured in seconds, converted to ticks at runtime.** Ticks
  per second is derived once at stage start via a one-second `sce2c` difference
  rather than hardcoding 16.667.
- **Commit in batches of 200 products**, not per product. The invariant that
  matters is that `mark_done` lands in the *same transaction* as the row it
  describes — batching preserves that while avoiding 14,453 fsyncs. (`opus`
  commits per product because each iteration may do a network fetch; here the
  work is pure CPU.)
- **A missing kernel file overrides "done"**, matching the rule `opus` and
  `horizons` already follow for their raw responses.
- **`has_pointing = 0` rows are still written and still marked done.** The image
  was processed; the answer is "no pointing available". Skipping them would make
  them look pending forever. Matches how `cog` writes NULL diagnostics for
  images it can't load.
- **Stage depends on `("ingest", "qc")`** — it needs `pvl_json` (plate scale) and
  `is_used`.
- **`de440s.bsp` replaces `de440.bsp`** (31 MB vs 120 MB). The POC used the full
  kernel; step 8 below verifies the swap changes nothing.


## 2. `config.py` additions

```python
# SPICE
SPICE_DIR = REPO_ROOT / "data/external/spice"
SPICE_NAIF_BASE = "https://naif.jpl.nasa.gov/pub/naif"
SPICE_KERNELS = (                       # (url path relative to SPICE_NAIF_BASE)
    "VOYAGER/kernels/ck/vg1_sat_qmw_na.bc",
    "VOYAGER/kernels/ck/vg1_sat_qmw_wa.bc",
    "VOYAGER/kernels/spk/Voyager_1.a54206u_V0.2_merged.bsp",
    "VOYAGER/kernels/spk/sat337.bsp",
    "VOYAGER/kernels/sclk/vg100051.tsc",
    "VOYAGER/kernels/ik/vg1_issna_v02.ti",
    "VOYAGER/kernels/ik/vg1_isswa_v01.ti",
    "generic_kernels/spk/planets/de440s.bsp",
    "generic_kernels/lsk/naif0012.tls",
    "generic_kernels/pck/pck00011.tpc",
)

SPICE_SC_ID = -31             # Voyager 1
SPICE_TARGET_ID = 699         # Saturn body centre (NOT barycenter 6 — see KI-3)
SPICE_SUN_ID = 10
SPICE_CK_ID = {INSTRUMENT_NA: -31001, INSTRUMENT_WA: -31002}
SPICE_ABCORR = "LT+S"
SPICE_CK_TOLERANCE_SEC = 800.0
SPICE_OPTICAL_AXIS_COL = 499.5    # untested assumption — see about_spice.md §5.2
SPICE_OPTICAL_AXIS_ROW = 499.5
SPICE_REF_FRAME = "J2000"
SPICE_SATURN_FRAME = "IAU_SATURN"
# ring radii used only for notebook overlays (C/B inner, B/A gap, A outer), km
SPICE_RING_RADII_KM = (74500.0, 117580.0, 136775.0)
```

`pyproject.toml`: add `"spiceypy>=6.0"` to `dependencies`.


## 3. `src/voyager_flyby/spice_geom.py` — pure maths, no kernels

```python
def project_to_pixel(cmat, vec_j2000, plate_scale_deg_px, origin=(499.5, 499.5)) -> tuple[float, float]:
    """(col, row) of a J2000 vector, given the camera C-matrix. Returns None if behind."""

def position_angle(col_c, row_c, col_tip, row_tip) -> float:
    """Counter-clockwise from image-right, accounting for row-increases-downward:
       degrees(atan2(-(row_tip - row_c), col_tip - col_c)) % 360"""

def projected_polar_radius_px(eq_radius_px, polar_radius_km, eq_radius_km, sub_lat_deg) -> float:
    """Semi-minor axis of the projected limb ellipse:
       sqrt(polar^2 sin^2 B + equatorial^2 cos^2 B), scaled to pixels."""

def angle_between(a, b) -> float
```

Every function takes plain arrays/floats. No `spiceypy` import in this module.


## 4. `src/voyager_flyby/stages/spice.py`

### Schema

```sql
CREATE TABLE IF NOT EXISTS spice_geometry (
  product_id             TEXT PRIMARY KEY,
  has_pointing           INTEGER NOT NULL,
  pointing_dt_s          REAL,     -- signed; negative = record precedes the image
  saturn_col             REAL,     -- may fall far outside 0..999
  saturn_row             REAL,
  saturn_eq_radius_px    REAL,
  saturn_polar_radius_px REAL,
  distance_km            REAL,
  speed_km_s             REAL,
  phase_angle_deg        REAL,
  sub_sc_lat_deg         REAL,
  sub_sc_lon_deg         REAL,
  ring_opening_deg       REAL,     -- positive = north face visible
  solar_ring_opening_deg REAL,
  ring_pos_angle_deg     REAL,
  pole_pos_angle_deg     REAL,
  sun_pos_angle_deg      REAL,
  velocity_col           REAL,
  velocity_row           REAL,
  boresight_ra_deg       REAL,
  boresight_dec_deg      REAL,
  plate_scale_deg_px     REAL,
  cmatrix_json           TEXT,     -- 9 elements, raw pointing
  state_json             TEXT      -- Saturn state, Sun vector, Saturn pole vector
);

CREATE TABLE IF NOT EXISTS spice_kernels (
  filename    TEXT PRIMARY KEY,
  url         TEXT NOT NULL,
  bytes       INTEGER NOT NULL,
  sha256      TEXT NOT NULL,
  fetched_at  TIMESTAMP NOT NULL
);
```

### `run(conn)`

1. `CREATE TABLE IF NOT EXISTS` both tables.
2. **Fetch kernels.** For each entry in `SPICE_KERNELS`: skip if the file exists;
   otherwise download to `.tmp` and rename (same atomic pattern as `opus._fetch`).
   Upsert a `spice_kernels` row with size, sha256, and fetch time. Connection
   errors retry with backoff; HTTP errors fail the run.
3. **`furnsh`** every kernel. Guard against double-furnsh if `run` is called
   twice in one process (`inv run-all`) by tracking a module-level flag.
4. **Compute `ticks_per_sec`** once: `sce2c(sc, et+1) - sce2c(sc, et)` at a
   reference epoch inside the encounter. `tol_ticks = SPICE_CK_TOLERANCE_SEC * ticks_per_sec`.
5. **Read constants once**: `bodvrd("SATURN", "RADII", 3)` → `(a, a, c)`.
6. **Input set**: `SELECT product_id, image_time, instrument_name, pvl_json FROM
   image_metadata WHERE is_used = 1`, minus `done_ids(conn, "spice")`. If any
   kernel file is missing, treat everything as pending.
7. **Per image** (see §5), upsert into `spice_geometry` + `db.mark_done`. Commit
   every 200.
8. **Print a coverage summary** at the end (see §7).

### Per-image computation (§5)

```
et      = utc2et(image_time.strftime('%Y-%m-%dT%H:%M:%S.%f'))       # image_time is UTC-aware
sclk    = sce2c(SPICE_SC_ID, et)
ck_id   = SPICE_CK_ID[instrument_name]

try:    cmat, clkout = ckgp(ck_id, sclk, tol_ticks, "J2000")
        pointing_dt_s = sct2e(SPICE_SC_ID, clkout) - et             # signed
except SpiceyError:
        write has_pointing=0, all geometry NULL, mark done, continue

state, _ = spkezr("699", et, "J2000", "LT+S", "-31")   # pos + vel, Saturn from VGR1
pos, vel = state[:3], state[3:]
d        = norm(pos)
M        = pxform("IAU_SATURN", "J2000", et);  pole = ascontiguousarray(M[:, 2])
sun_sat  = spkpos("10", et, "J2000", "LT+S", "699")    # Sun from Saturn  -> phase
sun_sc   = spkpos("10", et, "J2000", "LT+S", "-31")    # Sun from VGR1    -> on-image direction
scale    = json.loads(pvl_json)["IMAGE"]["HORIZONTAL_PIXEL_FOV"]
```

Derived quantities:

| Column | Expression |
|---|---|
| `saturn_col/row` | `project_to_pixel(cmat, pos, scale)` |
| `saturn_eq_radius_px` | `degrees(arcsin(a / d)) / scale` |
| `saturn_polar_radius_px` | `projected_polar_radius_px(...)` using `sub_sc_lat_deg` |
| `distance_km` | `norm(pos)` |
| `speed_km_s` | `norm(vel)` |
| `phase_angle_deg` | `angle_between(sun_sat, -pos)` |
| `sub_sc_lat_deg` | `degrees(arcsin(dot(-pos/d, pole)))` |
| `sub_sc_lon_deg` | from `-pos` rotated into `IAU_SATURN` via `M.T` |
| `ring_opening_deg` | `90 - angle_between(pole, -pos)` — positive = north face |
| `solar_ring_opening_deg` | `90 - angle_between(pole, sun_sat)` |
| `pole_pos_angle_deg` | PA of `project(pos + k·pole)` relative to Saturn centre |
| `ring_pos_angle_deg` | PA of `project(pos + k·(pole × pos)/‖·‖)` — 90° from the pole |
| `sun_pos_angle_deg` | PA of `project(pos + k·(sun_sc − pos)/‖·‖)` |
| `velocity_col/row` | `project(pos + (−vel/‖vel‖)·d·0.3)` — spacecraft's own heading |
| `boresight_ra/dec_deg` | from `cmat.T @ [0,0,1]` |

`k` is any positive scale; the PA is scale-invariant. Use `k = a` (one Saturn
radius) so the tip stays near the disc and behind-camera cases are rare.

**Off-frame values are stored as-is.** Near closest approach `saturn_col` reaches
~5,700 with a radius of ~5,500 px. That is correct output, not an error.


## 5. `opus.py` — the KI-1 fix

One line in `FIELD_MAP`:

```python
"phase_angle_deg": "SURFACEGEOsaturn_centerphaseangle1",   # was ...phase1 (KI-1)
```

Then `inv mark-dirty opus && inv opus`. This re-parses all 17,364 raw JSON files
**from disk** — `_fetch` is skipped because the files exist — so it's a few
minutes of CPU and zero network. Update the comment in the module docstring and
mark `KI-1` **Fixed in turn 3** in `KNOWN_ISSUES.md`.


## 6. Wiring

- **`pipeline.registry()`** — import `SpiceStage`, append after `CogStage()`.
  `run-all` iterates the registry, so it's picked up automatically.
- **`tasks.py`** — add:
  - `@task def spice(c)` → `_run_stage("spice")`
  - `@task(name="notebook-spice")` → `_notebook(c, "spice")`
  - `"spice": used` in the `status` `inputs` dict
  - a coverage block in `status` (see §7)


## 7. Coverage reporting (brief scope item 7)

The same summary in three places, computed by one shared helper so they can't
disagree:

```
spice pointing coverage: 14,4xx / 14,453 (xx.x%) with pointing
  |dt| <= 2s :  13,974 (96.7%)   fresh
  |dt| <= 60s:  13,984 (96.8%)
  |dt| > 60s :     xxx ( x.x%)   borrowed from a neighbouring observation
  no pointing:     xxx ( x.x%)
```

1. Printed by the stage at the end of `run`.
2. Printed by `inv status` (when `spice_geometry` exists).
3. Rendered in `notebook-spice` as a table plus a `pointing_dt_s` histogram.


## 8. `src/analysis/notebook_spice.py`

Following the existing notebook idiom (marimo app, `notebook_helpers as nh`,
plotly). Panels, in order:

1. **Header** — row count, coverage block from §7, and a plain-language note that
   pointing is a prior with ~30 px absolute error (`KI-5`) and that ~3% of rows
   borrow pointing from a neighbouring observation (`KI-7`).
2. **`pointing_dt_s` histogram** (log y) — the spike at ~0 and the tail.
3. **Overlay grid** — the headline validation. For ~9 frames spanning
   1980-08 → 1980-12 including one December frame and one near closest approach:
   rescaled image, predicted limb drawn as an **ellipse** (`saturn_eq_radius_px`,
   `saturn_polar_radius_px`, `pole_pos_angle_deg`), plus the three ring circles
   from `SPICE_RING_RADII_KM` projected through the stored C-matrix.
4. **Saturn centre vs time** — `saturn_col`/`saturn_row`, and radius (log y).
5. **Ring opening angle vs time** — must cross zero at Nov 12/13.
6. **Phase angle vs time** — must trace 14° → 137° → 118°.
7. **OPUS cross-check** — join `opus_geometry` on the 56% overlap; scatter and
   residual stats for ring opening angle and phase angle. Caption must state that
   OPUS derives from the same SEDR, so this validates arithmetic, not pointing.
8. **Jitter check** — frame-to-frame movement of `saturn_col/row` over a
   contiguous September run, against the raw baseline.

Ring circles need the C-matrix, so the notebook reads `cmatrix_json` — this is
the first real consumer of the stored raw values and confirms they're sufficient.


## 9. Tests

**`tests/test_spice_geom.py`** — no kernels, runs in `pre-commit`:

- `project_to_pixel` with an identity C-matrix and `[0,0,1]` → exactly the origin.
- A vector at a known off-axis angle → `angle/plate_scale` pixels from origin, on
  the correct axis and sign (locks in ground-truth finding #2).
- A vector with `z <= 0` → `None`.
- `position_angle` for the four cardinal directions → 0°, 90°, 180°, 270°,
  including the row-flip.
- `projected_polar_radius_px`: at `B = 0` → polar radius; at `B = ±90°` →
  equatorial radius; monotonic in between.
- `angle_between` on orthogonal and antiparallel vectors.

**`tests/test_spice_stage.py`** — `@pytest.mark.integration`, needs kernels:

- CK ids `-31001`/`-31002` are present via `ckobj`, and the IK ids are *not*
  (guards against ground-truth finding #3 regressing).
- One known product reproduces the POC numbers within tolerance
  (`C3317515_GEOMED` → col ≈ 471.6, row ≈ 490.5, radius ≈ 98.3 px).
- Coverage over `is_used` ≥ 99% at `SPICE_CK_TOLERANCE_SEC`.
- Agreement with `opus_geometry` on the overlap: ring opening angle and phase
  within 0.05°.
- `ring_pos_angle_deg` and `pole_pos_angle_deg` differ by 90° ± 0.01 on a sample.

**`tests/test_opus.py`** — extend the existing parse test to assert
`phase_angle_deg` now reads `centerphaseangle1` from the committed fixture.


## 10. Documentation (AGENTS.md step 7)

- **`SPEC.md`**: new *SPICE geometry* subsection under *Stages*; add `spice` to
  the stage/dependency table; `spice_geometry` + `spice_kernels` under *Storage*;
  the new config block; `notebook-spice`; `inv spice`; the testing split. State
  the **optical-axis assumption explicitly as an assumption**.
- **`KNOWN_ISSUES.md`**: `KI-1` → *Fixed in turn 3*. `KI-4` → note SPICE
  supersedes it. `KI-7` → record the tolerance actually shipped. Add new entries
  for anything discovered during the build.
- **`about_spice.md`** stays as the turn-3 reference; its durable content is what
  `SPEC.md` gets a condensed version of.


## 11. Order of work

1. `config.py` + `pyproject.toml` (declare `spiceypy`, `uv sync`).
2. `spice_geom.py` + `tests/test_spice_geom.py` — green before touching kernels.
3. `stages/spice.py`: kernel fetch + provenance. Verify `de440s` loads and
   reproduces a POC number (guards decision §1's swap).
4. Per-image computation; run over ~200 images; eyeball against POC values.
5. Full run (14,453 images). Expect minutes, not hours — no image loading.
6. `pipeline.registry()`, `tasks.py`, coverage helper.
7. `notebook_spice.py`; **look at the overlay grid** — this is the real
   acceptance test, not a number.
8. KI-1 fix + `mark-dirty opus` + re-run + OPUS cross-check panel.
9. Integration tests.
10. `SPEC.md` / `KNOWN_ISSUES.md`.
11. `uv run pytest`; confirm a clean `uv sync` gives a working `inv spice`.


## 12. Risks

- **`de440s` vs `de440`.** Coverage is 1849–2150 so 1980 is fine, but the POC
  used the full kernel. Step 3 verifies explicitly.
- **`furnsh` in a long-lived process.** `inv run-all` calls every stage on one
  connection; double-`furnsh` is harmless but noisy. Guarded by a module flag.
- **Sign conventions** are the most likely silent bug — ring opening angle, the
  row flip in position angles, and the direction of `velocity_col/row`. Each has
  a dedicated test or a notebook panel with a known expected shape (the Nov 12/13
  zero crossing is the sharpest one).
- **Storing `plate_scale_deg_px`** duplicates a PVL value. Accepted for
  convenience; it is a copy, not a second source of truth.
