# Turn 26 — plan

Builds `brief.md`'s §2 direction with §3's answered leans: real
ray/oblate-spheroid intersection driving the disk's mask, limb, terminator
and shading all from one model; a real shadow ray for ring-on-disk shadow
(and, per Q1, disk-on-ring shadow too); a real Cassini-division gap in the
rings. Replaces `disk_mask_and_shading` outright (Q4) rather than keeping
it alongside the new path.


## 1. Config — `src/voyager_flyby/config.py`

```python
# Saturn's physical radii, km (IAU-reported; the same values this project's
# SPICE stage already fetches at runtime via sp.bodvrd("SATURN", "RADII", 3)
# -- named here because turn 26's ray-traced renderer needs them directly
# and has no kernel access, only spice_geometry's cached derived columns).
SATURN_EQ_RADIUS_KM = 60268.0
SATURN_POLAR_RADIUS_KM = 54364.0

# Ring bands for the synthetic renderer (turn 26): explicit (inner_km,
# outer_km, albedo) triples, replacing turn 25's implicit "consecutive
# SPICE_RING_RADII_KM pairs" -- which touched directly at the Cassini
# division with no gap. 117580/122170 is the division's real inner/outer
# bound; the outer two numbers are unchanged from SPICE_RING_RADII_KM.
# Albedo values remain untuned placeholders (KI-39), now three instead of
# two only because there are three bands, not because they're better
# measured.
SYNTH_RING_BANDS = (
    (74500.0, 117580.0, 0.55),   # B/C-ish
    (122170.0, 136775.0, 0.35),  # A-ish
)

# SYNTH_LIMB_DARKENING is removed -- shading is now a real Lambertian
# max(0, normal . sun_direction) computed from a true 3D surface normal,
# not a heuristic radial falloff with a free strength parameter.
```

`SPICE_RING_RADII_KM` (notebook-overlay use) and `SYNTH_RING_ALBEDO` (turn
25) are left alone / removed respectively — `SYNTH_RING_ALBEDO` is
superseded by the per-band albedo now living in `SYNTH_RING_BANDS` itself.


## 2. `spice_geom.py` — two changes

### 2.1 `ring_plane_intersection_distance` gains an optional ray origin

```python
def ring_plane_intersection_distance(
    ray_dir_ref: np.ndarray,
    saturn_pos_km,
    pole_j2000,
    ray_origin_ref: np.ndarray | float = 0.0,
) -> np.ndarray:
    """... (docstring gains one paragraph: ray_origin_ref, default the
    spacecraft (0,0,0) -- turn 25's original convention, unchanged for every
    existing caller/test -- lets turn 26 cast a shadow ray from a disk
    surface point instead of from the spacecraft, reusing the identical
    plane-intersection math.
    """
    pole = np.asarray(pole_j2000, dtype=float)
    ray = np.asarray(ray_dir_ref, dtype=float)
    origin = np.asarray(ray_origin_ref, dtype=float)
    denom = np.tensordot(ray, pole, axes=([-1], [0]))
    safe_denom = np.where(np.abs(denom) < 1e-9, np.nan, denom)
    plane_offset = np.asarray(saturn_pos_km, dtype=float) - origin
    t = np.tensordot(plane_offset, pole, axes=([-1], [0])) / safe_denom
    return np.where(np.isfinite(t) & (t > 0), t, np.inf)
```

`ray_origin_ref=0.0` (a scalar broadcasting to the zero vector) exactly
reproduces turn 25's formula, so every existing test in
`tests/test_spice_geom.py` for this function passes unchanged — run them
first, before writing anything new, to confirm the refactor is a pure
generalization and not a behaviour change.

### 2.2 New: `ray_ellipsoid_intersection`

```python
def ray_ellipsoid_intersection(
    ray_dir_ref: np.ndarray,
    saturn_pos_km,
    pole_j2000,
    eq_radius_km: float,
    polar_radius_km: float,
    ray_origin_ref: np.ndarray | float = 0.0,
) -> tuple[np.ndarray, np.ndarray]:
    """Where a ray hits Saturn's oblate spheroid, and the true outward
    surface normal there.

    Returns (t, normal_ref): t is the distance to the near intersection
    (np.inf where the ray misses or the intersection is behind ray_origin,
    matching ring_plane_intersection_distance's convention), normal_ref is
    the unit outward normal at the hit point, in the reference frame (NaN
    where t is inf).

    Body-aligned basis (e1, e2, pole) spans an arbitrary but orthonormal
    frame -- the ellipsoid x^2/eq^2 + y^2/eq^2 + z^2/polar^2 = 1 is
    rotationally symmetric about the pole, so unlike ring_plane_points the
    exact choice of e1/e2 doesn't matter for correctness, only that they're
    orthonormal and perpendicular to pole.
    """
    ...
```

**The function body is deliberately left as `...` here** rather than
written in full — turn 25's own experience (`unproject_pixel`'s matrix
orientation, discovered wrong on the first test run despite a plausible
derivation) is the reason: this gets written directly against the tests in
§4, not trusted from algebra alone. What follows is the algorithm those
tests pin down, worked through by hand before this plan was written, ready
to translate into batched numpy (rays may be scalar-shaped or
`(pane_px, pane_px, 3)` — every dot product needs
`np.tensordot(..., axes=([-1], [0]))`, exactly as
`ring_plane_intersection_distance` already does):

1. `O = -saturn_pos_km` (spacecraft position relative to Saturn's centre),
   `D = ray_dir_ref` (unit). Project both onto the body basis:
   `(Ox,Oy,Oz) = (O·e1, O·e2, O·pole)`, `(Dx,Dy,Dz) = (D·e1, D·e2, D·pole)`.
2. Quadratic in `t`: `A t^2 + B t + C = 0` where
   `A = Dx^2/a^2 + Dy^2/a^2 + Dz^2/b^2`,
   `B = 2*(Ox*Dx/a^2 + Oy*Dy/a^2 + Oz*Dz/b^2)`,
   `C = Ox^2/a^2 + Oy^2/a^2 + Oz^2/b^2 - 1` (`a`=`eq_radius_km`, `b`=`polar_radius_km`).
3. `disc = B^2 - 4AC`; miss (`t=inf`) where `disc < 0`.
4. Near root `t = (-B - sqrt(disc)) / (2A)` (`A` is always > 0, a sum of
   squares over positive `a^2`/`b^2`, so the minus root is always the
   nearer of the two intersections); miss where `t <= 0` (behind the ray),
   same convention `ring_plane_intersection_distance` already uses.
5. **The hit point in the reference frame needs no basis conversion**: `t`
   parametrizes the same physical ray in either coordinate system (the body
   basis is a pure rotation of the spacecraft-relative frame, which
   preserves a unit-speed ray's arc-length parameter), so
   `hit_point_ref = ray_origin_ref + t * ray_dir_ref` directly — this is
   the same shortcut turn 25's ring code already relies on.
6. The **normal** does need the basis: in body coordinates the outward
   normal of `x^2/a^2+y^2/a^2+z^2/b^2=1` at `(Hx,Hy,Hz)` is proportional to
   `(Hx/a^2, Hy/a^2, Hz/b^2)`; converted to the reference frame via
   `normal_ref = (Hx/a^2)*e1 + (Hy/a^2)*e2 + (Hz/b^2)*pole`, then
   normalized.

**Correctness is pinned by tests, not this derivation** (§4): a spherical
case (`eq_radius_km == polar_radius_km`) checked against the simple,
independently-obvious sphere formula; an on-axis case solvable by hand;
a guaranteed-miss case; and a normal-direction sanity check (the normal at
the hit point must point away from the body centre, i.e.
`dot(normal, hit_point - centre) > 0`).


## 3. `synth_render.py` — disk becomes ray-traced; rings gain shadow and a gap

### 3.1 One ray grid, computed once, shared by disk and rings

`render_synthetic_pane` currently calls `disk_mask_and_shading` then
`ring_band_masks`/`ring_visible_mask`, the latter internally recomputing a
per-pixel `unproject_pixel` grid that a ray-traced disk would also need.
Refactor to build the grid once:

```python
def _camera_rays(row, pane_px):
    rr, cc = np.mgrid[0:pane_px, 0:pane_px]
    src_col = cc - pane_px / 2.0 + row["saturn_col"]
    src_row = rr - pane_px / 2.0 + row["saturn_row"]
    cmat = np.array(json.loads(row["cmatrix_json"])).reshape(3, 3)
    return spice_geom.unproject_pixel(cmat, src_col, src_row, row["plate_scale_deg_px"])
```

### 3.2 Disk: intersection, shading, ring-shadow-on-disk

```python
def disk_hit(row, rays):
    """t (distance), hit points (ref frame), normals -- the near
    intersection of every camera ray with Saturn's oblate spheroid."""
    state = json.loads(row["state_json"])
    pos, pole = np.array(state["saturn_pos_km"]), np.array(state["saturn_pole_j2000"])
    t, normal = spice_geom.ray_ellipsoid_intersection(
        rays, pos, pole, config.SATURN_EQ_RADIUS_KM, config.SATURN_POLAR_RADIUS_KM
    )
    disk_mask = np.isfinite(t)
    hit_points = rays * t[..., None]  # ray_origin_ref=0 (the spacecraft)
    return disk_mask, hit_points, normal


def disk_shading(row, disk_mask, hit_points, normal):
    """Lambertian shading, then darkened wherever the ring casts a shadow."""
    state = json.loads(row["state_json"])
    sun_dir = np.array(state["sun_from_saturn_km"])
    sun_dir = sun_dir / np.linalg.norm(sun_dir)
    lit = np.clip(np.tensordot(normal, sun_dir, axes=([-1], [0])), 0.0, None)
    shading = config.SYNTH_DISK_BASE * lit

    pos, pole = np.array(state["saturn_pos_km"]), np.array(state["saturn_pole_j2000"])
    in_ring_shadow = ring_crossing_mask(hit_points, sun_dir, pos, pole)
    shading = np.where(in_ring_shadow, 0.0, shading)  # opaque shadow, v1
    return np.where(disk_mask, shading, 0.0)
```

`ring_crossing_mask(origins, ray_dir, saturn_pos_km, pole)`: shared by both
shadow directions (§3.4) — casts a ray from each `origins` point toward
`ray_dir`, finds where (if anywhere) it crosses the ring plane via
`spice_geom.ring_plane_intersection_distance(ray_dir, saturn_pos_km, pole,
ray_origin_ref=origins)`, then tests whether that crossing point's radial
distance from the pole axis falls inside any `SYNTH_RING_BANDS` interval:

```python
def ring_crossing_mask(origins, ray_dir, saturn_pos_km, pole):
    dist = spice_geom.ring_plane_intersection_distance(
        ray_dir, saturn_pos_km, pole, ray_origin_ref=origins
    )
    crossing = origins + dist[..., None] * ray_dir  # inf * anything -> inf, filtered next
    radial = crossing - np.array(saturn_pos_km)
    radial = radial - np.tensordot(radial, pole, axes=([-1], [0]))[..., None] * pole
    radial_km = np.linalg.norm(radial, axis=-1)
    in_any_band = np.zeros(dist.shape, dtype=bool)
    for inner, outer, _albedo in config.SYNTH_RING_BANDS:
        in_any_band |= (radial_km >= inner) & (radial_km <= outer)
    return np.isfinite(dist) & in_any_band
```

`ray_dir` here is a single fixed direction (`sun_dir`, one 3-vector) applied
against a whole grid of different `origins` — `ring_plane_intersection_distance`
and its `tensordot`-based dot products already handle a shape mismatch of
this kind (array origin, scalar-shaped direction) the same way turn 25's
`ring_visible_mask` already broadcasts a fixed `saturn_pos_km`/`pole`
against a per-pixel ray grid; confirmed by test, not assumed (§4).

### 3.3 Rings: real bands with a gap, occlusion, and disk-on-ring shadow

`ring_band_masks` changes signature to iterate `config.SYNTH_RING_BANDS`
directly (three-tuples, not consecutive pairs of a flat radius list) — the
Cassini-division fix is exactly *not* generating a contour/mask for the gap
interval, so nothing is ever drawn there. `ring_visible_mask` (disk
occlusion) is unchanged in logic, only in which bands it's called for.

New, symmetric to §3.2's ring-shadow-on-disk: disk-shadow-on-rings (brief.md
§3 Q1, included). For each visible ring pixel (after occlusion), its 3D
position is recoverable the same way §3.2's disk hit points are (intersect
the camera ray with the *ring plane*, not the spheroid — already computed as
a byproduct of `ring_band_masks`' own contour projection, or recomputed
directly via `ring_plane_intersection_distance` from the spacecraft). Cast a
ray from that point toward `sun_dir`; if it hits the disk (`ray_ellipsoid_intersection`
returns a finite, positive `t`) before reaching the sun, the ring pixel is
in the planet's shadow — darken it the same way.

### 3.4 Orchestration

```python
def render_synthetic_pane(row, pane_px):
    if row["saturn_row"] is None or row["saturn_eq_radius_px"] is None:
        return _blank_pane(pane_px, "no geometry")
    rays = _camera_rays(row, pane_px)
    disk_mask, hit_points, normal = disk_hit(row, rays)
    canvas = disk_shading(row, disk_mask, hit_points, normal)
    for band_mask, visible, shaded in ring_bands_with_shadow(row, pane_px, rays, disk_mask):
        canvas[visible & ~shaded] = ...  # lit ring intensity
        canvas[visible & shaded] = ...   # shadowed ring intensity (darker, not necessarily 0)
    return Image.fromarray(np.clip(canvas, 0, 255).astype(np.uint8), "L").convert("RGB")
```

Exact function boundaries above (`ring_bands_with_shadow` folding shadow
into the existing occlusion loop vs. a separate pass) are an implementation
detail to settle while writing the code, not a design commitment worth
locking down further in this plan — the algorithm each piece runs is
already specified in §3.2/§3.3.


## 4. Tests

- **`tests/test_spice_geom.py`**:
  - Full existing `ring_plane_intersection_distance` suite passes unchanged
    against the `ray_origin_ref` refactor (run first, before anything new).
  - `test_ring_plane_intersection_distance_with_nonzero_origin` — a hand
    case with `ray_origin_ref` away from zero, distance computed by hand.
  - `test_ray_ellipsoid_intersection_sphere_case` — `eq_radius_km ==
    polar_radius_km`; hit distance matches the plain sphere formula
    (`distance_km - radius_km` on-axis, or reuse `angular_radius_px`-style
    reasoning for an off-axis case).
  - `test_ray_ellipsoid_intersection_on_axis_hand_case` — camera looking
    straight down the pole at a centred body; hit point and normal both
    computable by hand.
  - `test_ray_ellipsoid_intersection_miss` — a ray that clearly passes the
    body by, `t == inf`.
  - `test_ray_ellipsoid_intersection_normal_points_outward` — `dot(normal,
    hit_point - centre) > 0` on a handful of cases, including an oblate
    (non-spherical) one.
- **`tests/test_synth_render.py`**:
  - Re-derive the three lit/dark boundary tests against the new Lambertian
    model, using `sun_from_saturn_km` directly instead of `phase_angle_deg`
    (phase 0-equivalent: sun direction == camera direction; phase
    180-equivalent: opposite) — same boundary-condition spirit as turn 25,
    updated for the new inputs.
  - `test_disk_hit_matches_ray_ellipsoid_intersection_directly` — "test the
    path" check: `disk_hit`'s mask/hit-points/normals equal calling
    `spice_geom.ray_ellipsoid_intersection` directly with the same rays.
  - `test_ring_shadow_on_disk_darkens_the_expected_region` — a hand-placed
    ring (as in turn 25's `_face_on_state` style) positioned so a known disk
    surface point's sun-ray obviously crosses a ring band, and a second
    point where it obviously doesn't; assert shaded vs. not.
  - `test_disk_shadow_on_rings_darkens_the_expected_region` — the symmetric
    case for §3.3's new direction.
  - `test_cassini_division_is_not_rendered` — a canvas pixel whose radial
    ring-plane distance falls inside the 117580-122170 km gap must not be
    part of any band's visible mask, at a geometry where that radius is
    otherwise comfortably inside the rendered extent.
  - Existing `test_ring_band_masks_are_annuli_around_the_disk_centre` /
    `test_ring_occlusion_*` updated for `SYNTH_RING_BANDS`'s new shape
    (three-tuples) rather than removed — the underlying claims (bands
    rasterize, occlusion splits correctly) still need covering.
- Full suite green (`inv test`) before the real render.


## 5. Documentation

- **`SPEC.md`**: update the `inv synth-compare` description (added in turn
  25) to describe the ray-traced disk (real 3D normals, Lambertian shading,
  ring shadow both directions) and the Cassini-division gap; remove the
  now-inaccurate "terminator and oblateness decoupled" framing.
- **`KNOWN_ISSUES.md`**: update `KI-39`, don't replace it — per this
  project's own rule, closed sub-items get their status updated in place,
  not deleted. Mark closed: the terminator/oblateness decoupling (now one
  ray-traced model), the missing ring shadow (both directions, if §3 Q1 is
  built), and the Cassini-division gap. Still open, explicitly: no fine ring
  structure beyond the division, no cloud-band/latitude texture, untuned
  photometry (`SYNTH_DISK_BASE` and the three band albedos remain
  unmeasured placeholders — a real Lambertian law is a better *shape*, not
  a calibrated *brightness*).


## 6. Run

1. Implement §1-§3, tests green, `inv lint` clean.
2. `inv synth-compare --limit 10 --out output/synth_compare_smoketest` —
   sanity pass: does the disk show real shading (not flat), does a ring
   shadow band appear on an early frame where geometry suggests one should,
   does the Cassini gap actually show as a gap.
3. A handful of specific frames worth checking by eye, not just the first
   10: a departure frame (large phase angle, ~118-122 degrees, where turn
   25 already showed a dramatic crescent) to confirm the new Lambertian
   terminator still produces one and check whether its shape reads as more
   correct than turn 25's; a frame from the 1980-10-29..31 degraded window,
   for continuity with turn 25's check.
4. Full `inv synth-compare` (whole mission, same frame list turn 25 used —
   `export.select_frames()`, unchanged). Report actual wall time (the
   per-pixel ray/ellipsoid intersection and two shadow-ray passes are more
   arithmetic per frame than turn 25's ellipse-membership test; measure
   rather than assume it's still ~0.4s/frame).
5. Watch the result. Report plainly whether the three original complaints
   (shadow, shape, shading) are actually fixed, not just "the code now
   computes a shadow" — the same standard turn 25's own report held itself
   to.


## 7. Not in scope

- Cloud-band/latitude texture (`brief.md` §3 Q3) — unless the user says
  otherwise on return.
- Tuned photometry of any kind.
- Fine ring structure beyond the Cassini division.
- Any change to `render_real_pane`, `candidate_frames`, `compose_side_by_side`,
  the task CLI, or frame selection/placement — all untouched.
- Matching/correlation against the synthetic render (Phase 2, still not
  attempted).
