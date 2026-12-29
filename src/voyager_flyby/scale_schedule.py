"""Scale-continuity schedule: pure maths, numpy only.

The two ISS cameras' plate scales differ by R = s_WA / s_NA = 7.4956, so
switching between them pops Saturn's apparent size by that factor. This module
schedules the **output scale** sigma (degrees per canvas pixel) continuously
across the encounter, and derives each frame's magnification from it:

    z = plate_scale / sigma          displayed diameter D = theta / sigma

Because D has no camera term, a pop at a camera change is structurally
impossible rather than something the schedule has to arrange. The familiar
no-pop condition z_WA = R * z_NA falls out automatically.

Four regimes, anchored on Saturn's true angular diameter theta:

    A  approach   NA   sigma: s_NA   -> sigma_cut     z: 1.00 -> 0.66
    B  closing    WA   sigma: cut    -> s_WA          z: 4.95 -> 1.00
    C  receding   WA   sigma: s_WA   -> sigma_cut     z: 1.00 -> 4.95
    D  departure  NA   sigma: cut    -> s_NA          z: 0.66 -> 1.00

Interpolation is geometric in **log theta**, not in time. That is load-bearing:
it makes displayed size monotonic exactly when theta grows faster than sigma
coarsens, whereas interpolating on time lets Saturn shrink while the spacecraft
is closing. See turns/5/build.md §3.5.

Deliberately free of sqlite, Pillow and spiceypy so it unit-tests with no
fixtures and runs inside pre-commit.
"""

import math
from datetime import datetime

import numpy as np

from voyager_flyby import config

REGIMES = ("A", "B", "C", "D")


def plate_scale_for(instrument_name: str) -> float:
    """Native deg/px for a camera, from the GEOMED plate scales."""
    if instrument_name == config.INSTRUMENT_NA:
        return config.PLATE_SCALE_NA
    if instrument_name == config.INSTRUMENT_WA:
        return config.PLATE_SCALE_WA
    raise ValueError(f"no plate scale for instrument {instrument_name!r}")


def sigma_anchors() -> dict[str, float]:
    """The three output-scale anchors, all derived from SCALE_Z_NA_CUT.

    start   narrow-angle native -- no rescaling at the extremes
    cut     at both camera cutovers
    closest wide-angle native at closest approach
    """
    return {
        "start": config.PLATE_SCALE_NA,
        "cut": config.PLATE_SCALE_NA / config.SCALE_Z_NA_CUT,
        "closest": config.PLATE_SCALE_WA,
    }


def regime_for(image_time: datetime) -> str:
    """Which regime an epoch falls in. Boundaries are start-inclusive."""
    if image_time < config.SCALE_REGIME_B_START:
        return "A"
    if image_time < config.SCALE_REGIME_B_END:
        return "B"
    if image_time < config.SCALE_REGIME_C_END:
        return "C"
    return "D"


def regime_endpoints(
    regime: str, theta_anchors: dict[str, float]
) -> tuple[float, float, float, float]:
    """(theta_start, theta_end, sigma_start, sigma_end) for a regime.

    `theta_anchors` carries Saturn's angular diameter at the five schedule
    epochs: 'start', 'cut1', 'closest', 'cut2', 'end'.
    """
    s = sigma_anchors()
    if regime == "A":
        return theta_anchors["start"], theta_anchors["cut1"], s["start"], s["cut"]
    if regime == "B":
        return theta_anchors["cut1"], theta_anchors["closest"], s["cut"], s["closest"]
    if regime == "C":
        return theta_anchors["closest"], theta_anchors["cut2"], s["closest"], s["cut"]
    if regime == "D":
        return theta_anchors["cut2"], theta_anchors["end"], s["cut"], s["start"]
    raise ValueError(f"unknown regime {regime!r}")


def output_scale(theta_deg: float, regime: str, theta_anchors: dict[str, float]) -> float:
    """Scheduled output scale sigma (deg per canvas px) for a frame.

    Geometric interpolation in log theta, clamped to the regime's endpoints so
    a frame slightly outside the anchor range cannot extrapolate.
    """
    th0, th1, s0, s1 = regime_endpoints(regime, theta_anchors)
    if theta_deg <= 0 or th0 <= 0 or th1 <= 0:
        raise ValueError("angular sizes must be positive")
    if math.isclose(th0, th1):
        return s1
    u = (math.log(theta_deg) - math.log(th0)) / (math.log(th1) - math.log(th0))
    u = min(1.0, max(0.0, u))
    return s0 * (s1 / s0) ** u


def zoom_for(sigma: float, plate_scale_deg_px: float) -> float:
    """Magnification applied to a source frame: z = plate_scale / sigma."""
    if sigma <= 0:
        raise ValueError("sigma must be positive")
    return plate_scale_deg_px / sigma


def displayed_diameter_px(theta_deg: float, sigma: float) -> float:
    """Saturn's on-screen diameter. Note: no camera term -- that is the point."""
    if sigma <= 0:
        raise ValueError("sigma must be positive")
    return theta_deg / sigma


def scaled_paste_offset(
    zoom: float, center_row: float, center_col: float, canvas: int | None = None
) -> tuple[int, int]:
    """Canvas (row, col) that source pixel (0, 0) lands on, after scaling.

    `center_row/col` is the source pixel that should land at the canvas centre --
    Saturn's predicted position normally, or the frame centre inside a
    degraded-pointing window. Keeping it a free point rather than "Saturn" is
    what lets the rest of the pipeline stay free of centring-mode branches.

    Scaling is conceptually applied *after* centring, about the canvas centre.
    Because the centre point is the fixed point of the scaling, scaling the
    centred canvas and scaling the source then pasting at this offset are
    algebraically identical -- see turns/5/build.md §4.
    """
    canvas = canvas if canvas is not None else config.EXPORT_CANVAS_SIZE
    half = canvas / 2.0
    return int(round(half - zoom * center_row)), int(round(half - zoom * center_col))


def crop_margin_px(zoom: float, support: int | None = None) -> int:
    """Extra source pixels to crop beyond the visible window, for the filter.

    A resampling kernel reaches `support` source pixels when magnifying and
    `support / zoom` when reducing. Cropping exactly the visible window leaves
    the kernel without neighbours at the edges, which shows up as a ring around
    the visible region -- measured at ~900 counts on a 0-3000 range before this
    margin was added.
    """
    support = support if support is not None else config.SCALE_LANCZOS_SUPPORT
    return int(math.ceil(support / min(zoom, 1.0))) + 2


def crop_window(
    zoom: float,
    center_row: float,
    center_col: float,
    canvas: int | None = None,
    source_size: int | None = None,
    margin: int | None = None,
) -> tuple[int, int, int, int]:
    """Source-pixel window (r_lo, r_hi, c_lo, c_hi) that needs resampling.

    Only canvas/zoom source pixels are ever visible, so for large zoom this is a
    small fraction of the frame. Clamped to the source bounds; may be empty when
    the centre point is far outside the frame near closest approach.
    """
    canvas = canvas if canvas is not None else config.EXPORT_CANVAS_SIZE
    source_size = source_size if source_size is not None else config.EXPORT_SOURCE_SIZE
    margin = margin if margin is not None else crop_margin_px(zoom)
    reach = (canvas / 2.0) / zoom + margin
    r_lo = max(0, int(math.floor(center_row - reach)))
    r_hi = min(source_size, int(math.ceil(center_row + reach)))
    c_lo = max(0, int(math.floor(center_col - reach)))
    c_hi = min(source_size, int(math.ceil(center_col + reach)))
    return r_lo, max(r_lo, r_hi), c_lo, max(c_lo, c_hi)


def interpolate_theta(times: np.ndarray, thetas: np.ndarray, at: float) -> float:
    """Saturn's angular diameter at an arbitrary epoch, from the frame series.

    Linear in log theta against time, between the two bracketing frames. Used to
    pin the schedule's anchors to exact epochs rather than to whichever frame
    happens to sit nearest one.
    """
    if len(times) == 0:
        raise ValueError("no frames to interpolate from")
    at = float(np.clip(at, times[0], times[-1]))
    return float(np.exp(np.interp(at, times, np.log(thetas))))


def in_degraded_window(image_time: datetime) -> bool:
    """Whether an epoch falls in a window where the pointing record is unusable.

    Start-inclusive, end-exclusive, matching the regime boundaries.
    """
    return any(lo <= image_time < hi for lo, hi in config.DEGRADED_POINTING_WINDOWS)


def centering_for(image_time: datetime, contradicted: bool = False) -> str:
    """Which point this frame is centred on, and why the prediction was refused.

    Three values, and the distinction between the two refusals is worth keeping
    rather than collapsing, because they are refused on different evidence:

    - ``'source'`` -- inside a degraded-pointing window. Decided by *time*: the
      C-kernel has a three-day hole there and hands out records from unrelated
      observations (`KI-7`).
    - ``'contradicted'`` -- decided by *this frame's pixels*. The record is
      fresh but the picture disproves it (`KI-16`, `pointing_check`).
    - ``'saturn'`` -- the prediction is used.

    Both were rendered and compared: source-centring roughly halves the
    frame-to-frame jitter through the window (114 px vs 243 px), though neither
    is watchable, because in that window nothing actually knows where Saturn is.
    Only image-based refinement fixes that.

    Source-centring is kept anyway because it makes `center_point` genuinely
    vary. That keeps the centre-point seam alive and tested -- and it is the
    seam refinement will plug into, since the renderer already consumes
    "wherever you say the centre is" without caring where it came from.
    """
    if in_degraded_window(image_time):
        return "source"
    return "contradicted" if contradicted else "saturn"


def center_point(
    image_time: datetime,
    saturn_row: float,
    saturn_col: float,
    source_size: int | None = None,
    centering: str | None = None,
) -> tuple[float, float]:
    """The source pixel that should land at the canvas centre.

    Whenever the prediction is *not* being used -- inside a degraded-pointing
    window, or on a frame whose pixels contradict it -- this is the frame
    centre. The scan platform was aimed at Saturn, so the frame centre is the
    better estimator: measured through the degraded window, Saturn sits a median
    49 px away and is inside the visible window on 100% of frames.

    The test is `!= "saturn"` rather than a list of refusal modes, so a future
    reason to distrust the pointing inherits the right behaviour instead of
    needing this function edited.
    """
    if centering is None:
        centering = centering_for(image_time)
    if centering != "saturn":
        size = source_size if source_size is not None else config.EXPORT_SOURCE_SIZE
        half = (size - 1) / 2.0
        return half, half
    return saturn_row, saturn_col


def tilt_target_for(image_time: datetime) -> float:
    """The pole position angle to hold, in degrees, for this epoch's leg.

    Two constants rather than one: Saturn is close to inverted on the way out
    (the targets are ~201 deg apart), because the spacecraft flew past and is
    looking back.
    """
    if image_time < config.TILT_SEGMENT_BOUNDARY:
        return config.TILT_INBOUND_TARGET_PA_DEG
    return config.TILT_OUTBOUND_TARGET_PA_DEG


def rotation_for(image_time: datetime, pole_pos_angle_deg: float | None, centering: str) -> float:
    """Rotation that puts Saturn's pole on its leg's target angle, in degrees.

    Holding a constant non-vertical target keeps the tilt -- which is wanted --
    while still cancelling the frame-to-frame wobble, which is not. Wrapped to
    (-180, 180] so no frame ever turns more than half a turn.

    Zero whenever the pointing is untrusted -- any `centering` other than
    `"saturn"`, so a degraded-pointing window and a pixel-contradicted frame
    both qualify -- or when there is no predicted angle. If a record is untrusted
    enough to stop centring on it, it is untrusted enough not to rotate by it;
    rotating by a broken record would turn a slow drift into noise.
    """
    if pole_pos_angle_deg is None or centering != "saturn":
        return 0.0
    delta = (tilt_target_for(image_time) - pole_pos_angle_deg) % 360.0
    return delta - 360.0 if delta > 180.0 else delta


# Passthrough placement (`passthrough_images.json`) lived here until turn 11. All
# 70 of its entries fell inside the dwell window, where the timelapse is cut and
# hand-picked stills play instead -- and a dwell still is placed by identity,
# which is what passthrough meant. The list became unreachable, so it was deleted
# rather than left to rot. See KI-13.
