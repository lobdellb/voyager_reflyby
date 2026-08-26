"""Detecting a pointing solution that contradicts the pixels.

Pure numpy: no DB, no Pillow, no SPICE, so it unit-tests without fixtures --
same shape as `spice_geom`, `scale_schedule` and `stretch`.

Some C-kernel records are *fresh* -- a record at the image's own shutter close,
so `KI-7`'s staleness measure does not catch them -- and still wrong by
thousands of pixels (`KI-16`). Centring on one puts the crop window off the
source entirely and the frame renders blank.

The test is not "did the crop come back empty", which is a symptom whose
threshold is safe only by accident: near closest approach a predicted centre
thousands of pixels off-frame is entirely correct. It is a test of the thing
that is actually wrong -- the prediction disagrees with the picture:

1. the predicted disc does not touch the frame at all, so SPICE claims nothing
   of Saturn is visible; **and**
2. the frame nonetheless holds a substantial bright subject; **and**
3. that subject is too far from the predicted centre to be Saturn or its rings.

Gate 1 does the heavy lifting. It is arithmetic on stored columns, it excludes
all but ~65 of 14,486 frames before a pixel is read, and it confines the test to
the case it can prove. Where the prediction says the disc *is* in frame, a
disagreement is a matter of degree (`KI-5`), and this module declines to have an
opinion about it.
"""

from typing import NamedTuple

import numpy as np

from voyager_flyby import config


class Verdict(NamedTuple):
    """The decision and the two numbers behind it.

    `bright_fraction` and `offset_radii` are stored per frame so that "why was
    this frame not centred on Saturn?" is a query rather than an argument --
    the same reason `spice_geometry` stores `pointing_dt_s` rather than a
    `pointing_is_fresh` boolean. Both are None when gate 1 did not fire, and
    `offset_radii` is None when the frame holds no bright mass to locate.
    """

    contradicted: bool
    bright_fraction: float | None
    offset_radii: float | None


def disc_misses_frame(
    saturn_row: float,
    saturn_col: float,
    radius_px: float,
    size: int | None = None,
) -> bool:
    """Whether the predicted Saturn disc fails to intersect the frame at all.

    Distance from the predicted centre to the nearest point of the frame
    rectangle, against the radius. The equatorial (larger) radius is the right
    one to pass: it makes the gate conservative in the direction of *not*
    firing, which is the safe direction for a guard that overrides geometry.

    False for the ordinary near-closest-approach case, where the centre is
    legitimately thousands of pixels outside a frame the disc still covers.
    """
    size = config.EXPORT_SOURCE_SIZE if size is None else size
    half = size / 2.0
    d_row = max(0.0, abs(saturn_row - half) - half)
    d_col = max(0.0, abs(saturn_col - half) - half)
    return float(np.hypot(d_row, d_col)) > radius_px


def bright_subject(image: np.ndarray) -> tuple[float, float | None, float | None]:
    """`(fraction, centroid_row, centroid_col)` of the frame's bright content.

    The threshold is robust -- median and MAD over the ROI -- because the
    baseline must not be movable by the very artifacts this dataset is full of.
    A dropout band or a bright limb shifts a mean; taking the level from the
    frame's own median and scatter is the same discipline `bands.py` documents
    after flagging healthy sky on every frame where Saturn covered half the
    width.

    The centroid is of the bright *mask*, not intensity-weighted over the whole
    frame like `image_cog`. That is deliberate: it answers "where is the
    subject" rather than "where is the centre of light", and it sidesteps
    `KI-6`, which warns that the intensity-weighted centroid is pulled by rings
    and background. This test needs hundreds of pixels of accuracy where `KI-6`
    warns about tens, but there is no reason to take the looser estimator when
    the tighter one is free.

    Returns `(0.0, None, None)` for a frame with no scatter, and
    `(fraction, None, None)` when nothing clears the threshold.
    """
    m = config.NORMALIZE_BORDER_MARGIN_PX
    roi = image[m:-m, m:-m]
    median = float(np.median(roi))
    mad = float(np.median(np.abs(roi - median))) * 1.4826
    if mad <= 0.0:
        return 0.0, None, None
    mask = (roi - median) / mad > config.POINTING_CONTRADICTION_BRIGHT_SIGMA
    fraction = float(mask.mean())
    if not mask.any():
        return fraction, None, None
    rows, cols = np.nonzero(mask)
    return fraction, float(rows.mean()) + m, float(cols.mean()) + m


def contradicts_pixels(
    image: np.ndarray,
    saturn_row: float,
    saturn_col: float,
    radius_px: float,
    size: int | None = None,
) -> Verdict:
    """Whether this frame's pointing solution is contradicted by its own pixels.

    Only meaningful once `disc_misses_frame` is true; callers gate on that
    first so the pickle is never loaded for the other 99.6% of frames. Called
    directly it re-checks the gate, so the rule is complete in one place.
    """
    if radius_px is None or not disc_misses_frame(saturn_row, saturn_col, radius_px, size):
        return Verdict(False, None, None)

    fraction, row, col = bright_subject(image)
    if fraction < config.POINTING_CONTRADICTION_MIN_BRIGHT_FRACTION or row is None:
        return Verdict(False, fraction, None)

    offset_radii = float(np.hypot(row - saturn_row, col - saturn_col)) / radius_px
    return Verdict(offset_radii >= config.POINTING_CONTRADICTION_MIN_RADII, fraction, offset_radii)
