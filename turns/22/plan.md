# Turn 22 — plan

Builds §2/§2.1 of `brief.md`: a correlator-independent limb fit, center-only,
plus a full diagnostic image set. No pipeline integration (§4) — this plan
adds a new stage and a new `inv` task, nothing downstream reads either yet.


## 1. The algorithm — `src/voyager_flyby/limb_fit.py`

Pure numpy, no DB, no PIL image loading (mirrors `register.py`'s shape) —
operates on the raw **source** image (1000×1000, `EXPORT_SOURCE_SIZE`) in
source-pixel coordinates, the same space `saturn_row`/`saturn_col`/
`saturn_eq_radius_px`/`saturn_polar_radius_px`/`pole_pos_angle_deg` already
live in. No canvas placement involved — that is display-only, handled by the
diagnostic script in §3.

Reuses `src/analysis/notebook_helpers.limb_ellipse_points`'s exact
parametrization and rotation convention rather than re-deriving it — this
project has shipped a sign-convention bug in a rotation before (`KI-31`) and
a second one is not worth risking for a one-line reuse:

```
theta = radians(pole_pa_deg)
ux, uy = cos(theta), -sin(theta)      # along the pole, in (col, row)
M1 = (-uy, ux)                        # equatorial (major-axis) direction
M2 = (ux, uy)                         # polar (minor-axis) direction
point(t) = center + a*cos(t)*M1 + b*sin(t)*M2
```

**The key move: an affine change of coordinates turns "fit an ellipse of known
shape and rotation" into "fit a unit circle."** Because `M1`, `M2` are
orthonormal, any point `P` projects as `P = dot(P,M1)*M1 + dot(P,M2)*M2`.
Define `u(P) = (dot(P,M1)/a, dot(P,M2)/b)`. A point on the true ellipse
(unknown center `C`) satisfies `(dot(P-C,M1)/a)^2 + (dot(P-C,M2)/b)^2 = 1`,
which — because `u` is linear — is exactly `|u(P) - u(C)|^2 = 1`: a **unit
circle centered at `u(C)`**, in transformed space. So:

1. Transform every candidate point and the SPICE-predicted centre through `u`.
2. Fit a *known-radius-1* circle centre in transformed space — never
   confusing "is the radius right" with "is the centre right", which is
   exactly the 2-DOF-only framing `brief.md` §2 commits to.
3. Invert `u` once at the end (`C = u1*a*M1 + u2*b*M2`) to get the answer back
   in source pixels.

### 1.1 `detect_edge_points(image, center_rc, a, b, pole_pa_deg, n_angles=180, search_px=40, n_samples=81) -> DetectedPoint list`

One candidate per angle, not a 2D edge mask — bounded, structured, and gives
arc coverage for free:

- For each of `n_angles` evenly-spaced `t`, compute the SPICE-predicted
  boundary point `P(t)` and the outward direction `dir(t) = normalize(P(t) -
  center)`.
- Sample the image along the segment `P(t) + s*dir(t)` for `s` in
  `linspace(-search_px, search_px, n_samples)`, bilinearly interpolated
  (`s<0` samples land just inside the true edge as predicted, `s>0` just
  outside — the predicted edge is the window's own centre, so a modest window
  is enough even when the prediction is off by tens of px).
- The edge is the location of the **maximum absolute gradient** of that 1D
  profile (Saturn's limb is not a subtle step). Confidence is that peak
  gradient relative to the profile's own robust noise floor (median absolute
  deviation of the flat parts) — low-confidence detections are kept but
  flagged, not silently dropped, so the fit step can reject them explicitly.
- **Truncation handled for free**: if `P(t)`'s search window falls partly or
  wholly outside the 1000×1000 array, those samples are marked invalid and
  the angle contributes nothing — exactly the frames-overflow-the-canvas case
  this turn exists for. A Saturn overflowing three of four sides still leaves
  the fourth's angles fully sampled.

### 1.2 `fit_center(points, predicted_center_rc, a, b, pole_pa_deg, max_iter=50, tol=1e-4) -> LimbFit`

Iterative, robust, in the unit-circle space from above:

1. `U = u(predicted_center)` — the starting estimate.
2. Each iteration: for every transformed point `u_i`, its direction from the
   current `U` implies where the centre would be *if that point is exactly on
   the unit circle*: `candidate_i = u_i - normalize(u_i - U)`. Take the
   coordinate-wise **mean** of all `candidate_i` — this is the exact
   calculus-derived stationary point of the least-squares circle fit
   (differentiate `sum((dist_i - 1)**2)` and set to zero). A median was tried
   first, hoping for outlier robustness "for free" without a separate RANSAC
   pass; it agrees with the mean on a full arc (the candidates are symmetric
   around the true centre) but converges to a measurably *biased* centre on a
   partial arc — verified directly by checking the converged centre against
   the points' own distance-1 constraint, which gave residuals of several
   percent instead of the ~0 the true centre gives. That is exactly the
   truncated-frame case this turn is for, so the median was dropped. Outlier
   robustness instead comes entirely from step 4's residual-based rejection,
   which runs every iteration regardless of the update rule.
3. Update `U` to that mean; repeat. Starting near the truth (SPICE's
   prediction) means this converges in a handful of iterations, not a general
   nonlinear solve — though not as few as a first guess assumed: a 75px
   offset on a ~180px radius needed ~20 iterations for sub-0.01px precision,
   so `max_iter` is a generous cap with a `tol`-based early exit, not a fixed
   count.
4. Reject points whose final residual `|dist(u_i, U) - 1|` exceeds a
   threshold relative to the *median* residual (not an absolute one — this
   project's own rule: thresholds relative to the event's own scale stay
   meaningful across regimes with very different pixel scales, `turns/20`).
5. Invert `U` back to source pixels for the reported centre.

`LimbFit` fields: `fitted_row`, `fitted_col`, `n_used`, `n_rejected`,
`arc_coverage_deg` (largest gap between consecutive *used* angles, subtracted
from 360 — a genuine partial-arc frame reads as low coverage, not just as
"fewer points"), `residual_px` (RMS of used points' distance from the fitted
circle, converted back to pixels via `sqrt(a*b)`), `status` (`"fit"` if
`n_used` clears a minimum, else `"insufficient_arc"`).

### 1.3 `observed_rotation_deg(points, fitted_center_rc) -> float | None`

Diagnostic only, not fed back into the fit — labelled as approximate in its
own docstring. PCA on the *used* points' offsets from the fitted centre: the
dominant eigenvector's angle is the observed major-axis direction. Good
enough to catch a `KI-36`-style gross orientation mismatch (many tens of
degrees), not a precision measurement — a real orientation fit is out of
scope here, per `brief.md` §2's "center-only" decision.


## 2. The stage — `src/voyager_flyby/stages/limb_fit.py`, table `image_limb`

```
CREATE TABLE image_limb (
  product_id        TEXT PRIMARY KEY,
  status            TEXT NOT NULL,   -- 'fit' | 'insufficient_arc' | 'no_spice'
  fitted_row        REAL, fitted_col REAL,
  predicted_row     REAL, predicted_col REAL,  -- copied, not joined, so a row is self-contained
  correction_px     REAL,           -- |fitted - predicted|
  n_used            INTEGER, n_rejected INTEGER,
  arc_coverage_deg  REAL,
  residual_px       REAL,
  observed_rotation_deg REAL,       -- NULL when n_used too small to trust it
  rotation_residual_deg REAL        -- observed - pole_pos_angle_deg, wrapped to (-180, 180]
)
```

**Row selection is `export.select_frames`, deduplicated by product (`brief.md`
§2.1 Q5)** — every frame that would appear in the video, once per distinct
source image, not once per rendered output frame (the dwell hold repeats one
product ~90 times). `depends_on = ("ingest", "qc", "spice")`; resumable via
`pipeline_state` the normal way (order doesn't matter — this is an
independent per-image fit, no chain, unlike `register`).

**Step 0, before fitting anything**: no usable `spice_geometry` row, or
`saturn_eq_radius_px`/`saturn_col` `NULL` → `status = 'no_spice'`, no fit
attempted (`brief.md` §2's first hazard). Otherwise run §1.1 then §1.2/§1.3
and record whatever `LimbFit` reports.


## 3. The diagnostic images — `inv limb-fit-diagnostic`

One PNG per row in `image_limb`, written to `output/limb_fit_{timestamp}/
images/`, matching the export directory convention. Simplification from
`brief.md`'s "reuse export's placement/rescale code" for canvas view: renders
the **raw source frame** (rescaled via the frame's own `histogram_norm`
`p01`/`p99`, the same call `export.rescale` makes) rather than the full
canvas-placed view — the fit and every overlay below are about the source
image directly, and going through canvas placement would couple this
diagnostic to `register`'s current (possibly-wrong) correction, which is
exactly what's being evaluated, not a baseline to render on top of. Per
image:

- source frame, rescaled;
- SPICE-predicted ellipse, dashed, thin;
- the fitted ellipse (predicted shape, at the *fitted* centre), solid;
- detected points: used = green dot, rejected = red dot, no-detection angles
  simply absent (visible as gaps in the dashed/solid outlines' point cloud);
- fitted centre (red +), predicted centre (cyan ×), CoG (yellow •);
- caption: product id, image time, `status`, `n_used`/`n_rejected`,
  `arc_coverage_deg`, `residual_px`, `correction_px`, `rotation_residual_deg`.

Frame numbers aren't meaningful here (this runs over distinct products, not
rendered output frames), so the filename is `image_{product_id}.png`, sorted
by `image_time` for browsing — the user has their own tooling for a large set
(`brief.md` §2.1 Q5) rather than needing a frame-number scheme.


## 4. Tests

- `tests/test_limb_fit.py`: synthetic ellipses (no images, no DB, mirrors
  `test_register.py`'s style) —
  - a clean synthetic ellipse image recovers the known center to sub-pixel
    accuracy;
  - a **partial arc** (e.g. only 90° of the boundary rendered, simulating
    truncation) still recovers the center — the actual claim this turn rests
    on;
  - injected outlier points (simulating a ring or a cosmic ray) get rejected
    and do not move the fit materially;
  - a frame with no usable edge (blank / uniform) reports `insufficient_arc`,
    not a fabricated center;
  - `arc_coverage_deg` reports low coverage on the partial-arc case and near
    360° on the full one.
- `tests/test_limb_fit_stage.py`: in-memory DB, mirrors `test_saturn_
  centered_scaled_stage.py` — a `no_spice` row is skipped correctly, a normal
  row round-trips through the real stage into `image_limb`, resumability
  works.
- Full suite green, lint clean, before running this over the archive.


## 5. Running it

1. `inv limb-fit` (new task, depends on `ingest`/`qc`/`spice` like the others).
2. `inv limb-fit-diagnostic` to render the images.
3. Report back: how many frames got `'fit'` vs `'insufficient_arc'` vs
   `'no_spice'`, the `correction_px`/`residual_px` distributions, and point at
   a handful of frames worth looking at by hand (the `KI-36` degraded window,
   the ring-plane-crossing risk `brief.md` §2 names, and a few ordinary
   frames as a sanity check) — not a verdict on Q1, which is the user's call
   once they've looked at the images themselves.


## 6. Not in scope

Everything `brief.md` §4 already excludes: no pipeline integration, no video,
no revisiting `REGISTER_ANCHOR_PRIOR_WEIGHT`/`SIGMA`, no reopening turn 21's
parked faster-drag idea, no building turn 23 §5's parked rotation-correction
follow-on (this plan's `observed_rotation_deg` is diagnostic-only, per
`brief.md` §2's center-only decision — promoting it to a real correction is
exactly that parked follow-on, decided later, not here).
