"""The frame list, the geometry, and the image view that keypoints are detected on.

Geometry (written out in `turns/37/plan.md`). With zoom `z`, rotation `R` and base
centre `c0`, a source pixel `p` lands at canvas offset

    w = R (p - c) z,  where c = c0 + x / z  (x is a register-style canvas delta)
      = R (p - c0) z - y,  where y = R x

so if `v = (p - c0) z` is a keypoint's position in the frame's zoom-only view, the
same scene point in two frames lines up when `y_j - y_i = R_j v_j - R_i v_i`. That
right-hand side is the measured shift `d_ij`; `y` is what the solve finds.
"""

from __future__ import annotations

import math
import pickle
import sqlite3
from dataclasses import dataclass

import cv2
import numpy as np

from orb_trial import config
from voyager_flyby import db as _db  # noqa: F401 -- importing registers the TIMESTAMP converter
from voyager_flyby import placement


def connect_pipeline_readonly() -> sqlite3.Connection:
    """The pipeline database, opened so that writing is impossible."""
    conn = sqlite3.connect(
        f"file:{config.PIPELINE_DB}?mode=ro",
        uri=True,
        detect_types=sqlite3.PARSE_DECLTYPES | sqlite3.PARSE_COLNAMES,
    )
    conn.row_factory = sqlite3.Row
    return conn


@dataclass(frozen=True)
class Frame:
    """One film frame and each layer of its existing placement."""

    index: int
    product_id: str
    image_time: str
    camera: str  # "NAC" or "WAC"
    filter_name: str
    base: placement.Transform
    register_delta: tuple[float, float] | None  # (row, col), canvas px at base zoom
    pin: placement.Pin | None
    cog: tuple[float, float] | None  # (row, col), source px


def load_frames(limit: int | None = None) -> list[Frame]:
    """The film's frames in film order, via the pipeline's own `FrameSequence`."""
    conn = connect_pipeline_readonly()
    # the pre-turn-40 film's layers: the trial compares against `register`
    seq = placement.FrameSequence.load(conn, limit=limit, source="register")
    meta = {
        r["product_id"]: r
        for r in conn.execute(
            "SELECT product_id, image_time, instrument_name, filter_name FROM image_metadata"
        )
    }
    cogs = {
        r["product_id"]: (r["cog_row"], r["cog_col"])
        for r in conn.execute("SELECT product_id, cog_row, cog_col FROM image_cog")
        if r["cog_row"] is not None
    }
    frames = []
    for i, pid in enumerate(seq):
        base = seq.transform(pid, upto="base")
        if base is None:
            raise ValueError(f"{pid} has no base geometry")
        base = base._replace(rotation_deg=base.rotation_deg or 0.0)
        m = meta[pid]
        frames.append(
            Frame(
                index=i,
                product_id=pid,
                image_time=str(m["image_time"]),
                camera="NAC" if "NARROW" in m["instrument_name"] else "WAC",
                filter_name=m["filter_name"],
                base=base,
                register_delta=seq.position_delta(pid),
                pin=seq.pin(pid),
                cog=cogs.get(pid),
            )
        )
    conn.close()
    return frames


def load_image(product_id: str) -> np.ndarray:
    with open(config.IMAGES_DIR / f"{product_id}.pkl", "rb") as f:
        return pickle.load(f).astype(np.float32)


def valid_mask(image: np.ndarray) -> np.ndarray:
    """Scene pixels: not GEOMA's exact-zero padding, not a dropout below the pedestal."""
    return (image != 0.0) & (image > config.PEDESTAL_FLOOR_DN)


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
    """Sub-floor pixels in runs along a row of at least DROPOUT_MIN_RUN_PX."""
    low = ((image <= config.PEDESTAL_FLOOR_DN) & (image != 0.0)).astype(np.uint8)
    kernel = np.ones((1, config.DROPOUT_MIN_RUN_PX), np.uint8)
    return cv2.morphologyEx(low, cv2.MORPH_OPEN, kernel) > 0


def stretch_to_uint8(image: np.ndarray, valid: np.ndarray) -> np.ndarray:
    """A square-root stretch between robust percentiles. Only for finding keypoints."""
    pixels = image[valid] if valid.any() else image
    lo, hi = np.percentile(pixels, config.STRETCH_PERCENTILES)
    scaled = np.clip((image - lo) / max(float(hi - lo), 1e-6), 0.0, 1.0)
    return (np.sqrt(scaled) * 255.0).astype(np.uint8)


@dataclass(frozen=True)
class View:
    """A frame resampled to canvas scale, unrotated, centred on its base centre.

    A view pixel `(row, col)` is the zoom-only position `v = (row + origin_row,
    col + origin_col)`.
    """

    image: np.ndarray  # uint8
    mask: np.ndarray  # uint8; 255 where keypoints may be detected
    origin_row: int
    origin_col: int


def build_view(image: np.ndarray, base: placement.Transform) -> View:
    """Resample so one view pixel is one canvas pixel, keeping only what can be rendered."""
    z, _, c_row, c_col = base
    h, w = image.shape
    reach = config.VIEW_REACH_PX
    r0 = int(math.floor(max((0 - c_row) * z, -reach)))
    r1 = int(math.ceil(min((h - 1 - c_row) * z, reach)))
    c0 = int(math.floor(max((0 - c_col) * z, -reach)))
    c1 = int(math.ceil(min((w - 1 - c_col) * z, reach)))
    size = (max(c1 - c0 + 1, 1), max(r1 - r0 + 1, 1))  # (width, height), as cv2 wants it
    m = np.array([[z, 0.0, -c_col * z - c0], [0.0, z, -c_row * z - r0]], dtype=np.float64)

    if config.PREP == "denoise":
        excluded = border_padding(image) | dropouts(image)
        valid = ~excluded & (image > config.PEDESTAL_FLOOR_DN)  # what the stretch is measured on
        # clamp first: one -32767 dropout pixel would otherwise blur into a dark blob
        clamped = np.maximum(image, np.float32(config.PEDESTAL_FLOOR_DN))
        blurred = cv2.GaussianBlur(clamped, (0, 0), config.DENOISE_SIGMA_SOURCE_PX)
        stretched = stretch_to_uint8(blurred, valid)
        allowed = ~excluded  # lone sub-floor noise pixels do not shut out their surroundings
    else:
        valid = valid_mask(image)
        stretched = stretch_to_uint8(image, valid)
        allowed = valid
    k = 2 * config.EDGE_ERODE_SOURCE_PX + 1
    eroded = cv2.erode(allowed.astype(np.uint8) * 255, np.ones((k, k), np.uint8))
    return View(
        image=cv2.warpAffine(stretched, m, size, flags=cv2.INTER_LINEAR),
        mask=cv2.warpAffine(eroded, m, size, flags=cv2.INTER_NEAREST),
        origin_row=r0,
        origin_col=c0,
    )


def rotation_matrix(rotation_deg: float) -> np.ndarray:
    """`R` for (row, col) vectors, matching `export.place_on_canvas`'s rotation."""
    th = math.radians(rotation_deg)
    cos_t, sin_t = math.cos(th), math.sin(th)
    # place_on_canvas maps canvas offset (u=col, v=row) to source by
    #   dcol = cos u - sin v,  drow = sin u + cos v
    # and R is the inverse of that, here written on (row, col):
    return np.array([[cos_t, -sin_t], [sin_t, cos_t]])


def to_rotated(v_rc: np.ndarray, rotation_deg: float) -> np.ndarray:
    """Zoom-only offsets -> rotated canvas offsets (`w = R v`). Shape (..., 2) of (row, col)."""
    return v_rc @ rotation_matrix(rotation_deg).T


def from_rotated(w_rc: np.ndarray, rotation_deg: float) -> np.ndarray:
    """The inverse of `to_rotated`."""
    return w_rc @ rotation_matrix(rotation_deg)


def x_from_center(center_rc: tuple[float, float], base: placement.Transform) -> np.ndarray:
    """The register-style delta that would put `center_rc` at the canvas centre."""
    return np.array(
        [(center_rc[0] - base.center_row) * base.zoom, (center_rc[1] - base.center_col) * base.zoom]
    )


def center_from_x(x_rc: np.ndarray, base: placement.Transform) -> tuple[float, float]:
    """The inverse of `x_from_center`; the same formula as `placement.compose`."""
    z = max(base.zoom, 1e-6)
    return base.center_row + float(x_rc[0]) / z, base.center_col + float(x_rc[1]) / z
