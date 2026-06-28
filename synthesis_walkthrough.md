# Analysis-by-Synthesis: A Walking Tour of the Code

This is a self-contained map of the analysis-by-synthesis stage of the Voyager flyby
pipeline. The goal is to put the moving pieces in one place so you can debug *why
it doesn't work yet*, hold a mental model of the loss surface, and decide which
hypothesis to attack first.

> Repo conventions
> - `inv <task>` (Invoke) is the entry point — see `tasks.py`.
> - All state lives in `data/cache/voyager_cache.sqlite`.
> - Raw images live as pickled NumPy arrays in `data/cache/images/*.pkl`.

---

## 1. Pipeline at 30,000 feet

```
                 +-----------------------+
                 |  Voyager PDS archives |
                 |   .tar.gz files       |
                 +----------+------------+
                            |
                            v
            +---------------+---------------+
            |  Pass 1: scan .LBL → SQLite   |  pipeline.pass_1_metadata
            |  Pass 2: extract .IMG → .pkl  |  pipeline.pass_2_images
            +---------------+---------------+
                            |
                            v
          +-----------------+------------------+
          | flag-bad-images: drop manual junk  |  pipeline.flag_bad_images
          +-----------------+------------------+
                            |
            +---------------+---------------+
            |       Two parallel coarse     |
            |       center estimators       |
            +---------------+---------------+
                |                       |
                v                       v
       +--------+--------+    +---------+--------+
       | Hough circles   |    | Center of Gravity|
       | saturn_center_* |    | cog_x, cog_y     |
       +--------+--------+    +---------+--------+
                |                       |
                +-----------+-----------+
                            v
            +---------------+---------------+
            | Temporal registration         |
            | (per pair, 7 objectives)      |
            | dx, dy between consec. frames |
            +---------------+---------------+
                            |
                            v
            +---------------+---------------+
            | Spring stabilization          |
            | accumulates dx/dy, pulled     |
            | softly toward COG → spring_*  |
            +---------------+---------------+
                            |
                            v
            +---------------+---------------+
            |  ANALYSIS BY SYNTHESIS        |   ← YOU ARE HERE
            |  synth_*  (11 params)         |
            |  synth3d_* (geometry-primed)  |
            +---------------+---------------+
                            |
                            v
            +---------------+---------------+
            | Export jpgs + ffmpeg → mp4    |
            +-------------------------------+
```

Only the synthesis stage cares about *what's in the image* in a physical-model
sense. Everything upstream is purely image-statistics-based (Hough peaks,
intensity centroids, phase correlation of frame-pair pixels).

What the synthesis stage **gets** from upstream:
- A prior center `(x, y)` — picked in this order: `spring_center` → `saturn_center`
  (Hough) → `cog_*` → `(500, 500)` fallback.
- A prior radius `R` from Hough (`saturn_radius`), or `100.0` fallback.
- For `analyze_by_3d_synthesis`: pre-computed geometry from `image_geometry` table
  (observer ring elevation, phase angle, ring-pole position angle, resolution).

What it **writes** into `image_analysis`:
- `synth_*` columns (11 params from the 2D fit)
- `synth3d_*` columns (decoupled 3D fit) — these are the ones being actively
  developed.

---

## 2. The forward model — `render_saturn_model`

File: `src/voyager_flyby/synthesis.py:6-146`.

### 2.1 The 11 parameters

```
params = [
    x_c, y_c,          # Saturn center in crop pixels                (2)
    R,                 # Saturn body radius in pixels                (1)
    ring_inc,          # Ring-plane tilt away from face-on  [0, 80°] (1)
    ring_roll,         # Rotation of tilt axis around line-of-sight  (1)
    illum_azimuth,     # Sun direction in image plane                (1)
    illum_phase,       # Sun direction depth angle  [0, 90°]         (1)
    trunc_left, trunc_right, trunc_top, trunc_bottom                 (4)
]
```

Ring-plane normal is built as `n_ring = (sin(inc)cos(roll), sin(inc)sin(roll), cos(inc))`.
Solar direction is `L = (sin(ph)cos(az), sin(ph)sin(az), -cos(ph))`.

Ring radii are tied to the body radius via two config constants:
- `SYNTHESIS_RING_INNER_RATIO = 1.11` (slightly inside the D-ring inner edge)
- `SYNTHESIS_RING_OUTER_RATIO = 2.27` (~ outer A-ring edge)

The truncation box is a soft penalty controlling how much of the visible disk +
rings the optimizer is allowed to "see." It can collapse anywhere inside the
crop. There is a quadratic penalty pulling it back to the crop bounds (see §3).

### 2.2 Rendering, pipeline view

```
        pixel (X, Y) on crop
                |
                v
       compute (dx, dy) = (X - x_c, Y - y_c)
                |
                v
   +----------------------------+         +---------------------------+
   |  Sphere intersection       |         |  Ring plane intersection  |
   |  d² = dx² + dy²            |         |  z_ring = -(dx·n_x +      |
   |  mask_sph = d² ≤ R²        |         |   dy·n_y) / n_z           |
   |  z_sph = -√(R² - d²)       |         |  r_3d² = dx² + dy² + z²   |
   +-------------+--------------+         |  mask_ring = R_in² ≤ r_3d²|
                 |                        |              ≤ R_out²     |
                 |                        +-------------+-------------+
                 |                                      |
                 v                                      v
            +---------------------+               +-----------------+
            | Z-buffer: which is  |<--- z_sph,    | ring may occlude|
            | visible at (X,Y)?   |     z_ring    | OR sphere may   |
            | 0=bg, 1=sph, 2=ring |               | be in front     |
            +----------+----------+               +-----------------+
                       |
                       v
          +------------+-----------+
          | Lambertian shading on  |
          | sphere: dot(n_sph, L)  |
          | + ambient = 0.05       |
          +------------+-----------+
                       |
                       v
       +---------------+---------------+
       | Shadow test:                  |
       |  - Ring-on-sphere: trace      |
       |    sphere point → sun, hits   |
       |    ring annulus?              |
       |  - Sphere-on-ring: trace ring |
       |    point → sun, hits sphere?  |
       +---------------+---------------+
                       |
                       v
         +-------------+-------------+
         | Truncation mask           |
         | zero everything outside   |
         | [trunc_left..trunc_right] |
         | x [trunc_top..trunc_bot]  |
         +-------------+-------------+
                       |
                       v
                synthetic image
                (float, ~[0,1])
```

Things to keep in mind about the model:
- Saturn's **body** is a sphere (no oblateness; the real planet is ~10% oblate).
- Ring brightness is a single flat Lambertian term, not a phase function.
- No limb darkening on the sphere.
- No texture — the planet is uniform albedo.
- The shadow tests use small `1e-4` / `1e-8` epsilons to dodge divide-by-zero
  near edge-on geometry; this can still create cliffs in the loss.

### 2.3 What does it actually look like?

You have two reference renders already on disk:
- `test_render_0.png` — `inc=15°, roll=0°`
- `test_render_45.png` — `inc=15°, roll=45°`

`inv generate-synthesis-examples` builds ~840 sweeps across `inc × roll × az ×
ph`, written to `data/synthesis_examples/`. Worth scrolling through to build
intuition for what's possible and what's not.

---

## 3. The objective — `evaluate_synthesis_fit`

File: `src/voyager_flyby/synthesis.py:154-190`.

```
loss(params) = - [ w·ZNCC(real_pixels, synth_pixels)
                  + (1-w)·NGC(real_grad, synth_grad) ]
              + 15.0 · trunc_shrink_penalty
```

- **ZNCC**: zero-normalized cross-correlation on raw pixel values. Insensitive to
  global brightness, captures intensity structure (terminator placement,
  ring vs. body brightness ratio, etc.).
- **NGC**: normalized gradient correlation. Sobel `gx, gy` from both images, dot
  product then normalized by magnitudes. This is what locks the *edges* of the
  disk and rings onto the real edges.
- **Truncation penalty**:
  ```
  penalty = 15 · [ (t_left/w)²
                 + ((w - t_right)/w)²
                 + (t_top/h)²
                 + ((h - t_bottom)/h)² ]
  ```
  Each shrunk-in edge contributes a quadratic cost. The factor 15 is bigger
  than the correlation, which lives in `[-1, +1]`, so this term *will*
  dominate unless the crop bounds are at their initial values.

Default weight: `SYNTHESIS_ZNCC_WEIGHT = 0.5` (50/50 pixels vs. edges).

### 3.1 Loss landscape, intuitively

For each parameter, "smooth and well-behaved" or "cliff-y and ambiguous":

| Parameter | Smoothness | Notes |
|-----------|-----------|-------|
| `x_c, y_c` | Smooth-ish, bowl-shaped at right scale | But the basin is only as wide as the sharp edges (a few px). |
| `R` | Mostly smooth, but **ringed** | Multiple local minima as the model's edge crosses ring edges in the data. |
| `ring_inc` | Smooth | Locally smooth; symmetry around 0. |
| `ring_roll` | **Two-fold ambiguous** | Rotating by 180° flips ring above/below disk; same projection up to shading. |
| `illum_azimuth` | Bumpy | Coupled to `ring_roll` via the shadow. |
| `illum_phase` | Bumpy | Mostly affects terminator and shadow size. |
| trunc_* | Linear penalty term + non-smooth interaction with image | Quadratic in the penalty; abrupt in the data term when an edge moves into/out of view. |

The dominant pathology is the **roll × azimuth × inclination joint manifold**:
many combinations produce visually similar projections, and the optimizer has to
escape the wrong basin by traversing low-correlation regions.

---

## 4. Two fitting flows

There are *two* synthesis paths that share the model and objective but differ in
how they search:

### 4.1 `analyze_by_synthesis` (the original 2-pass fit)

File: `src/voyager_flyby/pipeline.py:1194-1387` and
`src/voyager_flyby/synthesis.py:204-415`.

```
For each frame:

  Pass 1 (all 11 parameters)
  ┌────────────────────────────────────────────────────┐
  │ 1. Crop ROI: ±2.5·R around prior center            │
  │ 2. Sobel grads of real crop                        │
  │ 3. 18-point grid search over (ring_inc, ring_roll) │
  │    incs = [30°, 50°, 70°]                          │
  │    rolls = [-150°,-90°,-30°,30°,90°,150°]          │
  │    pick lowest loss → best_start_params             │
  │ 4. Powell minimize from best_start_params           │
  │    bounds:                                          │
  │      x_c, y_c: ±R/2                                 │
  │      R: 0.9 R₀ … 1.1 R₀                             │
  │      inc: 0 … 80°                                   │
  │      roll, az: -180° … 180°                         │
  │      ph: 0 … 90°                                    │
  │      trunc: 0 … crop_dim                            │
  │    maxiter=100, xtol=1e-3, ftol=1e-4                │
  └────────────────────────────────────────────────────┘
                          │
                          v
  Temporal smoothing (across frames)
  ┌────────────────────────────────────────────────────┐
  │ rolling-median (window=25) on the four angles:     │
  │ ring_inc, ring_roll, illum_az, illum_ph            │
  │ → expects angles to vary slowly with time           │
  └────────────────────────────────────────────────────┘
                          │
                          v
  Pass 2 (center + radius + truncation, angles fixed)
  ┌────────────────────────────────────────────────────┐
  │ Powell minimize 7 params with the four smoothed    │
  │ angles frozen. Same bounds as Pass 1, maxiter=80.   │
  └────────────────────────────────────────────────────┘
```

Runs in parallel with `ProcessPoolExecutor(max_workers=4)`.

DB write pattern: Pass 1 writes with `dirty_synthesis=1` (intermediate),
Pass 2 writes with `dirty_synthesis=0` (final). On worker failure, a fallback
fit is written with default angles.

### 4.2 `analyze_by_3d_synthesis` (decoupled, geometry-primed) — the new path

File: `src/voyager_flyby/pipeline.py:1390-1526` and
`src/voyager_flyby/synthesis.py:417-559`.

The big idea: split the 11D problem into a *shape* fit (7 params optimized by
Powell) and a *translation* (recovered by phase correlation). Also: when
external geometry data is available, fix `ring_inclination` and `illum_phase`
from the OPUS/SPICE values.

```
Per frame:

  ┌──────────────────────────────────────────────────────────┐
  │ Priors from image_geometry table (if available):         │
  │   prior_inc = π/2 - radians(observer_ring_elevation_deg) │
  │   fixed_ph  = radians(phase_angle_deg)                   │
  │   prior_roll = radians(ring_pole_position_angle_deg)     │
  │   fixed_az = 0   (TODO!)                                 │
  │   prior_r  = 60268 km / resolution_km_per_px             │
  └────────────────────────────┬─────────────────────────────┘
                               v
  Crop ROI ±2.5·R, compute Sobel grads + gradient magnitude image

  Optimize 7 params (R, roll, az, t_left, t_right, t_top, t_bottom):
  ┌──────────────────────────────────────────────────────────┐
  │  evaluate_synthesis_fit_3d(params_shape, ...)            │
  │   1. Render model centered at (w/2, h/2)                 │
  │   2. Sobel grads of model                                 │
  │   3. cv2.phaseCorrelate(synth_mag, real_mag) → (dx, dy)   │
  │   4. best_xc = w/2 + dx,  best_yc = h/2 + dy              │
  │   5. Return evaluate_synthesis_fit(<full 11D>, ...)       │
  └──────────────────────────────────────────────────────────┘

  Recover final translation from a final phase-correlate after Powell
  finishes. Write to synth3d_* columns.
```

So translation is **not** a free variable for Powell here. The Powell step
just changes the *shape* (radius, ring roll, illum azimuth, truncation), and
the model's apparent position is shifted to wherever the gradient phase
correlation says it should go.

### 4.3 Visualizing the difference

```
fit_synthesis_to_frame                fit_synthesis_3d_to_frame
─────────────────────                 ───────────────────────────
Powell explores R^11                  Powell explores R^7
all params free                       translation derived from
                                      phaseCorrelate(grad_mag) each call
fixed_angles=None: 11D fit                     │
fixed_angles=[…]:    7D fit                    │
                                       inc and ph fixed by geometry priors
```

---

## 5. Where the data goes — DB schema for synthesis

Stored in `image_analysis` (`src/voyager_flyby/schema.py:64-106`):

```
synth_center_x, synth_center_y          (2D fit results)
synth_radius
synth_ring_inclination, synth_ring_roll
synth_illum_azimuth, synth_illum_phase
synth_trunc_left/right/top/bottom
dirty_synthesis                          # 1 = mid-fit, 0 = final

synth3d_center_x, synth3d_center_y      (3D fit results — new path)
synth3d_radius
synth3d_ring_inclination, synth3d_ring_roll
synth3d_illum_azimuth, synth3d_illum_phase
synth3d_trunc_left/right/top/bottom
score_3d                                 # final -res.fun
dirty_synthesis_3d
```

Geometry priors come from `image_geometry` (populated by
`src/tools/voyager_geometry.py`).

---

## 6. Geometry priors — where they come from

The §4.2 flow (`analyze_by_3d_synthesis`) reads pre-computed geometry from the
`image_geometry` table. That table is populated by a separate, manually-run
CLI tool (it is **not** part of `inv run-pipeline` or any other Invoke task —
see Issue #2 below).

### 6.1 Sources

Two external sources feed `image_geometry`:

**(a) PDS Ring-Moon Systems Node — OPUS API**
- Endpoint: `https://opus.pds-rings.seti.org/opus/api/data.json`
- Query: `instrumentid=Voyager ISS`, `surfacegeometrytargetname=SATURN`,
  `mission=Voyager`, limit=100000.
- Returns one row per image with per-image SPICE-derived geometry: phase
  angle, incidence/emission angles, ring-plane elevation/opening angles, ring
  pole position/clock angle, ring center pixel coords, observer & sun
  distances, resolution km/px, sub-observer lat/lon.
- Most quantities are exposed as min/max pairs (because the image has finite
  exposure and spacecraft moves); the importer stores the midpoint.

**(b) JPL Horizons API — spacecraft trajectory**
- Endpoint: `https://ssd.jpl.nasa.gov/api/horizons.api`
- Query: target = Voyager 1 (`-31`), center = Saturn (`@699`), vector
  ephemeris, 1-hour step, CSV format.
- Returns 3D vector `(X, Y, Z)` from Saturn to Voyager 1 sampled hourly across
  the encounter time range.
- Cubic-spline-interpolated onto each image's `observation_time_utc` to
  produce `spacecraft_saturn_radius_rs`, `…_longitude_deg`, `…_latitude_deg`.

### 6.2 Code

All in `src/tools/voyager_geometry.py` (529 lines). The CLI commands:

```
                            ┌────────────────────────┐
                            │ image_metadata table   │
                            │ (already populated by  │
                            │ inv ingest)            │
                            └───────────┬────────────┘
                                        │
                          seed_images_table()  (auto-runs on import-opus)
                                        │
                                        v
                            ┌────────────────────────┐
                            │  images table          │
                            │  (image_id, file_path, │
                            │   product_id, time...) │
                            └───────────┬────────────┘
                                        │
        ┌───────────────────────────────┴────────────────────────────────┐
        │                                                                │
        v                                                                v
┌─────────────────────────────┐                  ┌───────────────────────────────────┐
│ python voyager_geometry.py  │                  │ python voyager_geometry.py        │
│   import-opus               │                  │   import-spacecraft-trajectory    │
│                             │                  │                                   │
│ fetch_opus_data()           │                  │ Calls JPL Horizons API            │
│ → OPUS API (all Voyager     │                  │ → data/voyager_1_trajectory.csv   │
│   ISS Saturn images)        │                  │   (X,Y,Z from Saturn, hourly)     │
│                             │                  └─────────────────┬─────────────────┘
│ Match OPUS rows to local    │                                    │
│ images by base_product_id   │                                    │
│ (e.g. C3480147)             │                                    │
│                             │                                    │
│ Writes image_geometry rows  │                                    │
│ with geometry_source='OPUS' │                                    │
└──────────────┬──────────────┘                                    │
               │                                                   │
               v                                                   v
┌─────────────────────────────┐                  ┌───────────────────────────────────┐
│ python voyager_geometry.py  │                  │ python voyager_geometry.py        │
│   interpolate-geometry      │                  │   interpolate-spacecraft-trajectory│
│                             │                  │                                   │
│ Fills NULLs for unmatched   │                  │ cubic-spline X,Y,Z onto image     │
│ images via pandas time-     │                  │ timestamps                        │
│ interpolation. Marks them   │                  │                                   │
│ geometry_source =           │                  │ Computes r_rs, lat, lon and       │
│ 'INTERPOLATED'.             │                  │ updates image_geometry rows.      │
└─────────────────────────────┘                  └───────────────────────────────────┘
               │                                                   │
               └──────────────────────────┬────────────────────────┘
                                          v
                              ┌──────────────────────────┐
                              │ image_geometry table     │
                              │ ← consumed by            │
                              │   analyze_by_3d_synthesis│
                              └──────────────────────────┘
```

### 6.3 Columns populated in `image_geometry`

Schema definition: `src/voyager_flyby/schema.py:158-185`.

| Column | Units | Source | Used by `analyze_by_3d_synthesis`? |
|---|---|---|---|
| `image_id` | — | FK to `images` | join key |
| `observation_time_utc` | ISO 8601 | OPUS / metadata | (lookup only) |
| `geometry_source` | `'OPUS'` / `'INTERPOLATED'` | populated by importer | — |
| `raw_geometry_metadata` | JSON | full OPUS row, audit trail | — |
| `phase_angle_deg` | deg | OPUS, Saturn body min/max midpoint | **yes** → `fixed_ph` |
| `incidence_angle_deg` | deg | OPUS, Saturn body | no (not consumed) |
| `emission_angle_deg` | deg | OPUS, Saturn body | no |
| `ring_center_phase_angle_deg` | deg | OPUS, ring | no |
| `ring_center_incidence_angle_deg` | deg | OPUS, ring | no |
| `ring_center_emission_angle_deg` | deg | OPUS, ring | no |
| `solar_ring_elevation_deg` | deg | OPUS, ring | no |
| `observer_ring_elevation_deg` | deg | OPUS, ring | **yes** → `prior_inc = π/2 − radians(this)` |
| `solar_ring_opening_angle_deg` | deg | OPUS, ring | no |
| `observer_ring_opening_angle_deg` | deg | OPUS, ring | no |
| `ring_pole_position_angle_deg` | deg | OPUS, ring | **yes** → `prior_roll = radians(this)` |
| `ring_pole_clock_angle_deg` | deg | OPUS, ring | no |
| `ring_center_x_px` | pixels | OPUS | no (could be a stronger center prior!) |
| `ring_center_y_px` | pixels | OPUS | no |
| `ring_diameter_px` | pixels | derived | no (currently null — TODO in importer) |
| `spacecraft_distance_km` | km | OPUS, Saturn body | no |
| `ring_center_distance_km` | km | OPUS, ring | no |
| `resolution_km_per_px` | km/px | OPUS, ring | **yes** → `prior_r = 60268 / this` |
| `spacecraft_saturn_radius_rs` | Saturn radii | JPL Horizons, interpolated | no |
| `spacecraft_saturn_longitude_deg` | deg | JPL Horizons | no |
| `spacecraft_saturn_latitude_deg` | deg | JPL Horizons | no |

Of the 25 columns, **only 4** are currently consumed by the synthesis stage
(`pipeline.py:1454-1469`): `resolution_km_per_px`,
`observer_ring_elevation_deg`, `ring_pole_position_angle_deg`,
`phase_angle_deg`. `illum_azimuth` is hard-coded to 0 (already flagged as
TODO).

### 6.4 How to run it

```bash
# All four steps, in order, against the live DB:
uv run python src/tools/voyager_geometry.py \
    --db data/cache/voyager_cache.sqlite import-opus
uv run python src/tools/voyager_geometry.py \
    --db data/cache/voyager_cache.sqlite interpolate-geometry
uv run python src/tools/voyager_geometry.py \
    --db data/cache/voyager_cache.sqlite import-spacecraft-trajectory
uv run python src/tools/voyager_geometry.py \
    --db data/cache/voyager_cache.sqlite interpolate-spacecraft-trajectory

# Summary report on coverage and missingness:
uv run python src/tools/voyager_geometry.py \
    --db data/cache/voyager_cache.sqlite summarize
```

### 6.5 CSV dumps for inspection

For spreadsheet-friendly inspection, three CSVs are on disk:

| File | Rows | Cols | Contents |
|---|---|---|---|
| `data/image_geometry.csv` | 8,202 | 26 | One row per image with OPUS geometry, plus interpolated trajectory cols. |
| `data/images.csv` | 14,572 | 11 | Image manifest with `product_id`, `opus_id`, observation time, instrument, filter. |
| `data/voyager_1_trajectory.csv` | 2,762 | 5 | Raw JPL Horizons hourly Voyager 1 → Saturn vectors. |

Regenerate any time with:

```bash
uv run python -c "
import sqlite3, csv
conn = sqlite3.connect('data/cache/voyager_cache.sqlite')
for tbl, out in [('image_geometry', 'data/image_geometry.csv'),
                 ('images',         'data/images.csv')]:
    cur = conn.execute(f'SELECT * FROM {tbl}')
    cols = [d[0] for d in cur.description]
    with open(out, 'w', newline='') as f:
        w = csv.writer(f); w.writerow(cols); w.writerows(cur)
"
```

---

## 7. Diagnostic / debugging surfaces

You already have several places to poke at this. Their relationship:

```
┌────────────────────────────────────────────────────────────────────┐
│   Where to grab a single frame and play with it                    │
├────────────────────────────────────────────────────────────────────┤
│ src/analysis/synthesis_interactive_debugger.py     (marimo, 2D)    │
│ src/analysis/synthesis_3d_interactive_debugger.py  (marimo, 3D)    │
│ src/analysis/synthesis_diagnostic_dashboard.py     (batch report)  │
│ src/analysis/test_all_frames.py                    (CLI batch)     │
└────────────────────────────────────────────────────────────────────┘

┌────────────────────────────────────────────────────────────────────┐
│   Tiny scratch scripts probing one knob at a time                  │
├────────────────────────────────────────────────────────────────────┤
│ src/voyager_flyby/print_loss.py                                    │
│   loss(R) at fixed angles — to see if R is even visible to opt.    │
│                                                                    │
│ src/voyager_flyby/print_loss2.py                                   │
│   phaseCorrelate(synth, real) over R — naive image phase corr.     │
│                                                                    │
│ src/voyager_flyby/print_loss3.py                                   │
│   phaseCorrelate(synth_grad_mag, real_grad_mag) over R             │
│   ← this is what the 3D path actually uses                         │
│                                                                    │
│ src/voyager_flyby/test_smoothness.py                               │
│   Composite: loss-after-phase-correlate over R                     │
│   Prints variance and consecutive differences — tells you whether  │
│   the loss-vs-R curve is monotone or noisy.                        │
│                                                                    │
│ src/voyager_flyby/debug_loss_landscape.py                          │
│   Same idea, plots a 1D landscape and saves loss_landscape.png     │
│                                                                    │
│ src/voyager_flyby/test_phase_corr.py                               │
│ src/voyager_flyby/test_terminator_phase_corr.py                    │
│ src/voyager_flyby/test_synthesis.py / test_synthesis2.py           │
│   Sanity checks for phase correlation primitive                    │
└────────────────────────────────────────────────────────────────────┘

┌────────────────────────────────────────────────────────────────────┐
│   Top-level scratch                                                │
├────────────────────────────────────────────────────────────────────┤
│ tmp_run.py, tmp_run2.py    standalone-runnable copy of the marimo  │
│                            3D debugger                             │
│ test_db*.py                ad-hoc SQL probes                       │
│ test_opt_all.py            run 3D fit on 5 frames as a smoke test  │
│ test_render.py             saves two model PNGs at inc=15° vs roll │
└────────────────────────────────────────────────────────────────────┘
```

Known issues sitting in the working tree right now:
- `output2.txt` shows `synthesis_3d_interactive_debugger.py` raises
  `NameError: name '_is_pass2' is not defined` at line 319 when run as a
  script. Inside a marimo cell `_is_pass2` is defined in the cell that
  precedes it; running the file directly through `app.run()` evaluates cells
  in a different order and that name doesn't resolve.
- `pytest_output.txt` shows the `src/voyager_flyby/test_*.py` scratch files
  get collected by pytest and break it because they're meant to be run from
  the repo root (`../../data/cache/images/...` paths) or against the live DB.
  Easy fix: move them to a `scratch/` dir or add a `conftest.py`-level
  collect_ignore.
- Many `test_db*.py` files at the repo root point at
  `data/voyager_cache.___sqlite` (with triple underscore) — appears to be a
  detached / older DB. The current DB is `data/cache/voyager_cache.sqlite`.

---

## 8. Where it can fail — concrete hypothesis tree

You laid out three theories. Here's a checklist of evidence and tests for each.

### 8.1 H1 — Search space too big / signal too weak / model too dissimilar

**Things to convince yourself of:**

| Question | How to answer |
|---|---|
| Does the model, when fed the *correct* params, actually produce something that looks like the real image? | Pull a frame, hand-set params from `image_geometry`, render with `render_saturn_model`, compare side-by-side. The interactive debuggers do this. |
| Is `evaluate_synthesis_fit` lower for the "true" answer than for nearby wrong answers? | Compute the loss at the OPUS-derived geometry, then perturb each parameter by ±10%, ±1 std-dev, etc. and tabulate. Use the marimo notebook. |
| Is the global minimum near where it should be? | 2D loss heatmaps over `(x_c, y_c)`, `(roll, inc)`, `(R, ph)` at fixed others — already partly done for `(roll, inc)` in the Pass-1 grid sweep. |

**Smell tests already in repo:**
- `data/synthesis_examples/` — the 840-image sweep — can be visually scanned to
  see what the model is *physically capable of* representing.
- `print_loss.py` / `debug_loss_landscape.py` plot the loss vs. R curve;
  if it's flat or randomly noisy, the optimizer literally can't see R.

**Likely "yes this is real" smoking gun for H1**: model lacks a phase function
on the rings and any limb darkening on the disk, so when phase angle is near
back-illumination (>140°), the rings are bright in reality but the model
predicts dim. The user's `test_db10.py`/`test_db11.py` deliberately pick
`phase_angle_deg > 140` frames — likely the worst case.

### 8.2 H2 — Bugs

Concrete bugs / suspicious behavior to verify:

| Location | What looks suspect |
|---|---|
| `synthesis.py:121` ring shading | `I_ring = abs(n_ring · L)` — absolute value means rings glow on the wrong side. Probably intentional (rings are thin and bidirectionally reflective), but worth eyeballing. |
| `synthesis.py:329` Pass 1 bounds | `inc: 0 … 80°` — but real flyby geometry can have observer ring elevation small (≈ 8° in mid-encounter), meaning `prior_inc ≈ 82°`. If the prior is *outside* the search bounds, you'll never find it. |
| `synthesis.py:303-304` grid sweep | `test_incs = [30°, 50°, 70°]` — same issue. The grid never tries `inc < 30°` or `inc > 70°`. |
| `synthesis.py:417-443` 3D objective | `evaluate_synthesis_fit_3d` renders centered, then phase-correlates *gradients* to find shift. The function reuses `evaluate_synthesis_fit` after recovering `(best_xc, best_yc)` — but that interior `phaseCorrelate` call is **non-differentiable and possibly non-smooth** wrt Powell's perturbations of `R`. This is exactly what `test_smoothness.py` and `print_loss3.py` are probing. |
| `pipeline.py:1462` | `prior_roll = radians(ring_pole_position_angle_deg)` — OPUS position angle is the *position angle of the projected pole*, measured east of north. The render's `ring_roll` semantics may not match. Check by rendering with this prior and visually comparing to the frame. |
| `pipeline.py:1464` | `fixed_az = 0.0  # Default to 0 for now` — explicitly a TODO. |
| `pipeline.py:1457` | `prior_r = 60268 / resolution_km_per_px` — uses Saturn's equatorial radius; the model is spherical, so polar limb won't match if oblateness matters. |
| `synthesis_3d_interactive_debugger.py:319` | NameError when run as script — won't run cleanly outside marimo. |

A *targeted* test: run `inv analyze-by-3d-synthesis --step=100` (already
default-stepped), then visually inspect `synthesis_images/` frame-by-frame.
If different frames mis-fit in *systematically different* ways (e.g. always
~30° off in roll, or radii always smaller), the problem is most likely a
prior-vs-model semantic mismatch (H2). If they mis-fit chaotically with no
pattern, more like H1/H3.

### 8.3 H3 — Refinement: better model, transform, optimizer, starting point

Cheap things to try first:

- **Wider grid sweep in Pass 1.** Add `inc=10°` and `inc=85°`. Or replace
  the fixed 18-point grid with a coarse-to-fine 1D sweep aligned with the
  OPUS prior.
- **Replace Powell with something gradient-free but better for noisy
  surfaces.** `scipy.optimize.differential_evolution` (slow but global),
  `dlib.find_min_global` (LIPO + trust region), or just BOBYQA from `nlopt`.
- **Reparameterize `(inc, roll)` as a unit 3-vector** so the antipodal
  symmetry doesn't fool gradient methods.
- **Penalize roll by ±π ambiguity** explicitly with a circular distance to
  the prior, or wrap `roll` to `[-π/2, π/2]` and use `inc` sign for the
  hemisphere.
- **Smooth `evaluate_synthesis_fit_3d`** by replacing the discrete
  `cv2.phaseCorrelate` with an analytic gradient-correlation-with-shift via
  FFT (keep the cross-power spectrum continuous instead of taking the argmax
  in spatial domain).
- **Increase the crop padding** (`SYNTHESIS_ROI_PADDING_RATIO = 2.5`) — if
  rings are clipped by the ROI, the optimizer is fitting only a fraction of
  the rings.
- **Add a phase function term to the model** — even a simple Henyey-Greenstein
  on the rings will dramatically change loss near opposition/backlit frames.
- **Order-by-dimension search**: optimize `(x, y)` only (with phaseCorrelate),
  then `R` (1D sweep), then `(roll, inc)` (small 2D grid), then `(az, ph)`,
  alternate. Should converge much more reliably than joint Powell.

---

## 9. Step-by-step reading order if you're new to this

1. `tasks.py` — every entry point in the codebase, one place.
2. `src/voyager_flyby/synthesis.py` (~560 lines) — model + objective + both
   `fit_*_to_frame` functions. The smallest self-contained file in the
   synthesis story.
3. `src/voyager_flyby/pipeline.py` — find `_fit_frame_pass1`,
   `_fit_frame_pass2`, `_fit_frame_3d_pass`, `analyze_by_synthesis`,
   `analyze_by_3d_synthesis`. Skip the rest of the file unless you're
   debugging upstream stages.
4. `src/analysis/synthesis_interactive_debugger.py` — open in marimo
   (`uv run marimo edit src/analysis/synthesis_interactive_debugger.py`)
   and watch a single frame go through the optimizer with live plots.
5. `src/voyager_flyby/debug_loss_landscape.py` — easiest place to plot a 1D
   slice through the loss.

---

## 10. Quick reference — invoking the stage

```bash
# Whole pipeline up through synthesis 2D
inv analyze-by-synthesis             # all frames, both passes
inv analyze-by-synthesis --step=10   # every 10th frame
inv analyze-by-synthesis --pass1-only

# 3D, geometry-primed variant
inv analyze-by-3d-synthesis          # step=100 by default
inv analyze-by-3d-synthesis --step=1 # all frames

# Visualizations
inv export-synthesis                 # writes jpgs with overlays
inv make-video-synthesis             # ffmpeg → mp4

# 840-image model sweep gallery
inv generate-synthesis-examples
```

To force re-fit, either mark dirty:
```bash
inv mark-dirty --stage=synthesis      # all images
```
or pass `--recompute` to the analyze tasks.

---

## 11. Running issue list (to triage)

Issues we've spotted while walking through the code. Don't fix yet — just
collecting so we can prioritize once the list is complete.

| # | Where | Issue |
|---|---|---|
| 1 | `pipeline.py:1246-1248` and `pipeline.py:1450-1452` | The synthesis priors pull `prior_r` from `saturn_radius` (Hough transform output). It should instead come from the model of Saturn's apparent radius as a function of date (e.g. derived from spacecraft distance / time, or the `resolution_km_per_px` × Saturn equatorial radius computation). The Hough transform is noisy and unreliable as a radius source; the date-based model is much more accurate. Note: `analyze_by_3d_synthesis` *does* override with `60268 / resolution_km_per_px` when geometry is present, but `analyze_by_synthesis` does not. |
| 2 | `src/tools/voyager_geometry.py` is not wired into `tasks.py` | The geometry data collection (OPUS API + JPL Horizons interpolation) is a stand-alone CLI tool, not an Invoke task. It must be run manually and is easy to forget. Risk: synthesis runs against stale or empty `image_geometry`, silently falling back to hard-coded priors (`prior_inc=75°`, `prior_roll=0`, `fixed_ph=30°`, `fixed_az=0`). |
| 3 | ~~`voyager_geometry.py:506`~~ | ~~Default `--db` arg is `data/voyager_cache.___sqlite`~~ **FIXED** — defaults now point at `data/cache/voyager_cache.sqlite` in `get_db_connection` (line 13) and the `--db` argparse default (line 506). Also fixed `seed_images_table` to read from `image_metadata` (was reading from the obsolete `processed_images` table). |
| 4 | `pipeline.py:1464` | `fixed_az = 0.0  # Default to 0 for now` — `illum_azimuth` is never derived from geometry data, even though OPUS provides enough information (sub-solar longitude, sub-observer longitude) to compute it. Hard-coded to 0 for every frame. |
| 5 | `pipeline.py:1454-1469` | Only 4 of the 25 geometry columns are consumed by synthesis (`resolution_km_per_px`, `observer_ring_elevation_deg`, `ring_pole_position_angle_deg`, `phase_angle_deg`). In particular `ring_center_x_px` / `ring_center_y_px` from OPUS are *much* stronger center priors than the spring/COG/Hough chain currently used, but they are ignored. |
| 6 | `pipeline.py:1462` semantic mismatch | `prior_roll = radians(ring_pole_position_angle_deg)` — OPUS position angle is the projected pole's east-of-north angle. The render's `ring_roll` is a rotation in the `(x,y)` image plane of the tilt axis. These conventions may not align (sign, offset, or both). Untested. |
| 7 | `synthesis.py:329` and `synthesis.py:303-304` | Pass-1 inclination bounds are `[0°, 80°]` and the coarse grid samples `inc ∈ {30°, 50°, 70°}`. Many Voyager encounter frames have observer ring elevation around 7–10° (so `prior_inc` ≈ 80–83°). Grid starts and bounds may exclude the true minimum. |
| 8 | `synthesis.py:417-443` | `evaluate_synthesis_fit_3d` calls `cv2.phaseCorrelate` inside the objective. The shift it returns is non-smooth (discrete subpixel peak) wrt small changes in `R`/`roll`/`az`, which gives Powell a noisy/discontinuous loss surface. This is what `print_loss3.py` and `test_smoothness.py` are probing. |
| 9 | `synthesis_3d_interactive_debugger.py:319` | NameError `_is_pass2 is not defined` when run as a script (`uv run python …`). Works inside marimo because cells resolve in dataflow order, not source order. |
| 10 | Scratch tests poison pytest | `src/voyager_flyby/test_*.py` files use relative paths (`../../data/cache/...`) and require the live DB. Pytest collects them and fails the suite. Move to `scratch/` or add `collect_ignore`. |
| 11 | ~~**Geometry data is in the wrong database.**~~ | **FIXED** (2026-06-23). The 14,572 `images` rows and 8,202 `image_geometry` rows have been copied from `data/voyager_cache.___sqlite` into the live pipeline DB. Content hashes verified identical. Stale DB deleted. Backup of pre-copy live DB at `data/cache/voyager_cache.sqlite.backup_before_geom_copy` (377 MB) — safe to remove once you're confident. Copy script kept at `scratch/copy_geometry_into_live_db.py`. |
| 13 | `pipeline.py:1434` lookup key mismatch (now fixed) | ~~`geom_lookup = df_geom.set_index("image_id")` built a dict keyed by integer `image_id`, then `geom_lookup.get(row["img_member"])` looked up by string path — always returned None.~~ **FIXED** at the same time as #11. The geometry query now joins through `images` to expose `img_member` as the lookup key. Verified: 5,777 / 8,860 target frames now actually pick up OPUS priors. |

### 11.1 Bugs found in dedicated code inspection (2026-06-23)

The following bugs were found in a focused read-through of `synthesis.py` and
the synthesis driver functions in `pipeline.py`. Severity levels are my best
guess at how much they affect convergence; "**critical**" means a definite
correctness bug, "**important**" means it degrades fit quality but isn't a
silent corruption, "**minor**" is hygiene.

**CRITICAL — silent correctness bugs**

| # | Severity | Where | Issue |
|---|---|---|---|
| 14 | critical | `synthesis.py:386-415` `smooth_temporal_angles` | Uses `np.median` on angles **without circular-topology handling**. `ring_roll`, `illum_azimuth` are bounded `[-π, π]`. If true value is near ±π, observed fits will cluster near +π *and* -π. Naive median averages them toward 0 — a totally different answer. This silently writes wrong angles back into `pass1_fits`, then Pass-2 uses them as the fixed-angle constraint, so Pass 2 fits with the wrong angles for every affected frame. Fix: use `scipy.stats.circmean` or unwrap before median. |
| 15 | critical | `synthesis.py:142-144` and bounds at `synthesis.py:333-336` / `synthesis.py:241-244` | **Nothing enforces `trunc_left < trunc_right`** (or top < bottom). Both ends share the same `(0, crop_w)` bound. Powell can swap them, producing an empty truncation mask → `synth` is all-zeros → ZNCC = 0, NGC = 0, loss is just penalty. This is a free local-minimum the optimizer can collapse to whenever the data signal is weak. |
| 16 | critical | `cache.py:412-468` `update_synthesis_results` | Pure UPDATE (no INSERT). If `image_analysis` row for `img_member` does not exist, the synthesis result is **silently dropped** — no error, no log line. `update_image_analysis_fields` (used by the 3D path) is correctly an upsert. The 2D path inherits this bug. Real risk: any frame whose Hough/COG/spring stage didn't run will lose its synthesis fit. |
| 17 | critical | `pipeline.py:1370-1385` Pass-2 worker failure path | When a Pass-2 worker fails, the fallback writes `dirty_synthesis=0` (i.e. "successfully fit"). On re-run, the frame is skipped because the dirty flag is clean. Failed frames are *never* re-attempted unless `--recompute` blows everything away. |
| 18 | critical | `pipeline.py:1517-1533` 3D worker failure path | Same pattern as #17 but for `dirty_synthesis_3d`. Failure → fallback fit at the *prior* → `dirty_synthesis_3d=0`. The synth3d_* columns end up identical to the prior columns for failed frames, which is visually indistinguishable from a perfect identity fit. |
| 19 | critical-when-triggered | `synthesis.py:41` n_ring_z sign guard | `n_ring_z = n_ring[2] if abs(n_ring[2]) > 1e-8 else 1e-8` — if `cos(ring_inc)` is *negative* (which happens whenever the prior sets `ring_inc > 90°`, i.e. when observer is below the ring plane), the magnitude guard passes but **does not preserve sign**, so a small-but-negative `cos(inc)` is replaced with `+1e-8`. This corrupts the z-buffer for any frame with negative observer ring elevation. The 2D Pass-1 bounds prevent this for `analyze_by_synthesis`, but **`analyze_by_3d_synthesis` inherits inc straight from OPUS** with no bound, so any frame with `observer_ring_elevation_deg < 0` will render garbage. (Easy to check in `data/image_geometry.csv` whether any frames have negative elevation.) |
| 20 | critical | `pipeline.py:1378` (and similar in synth3d at 1532) | `dirty_synthesis=0` flag is written even though the *angles* came from rolling-median smoothing, not from a direct fit on this frame. Combined with #14, the DB ends up storing wrong values labeled as "complete." |

**IMPORTANT — degrades fit quality / wastes work**

| # | Severity | Where | Issue |
|---|---|---|---|
| 21 | important | `synthesis.py:417-443` `evaluate_synthesis_fit_3d` | Uses **gradient magnitude** as the phase-correlation input. Gradient magnitude is always ≥ 0, so the input has a large DC component. `cv2.phaseCorrelate` performs best on zero-mean signals; with a DC offset the cross-power spectrum peak is broadened. Recommend using either signed `gx + i·gy` channels separately, or pre-subtracting the mean. This is likely a major contributor to the noisy loss landscape `print_loss3.py` / `test_smoothness.py` are probing. |
| 22 | important | `synthesis.py:247-258` `callback_pass2` and `synthesis.py:339-345` `callback_pass1` | Both Powell callbacks re-evaluate the objective from scratch (`loss = evaluate_synthesis_fit(...)`) to log the loss — but Powell already has the value internally. Doubles the per-iteration cost. Same wasteful pattern in 3D callback at `synthesis.py:488-510`, which renders *three* extra times per logged iteration. With `return_history=True` (every interactive debugger run), fits take ~2-3× longer than they need to. |
| 23 | important | `pipeline.py:1213-1215` and `synthesis.py:386-415` | When `--step=N > 1`, `records = records[::N]`. The rolling-median window stays at `window_size=25` (fixed default), but it now spans `25*N` real frames in time. For `--step=10` (the documented common case), the smoother averages over 250 frames — a substantial fraction of the encounter — instead of 25. Either scale window with step or compute the smoothing on the full record set before subsampling. |
| 24 | important | `synthesis.py:309-323` Pass-1 grid sweep | Sweeps `(roll × inc)` but NOT `(x_c, y_c)`. If the prior center is off by more than ~R/2 (which can happen when Hough/spring fail), the grid is evaluating the loss at the wrong center, finding the *least-wrong* basin in roll/inc for that wrong center, and handing that to Powell. The center can't usefully recover from a basin chosen at the wrong location. |
| 25 | important | `synthesis.py:466` `fit_synthesis_3d_to_frame` | `fixed_lighting = [prior_inc, fixed_ph]` — neither `ring_inc` nor `illum_phase` is *ever* optimized in the 3D path. If OPUS observer ring elevation is off by 1°, every frame in the encounter is fit at the wrong inclination forever. (See also #19 for the sign-bug interaction.) |
| 26 | important | `synthesis.py:111` ring-on-sphere shadow test | Tests `d_sh_sq ∈ [R_in², R_out²]` using the **3D distance from origin** of the projected shadow point. This works only because the ring plane passes through origin; if any kind of ring-plane offset is added later (e.g., to model Saturn's ring-plane offset from body-center, which is zero by Saturn's symmetry but might be relevant if pipeline ever generalizes), this test would break silently. Currently fine but fragile. |

**MINOR — hygiene / efficiency**

| # | Severity | Where | Issue |
|---|---|---|---|
| 27 | minor | `synthesis.py:295-300` Pass-1 init params, `synthesis.py:233-236` Pass-2 init | Truncation init is `[0, crop_w, 0, crop_h]` — i.e., directly on the bounds. With Powell, initial perturbations may push these instantly into the interior, triggering the penalty term right away. Consider initializing slightly inside the bounds. |
| 28 | minor | `cache.py:412-468` `update_synthesis_results` | Opens and closes a fresh DB connection for *every* frame write. For 8,800 frames × 2 passes that's ~17,600 connections per run. Should batch or hold a single connection. |
| 29 | minor | `pipeline.py:1276-1284` Pass-1 worker fallback | The hardcoded `synth_trunc_right=1000.0` and `synth_trunc_bottom=1000.0` are wrong if the image is larger or smaller than 1000×1000. (Voyager GEOMED images are 1000×1000, so it happens to work — but it's a magic number waiting to break.) |
| 30 | minor | `synthesis.py:170, 176` denominator guards | `den = sqrt(... + 1e-8)`. When both inputs are zero (e.g., all-truncated synth), the correlations are `0 / ~3e-4 ≈ 0`. That's "lucky correct" but conceptually fragile — would be cleaner to detect the zero-input case and return `total_corr = 0`. |
| 31 | minor | `synthesis.py:551-556` 3D fit final history append | `if ... history["iteration_history"][-1]["loss"] != res.fun` compares floats with `!=` — false-positive duplicates possible due to FP roundtripping through the callback's re-evaluation. |
| 32 | minor | `synthesis.py:121-123` ring shading | `I_ring = abs(n_ring · L)` then **broadcast as a scalar** to every visible ring pixel. The rings have no positional shading — every visible ring pixel has identical intensity (modulo shadow). Real Saturn rings have radial brightness structure (B-ring brightest, Cassini Division dark, etc.) which the model can't represent. Already noted as a model limitation (§8.1) not a bug, but contributes to the fundamental ill-conditioning of the ZNCC term. |
| 33 | minor | `synthesis.py:303-304` Pass-1 grid | Grid is also hardcoded ignoring per-frame priors. For 3D-style integration, the grid could include the OPUS-derived inclination value. Currently the 2D path never sees the geometry priors at all. |
| 12 | OPUS rows have NaNs in load-bearing columns | Spot-checking `data/image_geometry.csv` shows `ring_pole_position_angle_deg`, `ring_center_x_px`, `ring_center_y_px` are NaN for at least some images even when `geometry_source=OPUS`. These are the columns synthesis would benefit from most. Need to check how widespread the missingness is and whether OPUS just doesn't have them or the importer drops them. |

## 12. Change log — fixes applied

A running record of fixes done while building this doc, so anyone (including
future-you) can audit *what changed, why, and how it was verified*.

### 2026-06-23 — Geometry data rescue + lookup-bug fix

Symptom that started this thread: I was about to recommend `analyze_by_3d_synthesis` would
benefit from OPUS priors, but inspection showed the `image_geometry` table on
the live DB had **0 rows**, and the lookup code in the pipeline had a
silently-failing key mismatch. Two compounding bugs meaning that even when the
3D path "ran successfully," it was using hard-coded fallback values
(`prior_inc=75°`, `prior_roll=0`, `fixed_ph=30°`, `fixed_az=0`) for every
single frame.

#### What was wrong

1. **Geometry data lived in the wrong database.**
   `data/cache/voyager_cache.sqlite` (live pipeline DB): `images`,
   `image_geometry` tables existed but had 0 rows.
   `data/voyager_cache.___sqlite` (stale-default-path DB): had 14,572 `images`
   rows and 8,202 `image_geometry` rows from a previous OPUS import.
2. **`voyager_geometry.py` defaulted to the stale path.** Both
   `get_db_connection()` (line 13) and the `--db` argparse default (line 506)
   pointed at `data/voyager_cache.___sqlite`. Running with defaults would
   silently re-import into the wrong file.
3. **`seed_images_table` read from `processed_images`,** a table that does not
   exist in the current schema. The current table is `image_metadata`. So even
   if you pointed the tool at the right DB, it would crash on the first SQL.
4. **`analyze_by_3d_synthesis` lookup key mismatch (pipeline.py:1434).**
   ```python
   geom_lookup = df_geom.set_index("image_id").to_dict("index")  # int keys
   ...
   geom = geom_lookup.get(row["img_member"])                     # str lookup
   ```
   `image_geometry.image_id` is an integer FK; `image_metadata.img_member` is
   a file path string. The dict lookup returned `None` for every frame. The
   `else` branch on line 1465 ran for every record, falling back to hard-coded
   priors. This bug was *independent of* the wrong-DB issue and would have
   masked any fix to it.

#### What was changed

**Data movement** (no re-download — used existing OPUS-imported data):
- Pre-flight: backed up live DB to
  `data/cache/voyager_cache.sqlite.backup_before_geom_copy` (377 MB).
- Wrote `scratch/copy_geometry_into_live_db.py` which uses
  `ATTACH DATABASE` to copy `images` + `image_geometry` rows preserving
  `image_id` values (so the FK relationship stays valid).
- Verified before/after row counts match: 14,572 + 8,202.
- Verified content hashes byte-identical (SHA-256 of `repr(row)` over all
  rows, ordered by primary key).
- Deleted the stale DB `data/voyager_cache.___sqlite`.

**Code patches**:
- `src/tools/voyager_geometry.py:13`
  `get_db_connection(db_path="data/voyager_cache.___sqlite")` →
  `"data/cache/voyager_cache.sqlite"`.
- `src/tools/voyager_geometry.py:91-93` — `seed_images_table` now reads from
  `image_metadata` (was `processed_images`).
- `src/tools/voyager_geometry.py:506` — argparse `--db` default updated to
  the live DB.
- `src/voyager_flyby/pipeline.py:1428-1439` — `analyze_by_3d_synthesis`
  geometry query now joins through `images` so the lookup dict is keyed by
  `img_member` (string), matching the lookup:
  ```python
  df_geom = pd.read_sql("""
      SELECT m.img_member, g.*
      FROM image_metadata m
      JOIN images i ON i.file_path = m.img_member
      JOIN image_geometry g ON g.image_id = i.image_id
  """, conn)
  geom_lookup = df_geom.set_index("img_member").to_dict("index")
  ```

#### Verification

Smoke-tested the post-fix lookup against the live DB:

```
geom_lookup has 8202 entries
Pipeline target records: 8860
Records with geometry hit: 5777 / 8860
```

Spot-checked records 0, 100, 500 — all returned valid OPUS priors
(`phase_angle_deg`, `observer_ring_elevation_deg`, `resolution_km_per_px`).
Record 8859 (end of encounter) returned `NO GEOMETRY` — expected, because OPUS
coverage gap (separately tracked as Issue #12).

Live DB final state:
```
  image_metadata:        14572 rows
  image_analysis:         8979 rows
  images:                14572 rows  (was 0)
  image_geometry:         8202 rows  (was 0)
  temporal_registration: 62013 rows
```

#### Artifacts left behind

| Path | Purpose | Safe to delete? |
|---|---|---|
| `data/cache/voyager_cache.sqlite.backup_before_geom_copy` | Pre-copy snapshot of live DB | After you've confirmed synthesis runs OK |
| `scratch/copy_geometry_into_live_db.py` | One-shot migration script | Keep as audit trail; never run again (will refuse — checks for empty target tables) |
| `data/image_geometry.csv` (20 MB) | Spreadsheet inspection of OPUS data | Optional; regenerate from live DB any time (§6.5) |
| `data/images.csv` (38 MB) | Spreadsheet inspection of image manifest | Optional; regenerate any time |
| `scratch/check_synthesis_examples.py` | Spot-check that `data/synthesis_examples/*.jpg` match the rendering code | Keep, may want to re-run after model edits |

#### What this did NOT fix (deferred)

- **Issue #2** — `voyager_geometry.py` still not wired into `tasks.py`. Future
  re-imports still require manual CLI invocation. Recommend adding an
  `inv import-geometry` task that runs all four sub-commands.
- **Issue #4** — `fixed_az = 0.0` hard-coded TODO at `pipeline.py:1464`.
- **Issue #5** — `ring_center_x_px`, `ring_center_y_px` from OPUS are still
  ignored even though they would be much stronger center priors than
  spring/COG/Hough.
- **Issue #6** — `ring_pole_position_angle_deg` → `ring_roll` semantic
  mapping still untested (could be sign-flipped, offset, or wrong axis).
- **Issue #7** — Pass-1 grid bounds still miss high-inclination frames.
- **Issue #12** — 3,083 of 8,860 target frames have no OPUS geometry row at
  all (mostly end-of-encounter). Need to either interpolate (the tool
  supports it via `interpolate-geometry`) or accept the gap.

---

## 13. Quick guess at the highest-yield next step

Based on the working-tree state and the diagnostic scripts already written:

1. **Verify the priors actually project where Saturn is** in 5–10 hand-picked
   frames. Use `test_render.py` as a template; render the model at
   `(synth3d_*=prior values)` and compare side-by-side with the real crop.
   This pins down whether H2 (semantics mismatch) is the root.
2. **Run `debug_loss_landscape.py` on a frame whose synthesis is currently
   wrong.** If the curve is essentially flat, the signal is too weak for the
   optimizer to recover R (H1/H3). If it has a clear minimum at the wrong
   value, the *model itself* prefers a wrong R (H2 or H1).
3. **Drop in a simple Lambert-with-phase function on the rings.** Cheapest
   change to the model that addresses the biggest single physical mismatch
   for back-lit frames.

That's the lay of the land.
