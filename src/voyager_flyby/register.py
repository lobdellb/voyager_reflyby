"""Measuring the residual pointing error between two frames.

Pure numpy: no DB, no Pillow, no SPICE, so it unit-tests without fixtures --
same shape as `spice_geom`, `scale_schedule`, `stretch` and `pointing_check`.

SPICE puts Saturn within ~30 px absolute and ~11 px frame to frame (`KI-5`), and
that frame-to-frame component is the shake in the film: measured on the turn-15
render, the p90 step is 68 px on a 205 px Saturn through the approach. This
module measures it so the schedule can take it out.

**It is not "phase-correlate two frames".** That was tried and is worse than
doing nothing -- median residual against SPICE of 41 px, p90 151 px, with
confident failures in both directions (`turns/17/brief.md` §8.3). Three things
make the measurement well-conditioned, and each answers a specific measured
failure:

1. **Correlate patches centred on the predicted position**, not whole frames. Then
   Saturn is at the patch centre in both by construction, the expected answer is
   ~0, and the search can be bounded -- which structurally excludes the 224 px
   spurious answers.
2. **Hann window.** The measured dominant trap is GEOMA's barrel-shaped zero
   padding: a 100% contrast boundary at identical coordinates in every frame, so
   the correlator locks to zero shift and reports no motion. Windowing fixes it;
   cropping does not. (`KI-18`'s reseau grid was the original suspect and is not
   what dominates -- smoothing at 9 px, which would suppress a 2-5% grid,
   changes the answer not at all.)
3. **Agreement at the found shift as the confidence**, because peak strength is
   not one: a zero-lock scored 3.88 peak-to-next while missing 137 px of real
   motion. What is used instead is the ordinary correlation coefficient between
   the two patches once one is shifted onto the other -- unrelated frames score
   near zero however sharp their phase-correlation peak looked.

   Bidirectional consistency was tried first and is *worthless*: the phase
   correlation surface of (b, a) is the exact point reflection of (a, b), so the
   peaks always negate and the check is satisfied identically. Two pure-noise
   frames passed it with a disagreement of 0.0.
"""

import math
from typing import NamedTuple

import numpy as np
from PIL import Image

from voyager_flyby import config


class PairShift(NamedTuple):
    """The measured residual between two frames, and why to believe it."""

    drow: float
    dcol: float
    peak: float
    agreement: float
    ok: bool
    reason: str


def extract_patch(
    image: np.ndarray, row: float, col: float, size: int
) -> tuple[np.ndarray, np.ndarray]:
    """A `size`x`size` patch centred on `(row, col)`, plus a validity mask.

    The centre may be outside the frame, and the patch may hang over the edge;
    everything not backed by real pixels is marked invalid rather than wrapped
    or reflected, because a fabricated edge is exactly the stationary feature
    the Hann window exists to suppress.
    """
    half = size // 2
    r0, c0 = int(round(row)) - half, int(round(col)) - half
    out = np.zeros((size, size), dtype=np.float32)
    valid = np.zeros((size, size), dtype=bool)

    sr0, sc0 = max(0, r0), max(0, c0)
    sr1, sc1 = min(image.shape[0], r0 + size), min(image.shape[1], c0 + size)
    if sr1 > sr0 and sc1 > sc0:
        out[sr0 - r0 : sr1 - r0, sc0 - c0 : sc1 - c0] = image[sr0:sr1, sc0:sc1]
        valid[sr0 - r0 : sr1 - r0, sc0 - c0 : sc1 - c0] = True
    return out, valid


def prepare(patch: np.ndarray, valid: np.ndarray, window: bool = True) -> np.ndarray:
    """Make a patch correlatable regardless of how it is going to be displayed.

    Invalid pixels -- outside the frame, GEOMA's exact-zero padding, and the
    missing-data regions of `KI-25` / `KI-29`, which sit below the pedestal
    floor -- are replaced by the patch median so they carry no structure. Then
    the patch is centred and robustly scaled, which is what makes this
    independent of the brightness map: turn 16 and future item 5 change how a
    frame is *shown* and cannot change what this measures.

    Returns zeros when there is nothing usable, which `correlate` reports as a
    failure rather than a shift.
    """
    usable = valid & (patch > config.NORMALIZE_PEDESTAL_FLOOR_DN)
    if usable.sum() < config.REGISTER_MIN_VALID_PX:
        return np.zeros_like(patch)

    med = float(np.median(patch[usable]))
    x = np.where(usable, patch, med).astype(np.float32) - med
    scale = float(np.median(np.abs(x[usable]))) * 1.4826
    if scale <= 0:
        return np.zeros_like(patch)
    x /= scale

    if not window:
        return x
    w = np.hanning(patch.shape[0])[:, None] * np.hanning(patch.shape[1])[None, :]
    return x * w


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


def correlate(a: np.ndarray, b: np.ndarray, max_shift: int) -> tuple[float, float, float]:
    """Phase-correlate two prepared patches; `(drow, dcol, peak)` for b relative to a.

    The search is bounded to `max_shift`. That bound is doing real work, not
    saving time: unbounded, the strongest peak is frequently an artifact
    hundreds of pixels away, and where the prior is trustworthy a large answer is
    a detector failure rather than a discovery.
    """
    if not a.any() or not b.any():
        return 0.0, 0.0, 0.0
    A = np.fft.fft2(a)
    B = np.fft.fft2(b)
    R = A * np.conj(B)
    R /= np.maximum(np.abs(R), 1e-9)
    surface = np.fft.fftshift(np.real(np.fft.ifft2(R)))

    n0, n1 = surface.shape
    cr, cc = n0 // 2, n1 // 2
    m = max(1, min(max_shift, cr - 2, cc - 2))
    window = surface[cr - m : cr + m + 1, cc - m : cc + m + 1]
    i = int(np.argmax(window))
    wr, wc = np.unravel_index(i, window.shape)
    r, c = cr - m + wr, cc - m + wc
    dr, dc = _subpixel(surface, r, c)
    return float(r - cr + dr), float(c - cc + dc), float(surface[r, c])


def agreement(a: np.ndarray, b: np.ndarray, drow: float, dcol: float) -> float:
    """Correlation coefficient between the patches once b is shifted onto a.

    This is the confidence. Phase-correlation peak height is not: it scored 3.88
    peak-to-next on a zero-lock that missed 137 px of real motion. Neither is
    bidirectional consistency, which is satisfied identically by construction.
    Actual similarity at the claimed alignment is the thing that distinguishes a
    real match from an accidental peak.
    """
    r, c = int(round(drow)), int(round(dcol))
    shifted = np.roll(np.roll(b, -r, axis=0), -c, axis=1)
    n0, n1 = a.shape
    r0, r1 = max(0, -r) + 2, n0 - abs(r) - 2
    c0, c1 = max(0, -c) + 2, n1 - abs(c) - 2
    if r1 - r0 < 32 or c1 - c0 < 32:
        return 0.0
    x = a[r0:r1, c0:c1].ravel()
    y = shifted[r0:r1, c0:c1].ravel()
    if x.std() <= 0 or y.std() <= 0:
        return 0.0
    return float(np.corrcoef(x, y)[0, 1])


def smooth_correction(values: np.ndarray, window: int) -> np.ndarray:
    """Split a cumulative error series into the fast part we correct and the slow part we keep.

    Pairwise residuals integrate to a per-frame error estimate, but integrating
    alone is chaining and chaining drifts without bound -- which is what the
    previous attempt did, and why it needed the brightness centroid to drag
    Saturn back. Subtracting a running mean removes the low-frequency component
    instead of accumulating it, so the slow wander stays with SPICE (the
    absolute reference we trust) and only the jitter is taken out. Drift is
    impossible by construction rather than corrected after the fact.
    """
    if window <= 1 or values.size == 0:
        return values
    n = values.size
    k = min(window, n)
    pad = k // 2
    padded = np.pad(values, (pad, pad), mode="edge")
    kernel = np.ones(k) / k
    trend = np.convolve(padded, kernel, mode="same")[pad : pad + n]
    return values - trend


# --------------------------------------------------------------------------
# working-scale patches: the same angular scale regardless of camera or zoom
# --------------------------------------------------------------------------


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


def working_patch(
    image: np.ndarray, zoom: float, row: float, col: float
) -> tuple[np.ndarray, np.ndarray]:
    """A patch at *output* scale, so two frames are comparable whatever their camera.

    Every frame is resampled so that one working pixel is
    `REGISTER_CANVAS_PER_WORK_PX` canvas pixels. Two consequences, and the
    second is why the chain can run through a camera change:

    * the measured shift comes out in **canvas** pixels, which is the unit that
      matters visually. Measuring in source pixels and bounding them there is
      what made turn 17 worse in the wide-angle regime, where a 3 px correction
      became 17 canvas px at zoom 5.6;
    * the narrow and wide cameras differ by 7.5x in plate scale, but the scale
      schedule already resamples both to a common output scale -- that is what
      `saturn_centered_scaled` is for -- so after this they are directly
      comparable and the camera cut is just another pair.

    Working small is deliberate rather than a saving: we are measuring a shift
    of tens of pixels, the parabolic fit recovers fractions of a working pixel,
    and downsampling suppresses the reseau grid for free.

    Returns the patch and a **soft** validity mask (0..1), which is what lets
    `prepare` taper the frame's own boundary rather than leaving a step in the
    middle of the patch.
    """
    work = config.REGISTER_WORK_PX
    span = work * config.REGISTER_CANVAS_PER_WORK_PX / max(zoom, 1e-6)

    # Sub-pixel positioning. The centre arrives as a float -- it is the chain's
    # offset divided by zoom -- and rounding it to a whole source pixel injects
    # up to 0.5 * zoom canvas px of noise per frame, which is 2.8 px at zoom 5.6
    # against a sub-pixel fit that resolves ~0.4. The chain accumulates that as a
    # random walk. So crop on the integer grid with a margin and let PIL's float
    # `box` place the window exactly.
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
    soft = Image.fromarray(valid.astype(np.float32), mode="F").resize(
        (work, work), Image.Resampling.BILINEAR, box=box
    )
    return np.asarray(resized, dtype=np.float32), np.asarray(soft, dtype=np.float32)


def _boxblur(a: np.ndarray, k: int) -> np.ndarray:
    if k < 2:
        return a
    kern = np.ones(k, dtype=np.float32) / k
    out = np.apply_along_axis(lambda m: np.convolve(m, kern, mode="same"), 0, a)
    return np.apply_along_axis(lambda m: np.convolve(m, kern, mode="same"), 1, out)


def prepare_working(patch: np.ndarray, valid: np.ndarray) -> np.ndarray:
    """Normalise and apodise a working-scale patch.

    **Brightness-proof by construction**: the median is subtracted and a robust
    scale divided out, so neither a DC pedestal nor a brightness multiplier can
    move the correlation peak. That is what keeps registration independent of
    the brightness map -- turn 16 and future item 5 change how a frame is
    *shown*, not what this measures.

    The apodisation tapers **both** the patch edge and the frame's own boundary.
    The boundary matters: GEOMA pads every frame with exact zeros in a barrel
    shape, giving a 100%-contrast edge at identical coordinates in every frame,
    and raw phase correlation locks onto it and confidently reports *no motion*.
    Tapering by a blurred validity mask is what removes it; cropping does not.
    Where the frame is smaller than the patch (the approach, at zoom < 1) that
    boundary sits inside the patch, so a plain Hann window over the patch edge
    would not reach it.
    """
    inside = valid > 0.5
    if inside.sum() < config.REGISTER_MIN_VALID_PX:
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
    if usable.sum() < config.REGISTER_MIN_VALID_PX:
        return np.zeros_like(patch)
    x = np.where(usable, x, 0.0)
    n0, n1 = patch.shape
    hann = np.hanning(n0)[:, None] * np.hanning(n1)[None, :]
    taper = _boxblur(np.clip(valid, 0.0, 1.0) * usable, max(2, n0 // 16))
    return x * hann * taper


def measure_chain_step(
    prev_image: np.ndarray,
    image: np.ndarray,
    prev_zoom: float,
    zoom: float,
    prev_center: tuple[float, float],
    center: tuple[float, float],
) -> PairShift:
    """How far this frame's content sits from the previous frame's, in canvas px.

    Both patches are cut at output scale, so the answer does not depend on which
    camera took them. `prev_center` is the previous frame's *corrected* centre,
    not its prediction: with SPICE off by 40 px at the p90 and 80 px at worst,
    cutting the patch around the prediction would let the error this is meant to
    measure push Saturn away from the patch centre.
    """
    a = prepare_working(*working_patch(prev_image, prev_zoom, *prev_center))
    b = prepare_working(*working_patch(image, zoom, *center))
    if not a.any() or not b.any():
        return PairShift(0.0, 0.0, 0.0, 0.0, False, "no usable pixels")

    dr, dc, peak = correlate(a, b, config.REGISTER_MAX_SEARCH_WORK_PX)
    score = agreement(a, b, dr, dc)
    per = config.REGISTER_CANVAS_PER_WORK_PX
    ok = score >= config.REGISTER_MIN_AGREEMENT
    return PairShift(dr * per, dc * per, peak, score, ok, "" if ok else "weak match")


def drag_alpha(halflife_seconds: float, framerate: float) -> float:
    """Per-frame pull toward the centre-of-gravity, from a half-life in seconds.

    The drag is the whole of drift control: the chain accumulates error, and
    this bleeds it off. `KI-6` says the centre-of-gravity is a poor estimator of
    Saturn's *centre* -- pulled by the rings and by the lit limb at high phase --
    and the slowness is exactly what makes it usable anyway. A consistent bias
    just places Saturn slightly off centre, which is invisible; a fast drag would
    turn that same bias into visible motion.
    """
    n = max(halflife_seconds * framerate, 1e-6)
    return float(1.0 - 2.0 ** (-1.0 / n))
