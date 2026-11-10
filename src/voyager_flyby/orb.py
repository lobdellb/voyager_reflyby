"""ORB keypoints, blemishes, matches and shifts (turn 40). Pure: numpy, OpenCV, no DB.

Moved from the turn 37-39 trials (`src/orb_trial/`, `src/frame_checks/`) with the
blurred preparation of KI-63, which is the only one kept.

Geometry. With zoom `z`, rotation `R` and base centre `c0`, a source pixel `p` sits
at `v = (p - c0) z` in the frame's zoom-only view. Two frames line up when their
canvas positions `y` (rotated canvas px, `y = R x` for a register-style canvas
delta `x`) satisfy `y_j - y_i = R_j v_j - R_i v_i`; the right-hand side, voted on
over a pair's matches, is the pair's measured shift.

Rotation convention for the similarity fit: `v_j = s R(theta) v_i + t`. When the
schedule is right, `theta = rot_i - rot_j`.
"""

from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass

import cv2
import numpy as np
from scipy.ndimage import median_filter

from voyager_flyby import config
from voyager_flyby.placement import Transform

MIN_ZOOM = 1e-6
DESCRIPTOR_BYTES = 32


# --------------------------------------------------------------------------
# arrays in binary columns
# --------------------------------------------------------------------------


def to_blob(a: np.ndarray, dtype) -> bytes:
    """An array's raw little-endian bytes, in the column's fixed type."""
    return np.ascontiguousarray(a, dtype=np.dtype(dtype).newbyteorder("<")).tobytes()


def from_blob(blob: bytes | None, dtype, width: int = 1) -> np.ndarray:
    """The inverse of `to_blob`: shape (n,) or (n, width)."""
    a = np.frombuffer(blob or b"", dtype=np.dtype(dtype).newbyteorder("<")).astype(dtype)
    return a.reshape(-1, width) if width > 1 else a


def digest(*parts) -> str:
    """A short content hash over strings and bytes."""
    h = hashlib.sha1()
    for p in parts:
        h.update(p if isinstance(p, bytes) else str(p).encode())
        h.update(b"\x00")
    return h.hexdigest()[:20]


# --------------------------------------------------------------------------
# the view keypoints are found on
# --------------------------------------------------------------------------


def border_padding(image: np.ndarray) -> np.ndarray:
    """Exact zeros joined (4-connected) to the frame's border: GEOMA's padding.

    A clear-filter sky sits near 0 DN, so 4-8% of its pixels are exactly 0. Those are
    scattered, not joined to the border, and are scene.
    """
    zero = (image == 0.0).astype(np.uint8)
    _, labels = cv2.connectedComponents(zero, connectivity=4)
    edge = np.unique(np.concatenate([labels[0], labels[-1], labels[:, 0], labels[:, -1]]))
    edge = edge[edge != 0]
    return np.isin(labels, edge) & (zero > 0)


def dropouts(image: np.ndarray) -> np.ndarray:
    """Sub-floor pixels in runs along a row of at least ORB_DROPOUT_MIN_RUN_PX."""
    low = ((image <= config.NORMALIZE_PEDESTAL_FLOOR_DN) & (image != 0.0)).astype(np.uint8)
    kernel = np.ones((1, config.ORB_DROPOUT_MIN_RUN_PX), np.uint8)
    return cv2.morphologyEx(low, cv2.MORPH_OPEN, kernel) > 0


def stretch_to_uint8(image: np.ndarray, valid: np.ndarray) -> np.ndarray:
    """A square-root stretch between robust percentiles of `valid` pixels."""
    pixels = image[valid] if valid.any() else image
    lo, hi = np.percentile(pixels, config.ORB_STRETCH_PERCENTILES)
    scaled = np.clip((image - lo) / max(float(hi - lo), 1e-6), 0.0, 1.0)
    return (np.sqrt(scaled) * 255.0).astype(np.uint8)


@dataclass(frozen=True)
class View:
    """A frame resampled to canvas scale, unrotated, centred on its base centre.

    A view pixel `(row, col)` is the zoom-only position `v = (row + origin_row,
    col + origin_col)`.
    """

    image: np.ndarray  # uint8
    mask: np.ndarray  # uint8; 255 where keypoints may be found
    origin_row: int
    origin_col: int


def build_view(image: np.ndarray, base: Transform) -> View:
    """Blur, stretch and resample so one view pixel is one canvas pixel.

    Padding is only zeros joined to the border, dropouts only runs of sub-floor
    pixels; the image is clamped to the floor before the blur, so one -32767
    dropout pixel cannot blur into a dark blob.
    """
    image = image.astype(np.float32, copy=False)
    z, _, c_row, c_col = base
    h, w = image.shape
    reach = config.ORB_VIEW_REACH_PX
    r0 = int(math.floor(max((0 - c_row) * z, -reach)))
    r1 = int(math.ceil(min((h - 1 - c_row) * z, reach)))
    c0 = int(math.floor(max((0 - c_col) * z, -reach)))
    c1 = int(math.ceil(min((w - 1 - c_col) * z, reach)))
    size = (max(c1 - c0 + 1, 1), max(r1 - r0 + 1, 1))  # (width, height), as cv2 wants it
    m = np.array([[z, 0.0, -c_col * z - c0], [0.0, z, -c_row * z - r0]], dtype=np.float64)

    floor = np.float32(config.NORMALIZE_PEDESTAL_FLOOR_DN)
    excluded = border_padding(image) | dropouts(image)
    valid = ~excluded & (image > floor)  # what the stretch is measured on
    blurred = cv2.GaussianBlur(np.maximum(image, floor), (0, 0), config.ORB_BLUR_SIGMA_SOURCE_PX)
    stretched = stretch_to_uint8(blurred, valid)
    k = 2 * config.ORB_EDGE_ERODE_SOURCE_PX + 1
    # lone sub-floor noise pixels do not shut out their surroundings, so only
    # padding and dropouts are eroded around
    eroded = cv2.erode((~excluded).astype(np.uint8) * 255, np.ones((k, k), np.uint8))
    return View(
        image=cv2.warpAffine(stretched, m, size, flags=cv2.INTER_LINEAR),
        mask=cv2.warpAffine(eroded, m, size, flags=cv2.INTER_NEAREST),
        origin_row=r0,
        origin_col=c0,
    )


@dataclass(frozen=True)
class Keypoints:
    source_rc: np.ndarray  # (n, 2) float32, source px (row, col)
    response: np.ndarray  # (n,) float32
    octave: np.ndarray  # (n,) int16
    descriptors: np.ndarray  # (n, 32) uint8

    def __len__(self) -> int:
        return len(self.source_rc)

    def digest(self) -> str:
        return digest(
            to_blob(self.source_rc, np.float32), to_blob(self.descriptors, np.uint8), len(self)
        )

    def subset(self, keep: np.ndarray) -> Keypoints:
        return Keypoints(
            self.source_rc[keep], self.response[keep], self.octave[keep], self.descriptors[keep]
        )


def empty_keypoints() -> Keypoints:
    return Keypoints(
        np.zeros((0, 2), np.float32),
        np.zeros(0, np.float32),
        np.zeros(0, np.int16),
        np.zeros((0, DESCRIPTOR_BYTES), np.uint8),
    )


def detect(view: View, base: Transform) -> Keypoints:
    """The strongest ORB_MAX_FEATURES keypoints of a view, with their source pixels."""
    detector = cv2.ORB_create(
        nfeatures=config.ORB_MAX_FEATURES, fastThreshold=config.ORB_FAST_THRESHOLD
    )
    found = detector.detect(view.image, view.mask)
    if len(found) > config.ORB_MAX_FEATURES:
        found = sorted(found, key=lambda k: -k.response)[: config.ORB_MAX_FEATURES]
    found, descriptors = detector.compute(view.image, found)
    if not found or descriptors is None:
        return empty_keypoints()
    xy = np.array([k.pt for k in found], dtype=np.float64)
    v_rc = np.stack([xy[:, 1] + view.origin_row, xy[:, 0] + view.origin_col], axis=1)
    z = max(base.zoom, MIN_ZOOM)
    source_rc = v_rc / z + np.array([base.center_row, base.center_col])
    return Keypoints(
        source_rc.astype(np.float32),
        np.array([k.response for k in found], dtype=np.float32),
        np.array([k.octave & 0xFF for k in found], dtype=np.int16),
        descriptors.astype(np.uint8),
    )


def view_positions(source_rc: np.ndarray, base: Transform) -> np.ndarray:
    """Zoom-only view positions `v = (p - c0) z` of source pixels, float64."""
    c0 = np.array([base.center_row, base.center_col])
    return (source_rc.astype(np.float64) - c0) * base.zoom


# --------------------------------------------------------------------------
# blemishes
# --------------------------------------------------------------------------


def n_bins() -> int:
    return config.EXPORT_SOURCE_SIZE // config.ORB_BLEMISH_BIN_PX + 2


def bin_indices(source_rc: np.ndarray) -> np.ndarray:
    """The (row, col) bin of each source position, clipped into the map."""
    return np.clip((source_rc / config.ORB_BLEMISH_BIN_PX).astype(int), 0, n_bins() - 1)


def count_map(per_frame_source_rc) -> np.ndarray:
    """How many frames had at least one keypoint in each bin."""
    counts = np.zeros((n_bins(), n_bins()), dtype=np.int32)
    for source_rc in per_frame_source_rc:
        if len(source_rc):
            b = bin_indices(source_rc)
            hit = np.zeros(counts.shape, dtype=bool)
            hit[b[:, 0], b[:, 1]] = True
            counts += hit
    return counts


def flag_bins(counts: np.ndarray, n_frames: int) -> np.ndarray:
    """Bins that are both common and a sharp spike over their neighbourhood's median.

    Relative to the neighbourhood, not an absolute share of frames: Saturn sits in
    much the same part of the frame all mission, and an absolute threshold flags it.
    """
    local = median_filter(counts, size=config.ORB_BLEMISH_NEIGHBOURHOOD_BINS, mode="nearest")
    common = counts >= max(3, config.ORB_BLEMISH_MIN_FRAME_FRACTION * n_frames)
    return common & (counts >= config.ORB_BLEMISH_OVER_NEIGHBOURHOOD * np.maximum(local, 1))


def is_blemished(source_rc: np.ndarray, flagged: np.ndarray) -> np.ndarray:
    if not len(source_rc):
        return np.zeros(0, dtype=bool)
    b = bin_indices(source_rc)
    return flagged[b[:, 0], b[:, 1]]


# --------------------------------------------------------------------------
# matching and the two measurements of a pair
# --------------------------------------------------------------------------


def match_descriptors(da: np.ndarray, db: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(index in a, index in b, distance) of the ratio-test matches, the closest
    ORB_MAX_MATCHES by distance, closest first."""
    if len(da) < 2 or len(db) < 2:
        empty = np.zeros(0, dtype=np.int64)
        return empty, empty, np.zeros(0, dtype=np.uint16)
    out = []
    for pair in cv2.BFMatcher(cv2.NORM_HAMMING).knnMatch(da, db, k=2):
        if len(pair) == 2 and pair[0].distance < config.ORB_RATIO * pair[1].distance:
            out.append((pair[0].queryIdx, pair[0].trainIdx, pair[0].distance))
    out = sorted(out, key=lambda m: m[2])[: config.ORB_MAX_MATCHES]
    if not out:
        empty = np.zeros(0, dtype=np.int64)
        return empty, empty, np.zeros(0, dtype=np.uint16)
    a = np.array(out)
    return a[:, 0].astype(np.int64), a[:, 1].astype(np.int64), a[:, 2].astype(np.uint16)


def wrap_deg(angle):
    return (angle + 180.0) % 360.0 - 180.0


@dataclass(frozen=True)
class Fit:
    inliers: int
    rot_deg: float  # theta in `v_j = s R(theta) v_i + t`
    scale: float
    spread_px: float


def fit_similarity(v_a: np.ndarray, v_b: np.ndarray) -> Fit:
    """RANSAC rotation + scale + shift, which does not assume the scheduled rotation."""
    nan = float("nan")
    if len(v_a) < 3:
        return Fit(0, nan, nan, nan)
    cv2.setRNGSeed(config.ORB_FIT_SEED)
    m, mask = cv2.estimateAffinePartial2D(  # OpenCV works in (x, y) = (col, row)
        v_a[:, ::-1].astype(np.float32),
        v_b[:, ::-1].astype(np.float32),
        method=cv2.RANSAC,
        ransacReprojThreshold=config.ORB_FIT_RANSAC_TOL_PX,
        maxIters=config.ORB_FIT_RANSAC_ROUNDS,
        confidence=0.999,
        refineIters=10,
    )
    if m is None:
        return Fit(0, nan, nan, nan)
    keep = mask.ravel().astype(bool)
    # x' = a x - b y, y' = b x + a y is, on (row, col), [[a, b], [-b, a]]: rotation_matrix(-phi)
    theta = -math.degrees(math.atan2(m[1, 0], m[0, 0]))
    scale = float(np.hypot(m[0, 0], m[1, 0]))
    spread = float(np.sqrt(v_a[keep].var(axis=0).sum()))
    return Fit(int(keep.sum()), theta, scale, spread)


def rotation_error(theta: float, rot_i: float, rot_j: float) -> float:
    """Measured minus scheduled relative rotation: `delta_i - delta_j`, where `delta`
    is what has to be added to a frame's scheduled rotation to make it right."""
    return float(wrap_deg(theta - (rot_i - rot_j)))


def rotation_matrix(rotation_deg: float) -> np.ndarray:
    """`R` for (row, col) vectors, matching `export.place_on_canvas`'s rotation."""
    th = math.radians(rotation_deg)
    cos_t, sin_t = math.cos(th), math.sin(th)
    return np.array([[cos_t, -sin_t], [sin_t, cos_t]])


def to_rotated(v_rc: np.ndarray, rotation_deg: float) -> np.ndarray:
    """Zoom-only offsets -> rotated canvas offsets (`w = R v`), shape (..., 2)."""
    return v_rc @ rotation_matrix(rotation_deg).T


def from_rotated(w_rc: np.ndarray, rotation_deg: float) -> np.ndarray:
    """The inverse of `to_rotated`."""
    return w_rc @ rotation_matrix(rotation_deg)


def vote(shifts: np.ndarray, tol: float) -> np.ndarray:
    """The largest group of shifts within `tol` of one member, tightened once
    around that group's mean. Deterministic, unlike RANSAC."""
    if not len(shifts):
        return np.zeros(0, dtype=bool)
    distances = np.linalg.norm(shifts[:, None, :] - shifts[None, :, :], axis=2)
    best = int(np.argmax((distances < tol).sum(axis=1)))
    center = shifts[distances[best] < tol].mean(axis=0)
    return np.linalg.norm(shifts - center, axis=1) < tol


def vote_tolerance(zoom_i: float, zoom_j: float) -> float:
    return max(config.ALIGN_VOTE_TOL_PX, config.ALIGN_VOTE_TOL_PER_ZOOM * max(zoom_i, zoom_j))


@dataclass(frozen=True)
class Shift:
    n_inliers: int
    n_runner_up: int
    d: np.ndarray | None  # (2,) rotated canvas px, y_j - y_i


def measure_shift(
    v_i: np.ndarray, v_j: np.ndarray, rot_i: float, rot_j: float, tol: float
) -> Shift:
    """One shift for a pair's matches under rotations `rot_i`, `rot_j`, and the
    size of the largest disagreeing group (well away from it) for comparison."""
    if not len(v_i):
        return Shift(0, 0, None)
    shifts = to_rotated(v_j, rot_j) - to_rotated(v_i, rot_i)
    inliers = vote(shifts, tol)
    if not inliers.any():
        return Shift(0, 0, None)
    d = shifts[inliers].mean(axis=0)
    far = np.linalg.norm(shifts - d, axis=1) > 4 * tol
    runner = int(vote(shifts[far], tol).sum()) if far.any() else 0
    return Shift(int(inliers.sum()), runner, d)
