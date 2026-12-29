# Turn 5 Plan: Scale Continuity

Implementation plan for `turns/5/build.md`.

Two pieces: a new **stage** that computes and stores the per-frame scaling, and
a new **export recipe** that consumes it. The maths is settled in the spec; this
is how it gets built.


## 0. Ground truth, verified before planning

1. **Pillow resizes float32.** `Image.fromarray(a, mode="F").resize(..., LANCZOS)`
   works and returns float32. Confirmed.
2. **Lanczos overshoots**: a source with min 0 produced −920 after upscale. This
   is normal ringing, and it is an argument *for* the spec's ordering — resample
   in float, then percentile-rescale, so the overshoot is clipped naturally
   rather than wrapping in uint8.
3. **Crop-then-resize is exact in the interior** — max difference 0.0000 against
   a full-frame resize — **but wrong at the crop edges** (max 900 on a 0–3000
   range). The filter kernel needs neighbours beyond the crop. So the crop must
   carry a **margin**, trimmed after resizing. This was not in the spec and is a
   correctness requirement, not an optimization.
4. **Resize cost is driven by output pixels**: 0.198 s for a 2000² Lanczos
   output. Regime A (75% of frames) produces only ~660² outputs and is cheap;
   regimes B/C reach 2000². Budget roughly +0.05 s/frame on average, worse near
   closest approach.
5. **`CLOSEST_APPROACH` currently lives in `src/analysis/notebook_helpers.py:13`**,
   not `config.py`. The stage needs it, so it moves to config; `notebook_helpers`
   re-exports it so `notebook_ingest` keeps working.
6. **The export recipe contract is `offset(row) -> (r, c)`**
   (`export.py:123-144`), dispatched at `export.py:274`. It must become
   `placement(row) -> (zoom, offset)`.


## 1. Decisions taken (gaps resolved here)

- **Crop margin.** Lanczos support is 3 source pixels when upscaling and `3/z`
  when downscaling. Crop `margin = ceil(3 / min(z, 1)) + 2` extra source pixels
  on every side, resize, then trim `round(margin * z)` from each edge of the
  result. Worst case is 7 source pixels — negligible cost, and without it every
  frame gets a ringing artifact at the visible-region border.
- **θ at the regime anchors** is obtained by interpolating the stored `θ` series
  (linear in `log θ` against time, between the two bracketing frames) rather
  than by taking the nearest frame or re-querying kernels. Deterministic, no
  kernel dependency in this stage, and insensitive to which frames happen to
  exist near an anchor.
- **The stage stores the paste offset**, so the export does no geometry — it
  crops, resizes and pastes at a stored integer offset. Keeps the recipe dumb
  and makes the arithmetic inspectable in SQL.
- **Zoom is computed for each image's own camera**, using `z = s_cam / σ`, for
  every `is_used` row including ones the date rule will not select (spec §5).
- **Frames with no `spice_geometry` row** get `zoom = 1` and the source-centered
  offset — the same fallback `saturn_centered` already uses. Currently zero rows.
- **Module split**, matching turn 3: pure maths in `scale_schedule.py`
  (numpy only, no DB, no PIL) so it unit-tests without fixtures; DB work in the
  stage; resampling in `export.py`.


## 2. `config.py` additions

```python
# Closest approach (moved here from analysis/notebook_helpers.py)
CLOSEST_APPROACH = datetime(1980, 11, 12, 23, 46, tzinfo=UTC)

# Scale-continuity schedule (turn 5). See turns/5/build.md §3.
SCALE_Z_NA_CUT = 0.66          # the one dial: sets sigma at both cutovers
SCALE_REGIME_B_START = CAMERA_SWITCH_START     # Nov 1  — cut 1
SCALE_REGIME_B_END = CLOSEST_APPROACH          # Nov 12 — z reaches native
SCALE_REGIME_C_START = CLOSEST_APPROACH
SCALE_REGIME_C_END = CAMERA_SWITCH_END         # Nov 25 — cut 2
SCALE_RESAMPLE_FILTER = "LANCZOS"              # or "BICUBIC" if ringing shows
SCALE_LANCZOS_SUPPORT = 3                      # for the crop margin
```

`σ` anchors are derived, not configured: `σ_start = s_NA`,
`σ_cut = s_NA / SCALE_Z_NA_CUT`, `σ_closest = s_WA`.


## 3. `src/voyager_flyby/scale_schedule.py` — pure maths

```python
REGIMES = ("A", "B", "C", "D")

def regime_for(image_time) -> str
def sigma_anchors() -> dict            # {"start","cut","closest"} from config
def output_scale(theta, regime, theta_anchors) -> float      # sigma
def zoom_for(sigma, plate_scale_deg_px) -> float             # z = s_cam / sigma
def displayed_diameter_px(theta, sigma) -> float             # D = theta / sigma
def scaled_paste_offset(zoom, saturn_row, saturn_col, canvas) -> tuple[int,int]
def crop_window(zoom, saturn_row, saturn_col, canvas, source_size, margin)
      -> (r_lo, r_hi, c_lo, c_hi, margin_px)
```

`output_scale` is the geometric interpolation in `log θ` from spec §3.5. All of
these take plain floats; none touch the DB, Pillow or SPICE.


## 4. Stage `saturn_centered_scaled`

`src/voyager_flyby/stages/saturn_centered_scaled.py`,
`depends_on = ("ingest", "qc", "spice")`.

```sql
CREATE TABLE IF NOT EXISTS saturn_centered_scaled (
  product_id            TEXT PRIMARY KEY,
  regime                TEXT NOT NULL,          -- A|B|C|D
  theta_deg             REAL,
  output_scale_deg_px   REAL,                   -- sigma
  zoom                  REAL,                   -- s_cam / sigma
  displayed_diameter_px REAL,                   -- theta / sigma
  scaled_saturn_col     REAL,
  scaled_saturn_row     REAL,
  paste_col             INTEGER,
  paste_row             INTEGER,
  crop_window_px        INTEGER
);
```

`run(conn)`:

1. Create the table.
2. Load `θ(t)` for all `is_used` images from `spice_geometry`
   (`θ = 2 · saturn_eq_radius_px · plate_scale_deg_px`).
3. Interpolate `θ` at the four anchor epochs (§1).
4. Per pending product: assign regime, compute `σ`, `z`, `D`, the scaled Saturn
   position, the integer paste offset and the crop window; upsert; `mark_done`.
5. Commit every 200; print a summary — rows per regime, `z` range, `D` range,
   and the measured `σ` discontinuity at both cutovers.

Cheap (no images read), so a full run should be seconds, like `spice`.


## 5. `export.py` changes

### Generalize the placement contract

```python
def _place_basic(row)            -> (1.0, (500, 500))
def _place_saturn_centered(row)  -> (1.0, offset)            # unchanged behaviour
def _place_saturn_centered_scaled(row) -> (row["zoom"], (row["paste_row"], row["paste_col"]))
RECIPES = {"basic": ..., "saturn_centered": ..., "saturn_centered_scaled": ...}
```

`select_frames` gains a `LEFT JOIN saturn_centered_scaled USING (product_id)`,
guarded on the table existing exactly as the `spice_geometry` join already is.

### New: crop → resize → trim

```python
def crop_resize(image, zoom, saturn_row, saturn_col, canvas, filter_name) -> np.ndarray
```

1. Visible source window: `± (canvas/2)/zoom` around `(saturn_row, saturn_col)`.
2. Expand by `margin = ceil(3 / min(zoom, 1)) + 2`; clip to the source bounds.
3. Crop (float32), wrap as PIL mode `"F"`, resize by `zoom` with Lanczos.
4. Trim `round(margin * zoom)` from each edge.
5. Return float32.

Returns an empty array when the window misses the source entirely (Saturn far
off-frame near closest approach) — the frame is then black, exactly as the
current clip-and-carry-on rule already does.

### Ordering in the render loop

Per spec §4.1, resample **before** the percentile rescale:

```
load float32  →  crop_resize  →  rescale(p01, p99)  →  uint8  →  paste_on_canvas
```

`rescale` and `paste_on_canvas` are unchanged. `zoom == 1.0` short-circuits
`crop_resize` entirely, so `basic` and `saturn_centered` render byte-identically
to turn 4 — which their existing tests will confirm.


## 6. Wiring

- `pipeline.registry()` — append `SaturnCenteredScaledStage()` after `SpiceStage()`.
- `tasks.py` — `@task(name="saturn-centered-scaled")`; add `"saturn_centered_scaled": used`
  to the `status` inputs dict.
- `notebook_helpers.CLOSEST_APPROACH` becomes a re-export of `config.CLOSEST_APPROACH`.


## 7. Notebook

Extend `notebook_spice.py` rather than adding a notebook — the scaling is
downstream of the same geometry and belongs beside it:

- `σ`, `z` and `D` vs time, with regime boundaries marked.
- `D` continuity at both cutovers, as a number.
- Monotonicity check over all frames, as a number.
- Side-by-side frames either side of each cutover, rendered through
  `crop_resize`, to see the transition rather than trust the arithmetic.


## 8. Tests

**`tests/test_scale_schedule.py`** — no DB, no images, runs in pre-commit:

- `σ` hits its anchors exactly at regime boundaries.
- **`z_WA / z_NA == R` at both cutovers** — the no-pop condition, to 1e-9.
- `σ` is continuous across regime boundaries (both sides agree).
- `D` monotonic over a synthetic `θ` ramp in each regime.
- `zoom_for` inverts `output_scale` for both cameras.
- `scaled_paste_offset`: a marked pixel at `(saturn_row, saturn_col)` lands on
  the canvas centre for `z` ∈ {0.5, 1, 2, 4.947}.
- `crop_window` clamps at source edges and still yields a correct offset.
- Regime assignment at exact boundary instants.

**`tests/test_export.py`** additions:

- `crop_resize` interior matches a full-frame resize (guards the margin logic —
  this is the check that failed at 900 before the margin was added).
- `zoom == 1.0` path is byte-identical to the turn-4 output.
- A frame whose window misses the source entirely yields a black canvas.
- All existing export tests still pass untouched.

**`tests/test_saturn_centered_scaled.py`** — `@pytest.mark.integration`:

- Row for every `is_used` image; regimes all populated.
- `σ` discontinuity at both cutovers < 0.1%.
- `D` monotonic across all export-selected frames on approach and departure.
- Spot-check `z` at the cutovers: 0.660 / 4.947.


## 9. Docs

- **`SPEC.md`**: new stage in the table and a *Scale continuity* subsection under
  *Stages*; the recipe under *Export*; the new config block; the testing split.
- **`KNOWN_ISSUES.md`**: add the camera-transition pop as a new `KI-9` and mark
  it fixed in turn 5 (spec §5 — the defect currently exists only in a turn
  document, so there is nothing for the fix to close).
- Note under `KI-5` that `z_WA` magnifies the pointing error, up to ~150 px at
  cut 1.


## 10. Order of work

1. `config.py`, move `CLOSEST_APPROACH`, confirm `notebook_ingest` still runs.
2. `scale_schedule.py` + its tests — green before anything touches the DB.
3. Stage + integration tests; run it; check the summary numbers against spec
   §3.6 (`z` = 0.660/4.947 at the cutovers, `σ` continuous, `D` monotonic).
4. `crop_resize` + its tests, especially the margin check.
5. Generalize the placement contract; confirm `basic`/`saturn_centered` are
   unchanged.
6. **`inv export --name saturn_centered_scaled --limit 400`** over Oct 25 – Nov 5
   so the slice straddles cut 1. Look at it. This is the acceptance test.
7. Measure per-frame cost on that slice; decide on the full run.
8. Full run, `--compare` against `saturn_centered`.
9. Notebook, `SPEC.md`, `KNOWN_ISSUES.md`, `pytest`, `ruff`.


## 11. Risks

- **Crop-edge ringing** if the margin is wrong. Directly tested (§8); the
  pre-margin failure mode is already measured, so the test has a known-bad
  baseline.
- **Off-by-one in the crop offset** would drift Saturn off centre in proportion
  to `z` — invisible during approach, obvious at the cutover. Covered by the
  marked-pixel test across four zoom levels.
- **Render cost.** Up to +0.2 s/frame at 2000² output; the average should be far
  lower since 75% of frames are regime A at ~660². Measured at step 7 before
  committing to a full run.
- **Lanczos ringing on the limb** against black is a real possibility (the
  measured overshoot was −920 on a 0–3000 range). Config already carries a
  `BICUBIC` fallback; judged on the slice.
- **A `--limit` slice takes the *first* N frames**, so step 6 needs a date window
  or the limit will land in August. Simplest fix: temporarily narrow the query,
  or add an optional `--since/--until`; decide when writing step 6.
