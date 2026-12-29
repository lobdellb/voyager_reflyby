# Turn 25 — plan

Builds `brief.md`'s §1/§2 direction with §3's six answered questions: a
synthetic Saturn renderer, driven only by `spice_geometry`'s raw (uncorrected)
columns, composited side by side with the real frame across the whole
mission at the real film's own cadence. Diagnostic only — no new stage, no
new table, nothing feeding `register`/`export`/`normalize`.


## 0. Placement, settled up front

Both panes use the **same** raw-SPICE placement: `zoom=1.0`, no canvas
rotation, `center = (saturn_row, saturn_col)` straight from `spice_geometry`
— not `saturn_centered_scaled`/`register`'s corrected center, not
`rotation_deg`'s carry-forward override (`KI-36`). This is exactly
`export._place_saturn_centered`'s existing recipe, reused for the real pane.
The synthetic pane is built in the *same* canvas coordinate frame (zoom=1,
same center, same `pane_px`), so a canvas pixel means the same source-frame
location in both panes without any extra bookkeeping. `saturn_eq_radius_px`,
`saturn_polar_radius_px` and `pole_pos_angle_deg` — the disk's shape — are
likewise used exactly as stored; nothing about the disk's projection is in
question (`brief.md` §, disk ellipse silhouette).

`export.select_frames()` is reused **only** for its frame ordering and
filtering (camera-by-date, dwell-window exclusion, `EXPORT_EXCLUDED_FILTERS`
— already correct and tested there); its `center_row`/`center_col`/`zoom`/
`rotation_deg` columns (register- and schedule-corrected) are not used. This
avoids touching `export.py` at all — one extra bulk query fetches the
`spice_geometry` columns `select_frames()` doesn't already return, keyed by
`product_id`.


## 1. `spice_geom.py` — two new pure functions

Both pure numpy, no kernels, fit the module's existing charter (`register`
already established the precedent of reusing this module's conventions for
non-SPICE-stage geometry).

### 1.1 `unproject_pixel` — the inverse of `project_to_pixel`

```python
def unproject_pixel(
    cmat, col: float, row: float, plate_scale_deg_px: float,
    origin: tuple[float, float] | None = None,
) -> np.ndarray:
    """Unit ray direction (reference frame) that projects to (col, row).

    Inverse of project_to_pixel: recovers the 3D direction a pixel looks
    along, given the same camera model. Needed to test, for an arbitrary
    canvas pixel, what it would see if we looked straight through it --
    specifically, where that line of sight crosses Saturn's ring plane
    (ring_plane_intersection_distance below), to decide whether a ring pixel
    sits in front of or behind the disk.
    """
    if origin is None:
        origin = (config.SPICE_OPTICAL_AXIS_COL, config.SPICE_OPTICAL_AXIS_ROW)
    ax = np.radians((np.asarray(col, dtype=float) - origin[0]) * plate_scale_deg_px)
    ay = np.radians((np.asarray(row, dtype=float) - origin[1]) * plate_scale_deg_px)
    cam_dir = np.stack([np.tan(ax), np.tan(ay), np.ones_like(ax)], axis=-1)
    cam_dir /= np.linalg.norm(cam_dir, axis=-1, keepdims=True)
    return cam_dir @ np.asarray(cmat, dtype=float).reshape(3, 3)
```

**Correctness is pinned by a round-trip test, not asserted from the matrix
algebra above** — `to_camera` computes `cmat @ vec_ref`, so recovering
`vec_ref` from a camera-space direction needs `cmat`'s inverse (its
transpose, since it's a rotation matrix); whether that's `cam_dir @ cmat` or
`cmat.T @ cam_dir` (same thing, different call shape) or a sign/orientation
slip is exactly the kind of thing worth verifying by projecting a known
point, unprojecting the resulting pixel, and asserting the ray is parallel
to the original point's direction — not by trusting the derivation in prose.
`tests/test_spice_geom.py` gets this test before the function is used for
anything real (§5).

### 1.2 `ring_plane_intersection_distance`

```python
def ring_plane_intersection_distance(
    ray_dir_ref: np.ndarray, saturn_pos_km: np.ndarray, pole_j2000: np.ndarray,
) -> np.ndarray:
    """Distance from the spacecraft to where a ray (unit direction, reference
    frame) crosses Saturn's ring plane.

    The ring plane is Saturn's equatorial plane: point saturn_pos_km, normal
    pole_j2000. Ray origin is the spacecraft (0,0,0 in this project's
    spacecraft-relative convention -- state_json's vectors are already
    relative to the spacecraft, confirmed by notebook_helpers.render_overlay
    using them directly with project_to_pixel the same way).

    Near-parallel rays (denominator near zero) are exactly the ring-plane
    crossing's own hazard -- returns +inf there rather than a huge or
    negative garbage value, so a caller's distance comparison degrades to
    "occluded" (the conservative choice) instead of silently flipping sign.
    """
    denom = np.tensordot(ray_dir_ref, pole_j2000, axes=([-1], [0]))
    t = np.tensordot(saturn_pos_km, pole_j2000, axes=([-1], [0])) / np.where(
        np.abs(denom) < 1e-9, np.nan, denom
    )
    return np.where(np.isfinite(t) & (t > 0), t, np.inf)
```


## 2. `synth_render.py` — new module

### 2.1 Candidate frames

```python
def candidate_frames(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    """export.select_frames()'s own ordering/filtering, plus every
    spice_geometry column the renderer needs beyond what it already selects.

    Reuses select_frames() only for its (already correct, already tested)
    camera-by-date / dwell-window / EXPORT_EXCLUDED_FILTERS logic and frame
    order -- brief.md Q4, "match the real film exactly". Its own
    saturn_row/saturn_col/has_pointing are the raw SPICE prediction already
    (not register/schedule-corrected -- those live in separate columns
    select_frames also returns but this module ignores), so no separate
    fetch is needed for placement; only the extra geometry columns are
    joined in afterward, keyed by product_id.
    """
    base = export.select_frames(conn)
    pids = [r["product_id"] for r in base]
    geo = {
        r["product_id"]: r
        for r in conn.execute(
            f"""SELECT product_id, saturn_eq_radius_px, saturn_polar_radius_px,
                       pole_pos_angle_deg, phase_angle_deg, sun_pos_angle_deg,
                       distance_km, plate_scale_deg_px, cmatrix_json, state_json
                FROM spice_geometry
                WHERE product_id IN ({",".join("?" * len(pids))})""",
            pids,
        )
    }
    return [_merge(r, geo.get(r["product_id"])) for r in base]
```

`_merge` combines the two `sqlite3.Row`s into one `dict`-like row (plain
`dict`, matching the `_Row` test-stand-in pattern already used in
`test_export.py`/`test_filter_compare.py`); a `product_id` with no
`spice_geometry` match gets the extra columns as `None`, handled by §2.3's
skip path.

### 2.2 Real pane

```python
def render_real_pane(image: np.ndarray, row, pane_px: int) -> Image.Image:
    """The real frame, placed at SPICE's raw prediction, zoom 1, no rotation."""
    if row["saturn_row"] is None or not row.get("has_pointing", True):
        return _blank_pane(pane_px)
    v = export.place_on_canvas(
        image, 1.0, 0.0, row["saturn_row"], row["saturn_col"],
        canvas=pane_px, fill=row["p01"] or 0.0,
    )
    return Image.fromarray(export.rescale(v, row["p01"], row["p99"]), "L").convert("RGB")
```

### 2.3 Synthetic pane — the disk

All of §2.3/§2.4 operates on `(pane_px, pane_px)` numpy grids in one pass per
frame; no per-pixel Python loops, no PIL polygon draws for the disk (only
the ring boundary rasterization in §2.4 uses PIL, once per boundary circle).

```python
def _disk_mask_and_shading(row, pane_px: int) -> tuple[np.ndarray, np.ndarray]:
    """Boolean disk mask and its grayscale shading (limb darkening + terminator)."""
    rr, cc = np.mgrid[0:pane_px, 0:pane_px].astype(np.float64)
    drow, dcol = rr - pane_px / 2.0, cc - pane_px / 2.0  # canvas is centred on saturn_row/col

    theta_p = np.radians(row["pole_pos_angle_deg"])
    ux, uy = np.cos(theta_p), -np.sin(theta_p)  # "along the pole" -- same convention as
    a, b = row["saturn_eq_radius_px"], row["saturn_polar_radius_px"]  # notebook_helpers.limb_ellipse_points
    along_minor = dcol * -uy + drow * ux   # project onto pole axis (short axis)
    along_major = dcol * uy - drow * -ux   # perpendicular (long axis) -- signs mirror
    disk_mask = (along_major / a) ** 2 + (along_minor / b) ** 2 <= 1.0

    theta_s = np.radians(row["sun_pos_angle_deg"])
    R = a  # oblateness and the terminator are deliberately decoupled for v1 (§ note below):
            # the terminator is built on a spherical proxy of radius R = eq_radius_px, then
            # clipped to the true oblate disk_mask -- not a fully 3D-consistent single model.
    u = (dcol * np.cos(theta_s) - drow * np.sin(theta_s)) / R
    v = (dcol * np.sin(theta_s) + drow * np.cos(theta_s)) / R
    phase = np.radians(row["phase_angle_deg"])
    w = np.sqrt(np.clip(1.0 - u**2 - v**2, 0.0, None))
    lit = u * np.sin(phase) + w * np.cos(phase) >= 0.0

    mu = np.sqrt(np.clip(1.0 - (along_major / a) ** 2 - (along_minor / b) ** 2, 0.0, None))
    shading = np.where(
        lit,
        config.SYNTH_DISK_BASE * (1.0 - config.SYNTH_LIMB_DARKENING * (1.0 - mu)),
        0.0,
    )
    return disk_mask, shading
```

**The terminator formula (`lit = u sin φ + w cos φ >= 0`) is a derived,
verifiable result, not a memorized one** — it is "local sun elevation >= 0"
on a unit sphere with the sun placed at `(sin φ, 0, cos φ)` in a frame where
`+Z` is toward the observer and `+U` is the projected sun direction. Its
correctness is pinned by three boundary conditions, each a unit test
(§5): `φ=0` → the entire visible disk lit (sun directly behind observer);
`φ=90°` → exactly half-lit, a straight terminator along `u=0`; `φ=180°` →
entire disk dark. If the implementation doesn't reproduce these three
exactly, the derivation or the sign convention is wrong somewhere and needs
fixing before anything downstream is trusted.

### 2.4 Synthetic pane — rings

```python
def _ring_band_masks(row, pane_px: int) -> list[np.ndarray]:
    """One boolean washer-mask per (inner, outer) pair of SPICE_RING_RADII_KM,
    in canvas coordinates -- exact projected points (brief.md Q1), not a
    fitted ellipse."""
    cmat = np.array(json.loads(row["cmatrix_json"])).reshape(3, 3)
    state = json.loads(row["state_json"])
    pos, pole = np.array(state["saturn_pos_km"]), np.array(state["saturn_pole_j2000"])
    scale = row["plate_scale_deg_px"]

    def contour_mask(radius_km):
        pts = [
            spice_geom.project_to_pixel(cmat, p, scale)
            for p in spice_geom.ring_plane_points(pole, pos, radius_km, n=361)
        ]
        pts = [
            (row["saturn_col"] - c + pane_px / 2.0, row["saturn_row"] - r + pane_px / 2.0)
            for c, r in pts if c is not None
        ]
        # NOTE: (col, row) -> canvas offset uses the SAME zoom=1/no-rotation
        # transform as render_real_pane's placement (§0) -- verify the sign
        # convention (which corner canvas (0,0) is) against render_real_pane's
        # actual output during implementation, not assumed here.
        m = Image.new("1", (pane_px, pane_px), 0)
        if len(pts) > 2:
            ImageDraw.Draw(m).polygon(pts, fill=1)
        return np.asarray(m, dtype=bool)

    radii = config.SPICE_RING_RADII_KM
    contours = [contour_mask(r) for r in radii]
    return [outer & ~inner for outer, inner in zip(contours[1:], contours[:-1], strict=True)]
```

Occlusion — exact, via the ray/ring-plane intersection from §1.2, not a
sampled/interpolated approximation:

```python
def _ring_visible(row, pane_px: int, washer_mask: np.ndarray, disk_mask: np.ndarray) -> np.ndarray:
    """washer_mask, minus the part hidden behind the disk."""
    rr, cc = np.mgrid[0:pane_px, 0:pane_px]
    ray = spice_geom.unproject_pixel(
        json.loads(row["cmatrix_json"]),
        row["saturn_col"] - pane_px / 2.0 + cc,
        row["saturn_row"] - pane_px / 2.0 + rr,
        row["plate_scale_deg_px"],
    )
    state = json.loads(row["state_json"])
    dist = spice_geom.ring_plane_intersection_distance(
        ray, np.array(state["saturn_pos_km"]), np.array(state["saturn_pole_j2000"])
    )
    in_front = dist < row["distance_km"]
    return washer_mask & (~disk_mask | in_front)
```

Composite order is then simple *because* `_ring_visible` already resolved
occlusion: background (0) → disk (within `disk_mask`) → each ring band
(within its own `_ring_visible` mask) painted on top. A ring band's visible
mask only contains pixels genuinely in front of or beside the disk, so
painting it last is always correct — no separate near/far arc bookkeeping.

```python
def render_synthetic_pane(row, pane_px: int) -> Image.Image:
    if row["saturn_row"] is None or row["saturn_eq_radius_px"] is None:
        return _blank_pane(pane_px)  # "no geometry", labeled, per turn 22's precedent
    disk_mask, shading = _disk_mask_and_shading(row, pane_px)
    canvas = np.zeros((pane_px, pane_px), dtype=np.float64)
    canvas[disk_mask] = shading[disk_mask]
    for band_mask, albedo in zip(_ring_band_masks(row, pane_px), config.SYNTH_RING_ALBEDO, strict=True):
        visible = _ring_visible(row, pane_px, band_mask, disk_mask)
        canvas[visible] = config.SYNTH_DISK_BASE * albedo
    return Image.fromarray(np.clip(canvas, 0, 255).astype(np.uint8), "L").convert("RGB")
```

### 2.5 Composition and orchestration

```python
def compose_side_by_side(real: Image.Image, synth: Image.Image, pane_px: int, caption: str) -> Image.Image:
    """Two panes, real | synthetic, one caption bar -- same style as
    filter_compare's grid, one row instead of a 2x3 grid."""
    ...  # Image.new, paste at (0,0)/(pane_px,0), ImageDraw caption text

def run(conn, out_dir: Path, pane_px=None, limit=None, step=None) -> Path:
    """step (brief.md Q4's escape hatch): render every Nth of the real film's
    own frames rather than all of them, if a --limit smoke test shows the
    full cadence is too slow. Default step=1 -- match the real film exactly,
    per the answered question -- coarsening is a fallback, not the plan."""
    ...
```

Frame numbering, `ffmpeg` invocation, `config.EXPORT_FFMPEG_ARGS`,
`export.ffmpeg_exe()` — same pattern as `filter_compare.run`, video at
`config.SYNTH_FRAMERATE` (default `config.EXPORT_FRAMERATE`, so playback
pacing matches the real film exactly too, not just frame selection).


## 3. Config — `src/voyager_flyby/config.py`

```python
# --------------------------------------------------------------------------
# Synthetic Saturn renderer (turn 25) -- diagnostic only, no pipeline stage
# --------------------------------------------------------------------------

# Per-pane render size, px. Two panes side by side -> 2x this wide.
SYNTH_PANE_PX = 640

# Video framerate: matches the real film's own pacing (brief.md Q4 --
# "match the real film exactly" extends to playback speed, not just frame
# selection), not filter_compare's slower slideshow rate.
SYNTH_FRAMERATE = EXPORT_FRAMERATE

# Rendered disk brightness at the sub-solar point (0-255), deliberately well
# under 255 -- KI-38 found CLEAR frames genuinely blown out near white;
# nothing here should look pinned to the display ceiling by construction.
SYNTH_DISK_BASE = 200.0

# Limb-darkening strength: shading = SYNTH_DISK_BASE * (1 - k*(1-mu)).
# k=0 is a flat disk (no darkening); untuned placeholder, not fit to any
# real photometry -- deliberately, per this session's "don't chase
# photometric realism" agreement. See KI-39.
SYNTH_LIMB_DARKENING = 0.4

# Ring band albedo, relative to SYNTH_DISK_BASE, one value per gap between
# consecutive SPICE_RING_RADII_KM entries (2 bands from 3 radii: the
# inner C/B-ish band, then the A-ring-ish band past the Cassini gap).
# Untuned placeholders -- see KI-39.
SYNTH_RING_ALBEDO = (0.55, 0.35)
```


## 4. Task — `tasks.py`

```python
@task(name="synth-compare")
def synth_compare(c, out=None, pane_px=None, limit=None, step=None):
    """Real frame | synthetic SPICE-only render, side by side (turn 25).

    Whole mission, the real film's own frame list and cadence
    (export.select_frames()'s ordering/filtering, reused read-only).
    Diagnostic only -- writes output/synth_compare/{images,video.mp4}, no
    DB writes, no pipeline integration. --limit renders only the first N
    frames; --step N renders every Nth frame instead of every one, as an
    escape hatch if a --limit smoke test shows full cadence is too slow
    (brief.md Q4) -- default is every frame, matching the real film.

    Depends on spice and normalize (p01/p99 for the real pane); both are
    forced to run.
    """
    from pathlib import Path

    from voyager_flyby import config, synth_render

    _run_stage("spice")
    _run_stage("normalize")
    out_dir = Path(out) if out else config.REPO_ROOT / "output/synth_compare"
    synth_render.run(
        _connect(), out_dir,
        pane_px=int(pane_px) if pane_px is not None else None,
        limit=int(limit) if limit is not None else None,
        step=int(step) if step is not None else None,
    )
```


## 5. Tests

- **`tests/test_spice_geom.py`**:
  - `test_unproject_pixel_round_trips_with_project_to_pixel` — project a
    handful of known points (including off-axis and off-boresight, matching
    the existing `test_known_offaxis_angle_lands_at_the_expected_pixel`
    fixture style), unproject the resulting pixels, assert the recovered ray
    is parallel (normalized dot product ≈ 1) to the original point's
    direction. This is what actually settles §1.1's matrix-orientation
    question, not the docstring.
  - `test_ring_plane_intersection_distance_matches_a_hand_computed_case` —
    a simple axis-aligned setup (ring plane = XY plane at a known Z, ray
    straight down the Z axis) with an analytically obvious answer.
  - `test_ring_plane_intersection_distance_returns_inf_for_a_parallel_ray` —
    the near-ring-plane-crossing guard.
- **`tests/test_synth_render.py`**:
  - `test_lit_boundary_conditions` — the three derived cases from §2.3:
    `phase=0` → lit everywhere inside the unit disk; `phase=180` → lit
    nowhere (except the measure-zero limb); `phase=90` → lit iff `u>=0`.
  - `test_disk_mask_matches_a_known_ellipse` — `pole_pos_angle_deg=0`, known
    `a`/`b`; assert `disk_mask` agrees with a direct axis-aligned ellipse
    check at several hand-picked points (centre, just inside/outside each
    axis).
  - `test_ring_occlusion_hides_the_far_side_shows_the_near_side` — a
    synthetic geometry with an obviously-tilted ring (e.g. camera on the
    ring's rotation axis, looking straight down it, so "near" and "far"
    halves are unambiguous by construction) — assert the visible mask
    includes a known near-side point and excludes a known far-side point
    that falls within the disk's silhouette.
  - `test_render_real_pane_matches_export_pixels` — same "test the path, not
    just the data" check `filter_compare`'s equivalent test uses: assert
    `render_real_pane`'s output equals calling `export.place_on_canvas`
    (zoom=1, rotation=0) + `export.rescale` directly with the same row's
    `saturn_row`/`saturn_col`/`p01`/`p99`.
  - `test_render_synthetic_pane_blank_without_geometry` — a row with
    `saturn_eq_radius_px=None`; no crash, labeled blank pane.
  - `test_compose_side_by_side_places_panes_correctly` — solid-colour real
    and synthetic panes, assert each half's pixels land where expected (the
    same transposition-catching discipline `filter_compare`'s grid test
    used).
- Full suite green (`inv test`) before the real render.


## 6. Documentation

- **`SPEC.md`**: describe `inv synth-compare` (new tool, §0's placement
  choice, what it renders and doesn't — no ring shadow, no disk-on-ring
  shadow, terminator/oblateness decoupling, untuned albedo) next to
  `filter-compare`'s existing description; add it to the invoke-task
  inventory.
- **`KNOWN_ISSUES.md`**: new entry (`KI-39`) recording this turn's stated
  simplifications as a compromise, not a silently-accepted gap:
  - Terminator and disk oblateness are computed independently (terminator
    built on a spherical proxy of radius `eq_radius_px`, then clipped to the
    true oblate `disk_mask`) rather than as one 3D-consistent model — a
    real, if likely small, error at high sub-observer latitude.
  - No ring shadow on the disk, no disk shadow on the rings — both real,
    visible Voyager phenomena, not modeled.
  - Rings are two flat, infinitely-thin bands from `SPICE_RING_RADII_KM`'s
    three boundary radii (the same simplification `notebook-spice`'s
    overlay already accepts) — not the real ring system's fine structure.
  - `SYNTH_LIMB_DARKENING`/`SYNTH_RING_ALBEDO` are untuned placeholders, not
    fit to any real photometry — deliberate, per this session's "don't
    chase photometric realism" agreement (§1), not an oversight.


## 7. Run

1. Implement §1–§4, tests green, `inv lint` clean.
2. `inv synth-compare --limit 10` — fast sanity pass; check panes align
   (Saturn's synthetic disk should sit on the real disk, not offset by a
   stray sign error in the canvas-coordinate transform — §2.4's inline note
   flags exactly this as unverified-until-checked), rings look plausible,
   terminator boundary condition sanity (does a near-phase-0 frame look
   nearly fully lit).
3. `inv synth-compare --limit 100` spanning a stretch that crosses the
   1980-10-29..31 degraded-pointing window and, separately, a stretch
   through the ring-plane crossing (~Nov 12/13) — the two hazard windows
   named in `brief.md` §3 Q2/Q6 — to look at them specifically before
   committing to the full run.
4. Full `inv synth-compare` (whole mission, full cadence). Report actual
   instant count, wall time, and whether `--step` ended up necessary — no
   time estimate above is a promise (`CLAUDE.md`'s own rule about this).
5. Watch the result. Report plainly what tracks well and what doesn't — this
   turn's purpose is exactly to find that out, not to declare success.


## 8. Not in scope

- Any matching/correlation/registration using the synthetic render (Phase 2,
  a later turn's decision, made only after this turn's video is reviewed).
- A CNN or any learned component.
- Any change to `register`/`export`/`normalize` — `export.select_frames()`
  and `export.place_on_canvas`/`rescale` are called, not modified.
- Ring shadow, disk-on-ring shadow, fine ring structure, tuned photometry —
  all recorded as `KI-39`, none attempted here.
- Fixing `KI-7`, `KI-32`, `KI-35`, or `KI-36` — this turn produces the tool
  that might eventually inform a fix, not the fix itself.
