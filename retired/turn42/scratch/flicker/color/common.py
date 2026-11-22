"""Placement helpers shared by compose.py (colour groups) and clear_fill.py (CLEAR gap frames)."""

import functools
import pickle
import sys
from pathlib import Path

import cv2
import numpy as np

from voyager_flyby import config
from voyager_flyby.export import _place_saturn_stabilized, place_on_canvas

sys.path.insert(0, str(Path(__file__).parent.parent))
from saturn_mask import saturn_mask  # noqa: E402

CANVAS = 1000  # half the film's canvas
MIN_OVERLAP = 0.02  # skip a frame/group with less than this much valid canvas
# Partial-readout edit modes transmit only the middle of each line; the rest is
# fill that calibrates to ~-200 DN, not zero. GEOMED columns that hold real data
# (measured: 3:5 -> 215..780, 1:2 -> 262..732), trimmed by a few px.
TRANSMITTED_COLS = {"3:5": (220, 776), "1:2": (266, 728)}
RESEAU_DIR = Path(__file__).parent / "reseau"
RESEAU_RADIUS = 7  # GEOMED px; the painted-over patches are ~11 px across


def edge_zeros(img):
    """The exact-zero padding around a GEOMED frame: zero runs reaching in from
    any edge along rows or columns. (Not `img == 0`: dark sky is often DN 0.)"""
    z = img == 0

    def lead(a):  # True along each row up to its first non-zero
        return np.cumprod(a, axis=1).astype(bool)
    return lead(z) | lead(z[:, ::-1])[:, ::-1] | lead(z.T).T | lead(z.T[:, ::-1])[:, ::-1].T


def placed(seq, edit_mode, pid):
    """(placed float image, validity mask) on the half-size canvas.

    Missing data (exact-zero padding, off-frame) is filled with the frame's
    median before resampling and tracked in a separately resampled mask, so the
    Lanczos/bicubic filters never see a sentinel step and overshoot."""
    p = _place_saturn_stabilized(seq.row(pid, upto="override"))
    img = pickle.loads((config.REPO_ROOT / "data/cache/images" / f"{pid}.pkl").read_bytes()).astype(np.float32)
    ok = ~edge_zeros(img)
    if edit_mode.get(pid) in TRANSMITTED_COLS:
        lo, hi = TRANSMITTED_COLS[edit_mode[pid]]
        ok[:, :lo] = ok[:, hi:] = False
    img = np.where(ok, img, np.median(img[ok]))
    z = p.zoom * CANVAS / config.EXPORT_CANVAS_SIZE

    def put(a, fill):
        return place_on_canvas(a, z, p.rotation_deg, p.center_row, p.center_col, canvas=CANVAS, fill=fill)
    m = put(ok.astype(np.float32), 0.0) > 0.99
    return put(img, float(np.median(img))), cv2.erode(m.astype(np.uint8), np.ones((7, 7), np.uint8)).astype(bool)


@functools.cache
def _reseau(wide):
    return np.load(RESEAU_DIR / ("WIDE.npy" if wide else "NARROW.npy")).astype(np.float32)


def reseau(seq, pid, wide):
    """(where the archive painted over the reseau marks and the camera's fixed
    blemishes, 0..1; the reseau patch radius in canvas px). The patches sit at
    fixed GEOMED pixels per camera (KI-18; built by reseau_mask.py), placed
    exactly like the image."""
    p = _place_saturn_stabilized(seq.row(pid, upto="override"))
    z = p.zoom * CANVAS / config.EXPORT_CANVAS_SIZE
    m = place_on_canvas(_reseau(wide), z, p.rotation_deg, p.center_row, p.center_col, canvas=CANVAS, fill=0.0)
    return np.clip(m, 0, 1), RESEAU_RADIUS * z


def refill(img, patch, radius):
    """Rebuild each channel under its own reseau patches from the other channels.

    From each other channel g, the channel is predicted as mean + slope x (g -
    its mean), fitted by Gaussian-weighted least squares over the pixels where
    neither is patched (a guided filter with the patches held out). Inside the
    patch the predictions are evaluated on the other channels, which hold real
    data there when their patches fall elsewhere, and averaged, weighted towards
    the clean ones. Each prediction is already in this channel's units, so the
    weights can shift between channels without a step. Where all patches
    overlap, the archive's own smoothed data is used, but every channel then
    shares one shape, so the spot is not coloured. Needs two or more channels."""
    blur = lambda x: cv2.GaussianBlur(x, (0, 0), max(radius, 3.0))  # noqa: E731
    soften = lambda m: np.clip(cv2.GaussianBlur(m, (0, 0), max(radius / 5, 0.5)), 0, 1)  # noqa: E731
    patch = {f: soften(m) for f, m in patch.items()}
    out = {}
    for f, a in img.items():
        alpha = patch[f]
        if alpha.max() < 0.05:
            out[f] = a
            continue
        hole_free = (alpha < 0.05).astype(np.float32)
        fit, weight = 0.0, 0.0
        for g in (g for g in img if g != f):
            b = img[g]
            w = hole_free * (patch[g] < 0.05)
            W = blur(w) + 1e-6
            mean_f, mean_g = blur(a * w) / W, blur(b * w) / W
            cov = blur(a * b * w) / W - mean_f * mean_g
            var = blur(b * b * w) / W - mean_g ** 2
            eps = (0.02 * float(np.percentile(b, 99))) ** 2 + 1e-6
            c = np.clip(1 - 4 * patch[g], 0, 1) + 1e-3  # prefer clean, else any
            fit = fit + c * (mean_f + cov / (var + eps) * (b - mean_g))
            weight = weight + c
        out[f] = a * (1 - alpha) + fit / weight * alpha
    return out


def subject_and_sky(ref, valid):
    """Saturn+rings mask, and the sky well clear of it, within `valid`."""
    if valid.mean() < MIN_OVERLAP:
        return np.zeros_like(valid), np.zeros_like(valid)
    subj, _ = saturn_mask(np.where(valid, ref + 1e-3, -1e3).astype(np.float32))  # it reads 0 as padding
    sky = valid & ~cv2.dilate(subj.astype(np.uint8), np.ones((41, 41), np.uint8)).astype(bool)
    return subj, sky


def sky_spread(a, subj, sky, block=20):
    """Spread of the sky's block medians, as a fraction of Saturn's median."""
    h = a.shape[0] // block
    A = a[: h * block, : h * block].reshape(h, block, h, block).transpose(0, 2, 1, 3).reshape(h, h, -1)
    S = sky[: h * block, : h * block].reshape(h, block, h, block).transpose(0, 2, 1, 3).reshape(h, h, -1)
    full = S.mean(axis=-1) > 0.8
    meds = np.array([np.median(A[i, j][S[i, j]]) for i, j in zip(*np.nonzero(full))])
    sat = np.median(a[subj]) if subj.any() else np.nan
    if sat <= 0:
        return np.inf  # Saturn not brighter than black: a broken frame
    if meds.size < 20 or not np.isfinite(sat):
        return np.nan
    return (np.percentile(meds, 95) - np.percentile(meds, 5)) / sat
