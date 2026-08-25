"""The two thresholds the whole pipeline stretches by.

Pure numpy: no DB, no Pillow, no SPICE, so it unit-tests without fixtures --
same shape as `spice_geom` and `scale_schedule`.

This module exists because two call sites need *identical* behaviour and must
not drift: `stages.normalize`, which writes `histogram_norm`, and
`triage.stretch_pipeline`, whose whole job is to show what the export does.
Both previously carried their own copy of the ROI helper.
"""

import numpy as np

from voyager_flyby import config


def border_roi(image: np.ndarray, margin: int | None = None) -> np.ndarray:
    """The frame minus its border margin."""
    m = config.NORMALIZE_BORDER_MARGIN_PX if margin is None else margin
    return image[m:-m, m:-m]


def percentile_thresholds(image: np.ndarray) -> tuple[float, float]:
    """`(p01, p99)` over the ROI, ignoring pixels built from data that never arrived.

    Four diagnosed artifact classes -- the telemetry dropout band (`KI-25`), a
    playback that lost the first half of the frame, many thin line losses, and
    vidicon read-out editing (`KI-27`) -- all damage the film the same way. The
    affected region is not scene content: it is a dark-current frame subtracted
    from zeros, so it carries a negative pedestal of 40-500 DN. Being far the
    darkest thing in the frame, it captures the low percentile, and one absent
    region then relevels all 4,000,000 other pixels. Measured, the sky rendered
    at 40-243/255 instead of 0-11/255, and flickered because affected frames
    interleave with clean ones.

    Calibration removes the dark current, so healthy sky sits within a few DN of
    zero and nothing real sits hundreds of DN below it. An **absolute** floor
    therefore separates absent data from scene without locating either -- which
    is what lets this work with no classifier (`KI-26` is untrustworthy and is
    deliberately not on this path) and no label (`EDIT_MODE_ID` is wrong on at
    least three frames, `KI-28`).

    Taking the threshold relative to the frame's own level instead would be
    wrong for the reason `bands.py` documents: where Saturn covers most of the
    frame, the frame's own level *is the planet*.

    The floor is one-sided by construction -- discarding the lowest pixels can
    only raise `p01` -- so it can darken a frame and never brighten one. On 400
    random healthy frames the median change is zero on every statistic.

    Falls back to the unfloored percentiles in two cases, and in both the
    fallback is today's behaviour rather than a new one:

    - the floor would leave less than `NORMALIZE_MIN_ROI_FRACTION` of the ROI. A
      frame that is almost entirely pedestal is a bad frame, and that is `qc`'s
      question, not this function's -- a percentile over a handful of pixels is
      worse than the artifact;
    - the floor leaves a *uniform* remainder, so `p99 == p01`. `export.rescale`
      renders degenerate thresholds as a black frame, so without this a frame
      that lost most of its content to a dropout and whose remainder is empty
      sky would go from visible to entirely blank. The floor must never subtract
      a frame from the film.
    """
    roi = border_roi(image)
    keep = roi > config.NORMALIZE_PEDESTAL_FLOOR_DN
    if keep.mean() >= config.NORMALIZE_MIN_ROI_FRACTION:
        p01, p99 = np.percentile(roi[keep], config.NORMALIZE_PERCENTILES)
        if p99 > p01:
            return float(p01), float(p99)
    p01, p99 = np.percentile(roi, config.NORMALIZE_PERCENTILES)
    return float(p01), float(p99)
