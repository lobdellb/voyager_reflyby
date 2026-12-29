"""Phase correlation at output scale, for the annotation tool's auto-register.

`annotate.auto_register` cuts a patch of the frame and of the frame before it,
both at film scale, around where the user has placed the frame, and
`constrained_shift` searches a small window about that placement for the
sub-pixel shift that lines them up. Pure numpy and PIL: no DB, no SPICE.

This was the measurement of the frame-to-frame `register` stage, which placed the
film until the ORB stages replaced it (turn 40) and was retired (turn 42). The
chain-only functions (`measure_chain_step`, `select_shift`, `candidate_peaks`,
`drag_target`, `drag_alpha`) were removed on 2026-12-25; they are in tag
`retired-code-20261225`, and `HISTORY.md` records what was learnt. Three things
the stage found still shape this module:

1. **Correlate at output scale.** A frame is resampled so one working pixel is
   `REGISTER_CANVAS_PER_WORK_PX` canvas pixels, whatever its camera or zoom, so
   the answer is in canvas pixels and the two cameras are comparable.

2. **Taper by the validity mask.** GEOMA pads each frame with exact zeros in a
   barrel shape: a 100%-contrast boundary at the same place in every frame, which
   a correlator locks onto to report no motion. Tapering along the real data
   boundary fixes it; cropping does not; a global Hann window would also suppress
   the frame edges (`turns/19/brief.md` §4.6).

3. **Agreement, not peak height, is the confidence.** Peak strength lies: a
   zero-lock scored 3.88 peak-to-next while missing 137 px of real motion. The
   ordinary correlation coefficient at the chosen shift (`agreement`) is what the
   result reports.
"""

import math
from typing import NamedTuple

import numpy as np
from PIL import Image

from voyager_flyby import config


class PairShift(NamedTuple):
    """The measured step between two frames, in canvas px, and why to believe it."""

    drow: float
    dcol: float
    agreement: float
    ok: bool
    reason: str
    rank: int  # which candidate peak won; 0 is the global maximum


def _crop_at(image: np.ndarray, r0: int, c0: int, size: int) -> tuple[np.ndarray, np.ndarray]:
    """`size`x`size` crop whose top-left corner is source pixel `(r0, c0)`.

    Corner-based rather than centre-based so `working_patch` can keep the
    fractional part of the requested centre and hand it to the resampler.
    Anything not backed by real pixels is marked invalid rather than wrapped or
    reflected -- a fabricated edge is exactly the stationary feature the
    apodisation exists to suppress.
    """
    out = np.zeros((size, size), dtype=np.float32)
    valid = np.zeros((size, size), dtype=bool)
    sr0, sc0 = max(0, r0), max(0, c0)
    sr1, sc1 = min(image.shape[0], r0 + size), min(image.shape[1], c0 + size)
    if sr1 > sr0 and sc1 > sc0:
        out[sr0 - r0 : sr1 - r0, sc0 - c0 : sc1 - c0] = image[sr0:sr1, sc0:sc1]
        valid[sr0 - r0 : sr1 - r0, sc0 - c0 : sc1 - c0] = True
    return out, valid


def work_size(zoom_a: float, zoom_b: float) -> int:
    """The correlation array size for a pair, from the larger of its two zooms.

    Both frames of a pair must share a shape for the FFT, so the size is chosen
    from the pair rather than per frame.

    At one canvas pixel per working pixel the array's field of view *is* its
    size. `REGISTER_WORK_PX_LOW` = 1024 already contains a whole 1000 px source
    frame at zoom <= 1, which is 70% of rendered frames, and costs a quarter of
    what the larger array costs. Above that the array covers the whole 2000 px
    canvas -- everything that can appear on screen, plus half a canvas in each
    direction. It does not cover the whole source frame at high zoom, where the
    frame is up to 5,190 canvas px across; the part outside the canvas is never
    rendered, so that is where the search deliberately stops.
    """
    if max(zoom_a, zoom_b) <= 1.0:
        return config.REGISTER_WORK_PX_LOW
    return config.REGISTER_WORK_PX_HIGH


def working_patch(
    image: np.ndarray, zoom: float, row: float, col: float, work: int
) -> tuple[np.ndarray, np.ndarray]:
    """A patch at *output* scale, so two frames are comparable whatever their camera.

    Returns the patch and a **soft** validity mask (0..1), which is what lets
    `prepare_working` taper the frame's own boundary rather than leaving a step
    in the middle of the patch.
    """
    span = work * config.REGISTER_CANVAS_PER_WORK_PX / max(zoom, 1e-6)

    # Sub-pixel positioning. The centre arrives as a float -- a canvas offset
    # divided by zoom -- and rounding it to a whole source pixel injects up to
    # 0.5 * zoom canvas px of error, which is 2.8 px at zoom 5.6 against a
    # sub-pixel fit that resolves ~0.4. So crop on the integer grid with a margin
    # and let PIL's float `box` place the window exactly.
    r_lo, c_lo = row - span / 2.0, col - span / 2.0
    r0, c0 = int(math.floor(r_lo)), int(math.floor(c_lo))
    fr, fc = r_lo - r0, c_lo - c0
    n = max(8, int(math.ceil(span)) + 2)

    patch, valid = _crop_at(image, r0, c0, n)
    # GEOMA pads the resampled frame with *exact* zeros in a barrel shape, and
    # that padding is the stationary 100%-contrast feature a correlator locks
    # onto. Exact zero is what separates it from sky, which is noisy about zero
    # -- the same test `bands.py` uses to tell padding from a dropout.
    valid = valid & (patch != 0.0)

    box = (fc, fr, fc + span, fr + span)
    resized = Image.fromarray(patch, mode="F").resize(
        (work, work), Image.Resampling.BILINEAR, box=box
    )
    soft = np.asarray(
        Image.fromarray(valid.astype(np.float32), mode="F").resize(
            (work, work), Image.Resampling.BILINEAR, box=box
        ),
        dtype=np.float32,
    ).copy()

    # The array's own edge is marked invalid so the taper reaches it even when
    # the source frame runs past it (zoom > 2). Without the global Hann window
    # this is the only thing standing between the correlator and a hard crop
    # boundary, which is the same trap as GEOMA's padding.
    b = max(2, work // 32)
    soft[:b, :] = 0.0
    soft[-b:, :] = 0.0
    soft[:, :b] = 0.0
    soft[:, -b:] = 0.0
    return np.asarray(resized, dtype=np.float32), soft


def _boxblur(a: np.ndarray, k: int) -> np.ndarray:
    if k < 2:
        return a
    kern = np.ones(k, dtype=np.float32) / k
    out = np.apply_along_axis(lambda m: np.convolve(m, kern, mode="same"), 0, a)
    return np.apply_along_axis(lambda m: np.convolve(m, kern, mode="same"), 1, out)


def _feather(mask: np.ndarray) -> np.ndarray:
    """A smoothly tapered version of a validity mask.

    Computed at a quarter scale and resampled back up. The taper is smooth by
    construction so nothing is lost, and blurring a 2048x2048 array with a
    128-wide kernel costs 0.19 s -- 58 minutes over the archive, for both
    patches of every pair.
    """
    n = mask.shape[0]
    small = np.asarray(
        Image.fromarray(mask, mode="F").resize((n // 4, n // 4), Image.Resampling.BILINEAR),
        dtype=np.float32,
    )
    small = _boxblur(small, max(2, small.shape[0] // 16))
    return np.asarray(
        Image.fromarray(small, mode="F").resize((n, n), Image.Resampling.BILINEAR),
        dtype=np.float32,
    )


def prepare_working(patch: np.ndarray, valid: np.ndarray) -> np.ndarray:
    """Normalise and apodise a working-scale patch.

    **Brightness-proof by construction**: the median is subtracted and a robust
    scale divided out, so neither a DC pedestal nor a brightness multiplier can
    move the correlation peak. That is what keeps registration independent of
    the brightness map -- turn 16 and future item 5 change how a frame is
    *shown*, not what this measures.

    The apodisation follows the **validity mask**, which tapers both the frame's
    own boundary and the array edge (`working_patch` marks the latter invalid).
    There is deliberately no global Hann window: it would suppress the frame
    edges, where Saturn can be.
    """
    inside = valid > 0.5
    min_valid = config.REGISTER_MIN_VALID_FRACTION * patch.size
    if inside.sum() < min_valid:
        return np.zeros_like(patch)
    med = float(np.median(patch[inside]))
    scale = float(np.median(np.abs(patch[inside] - med))) * 1.4826
    if scale <= 0:
        return np.zeros_like(patch)

    # Normalise FIRST, then reject missing data in normalised units. Order
    # matters: an absolute floor would throw away an entire frame carrying a
    # genuine DC pedestal, which is exactly the brightness-sensitivity this is
    # supposed to be free of. A dropout sits many robust deviations below the
    # local sky whatever the pedestal is (KI-25, KI-29).
    x = ((patch - med) / scale).astype(np.float32)
    usable = inside & (x > -config.REGISTER_DROPOUT_SIGMA)
    if usable.sum() < min_valid:
        return np.zeros_like(patch)
    x = np.where(usable, x, 0.0)
    return x * _feather(np.clip(valid, 0.0, 1.0) * usable)


def _subpixel(surface: np.ndarray, r: int, c: int) -> tuple[float, float]:
    """Parabolic refinement about an integer peak."""

    def offset(a, b, cc):
        d = a - 2 * b + cc
        return 0.0 if d == 0 else 0.5 * (a - cc) / d

    dr = dc = 0.0
    if 0 < r < surface.shape[0] - 1:
        dr = offset(surface[r - 1, c], surface[r, c], surface[r + 1, c])
    if 0 < c < surface.shape[1] - 1:
        dc = offset(surface[r, c - 1], surface[r, c], surface[r, c + 1])
    return float(np.clip(dr, -1, 1)), float(np.clip(dc, -1, 1))


def correlation_surface(a: np.ndarray, b: np.ndarray, gamma: float | None = None) -> np.ndarray:
    """The phase-correlation surface of two prepared patches, origin at the centre.

    `gamma` (KI-34) interpolates the cross-power spectrum's whitening between
    full (0.0 -- classic phase correlation, every frequency weighted equally
    regardless of its real strength) and none (1.0, ordinary cross-correlation,
    dominated by the strongest/lowest frequencies): `R_gamma = R * |R|^(gamma -
    1)`. Read from `config.REGISTER_WHITENING_GAMMA` (0.25 -- not a strict
    improvement, see KI-34) when not given explicitly, so the default is set in
    one place.
    """
    if gamma is None:
        gamma = config.REGISTER_WHITENING_GAMMA
    A = np.fft.rfft2(a)
    B = np.fft.rfft2(b)
    R = A * np.conj(B)
    mag = np.maximum(np.abs(R), 1e-9)
    R = R * np.power(mag, gamma - 1.0)
    return np.fft.fftshift(np.fft.irfft2(R, s=a.shape))


def agreement(a: np.ndarray, b: np.ndarray, drow: float, dcol: float) -> float:
    """Correlation coefficient between the patches once b is shifted onto a.

    This is the confidence. Phase-correlation peak height is not: it scored
    3.88 peak-to-next on a zero-lock that missed 137 px of real motion. Actual
    similarity at the claimed alignment is the thing that distinguishes a real
    match from an accidental peak.

    **The roll is by `+drow`, not `-drow`.** The correlation surface gives the
    negative of b's content shift, so undoing that shift means rolling b *by* the
    returned value. Through turn 18 this rolled the other way and scored every
    pair at twice the wrong offset (`KI-31`): on a pure 9 px shift, 0.0023 at the
    true peak against 0.9972 at its negation.
    """
    r, c = int(round(drow)), int(round(dcol))
    shifted = np.roll(np.roll(b, r, axis=0), c, axis=1)
    n0, n1 = a.shape
    r0, r1 = max(0, r) + 2, n0 - abs(r) - 2
    c0, c1 = max(0, c) + 2, n1 - abs(c) - 2
    if r1 - r0 < 32 or c1 - c0 < 32:
        return 0.0
    x = a[r0:r1, c0:c1].ravel()
    y = shifted[r0:r1, c0:c1].ravel()
    if x.std() <= 0 or y.std() <= 0:
        return 0.0
    return float(np.corrcoef(x, y)[0, 1])


def constrained_shift(
    a: np.ndarray, b: np.ndarray, seed_drow: float, seed_dcol: float, radius: float
) -> PairShift:
    """Search only a small window about a human-placed seed, for the annotation tool.

    The human has *already* placed the frame roughly right by eye and wants
    sub-pixel refinement, not a second opinion about where Saturn is. So there is
    one window and one peak: a window this size has one basin in practice.

    `seed_drow`/`seed_dcol`/`radius` are in work px; the caller converts from
    canvas px at the boundary.
    """
    if not a.any() or not b.any():
        return PairShift(0.0, 0.0, 0.0, False, "no usable pixels", 0)

    surface = correlation_surface(a, b)
    n0, n1 = surface.shape
    cr, cc = n0 // 2, n1 // 2
    rad = max(1, int(math.ceil(radius)))
    r0 = max(0, cr + round(seed_drow) - rad)
    r1 = min(n0, cr + round(seed_drow) + rad + 1)
    c0 = max(0, cc + round(seed_dcol) - rad)
    c1 = min(n1, cc + round(seed_dcol) + rad + 1)
    window = surface[r0:r1, c0:c1]
    if window.size == 0:
        return PairShift(0.0, 0.0, 0.0, False, "seed outside surface", 0)

    wr, wc = np.unravel_index(int(np.argmax(window)), window.shape)
    r, c = r0 + wr, c0 + wc
    sub_dr, sub_dc = _subpixel(surface, r, c)
    drow, dcol = float(r - cr + sub_dr), float(c - cc + sub_dc)

    score = agreement(a, b, drow, dcol)
    ok = score >= config.REGISTER_MIN_AGREEMENT
    return PairShift(drow, dcol, score, ok, "" if ok else "no shift matches", 0)
