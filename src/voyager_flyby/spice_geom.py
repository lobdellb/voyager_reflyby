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
    ray_dir_ref: np.ndarray, saturn_pos_km, pole_j2000
) -> np.ndarray:
    """Distance from the spacecraft to where a ray crosses Saturn's ring plane.

    `ray_dir_ref` is a unit direction (or a `(..., 3)` array of them) in the
    reference frame, e.g. from `unproject_pixel`. The ring plane is Saturn's
    equatorial plane: point `saturn_pos_km`, normal `pole_j2000`. The ray
    origin is the spacecraft, i.e. (0, 0, 0) in this project's
    spacecraft-relative convention (`state_json`'s vectors are already
    spacecraft-relative -- `notebook_helpers.render_overlay` uses them
    directly with `project_to_pixel` on that same assumption).

    A ray nearly parallel to the ring plane (near the ring-plane crossing,
    the hazard this project already flags elsewhere) has a near-zero
    denominator; returned as `inf` rather than a huge or sign-flipped
    garbage value, so a caller's distance comparison degrades to "occluded"
    (the conservative choice) instead of silently misbehaving. A crossing
    behind the spacecraft (t <= 0) is also reported as `inf` -- not a ring
    plane crossing this ray can see.
    """
    pole = np.asarray(pole_j2000, dtype=float)
    ray = np.asarray(ray_dir_ref, dtype=float)
    denom = np.tensordot(ray, pole, axes=([-1], [0]))
    safe_denom = np.where(np.abs(denom) < 1e-9, np.nan, denom)
    t = np.tensordot(np.asarray(saturn_pos_km, dtype=float), pole, axes=([-1], [0])) / safe_denom
    return np.where(np.isfinite(t) & (t > 0), t, np.inf)
