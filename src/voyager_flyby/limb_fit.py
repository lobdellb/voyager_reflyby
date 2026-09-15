"""Finding Saturn's true centre directly from the image, not by correlation.

Pure numpy: no DB, no PIL, no SPICE calls -- same shape as `register`,
`spice_geom`, `scale_schedule` (turn 22, `turns/22/brief.md`).

Where this differs from `register`: that module measures how far one frame's
*content* sits from the previous frame's, which fails exactly when the subject
overflows the search window -- the truncated, near-closest-approach regime
`KI-32`/`KI-35` describe. This module instead fits Saturn's limb (the
disk/sky edge -- the highest-contrast feature in these images by a wide
margin) against the shape SPICE already predicts, solving only for the
*centre*. A partial arc is enough: unlike frame-to-frame correlation, this
does not need the whole shape to be visible, only enough of an arc to
constrain two numbers.

Deliberately not a general ellipse fit. A prior attempt at this (history not
visible from this repository) had too many free parameters and did not go
well; fixing shape and rotation from SPICE and solving for centre alone is a
2-parameter fit, not a 5-parameter one. `observed_rotation_deg` below is a
diagnostic, not a correction -- see `KI-36`, which is the reason this
distinction exists at all.

The key move is an affine change of coordinates that turns "fit an ellipse of
known shape and rotation" into "fit a circle of known radius 1": see
`_to_unit_circle_space` for the derivation. That is what lets the centre fit
be a simple, robust, always-converging iteration instead of a general
nonlinear solve.
"""

import math
from typing import NamedTuple

import numpy as np


class Detection(NamedTuple):
    """One candidate limb point, in source-pixel (row, col), plus how sure
    the edge search was that it found a real step and not noise."""

    row: float
    col: float
    confidence: float


class LimbFit(NamedTuple):
    """The centre-only fit result for one frame."""

    status: str  # "fit" or "insufficient_arc"
    fitted_row: float
    fitted_col: float
    n_used: int
    n_rejected: int
    arc_coverage_deg: float
    residual_px: float
    used_detections: list  # the surviving (non-rejected) Detection objects,
    # for a caller (e.g. observed_rotation_deg, or a diagnostic plot) that
    # wants exactly the points the fit itself trusted, not the raw input list


MIN_POINTS_FOR_FIT = 8  # below this a "fit" is noise, not a measurement
MIN_ARC_COVERAGE_DEG = 20.0  # below this the 2 DOF are not well constrained
REJECT_RESIDUAL_FACTOR = 4.0  # relative to the *median* residual, not absolute


def _pole_basis(pole_pa_deg: float) -> tuple[np.ndarray, np.ndarray]:
    """The (major, minor)-axis unit vectors, in (col, row), for a projected
    oblate limb -- exactly `notebook_helpers.limb_ellipse_points`'s
    convention, reused rather than re-derived (a second rotation-sign bug is
    not worth risking for a one-line reuse; the first one is `KI-31`).

    `pole_pa_deg` is measured counter-clockwise from image-right with row
    increasing downward, so the pole direction in (col, row) is (cos, -sin).
    """
    theta = math.radians(pole_pa_deg)
    ux, uy = math.cos(theta), -math.sin(theta)
    m1 = np.array([-uy, ux])  # equatorial (major-axis) direction
    m2 = np.array([ux, uy])  # polar (minor-axis) direction
    return m1, m2


def predicted_boundary_points(
    center_row: float, center_col: float, a: float, b: float, pole_pa_deg: float, n: int
) -> np.ndarray:
    """`n` points on the SPICE-predicted limb, evenly spaced in angle, as an
    `(n, 2)` array of (row, col). Same parametrization as
    `notebook_helpers.limb_ellipse_points`, returned in this module's (row,
    col) order rather than that one's (col, row).
    """
    m1, m2 = _pole_basis(pole_pa_deg)
    t = np.linspace(0.0, 2.0 * np.pi, n, endpoint=False)
    major = a * np.cos(t)[:, None] * m1
    minor = b * np.sin(t)[:, None] * m2
    offsets = major + minor  # (n, 2) in (dcol, drow)
    return np.stack([center_row + offsets[:, 1], center_col + offsets[:, 0]], axis=1)


def _bilinear_sample(image: np.ndarray, rows: np.ndarray, cols: np.ndarray) -> np.ndarray:
    """Bilinear interpolation at fractional (row, col), `nan` outside the array.

    Not `PIL`'s resampler: this samples along arbitrary 1D lines, not a
    resize, and needs an explicit out-of-bounds value to mark truncation.
    """
    h, w = image.shape
    valid = (rows >= 0) & (rows <= h - 1) & (cols >= 0) & (cols <= w - 1)
    r = np.clip(rows, 0, h - 1 - 1e-6)
    c = np.clip(cols, 0, w - 1 - 1e-6)
    r0, c0 = np.floor(r).astype(int), np.floor(c).astype(int)
    fr, fc = r - r0, c - c0
    v00 = image[r0, c0]
    v01 = image[r0, c0 + 1]
    v10 = image[r0 + 1, c0]
    v11 = image[r0 + 1, c0 + 1]
    out = v00 * (1 - fr) * (1 - fc) + v01 * (1 - fr) * fc + v10 * fr * (1 - fc) + v11 * fr * fc
    return np.where(valid, out, np.nan)


def detect_edge_points(
    image: np.ndarray,
    center_row: float,
    center_col: float,
    a: float,
    b: float,
    pole_pa_deg: float,
    n_angles: int = 180,
    search_px: float = 40.0,
    n_samples: int = 81,
) -> list[Detection]:
    """One candidate edge point per angle, found by scanning across the
    SPICE-predicted boundary rather than thresholding the whole frame.

    Bounded and structured (`n_angles` candidates, never a noisy 2D edge
    mask), and truncation is handled for free: an angle whose search window
    falls outside the array contributes nothing, so a Saturn overflowing
    three of four canvas edges still leaves the fourth's angles fully usable.
    """
    boundary = predicted_boundary_points(center_row, center_col, a, b, pole_pa_deg, n_angles)
    center = np.array([center_row, center_col])
    directions = boundary - center
    norms = np.hypot(directions[:, 0], directions[:, 1])
    norms = np.where(norms > 1e-9, norms, 1.0)
    directions = directions / norms[:, None]

    s = np.linspace(-search_px, search_px, n_samples)
    detections = []
    for point, direction in zip(boundary, directions, strict=True):
        rows = point[0] + s * direction[0]
        cols = point[1] + s * direction[1]
        profile = _bilinear_sample(image, rows, cols)
        if np.isnan(profile).any():
            continue  # this angle's window runs off the array -- truncated
        grad = np.abs(np.diff(profile))
        peak = int(np.argmax(grad))
        noise = float(np.median(np.abs(grad - np.median(grad)))) * 1.4826 + 1e-9
        confidence = float(grad[peak]) / noise
        if confidence < 3.0:
            continue  # no real step found along this ray
        # sub-pixel edge location: midpoint of the steepest sample pair
        edge_s = 0.5 * (s[peak] + s[peak + 1])
        detections.append(
            Detection(
                row=float(point[0] + edge_s * direction[0]),
                col=float(point[1] + edge_s * direction[1]),
                confidence=confidence,
            )
        )
    return detections


def _to_unit_circle_space(
    points_rc: np.ndarray, a: float, b: float, m1: np.ndarray, m2: np.ndarray
) -> np.ndarray:
    """The affine map under which the true ellipse becomes a unit circle.

    `M1`, `M2` are orthonormal, so any point `P` (as (col, row)) decomposes as
    `P = dot(P,M1)*M1 + dot(P,M2)*M2`. A point on the true ellipse (unknown
    centre `C`) satisfies `(dot(P-C,M1)/a)**2 + (dot(P-C,M2)/b)**2 = 1`, which
    -- because the dot product is linear -- is exactly `|u(P) - u(C)| = 1`
    for `u(P) = (dot(P,M1)/a, dot(P,M2)/b)`: a unit circle centred at `u(C)`.
    That turns "fit a known ellipse" into "fit a known-radius circle", which
    never confuses getting the radius right with getting the centre right.
    """
    points_cr = points_rc[:, ::-1]  # (row, col) -> (col, row)
    u1 = points_cr @ m1 / a
    u2 = points_cr @ m2 / b
    return np.stack([u1, u2], axis=1)


def _from_unit_circle_space(
    u: np.ndarray, a: float, b: float, m1: np.ndarray, m2: np.ndarray
) -> tuple[float, float]:
    col, row = u[0] * a * m1 + u[1] * b * m2
    return float(row), float(col)


def fit_center(
    detections: list[Detection],
    predicted_row: float,
    predicted_col: float,
    a: float,
    b: float,
    pole_pa_deg: float,
    max_iter: int = 50,
    tol: float = 1e-4,
) -> LimbFit:
    """The centre-only fit: robust, iterative, in unit-circle space.

    Starts from the SPICE-predicted centre and refines it -- this is a
    correction, not a blind search, not a general nonlinear solve. The update
    `center = mean(point_i - unit_direction_i(center))` is the exact
    stationary-point condition of the known-radius orthogonal circle fit
    (minimizing `sum((dist_i - 1)**2)`; differentiate and set to zero).

    **This must be a mean, not a median.** A median was tried first for
    robustness "for free" without a separate RANSAC pass, and it is correct
    for a *full* arc -- the candidate points are symmetric around the true
    centre, so mean and median agree. On a *partial* arc (exactly the
    truncated-frame case this turn exists for) they diverge: the candidates
    are no longer symmetric, the median settles on a systematically biased
    fixed point, and it is a genuine bias, not slow convergence -- verified
    directly by transforming the converged answer back into unit-circle space
    and checking it against the points' actual distance-1 constraint (residuals
    of several percent, not the ~0 a correct centre gives). Robustness against
    outliers (rings, cosmic rays) is handled by the separate residual-based
    rejection step below instead, which runs every iteration and does not
    depend on the update rule being median.

    Convergence is geometric but not fast when the starting point is a
    sizeable fraction of the radius away -- measured on a synthetic case, a
    75px offset on a ~180px radius needed ~20 iterations for sub-0.01px
    precision, not the 5 a first guess assumed. `max_iter` is a cap, not a
    target: it stops early once `center` moves by less than `tol`
    (unit-circle units, so ~`tol*a` source px), which is usually well under
    10 iterations from a real SPICE prediction.
    """
    m1, m2 = _pole_basis(pole_pa_deg)
    points = np.array([[d.row, d.col] for d in detections], dtype=float)

    if len(points) < MIN_POINTS_FOR_FIT:
        return LimbFit(
            "insufficient_arc",
            predicted_row,
            predicted_col,
            len(points),
            0,
            0.0,
            float("nan"),
            list(detections),
        )

    u = _to_unit_circle_space(points, a, b, m1, m2)
    center = np.array(
        _to_unit_circle_space(np.array([[predicted_row, predicted_col]]), a, b, m1, m2)[0]
    )

    keep = np.ones(len(u), dtype=bool)
    for _ in range(max_iter):
        if keep.sum() < MIN_POINTS_FOR_FIT:
            break  # don't let a bad iteration collapse to nothing and propagate NaNs
        active = u[keep]
        d = active - center
        dist = np.hypot(d[:, 0], d[:, 1])
        dist = np.where(dist > 1e-9, dist, 1e-9)
        candidates = active - d / dist[:, None]  # each point's implied centre
        new_center = np.mean(candidates, axis=0)  # mean, not median -- see docstring
        moved = float(np.hypot(*(new_center - center)))
        center = new_center

        # re-evaluate residuals for *all* points against the updated centre
        # (so a point rejected early can rejoin if the centre moves toward
        # it) before checking convergence, so a `break` never returns a
        # `keep` set computed against a stale centre.
        d_all = u - center
        residual = np.abs(np.hypot(d_all[:, 0], d_all[:, 1]) - 1.0)
        scale = float(np.median(residual)) + 1e-9
        keep = residual < REJECT_RESIDUAL_FACTOR * scale

        if moved < tol:
            break

    n_used = int(keep.sum())
    n_rejected = len(u) - n_used
    fitted_row, fitted_col = _from_unit_circle_space(center, a, b, m1, m2)

    used_points = points[keep]
    angles = np.degrees(np.arctan2(used_points[:, 1] - fitted_col, used_points[:, 0] - fitted_row))
    arc_coverage = _arc_coverage_deg(angles)

    d_used = u[keep] - center
    residual_norm = np.hypot(d_used[:, 0], d_used[:, 1]) - 1.0
    residual_px = float(np.sqrt(np.mean(residual_norm**2)) * math.sqrt(a * b))

    status = (
        "fit"
        if (n_used >= MIN_POINTS_FOR_FIT and arc_coverage >= MIN_ARC_COVERAGE_DEG)
        else "insufficient_arc"
    )
    used_detections = [d for d, k in zip(detections, keep, strict=True) if k]
    return LimbFit(
        status,
        fitted_row,
        fitted_col,
        n_used,
        n_rejected,
        arc_coverage,
        residual_px,
        used_detections,
    )


def _arc_coverage_deg(angles_deg: np.ndarray) -> float:
    """360 minus the largest angular gap between consecutive used points --
    a partial arc reads as low coverage, not merely as "fewer points"."""
    if len(angles_deg) == 0:
        return 0.0
    s = np.sort(angles_deg % 360.0)
    gaps = np.diff(np.concatenate([s, [s[0] + 360.0]]))
    return float(360.0 - gaps.max())


def observed_rotation_deg(
    detections: list[Detection], fitted_row: float, fitted_col: float
) -> float | None:
    """Diagnostic only (`KI-36`), not fed back into the fit -- approximate by
    construction. PCA on the used points' offsets from the fitted centre: for
    points scattered *around an ellipse's boundary* (not filling it), the
    spread is largest along the major axis and smallest along the minor
    (polar) one, so the **smallest**-eigenvalue eigenvector estimates the pole
    direction -- the same thing `pole_pos_angle_deg` names. Good enough to
    catch a gross (tens-of-degrees) orientation mismatch, not a precision
    measurement -- a real orientation fit is out of scope, per `brief.md`
    §2's centre-only decision. `None` if there isn't enough of an arc to make
    the estimate meaningful.
    """
    if len(detections) < MIN_POINTS_FOR_FIT:
        return None
    d = np.array([[det.row - fitted_row, det.col - fitted_col] for det in detections])
    cov = np.cov(d.T)
    eigvals, eigvecs = np.linalg.eigh(cov)
    pole_dir = eigvecs[:, int(np.argmin(eigvals))]  # (drow, dcol) of the minor axis
    # angle in the same convention as pole_pa_deg: ccw from image-right, row
    # increasing downward -> pole direction (col, row) = (cos, -sin) means
    # angle = atan2(-drow, dcol). Eigenvectors are sign-ambiguous (a line, not
    # a ray), so this is only meaningful modulo 180 deg -- callers comparing
    # against `pole_pos_angle_deg` must wrap the *difference*, not this value.
    return math.degrees(math.atan2(-pole_dir[0], pole_dir[1])) % 180.0
