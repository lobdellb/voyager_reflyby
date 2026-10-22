"""Measuring how far one frame's content sits from the previous frame's.

Pure numpy and PIL: no DB, no SPICE, so it unit-tests without fixtures -- same
shape as `spice_geom`, `scale_schedule`, `stretch` and `pointing_check`.

Each frame is aligned to its predecessor, so consecutive frames match by
construction; the stage chains those steps and bleeds off the accumulated drift
with a slow pull toward the brightness centre of gravity. SPICE seeds the chain
and no more, because its own frame-to-frame disagreement runs to a p90 of 40 px
and a max of 81 on a 205 px Saturn (`KI-5`'s "~11 px" is the median only).

Four things make the measurement work, and each answers a measured failure:

1. **Correlate at output scale.** Every frame is resampled so one working pixel
   is `REGISTER_CANVAS_PER_WORK_PX` canvas pixels, whatever its camera or zoom.
   The answer therefore comes out in canvas pixels -- the unit the eye sees --
   and the 7.5x narrow/wide plate-scale gap stops being a discontinuity, because
   the scale schedule already resamples both cameras to a common output scale.

2. **Taper by the validity mask.** The dominant trap is GEOMA's barrel-shaped
   zero padding: a 100%-contrast boundary at identical coordinates in every
   frame, which the correlator locks onto to report no motion at all. Windowing
   fixes it; cropping does not. A *global* Hann window would also work, and is
   what this module used through turn 18 -- but it suppresses the frame edges,
   which is exactly where a Saturn that can appear anywhere would be, so the
   taper now follows the real data boundary instead (`turns/19/brief.md` §4.6).

3. **Search globally; let agreement choose.** The peak search used to be bounded
   to a radius about the previous frame's position, which measurably truncated
   real motion of 230-260 canvas px. Unbounded, the global maximum of the
   correlation surface is frequently an artifact -- on 4 of 14 good pairs it
   scored 0.09, 0.00, 0.60 and 0.21 where the bounded answer scored 0.91, 0.58,
   0.87 and 0.53. So the surface is searched whole, several separated peaks are
   kept, and the ordinary correlation coefficient picks between them.

4. **Agreement, not peak height, is the confidence.** Peak strength lies: a
   zero-lock scored 3.88 peak-to-next while missing 137 px of real motion.
   Bidirectional consistency is worse than useless -- the reversed phase
   correlation surface is the exact point reflection of the forward one, so the
   peaks always negate; two pure-noise frames passed it with a disagreement of
   exactly 0.0.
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
    edges, and with a full-canvas array those edges are exactly where a Saturn
    the search is meant to find can be.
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
    1)`. Read from `config.REGISTER_WHITENING_GAMMA` (0.25, adopted this
    session -- not a strict improvement, see KI-34) when not given explicitly,
    so the pipeline's default is set in one place. Not exposed as a stage
    parameter or CLI flag -- see KI-34 for why.
    """
    if gamma is None:
        gamma = config.REGISTER_WHITENING_GAMMA
    A = np.fft.rfft2(a)
    B = np.fft.rfft2(b)
    R = A * np.conj(B)
    mag = np.maximum(np.abs(R), 1e-9)
    R = R * np.power(mag, gamma - 1.0)
    return np.fft.fftshift(np.fft.irfft2(R, s=a.shape))


def candidate_peaks(surface: np.ndarray, count: int, separation: int) -> list[tuple[float, float]]:
    """The `count` strongest separated peaks of a correlation surface, sub-pixel refined.

    Each accepted peak blanks a `separation`-wide box about itself, so the
    candidates are distinct peaks rather than the shoulders of one. This is the
    replacement for the bounded search: the surface is searched whole and the
    shortlist is handed to `agreement` to choose between.
    """
    remaining = surface.astype(np.float64, copy=True)
    n0, n1 = surface.shape
    cr, cc = n0 // 2, n1 // 2
    out: list[tuple[float, float]] = []
    for _ in range(count):
        r, c = np.unravel_index(int(np.argmax(remaining)), remaining.shape)
        if not np.isfinite(remaining[r, c]) or remaining[r, c] <= 0:
            break
        dr, dc = _subpixel(surface, int(r), int(c))
        out.append((float(r - cr + dr), float(c - cc + dc)))
        remaining[
            max(0, r - separation) : r + separation + 1,
            max(0, c - separation) : c + separation + 1,
        ] = -np.inf
    return out


def agreement(a: np.ndarray, b: np.ndarray, drow: float, dcol: float) -> float:
    """Correlation coefficient between the patches once b is shifted onto a.

    This is the confidence, and now also the selector. Phase-correlation peak
    height is neither: it scored 3.88 peak-to-next on a zero-lock that missed
    137 px of real motion. Actual similarity at the claimed alignment is the
    thing that distinguishes a real match from an accidental peak.

    **The roll is by `+drow`, not `-drow`.** `correlate` returns the negative of
    b's content shift, so undoing that shift means rolling b *by* the returned
    value. Through turn 18 this rolled the other way and so scored every pair at
    twice the wrong offset: measured on a pure 9 px shift, 0.0023 at the true
    peak against 0.9972 at its negation. It went unnoticed because the chain's
    steps are small and a small shift correlates nearly as well at +d as at -d;
    what it did instead was silently reject the pairs with genuinely large
    motion, which is exactly the population that was being held.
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


def _downsample(a: np.ndarray, k: int) -> np.ndarray:
    if k < 2:
        return a
    n = (a.shape[0] // k) * k
    return a[:n, :n].reshape(n // k, k, n // k, k).mean(axis=(1, 3))


def select_shift(
    a: np.ndarray, b: np.ndarray, anchor: tuple[float, float] | None = None
) -> PairShift:
    """Search the whole surface, then let agreement choose among the peaks.

    Candidates are scored on a downsampled copy -- a correlation coefficient over
    four million pixels costs ~50 ms and there are ten of them per pair -- and
    the winner is then re-scored at full resolution for the record.

    `anchor` (turn 21, KI-35) is an optional `(drow, dcol)` in this function's
    own coordinates (work px, same as `peaks`) -- the candidate shift that
    would land exactly on the CoG-based drag target. When given, it adds a
    soft, continuous bonus to a candidate's *ranking* score, favouring peaks
    closer to it, per `config.REGISTER_ANCHOR_PRIOR_WEIGHT`/`_SIGMA`. It never
    touches the *reported* agreement below -- that stays the pure real-pixel
    correlation at the winning shift, unbiased by position, because it is also
    `REGISTER_MIN_AGREEMENT`'s confidence measure and must mean what it says.
    """
    if not a.any() or not b.any():
        return PairShift(0.0, 0.0, 0.0, False, "no usable pixels", 0)

    peaks = candidate_peaks(
        correlation_surface(a, b),
        config.REGISTER_CANDIDATE_PEAKS,
        config.REGISTER_PEAK_SEPARATION_PX,
    )
    if not peaks:
        return PairShift(0.0, 0.0, 0.0, False, "no peak", 0)

    k = config.REGISTER_AGREEMENT_DOWNSAMPLE
    ad, bd = _downsample(a, k), _downsample(b, k)
    rank, best = 0, -2.0
    for i, (dr, dc) in enumerate(peaks):
        score = agreement(ad, bd, dr / k, dc / k)
        if anchor is not None:
            d = math.hypot(dr - anchor[0], dc - anchor[1])
            score += config.REGISTER_ANCHOR_PRIOR_WEIGHT * math.exp(
                -((d / config.REGISTER_ANCHOR_PRIOR_SIGMA) ** 2)
            )
        if score > best:
            best, rank = score, i

    drow, dcol = peaks[rank]
    score = agreement(a, b, drow, dcol)
    ok = score >= config.REGISTER_MIN_AGREEMENT
    return PairShift(drow, dcol, score, ok, "" if ok else "no shift matches", rank)


def constrained_shift(
    a: np.ndarray, b: np.ndarray, seed_drow: float, seed_dcol: float, radius: float
) -> PairShift:
    """Search only a small window about a human-placed seed, for the annotation tool.

    Unlike `select_shift` -- which searches the whole surface and lets
    `agreement` choose among several separated peaks, because the correlator's
    own best guess is frequently wrong before the chain has even started --
    this is for a human who has *already* placed the frame roughly right by
    eye and wants sub-pixel refinement, not a second opinion about where
    Saturn actually is. One window, one peak: `agreement`'s multi-candidate
    shortlist has no clear meaning when the search space is this small, and a
    window this size has one basin in practice.

    `seed_drow`/`seed_dcol`/`radius` are in this function's own coordinates
    (work px, same as `select_shift`'s `anchor`) -- the caller converts from
    canvas px at the boundary, same discipline as `measure_chain_step`.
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


def measure_chain_step(
    prev_image: np.ndarray,
    image: np.ndarray,
    prev_zoom: float,
    zoom: float,
    prev_center: tuple[float, float],
    center: tuple[float, float],
    anchor: tuple[float, float] | None = None,
) -> PairShift:
    """How far this frame's content sits from the previous frame's, in canvas px.

    Both patches are cut at output scale, so the answer does not depend on which
    camera took them. `prev_center` is the previous frame's *corrected* centre,
    not its prediction: with SPICE off by 40 px at the p90 and 80 px at worst,
    cutting the patch around the prediction would let the error this is meant to
    measure push Saturn away from the patch centre.

    `anchor` (turn 21, KI-35), if given, is in *canvas* px like everything else
    here -- converted to work px once, at this boundary, since `select_shift`
    itself stays purely in the array's own coordinates.
    """
    work = work_size(prev_zoom, zoom)
    a = prepare_working(*working_patch(prev_image, prev_zoom, *prev_center, work))
    b = prepare_working(*working_patch(image, zoom, *center, work))
    per = config.REGISTER_CANVAS_PER_WORK_PX
    anchor_work = (anchor[0] / per, anchor[1] / per) if anchor is not None else None
    res = select_shift(a, b, anchor=anchor_work)
    return res._replace(drow=res.drow * per, dcol=res.dcol * per)


def drag_target(
    cog_row: float | None,
    cog_col: float | None,
    center_row: float,
    center_col: float,
    zoom: float,
) -> np.ndarray | None:
    """The CoG drag target, in canvas px relative to the frame's predicted centre.

    `(cog - centre) * zoom` -- how far the brightness centre of gravity sits
    from the frame's predicted centre, scaled to canvas pixels. Used both as
    the drag's pull target and the correlator's anchor (`stages/register.py`),
    and as `register_jump`'s measure of how far off-centre a frame ends up;
    extracted here so both callers compute the identical quantity rather than
    two copies of the same formula that can quietly drift apart (`KI-33`).

    `None` when there is no CoG for this frame (`cog_row is None`) -- nothing
    to drag toward, and nothing to measure against.
    """
    if cog_row is None:
        return None
    centre = np.array([center_row, center_col], dtype=float)
    return (np.array([cog_row, cog_col], dtype=float) - centre) * zoom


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
