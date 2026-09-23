"""Pure geometry maths for the SPICE stage. Imports numpy only.

Deliberately free of `spiceypy` so these functions are unit-testable without
any kernels on disk, keeping the pre-commit test run fast and offline. The
kernel-dependent work lives in `voyager_flyby.stages.spice`.

Pixel convention (determined empirically against measured Saturn disc centres,
see turns/3/about_spice.md §3):

    col = optical_axis_col + degrees(atan2(x, z)) / plate_scale
    row = optical_axis_row + degrees(atan2(y, z)) / plate_scale

where (x, y, z) is the target in camera coordinates (+Z is the boresight).
Row increases downward, as in the image array.
"""

import numpy as np

from voyager_flyby import config


def to_camera(cmat, vec_ref) -> np.ndarray:
    """Rotate a vector from the reference frame (J2000) into camera coordinates."""
    return np.asarray(cmat, dtype=float) @ np.asarray(vec_ref, dtype=float)


def project_to_pixel(
    cmat,
    vec_ref,
    plate_scale_deg_px: float,
    origin: tuple[float, float] | None = None,
) -> tuple[float, float] | None:
    """(col, row) for a reference-frame vector, or None if it is behind the camera.

    `vec_ref` is measured from the spacecraft. Returned pixel coordinates are
    unbounded: near closest approach Saturn's centre legitimately lands
    thousands of pixels outside the 1000x1000 frame.
    """
    if origin is None:
        origin = (config.SPICE_OPTICAL_AXIS_COL, config.SPICE_OPTICAL_AXIS_ROW)
    x, y, z = to_camera(cmat, vec_ref)
    if z <= 0.0:
        return None
    col = origin[0] + np.degrees(np.arctan2(x, z)) / plate_scale_deg_px
    row = origin[1] + np.degrees(np.arctan2(y, z)) / plate_scale_deg_px
    return float(col), float(row)


def position_angle(col_c: float, row_c: float, col_tip: float, row_tip: float) -> float:
    """Degrees counter-clockwise from image-right, for the vector centre -> tip.

    Negates the row delta because row increases downward, so that 90 degrees is
    visually up on the displayed image rather than down.
    """
    return float(np.degrees(np.arctan2(-(row_tip - row_c), col_tip - col_c)) % 360.0)


def angle_between(a, b) -> float:
    """Angle between two vectors, in degrees."""
    a = np.asarray(a, dtype=float)
    b = np.asarray(b, dtype=float)
    na, nb = np.linalg.norm(a), np.linalg.norm(b)
    if na == 0.0 or nb == 0.0:
        raise ValueError("angle_between requires non-zero vectors")
    return float(np.degrees(np.arccos(np.clip(np.dot(a, b) / (na * nb), -1.0, 1.0))))


def angular_radius_px(radius_km: float, distance_km: float, plate_scale_deg_px: float) -> float:
    """Apparent radius of a sphere of `radius_km` seen from `distance_km`, in pixels."""
    if distance_km <= radius_km:
        raise ValueError(f"distance {distance_km} is inside the body radius {radius_km}")
    return float(np.degrees(np.arcsin(radius_km / distance_km)) / plate_scale_deg_px)


def projected_polar_radius_px(
    eq_radius_px: float,
    eq_radius_km: float,
    polar_radius_km: float,
    sub_observer_lat_deg: float,
) -> float:
    """Semi-minor axis of the projected limb ellipse of an oblate spheroid.

    Saturn is ~10% flattened (60268 x 60268 x 54364 km), which is plainly
    visible in the frames; a single radius would draw an overlay circle wrong by
    ~10 px. The apparent squashing depends on how far above the equator we are:

        b = sqrt(polar^2 * cos^2(B) + equatorial^2 * sin^2(B))

    At B = 0 (equator-on) the limb's short axis is the full polar radius; at
    B = +/-90 (pole-on) we look down the spin axis and the limb is a circle of
    the equatorial radius.
    """
    b = np.radians(sub_observer_lat_deg)
    semi_minor_km = np.sqrt((polar_radius_km * np.cos(b)) ** 2 + (eq_radius_km * np.sin(b)) ** 2)
    return float(eq_radius_px * semi_minor_km / eq_radius_km)


def ring_plane_points(pole_j2000, saturn_pos, radius_km: float, n: int = 361) -> np.ndarray:
    """Points on a circle of `radius_km` in Saturn's equatorial plane.

    Returned as vectors from the spacecraft, ready for `project_to_pixel`.
    Used by the diagnostic notebook to draw ring circles; projecting real
    points avoids any ellipse approximation.
    """
    pole = np.asarray(pole_j2000, dtype=float)
    pole = pole / np.linalg.norm(pole)
    # any two axes spanning the ring plane
    seed = np.array([1.0, 0.0, 0.0])
    if abs(np.dot(seed, pole)) > 0.9:
        seed = np.array([0.0, 1.0, 0.0])
    e1 = np.cross(pole, seed)
    e1 /= np.linalg.norm(e1)
    e2 = np.cross(pole, e1)
    t = np.linspace(0.0, 2.0 * np.pi, n)
    ring = radius_km * (np.cos(t)[:, None] * e1 + np.sin(t)[:, None] * e2)
    return np.asarray(saturn_pos, dtype=float) + ring


def unproject_pixel(
    cmat,
    col,
    row,
    plate_scale_deg_px: float,
    origin: tuple[float, float] | None = None,
) -> np.ndarray:
    """Unit ray direction (reference frame) that projects to (col, row).

    Inverse of `project_to_pixel`: recovers the 3D direction a pixel looks
    along, given the same camera model. `col`/`row` may be scalars or
    same-shaped arrays; the result has an extra trailing axis of length 3.

    Used by the synthetic renderer (turn 25) to test, for an arbitrary
    canvas pixel, where its line of sight crosses Saturn's ring plane --
    see `ring_plane_intersection_distance` -- to decide whether a ring pixel
    sits in front of or behind the disk.
    """
    if origin is None:
        origin = (config.SPICE_OPTICAL_AXIS_COL, config.SPICE_OPTICAL_AXIS_ROW)
    ax = np.radians((np.asarray(col, dtype=float) - origin[0]) * plate_scale_deg_px)
    ay = np.radians((np.asarray(row, dtype=float) - origin[1]) * plate_scale_deg_px)
    cam_dir = np.stack([np.tan(ax), np.tan(ay), np.ones_like(ax)], axis=-1)
    cam_dir = cam_dir / np.linalg.norm(cam_dir, axis=-1, keepdims=True)
    # to_camera computes cmat @ vec_ref (vec_ref a column vector); recovering
    # vec_ref from a camera-space direction needs cmat's inverse, i.e. its
    # transpose (cmat is a rotation matrix). For a batch of row-vectors this
    # is `cam_dir @ cmat` (equivalent to `(cmat.T @ v)` per row) -- verified
    # by round-trip test against project_to_pixel, not just asserted here.
    return cam_dir @ np.asarray(cmat, dtype=float).reshape(3, 3)


def ring_plane_intersection_distance(
    ray_dir_ref: np.ndarray,
    saturn_pos_km,
    pole_j2000,
    ray_origin_ref: np.ndarray | float = 0.0,
) -> np.ndarray:
    """Distance from `ray_origin_ref` to where a ray crosses Saturn's ring plane.

    `ray_dir_ref` is a unit direction (or a `(..., 3)` array of them) in the
    reference frame, e.g. from `unproject_pixel`. The ring plane is Saturn's
    equatorial plane: point `saturn_pos_km`, normal `pole_j2000`.
    `ray_origin_ref` defaults to the spacecraft, i.e. (0, 0, 0) in this
    project's spacecraft-relative convention (`state_json`'s vectors are
    already spacecraft-relative -- `notebook_helpers.render_overlay` uses
    them directly with `project_to_pixel` on that same assumption) --
    turn 25's original, unchanged behaviour. Turn 26 passes a per-pixel
    array of disk surface points here instead, to cast a shadow ray from
    each one toward the sun rather than from the spacecraft toward a canvas
    pixel; the math is identical either way, only the starting point moves.

    A ray nearly parallel to the ring plane (near the ring-plane crossing,
    the hazard this project already flags elsewhere) has a near-zero
    denominator; returned as `inf` rather than a huge or sign-flipped
    garbage value, so a caller's distance comparison degrades to "occluded"
    (the conservative choice) instead of silently misbehaving. A crossing
    behind `ray_origin_ref` (t <= 0) is also reported as `inf` -- not a ring
    plane crossing this ray can see.
    """
    pole = np.asarray(pole_j2000, dtype=float)
    ray = np.asarray(ray_dir_ref, dtype=float)
    origin = np.asarray(ray_origin_ref, dtype=float)
    denom = np.tensordot(ray, pole, axes=([-1], [0]))
    safe_denom = np.where(np.abs(denom) < 1e-9, np.nan, denom)
    plane_offset = np.asarray(saturn_pos_km, dtype=float) - origin
    t = np.tensordot(plane_offset, pole, axes=([-1], [0])) / safe_denom
    return np.where(np.isfinite(t) & (t > 0), t, np.inf)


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

    Returns `(t, normal_ref)`: `t` is the distance to the near intersection
    (`inf` where the ray misses or the intersection is behind
    `ray_origin_ref`, matching `ring_plane_intersection_distance`'s
    convention); `normal_ref` is the unit outward normal at the hit point,
    in the reference frame (garbage, masked out by the caller via `t`,
    where `t` is `inf`).

    Body-aligned basis (e1, e2, pole) spans an arbitrary but orthonormal
    frame -- the ellipsoid x^2/eq^2 + y^2/eq^2 + z^2/polar^2 = 1 is
    rotationally symmetric about the pole, so unlike `ring_plane_points`
    the exact choice of e1/e2 doesn't matter for correctness, only that
    they're orthonormal and perpendicular to `pole`.

    Algorithm: origin O = ray_origin_ref - saturn_pos_km (spacecraft-frame
    point relative to Saturn's centre), direction D = ray_dir_ref, both
    projected onto the body basis. The quadratic A t^2 + B t + C = 0 solves
    for where the ray meets the ellipsoid; A is always > 0 (a sum of
    squares), so the near root is always `(-B - sqrt(disc)) / (2A)`. The
    hit point needs no basis conversion back (`ray_origin_ref + t *
    ray_dir_ref` directly -- t is a coordinate-independent arc-length
    parameter along a unit-speed ray, the same shortcut
    `ring_plane_intersection_distance` already relies on); the normal does,
    since its *direction* is physically meaningful and must end up in the
    same frame as whatever it's dotted against (e.g. a sun direction).
    """
    pole = np.asarray(pole_j2000, dtype=float)
    pole = pole / np.linalg.norm(pole)
    seed = np.array([1.0, 0.0, 0.0])
    if abs(np.dot(seed, pole)) > 0.9:
        seed = np.array([0.0, 1.0, 0.0])
    e1 = np.cross(pole, seed)
    e1 /= np.linalg.norm(e1)
    e2 = np.cross(pole, e1)

    origin_ref = np.asarray(ray_origin_ref, dtype=float)
    ray = np.asarray(ray_dir_ref, dtype=float)
    o = origin_ref - np.asarray(saturn_pos_km, dtype=float)  # body-centre-relative

    def _dot(v, axis):
        return np.tensordot(v, axis, axes=([-1], [0]))

    ox, oy, oz = _dot(o, e1), _dot(o, e2), _dot(o, pole)
    dx, dy, dz = _dot(ray, e1), _dot(ray, e2), _dot(ray, pole)

    a2, b2 = eq_radius_km**2, polar_radius_km**2
    A = dx**2 / a2 + dy**2 / a2 + dz**2 / b2
    B = 2.0 * (ox * dx / a2 + oy * dy / a2 + oz * dz / b2)
    C = ox**2 / a2 + oy**2 / a2 + oz**2 / b2 - 1.0

    disc = B**2 - 4.0 * A * C
    safe_disc = np.where(disc < 0.0, np.nan, disc)
    t = (-B - np.sqrt(safe_disc)) / (2.0 * A)
    t = np.where(np.isfinite(t) & (t > 0.0), t, np.inf)
    # A finite stand-in for the miss/behind cases, so the normal math below
    # doesn't propagate inf*0 -> nan warnings for pixels the caller is going
    # to mask out via t anyway (t itself still carries the real inf).
    t_safe = np.where(np.isfinite(t), t, 0.0)

    hit_body = np.stack([ox + t_safe * dx, oy + t_safe * dy, oz + t_safe * dz], axis=-1)
    nx, ny, nz = hit_body[..., 0] / a2, hit_body[..., 1] / a2, hit_body[..., 2] / b2
    normal_ref = nx[..., None] * e1 + ny[..., None] * e2 + nz[..., None] * pole
    norm = np.linalg.norm(normal_ref, axis=-1, keepdims=True)
    normal_ref = normal_ref / np.where(norm == 0.0, np.nan, norm)
    return t, normal_ref


def rotation_between_vectors(u, v) -> np.ndarray:
    """The rotation matrix R with R @ u == v, for unit vectors u, v.

    Standard axis/angle (Rodrigues) construction: rotate by the angle
    between u and v about their cross product. Used by the pose sweep
    (turn 27) to build a camera-relative frame from spherical coordinates
    around a fixed pole+sun pair.

    Degenerate at u ~= v (returns the identity) and u ~= -v (the rotation
    is genuinely underdetermined there -- any 180-degree rotation about a
    vector perpendicular to u satisfies R @ u == v; one such vector is
    picked arbitrarily rather than left to a near-zero-magnitude cross
    product).
    """
    u = np.asarray(u, dtype=float)
    u = u / np.linalg.norm(u)
    v = np.asarray(v, dtype=float)
    v = v / np.linalg.norm(v)

    axis = np.cross(u, v)
    s = np.linalg.norm(axis)
    c = float(np.dot(u, v))

    if s < 1e-9:
        if c > 0.0:
            return np.eye(3)
        # u ~= -v: any unit vector perpendicular to u, rotated 180 degrees.
        seed = np.array([1.0, 0.0, 0.0])
        if abs(np.dot(seed, u)) > 0.9:
            seed = np.array([0.0, 1.0, 0.0])
        perp = np.cross(u, seed)
        perp = perp / np.linalg.norm(perp)
        K = np.array([[0, -perp[2], perp[1]], [perp[2], 0, -perp[0]], [-perp[1], perp[0], 0]])
        return np.eye(3) + 2.0 * (K @ K)  # Rodrigues at angle=180: I + 0 + 2*K@K

    axis = axis / s
    K = np.array([[0, -axis[2], axis[1]], [axis[2], 0, -axis[0]], [-axis[1], axis[0], 0]])
    return np.eye(3) + s * K + (1.0 - c) * (K @ K)
