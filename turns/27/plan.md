# Turn 27 — plan

Builds `brief.md`'s 5,184-image grid: a standalone generator, no pipeline,
no database, reusing `synth_render.render_synthetic_pane` exactly as turn 26
left it. The one real new piece is constructing a camera pose (pole + sun
direction) from spherical coordinates — derived and verified below, the same
discipline turn 26 used for `ray_ellipsoid_intersection`.


## 0. The frame this all lives in

Every synthetic row uses the **identity camera matrix**, always. Saturn
sits on the boresight at `(0, 0, distance_km)`; "camera inclination/azimuth"
are expressed entirely by how `saturn_pole_j2000` and `sun_from_saturn_km`
are built relative to that fixed axis, not by rotating a camera matrix.
Pointing offset is, as established for `synth-compare`, purely a canvas
re-centering choice (`saturn_row`/`saturn_col` fed to `camera_rays`), not a
geometry change — the "true" Saturn always projects to exactly the optical
axis (`config.SPICE_OPTICAL_AXIS_COL/ROW`, 499.5, 499.5); only where the
canvas is *centered* moves.


## 1. Deriving the camera-pose construction

**Goal:** given inclination `i`, azimuth `a` (measured from the sun's own
azimuthal direction — brief.md §1), roll `θ`, and sun elevation `e`, produce
`pole_j2000` and a `sun_from_saturn_km` direction, both expressed in the
frame from §0, such that re-deriving `ring_opening_deg`/`solar_ring_opening_deg`
from them by the **same formulas the real SPICE stage uses**
(`stages/spice.py`) recovers exactly `i` and `e`.

**Construction, worked by hand before writing any code:**

1. Work first in Saturn's own body frame: pole along body-Z, and — by
   *choice*, which is what pins the azimuth convention — the sun's
   azimuthal reference direction along body-X. So `sun_body = (cos e, 0, sin e)`.
2. The camera's direction from Saturn, in the *same* body frame, is the
   standard spherical-coordinates point: `u = (cos i · cos a, cos i · sin a, sin i)`.
   At `a = 0`, `u = (cos i, 0, sin i)` — in the same body X-Z half-plane as
   `sun_body`. That shared half-plane at `a = 0` **is** "camera aligned with
   the sun's direction," confirming the convention holds by construction,
   not by assertion.
3. Rendering needs the camera direction expressed as `(0, 0, -1)` in the
   frame from §0 (Saturn on the boresight, viewed from the origin). So find
   the rotation `Q` with `Q · u = (0, 0, -1)` — the minimal rotation between
   two unit vectors, via the standard axis/angle (Rodrigues) construction
   already used once in this codebase's own test fixtures
   (`tests/test_spice_geom.py`'s `_rotation_matrix` helper) — generalized
   here to "the rotation between *these two vectors*" rather than "rotation
   by a chosen angle about a chosen axis":
   ```
   axis = normalize(cross(u, v))       # v = (0, 0, -1)
   s = |cross(u, v)|                   # = sin(angle between u, v)
   c = dot(u, v)                       # = cos(angle between u, v)
   R = I + s·[axis]_x + (1 - c)·[axis]_x²      # Rodrigues, exactly as before
   ```
   Degenerate when `u ≈ v` (`R = I`) or `u ≈ -v` (any 180° rotation about a
   vector perpendicular to `u`) — guarded explicitly, not left to divide by
   a near-zero `s`.
4. `pole_frame = Q · (0, 0, 1)`, `sun_frame = Q · sun_body`.
5. Apply roll **last**, as a plain rotation of the X/Y components of both
   vectors by `θ`, leaving Z fixed — valid specifically because the viewing
   axis in this frame *is* the Z axis, so an X/Y-only rotation is exactly a
   rotation about the boresight, and it leaves Saturn's own position
   (already on the Z axis) untouched.

**Why this is provably correct, not just plausible** (worked out before
writing the plan, re-verified by the tests in §4, not trusted on the
algebra alone):
- `dot(pole_body, u) = sin(i)`, so `angle_between(pole_body, u) = 90° - i`.
  `Q` is a rigid rotation (preserves angles), and `Q·u = v` exactly, so
  `angle_between(pole_frame, v) = 90° - i` too — which is *exactly*
  `90° - ring_opening_deg`'s own definition, recovering `i`.
- The identical argument with `sun_body` in place of `pole_body` recovers
  `e` from `solar_ring_opening_deg`'s formula the same way.
- Closed form this construction implies for the *derived* phase angle
  (brief.md §1 — not computed by the renderer, just worth having to sanity
  check specific frames by hand): `phase = arccos(cos i · cos e · cos a + sin i · sin e)`.
  At `a = 0` this collapses to `arccos(cos(i - e)) = |i - e|`, a clean
  closed-form check.


## 2. `spice_geom.py` — one new function

```python
def rotation_between_vectors(u, v) -> np.ndarray:
    """The rotation matrix R with R @ u == v, for unit vectors u, v.

    Used by the pose sweep (turn 27) to build a camera-relative frame from
    spherical coordinates around a fixed pole+sun pair. Degenerate at
    u ~= v (returns identity) and u ~= -v (any 180-degree rotation about a
    vector perpendicular to u -- the choice is arbitrary there, since the
    problem itself is underdetermined at exact antipodes).
    """
```

Pure numpy, no kernels, fits the module's existing charter alongside
`unproject_pixel`/`ray_ellipsoid_intersection`.


## 3. Config — `src/voyager_flyby/config.py`

```python
# --------------------------------------------------------------------------
# Synthetic pose sweep (turn 27) -- no pipeline, no database, standalone
# --------------------------------------------------------------------------

# The seven swept axes, finalized after several rounds of range/budget
# negotiation (turns/27/brief.md SS1). 4*2*3*3*2*6*6 = 5,184 images.
SYNTH_SWEEP_DISTANCE_FRAC = (0.1, 0.33, 1.367, 2.0)          # Saturn's diameter / canvas width
SYNTH_SWEEP_SUN_ELEVATION_DEG = (15.0, 60.0)
SYNTH_SWEEP_OFFSET_FRAC = (0.0, 0.5, 0.75)                    # shared by row and col; one-sided, deliberately (brief.md)
SYNTH_SWEEP_ROLL_DEG = (0.0, 45.0)
SYNTH_SWEEP_INCLINATION_DEG = (-60.0, -20.0, 0.0, 15.0, 40.0, 80.0)
SYNTH_SWEEP_AZIMUTH_DEG = tuple(360.0 * k / 7 for k in range(6))  # 0, 51.43.., ... 257.14.. -- 7th point (308.6) dropped, gap left as-is

# How far off-canvas counts as "just a sliver left" -- px of Saturn (disk OR
# ring, whichever reaches further) still on the canvas at the offset extreme.
SYNTH_SWEEP_SLIVER_PX = 10.0

# Plate scale: reuses the real narrow-angle camera's own value
# (PLATE_SCALE_NA) rather than inventing a new one, so "distance" means the
# same thing here as in a real frame -- brief.md SS2.
```

`SYNTH_SWEEP_PLATE_SCALE_DEG_PX` is *not* a new constant — the sweep module
reads `config.PLATE_SCALE_NA` directly.


## 4. `src/voyager_flyby/synth_sweep.py` — new module

### 4.1 Camera pose

```python
def camera_pose(
    inclination_deg: float, azimuth_deg: float, roll_deg: float, sun_elevation_deg: float
) -> tuple[np.ndarray, np.ndarray]:
    """(pole_j2000, sun_from_saturn direction), both unit vectors, built per
    SS1's derivation. Pure function of the four angular parameters --
    independent of distance and pointing offset, which only affect
    placement, not orientation."""
    i, a, e = map(math.radians, (inclination_deg, azimuth_deg, sun_elevation_deg))
    u = np.array([math.cos(i) * math.cos(a), math.cos(i) * math.sin(a), math.sin(i)])
    v = np.array([0.0, 0.0, -1.0])
    Q = spice_geom.rotation_between_vectors(u, v)
    pole = Q @ np.array([0.0, 0.0, 1.0])
    sun = Q @ np.array([math.cos(e), 0.0, math.sin(e)])

    theta = math.radians(roll_deg)
    c, s = math.cos(theta), math.sin(theta)

    def roll_xy(vec):
        x, y, z = vec
        return np.array([x * c - y * s, x * s + y * c, z])

    return roll_xy(pole), roll_xy(sun)
```

### 4.2 Distance and sliver-limit

```python
def distance_km_for(distance_frac: float, pane_px: int) -> float:
    """Distance at which Saturn's equatorial diameter spans
    distance_frac * pane_px canvas pixels, at PLATE_SCALE_NA -- inverts
    spice_geom.angular_radius_px."""
    target_radius_px = distance_frac * pane_px / 2.0
    # angular_radius_px(r_km, d_km, scale) = degrees(arcsin(r_km/d_km)) / scale
    # invert for d_km given target_radius_px:
    angle_deg = target_radius_px * config.PLATE_SCALE_NA
    return config.SATURN_EQ_RADIUS_KM / math.sin(math.radians(angle_deg))


def sliver_limit_px(distance_km: float) -> float:
    """Offset (px) at which only SYNTH_SWEEP_SLIVER_PX of Saturn remains on
    canvas -- using the ring system's own outer radius, not just the disk,
    since the rings reach further than the disk in every direction except
    exactly pole-on."""
    outer_km = max(outer for _inner, outer, _albedo in config.SYNTH_RING_BANDS)
    reach_px = spice_geom.angular_radius_px(outer_km, distance_km, config.PLATE_SCALE_NA)
    return config.SYNTH_PANE_PX / 2.0 + reach_px - config.SYNTH_SWEEP_SLIVER_PX
```

### 4.3 Building one synthetic row

```python
def synthetic_row(
    distance_frac: float, inclination_deg: float, azimuth_deg: float, roll_deg: float,
    offset_row_frac: float, offset_col_frac: float, sun_elevation_deg: float,
    pane_px: int,
) -> dict:
    distance_km = distance_km_for(distance_frac, pane_px)
    pole, sun = camera_pose(inclination_deg, azimuth_deg, roll_deg, sun_elevation_deg)
    limit = sliver_limit_px(distance_km)
    state = {
        "saturn_pos_km": [0.0, 0.0, distance_km],
        "saturn_pole_j2000": pole.tolist(),
        "sun_from_saturn_km": sun.tolist(),
        "saturn_vel_km_s": [0.0, 0.0, 0.0],
        "sun_from_sc_km": sun.tolist(),
    }
    return dict(
        saturn_row=config.SPICE_OPTICAL_AXIS_ROW + offset_row_frac * limit,
        saturn_col=config.SPICE_OPTICAL_AXIS_COL + offset_col_frac * limit,
        distance_km=distance_km,
        plate_scale_deg_px=config.PLATE_SCALE_NA,
        cmatrix_json=json.dumps([1, 0, 0, 0, 1, 0, 0, 0, 1]),
        state_json=json.dumps(state),
    )
```

### 4.4 The grid, filenames, captions, manifest

```python
AXES = (  # order fixed here; used consistently for the grid, filenames, captions, manifest columns
    ("distance_frac", config.SYNTH_SWEEP_DISTANCE_FRAC),
    ("inclination_deg", config.SYNTH_SWEEP_INCLINATION_DEG),
    ("azimuth_deg", config.SYNTH_SWEEP_AZIMUTH_DEG),
    ("roll_deg", config.SYNTH_SWEEP_ROLL_DEG),
    ("offset_row_frac", config.SYNTH_SWEEP_OFFSET_FRAC),
    ("offset_col_frac", config.SYNTH_SWEEP_OFFSET_FRAC),
    ("sun_elevation_deg", config.SYNTH_SWEEP_SUN_ELEVATION_DEG),
)


def grid() -> list[dict]:
    """Every combination, as a dict keyed by AXES' names -- itertools.product
    over AXES in the fixed order above."""
    names = [n for n, _ in AXES]
    return [dict(zip(names, combo, strict=True)) for combo in itertools.product(*(v for _, v in AXES))]


def filename_for(params: dict) -> str:
    return (
        f"d{params['distance_frac']:.2f}"
        f"_i{params['inclination_deg']:+03.0f}"
        f"_az{params['azimuth_deg']:03.0f}"
        f"_r{params['roll_deg']:02.0f}"
        f"_or{round(params['offset_row_frac'] * 100):02d}"
        f"_oc{round(params['offset_col_frac'] * 100):02d}"
        f"_e{params['sun_elevation_deg']:02.0f}.png"
    )


def caption_lines(params: dict) -> list[str]:
    return [
        f"d={params['distance_frac']:.2f}x  i={params['inclination_deg']:+.0f}deg"
        f"  az={params['azimuth_deg']:.0f}deg  roll={params['roll_deg']:.0f}deg",
        f"offset=({params['offset_row_frac']:.0%},{params['offset_col_frac']:.0%})"
        f"  sun_elev={params['sun_elevation_deg']:.0f}deg",
    ]
```

Caption drawn bottom-left in blue (`(80, 160, 255)` — the same blue
`notebook_helpers.RING_COLOURS` already uses for a ring overlay, reused for
consistency rather than picking a fresh color), two lines, via
`ImageDraw.text`.

### 4.5 Orchestration

```python
def run(out_dir: Path, pane_px: int | None = None) -> Path:
    pane_px = pane_px if pane_px is not None else config.SYNTH_PANE_PX
    images_dir = out_dir / "images"
    images_dir.mkdir(parents=True, exist_ok=True)
    combos = grid()

    with open(out_dir / "manifest.csv", "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["filename", *[n for n, _ in AXES]])
        for n, params in enumerate(combos, 1):
            row = synthetic_row(
                params["distance_frac"], params["inclination_deg"], params["azimuth_deg"],
                params["roll_deg"], params["offset_row_frac"], params["offset_col_frac"],
                params["sun_elevation_deg"], pane_px,
            )
            img = synth_render.render_synthetic_pane(row, pane_px)
            d = ImageDraw.Draw(img)
            for i, line in enumerate(caption_lines(params)):
                d.text((6, pane_px - 34 + i * 14), line, fill=(80, 160, 255))
            fname = filename_for(params)
            img.save(images_dir / fname)
            writer.writerow([fname, *[params[n] for n, _ in AXES]])
            if n % 200 == 0 or n == len(combos):
                print(f"[synth-sweep] {n}/{len(combos)}")
    print(f"[synth-sweep] {len(combos)} images -> {out_dir}")
    return out_dir
```

No `ffmpeg`, no video — stills only, per brief.md §3.


## 5. Task — `tasks.py`

```python
@task(name="synth-sweep")
def synth_sweep(c, out=None, pane_px=None):
    """A parameter-space family of synthetic Saturn images (turn 27).

    5,184 images across seven camera/sun pose parameters (distance,
    inclination, azimuth, roll, pointing offset row/col, sun elevation) --
    no real mission frame, no database, no pipeline dependency at all.
    Writes output/synthetic_configurations/{images,manifest.csv}.
    """
    from pathlib import Path

    from voyager_flyby import config, synth_sweep as sweep

    out_dir = Path(out) if out else config.REPO_ROOT / "output/synthetic_configurations"
    sweep.run(out_dir, pane_px=int(pane_px) if pane_px is not None else None)
```

No `_run_stage` call — nothing to force-run, this touches no pipeline stage.


## 6. Tests

- **`tests/test_spice_geom.py`**:
  - `test_rotation_between_vectors_maps_u_to_v` — several non-trivial
    `(u, v)` pairs, assert `R @ u ≈ v` and `R` is orthonormal (`R @ R.T ≈ I`).
  - `test_rotation_between_vectors_identity_when_equal`.
  - `test_rotation_between_vectors_handles_antiparallel` — `u = -v`; assert
    `R @ u ≈ v` still holds (any valid 180° rotation), no `NaN`/exception.
- **`tests/test_synth_sweep.py`**:
  - `test_camera_pose_recovers_target_inclination` — for several
    `(inclination, azimuth)` pairs including `azimuth=0` and a non-zero
    case, rebuild `ring_opening_deg` from the returned pole via the *exact*
    formula `stages/spice.py` uses (`90 - angle_between(pole, (0,0,-1))`)
    and assert it equals the input inclination. This is what actually
    settles SS1's derivation, not the algebra in this plan.
  - `test_camera_pose_recovers_target_sun_elevation` — same idea against
    `solar_ring_opening_deg`'s formula.
  - `test_camera_pose_azimuth_zero_aligns_camera_with_sun` — at `azimuth=0`,
    assert the derived phase angle (`arccos(dot(unit camera-to-Saturn,
    unit Saturn-to-sun))`, computed directly from `camera_pose`'s outputs,
    not from a separate formula) equals `|inclination - sun_elevation|` —
    SS1's closed-form check.
  - `test_camera_pose_roll_rotates_about_the_boresight_only` — roll changes
    the X/Y components of pole/sun but never their Z component, and never
    moves Saturn's own position (roll doesn't touch `saturn_pos_km` at all,
    checked structurally by inspecting what `synthetic_row` produces at two
    different roll values for otherwise-identical parameters).
  - `test_distance_km_for_round_trips_through_angular_radius_px` — feed the
    result back into `spice_geom.angular_radius_px` and recover the
    requested `distance_frac * pane_px / 2`.
  - `test_sliver_limit_uses_the_rings_not_just_the_disk` — assert
    `sliver_limit_px` exceeds what a disk-only (`SATURN_EQ_RADIUS_KM`)
    calculation would give, at a fixed distance.
  - `test_grid_has_the_expected_size_and_no_duplicates` — `len(grid()) ==
    5184`, and every combination's tuple of values is unique.
  - `test_filename_for_is_unique_across_the_grid` — collect
    `filename_for(p)` for every `p` in `grid()`, assert no collisions
    (guards the rounding in `filename_for` against silently merging two
    distinct configurations).
  - `test_render_synthetic_pane_accepts_a_synthetic_row` — "test the path":
    build one row via `synthetic_row(...)`, confirm
    `synth_render.render_synthetic_pane` runs on it without error and
    produces a non-blank image (same non-flat-fill check turn 26's own
    `test_render_synthetic_pane_produces_a_real_looking_frame` uses).
- Full suite green (`inv test`) before the real run.


## 7. Documentation

- **`SPEC.md`**: a short new paragraph next to `synth-compare`'s own
  description, covering `inv synth-sweep` — what it is (a detached
  parameter-space family, not tied to the mission timeline), where it
  writes (`output/synthetic_configurations/`), and the filename/manifest/
  caption contract from brief.md §3. Add `inv synth-sweep [--out DIR]
  [--pane-px N]` to the task inventory.
- No new `KNOWN_ISSUES.md` entry expected — this reuses turn 26's renderer
  exactly as built (`KI-39`'s existing simplifications already cover it: no
  cloud-band texture, untuned photometry, etc), and the one-sided pointing
  offset is a deliberate user choice recorded in `brief.md`, not a
  compromise discovered along the way.


## 8. Run

1. Implement SS1-SS5, tests green, `inv lint` clean.
2. Smoke-test a small slice before the full 5,184 — e.g. temporarily
   monkeypatch/slice `grid()` to the first ~20 combinations (spanning a few
   different distances and inclinations) and inspect a handful by eye:
   captions legible and correctly placed, roll visibly doing something,
   azimuth=0 frames look sun-aligned, extreme offset fractions actually
   leave close to `SYNTH_SWEEP_SLIVER_PX` on screen.
3. Full `inv synth-sweep`. Report actual wall time and manifest row count
   (must be 5,184) — no time estimate above is a promise.
4. Spot-check the manifest itself: open it, confirm columns match `AXES`'
   order and a handful of rows' values match what their filenames claim.


## 9. Not in scope

- Any browsing UI, contact sheet, or index beyond the CSV manifest.
- Any change to `synth_render.py`'s rendering functions themselves.
- Any change to `synth-compare` or the real-mission video.
- Matching/correlation work using these images — still image generation
  only.
