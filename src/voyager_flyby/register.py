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

from typing import NamedTuple

import numpy as np

from voyager_flyby import config


class PairShift(NamedTuple):
    """The measured residual between two frames, and why to believe it."""

    drow: float
    dcol: float
    peak: float
    agreement: float
    ok: bool
    reason: str


def patch_size_for(radius_px: float) -> int:
    """How much of the frame to correlate, from Saturn's predicted size.

    Scaled to the ring system so the correlator sees the subject rather than
    mostly sky, and clamped so a tiny Saturn still gets enough context and a
    huge one does not drag the whole frame (and its boundary) back in.
    """
    want = config.REGISTER_PATCH_SCALE * 2.0 * config.NORMALIZE_SUBJECT_RADII * radius_px
    return int(np.clip(want, config.REGISTER_PATCH_MIN_PX, config.REGISTER_PATCH_MAX_PX))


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


def measure_pair(
    image_a: np.ndarray,
    image_b: np.ndarray,
    center_a: tuple[float, float],
    center_b: tuple[float, float],
    radius_px: float,
    max_shift: int | None = None,
) -> PairShift:
    """Residual displacement of frame B relative to frame A, after SPICE.

    Both patches are cut about each frame's *own* predicted Saturn position, so
    the prediction's own motion is already removed and what comes back is the
    error in it. A perfect prediction returns (0, 0).
    """
    max_shift = config.REGISTER_MAX_SEARCH_PX if max_shift is None else max_shift
    size = patch_size_for(radius_px)

    raw_a, valid_a = extract_patch(image_a, center_a[0], center_a[1], size)
    raw_b, valid_b = extract_patch(image_b, center_b[0], center_b[1], size)
    pa, pb = prepare(raw_a, valid_a), prepare(raw_b, valid_b)
    if not pa.any() or not pb.any():
        return PairShift(0.0, 0.0, 0.0, 0.0, False, "no usable pixels")

    dr, dc, peak = correlate(pa, pb, max_shift)
    score = agreement(
        prepare(raw_a, valid_a, window=False), prepare(raw_b, valid_b, window=False), dr, dc
    )

    if score < config.REGISTER_MIN_AGREEMENT:
        return PairShift(dr, dc, peak, score, False, "frames do not match")
    if np.hypot(dr, dc) > config.REGISTER_MAX_RESIDUAL_PX:
        return PairShift(dr, dc, peak, score, False, "residual too large")
    return PairShift(dr, dc, peak, score, True, "")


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
