"""The colour film's pixel work (turn 42): groups, channels, spot repair, tone, CLEAR fill.

Ported from the turn 41 prototype (`scratch/flicker/color/`, kept in tag
`retired-code-20261225` under `retired/turn42/`) with the same order of
operations, so it reproduces those frames. `export_colour` drives it; nothing
here touches the database or the disk except `placed`, which reads a frame's
pickle.

A colour frame is a **group**: the GREEN frame (or ORANGE, where there is no
GREEN nearby) and the nearest ORANGE, GREEN, BLUE and VIOLET frames of the same
camera within `COLOUR_MAX_DT_S`. Each channel is placed exactly as the film
places it (`export._place_saturn_stabilized` on the override-level row, scaled
to `COLOUR_CANVAS_PX`), shifted onto the reference channel by phase correlation,
repaired under its own repair-mask discs from the other channels (`refill`),
and toned. GEOMED DN are calibrated reflectance with the same scale factor for
every colour filter, so the channels share one white point and the colour is
not white-balanced by hand.

Where the film has no colour for a while, **CLEAR frames** fill the gap
(`plan_clear_fill`, `clear_tone`), converted into the colour frames' DN.

Pixel-sized constants are written for a 1000 px canvas and scaled by
`COLOUR_CANVAS_PX / 1000` (`px`).
"""

from __future__ import annotations

import pickle
from collections.abc import Callable
from pathlib import Path

import cv2
import numpy as np
import pandas as pd

from voyager_flyby import config
from voyager_flyby.export import _place_saturn_stabilized, place_on_canvas
from voyager_flyby.saturn_mask import saturn_mask
from voyager_flyby.stages.ingest import pickle_path
from voyager_flyby.stages.repair_mask import camera_of

FILTERS = ("ORANGE", "GREEN", "BLUE", "VIOLET")
CANDIDATES_PER_FILTER = 3  # a bad frame is replaced by the next-nearest of its filter


def scale() -> float:
    return config.COLOUR_CANVAS_PX / 1000.0


def px(n: float) -> int:
    """A size written for the 1000 px canvas, at the configured canvas size."""
    return max(1, int(round(n * scale())))


def zoom_for(placement) -> float:
    """The film's zoom, scaled from its canvas to the colour canvas."""
    return placement.zoom * config.COLOUR_CANVAS_PX / config.EXPORT_CANVAS_SIZE


# --------------------------------------------------------------------------
# placing a frame
# --------------------------------------------------------------------------


def edge_zeros(img: np.ndarray) -> np.ndarray:
    """The exact-zero padding around a GEOMED frame: zero runs reaching in from
    any edge along rows or columns. (Not `img == 0`: dark sky is often DN 0.)"""
    z = img == 0

    def lead(a):  # True along each row up to its first non-zero
        return np.cumprod(a, axis=1).astype(bool)

    return lead(z) | lead(z[:, ::-1])[:, ::-1] | lead(z.T).T | lead(z.T[:, ::-1])[:, ::-1].T


def placed(seq, edit_mode: dict, pid: str, images_dir: Path) -> tuple[np.ndarray, np.ndarray]:
    """(placed float image, validity mask) on the colour canvas.

    Missing data (exact-zero padding, untransmitted columns, off-frame) is
    filled with the frame's median before resampling and tracked in a separately
    resampled mask, so the resampling filters never see a sentinel step and
    overshoot."""
    p = _place_saturn_stabilized(seq.row(pid, upto="override"))
    img = pickle.loads(Path(pickle_path(images_dir, pid)).read_bytes()).astype(np.float32)
    return place_source(
        img, edit_mode.get(pid), zoom_for(p), p.rotation_deg, p.center_row, p.center_col
    )


def place_source(
    img: np.ndarray,
    edit_mode: str | None,
    zoom: float,
    rotation_deg: float,
    center_row: float,
    center_col: float,
) -> tuple[np.ndarray, np.ndarray]:
    """`placed`'s pixel work for a source frame and an explicit placement."""
    img = img.astype(np.float32)
    ok = ~edge_zeros(img)
    if edit_mode in config.COLOUR_TRANSMITTED_COLS:
        lo, hi = config.COLOUR_TRANSMITTED_COLS[edit_mode]
        ok[:, :lo] = ok[:, hi:] = False
    img = np.where(ok, img, np.median(img[ok]))
    canvas = config.COLOUR_CANVAS_PX

    def put(a, fill):
        return place_on_canvas(
            a, zoom, rotation_deg, center_row, center_col, canvas=canvas, fill=fill
        )

    m = put(ok.astype(np.float32), 0.0) > 0.99
    k = np.ones((px(7), px(7)), np.uint8)
    return put(img, float(np.median(img))), cv2.erode(m.astype(np.uint8), k).astype(bool)


def placed_repair_mask(seq, pid: str, mask: np.ndarray) -> tuple[np.ndarray, float]:
    """(where the archive repaired this frame, 0..1 on the colour canvas; the
    reseau patch radius in canvas px), placed exactly like the image."""
    p = _place_saturn_stabilized(seq.row(pid, upto="override"))
    return place_mask(mask, zoom_for(p), p.rotation_deg, p.center_row, p.center_col)


def place_mask(
    mask: np.ndarray, zoom: float, rotation_deg: float, center_row: float, center_col: float
) -> tuple[np.ndarray, float]:
    """`placed_repair_mask`'s pixel work for an explicit placement."""
    m = place_on_canvas(
        mask.astype(np.float32),
        zoom,
        rotation_deg,
        center_row,
        center_col,
        canvas=config.COLOUR_CANVAS_PX,
        fill=0.0,
    )
    return np.clip(m, 0, 1), config.REPAIR_RESEAU_RADIUS_PX * zoom


# --------------------------------------------------------------------------
# Saturn, the sky, and broken frames
# --------------------------------------------------------------------------


def subject_and_sky(ref: np.ndarray, valid: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Saturn+rings mask, and the sky well clear of it, within `valid`."""
    if valid.mean() < config.COLOUR_MIN_OVERLAP:
        return np.zeros_like(valid), np.zeros_like(valid)
    # saturn_mask reads 0 as padding, so the invalid area is pushed far below it
    subj, _ = saturn_mask(np.where(valid, ref + 1e-3, -1e3).astype(np.float32))
    k = np.ones((px(41), px(41)), np.uint8)
    sky = valid & ~cv2.dilate(subj.astype(np.uint8), k).astype(bool)
    return subj, sky


def sky_spread(a: np.ndarray, subj: np.ndarray, sky: np.ndarray) -> float:
    """Spread (p95 - p5) of the sky's block medians, as a fraction of Saturn's
    median: near 0 for a flat sky, large for a background step or bad lines.
    inf when Saturn is not brighter than black (a broken frame); nan when there
    is too little sky or no Saturn to judge."""
    block = px(20)
    h = a.shape[0] // block
    A = a[: h * block, : h * block].reshape(h, block, h, block).transpose(0, 2, 1, 3)
    S = sky[: h * block, : h * block].reshape(h, block, h, block).transpose(0, 2, 1, 3)
    A, S = A.reshape(h, h, -1), S.reshape(h, h, -1)
    full = S.mean(axis=-1) > 0.8
    meds = np.array([np.median(A[i, j][S[i, j]]) for i, j in zip(*np.nonzero(full), strict=True)])
    sat = np.median(a[subj]) if subj.any() else np.nan
    if sat <= 0:
        return np.inf
    if meds.size < 20 or not np.isfinite(sat):
        return np.nan
    return (np.percentile(meds, 95) - np.percentile(meds, 5)) / sat


# --------------------------------------------------------------------------
# colour groups
# --------------------------------------------------------------------------


def frame_table(rows: list[dict]) -> pd.DataFrame:
    """The film's frames as a time-sorted table: product_id, filter_name,
    instrument_name, t (UTC)."""
    d = pd.DataFrame(rows)
    d["t"] = pd.to_datetime(d.image_time, utc=True, format="ISO8601")
    return d.sort_values("t").reset_index(drop=True)


def candidates(d: pd.DataFrame, row, filt: str) -> list:
    """Up to CANDIDATES_PER_FILTER frames of `filt` from row's camera within
    COLOUR_MAX_DT_S, nearest first."""
    c = d[(d.instrument_name == row.instrument_name) & (d.filter_name == filt)]
    dt = (c.t - row.t).abs().dt.total_seconds()
    near = dt[dt <= config.COLOUR_MAX_DT_S].sort_values().index[:CANDIDATES_PER_FILTER]
    return [c.loc[i] for i in near]


def plan_groups(d: pd.DataFrame) -> list[dict]:
    """Every colour group, in time order: {filter: candidate rows, nearest first}.

    Every GREEN frame anchors one, and every ORANGE frame with no GREEN within
    COLOUR_MAX_DT_S (the late-Oct/early-Nov wide-angle B-V-O cycle). A group
    needs a BLUE or a VIOLET."""
    groups = []
    for _, a in d[d.filter_name.isin(["GREEN", "ORANGE"])].iterrows():
        if a.filter_name == "ORANGE" and candidates(d, a, "GREEN"):
            continue
        g = {f: candidates(d, a, f) for f in FILTERS}
        if g["BLUE"] or g["VIOLET"]:
            groups.append(g)
    return groups


def anchor_of(g: dict):
    """The group's reference frame: its nearest GREEN, else its nearest ORANGE."""
    return g["GREEN"][0] if g["GREEN"] else g["ORANGE"][0]


def tag(row) -> str:
    """`YYYYmmdd_HHMMSS_<product_id>`: a frame's file name stem, and its sort key."""
    return f"{row.t:%Y%m%d_%H%M%S}_{row.product_id}"


def choose(g: dict, place: Callable) -> tuple[dict | None, list[str]]:
    """Place the nearest frame of each filter; swap out frames with a bad sky.

    Returns ({filter: (row, placed image, valid)}, rejected product ids), or
    (None, rejected) when no reference channel survives."""
    pick = {f: 0 for f in FILTERS if g[f]}
    pl = {f: place(g[f][0].product_id) for f in pick}
    rejected = []
    for _ in range(3):
        valid = np.logical_and.reduce([m for _, m in pl.values()])
        ref = "GREEN" if "GREEN" in pl else "ORANGE" if "ORANGE" in pl else None
        if ref is None:
            return None, rejected
        subj, sky = subject_and_sky(pl[ref][0], valid)
        spread = {f: sky_spread(a, subj, sky) for f, (a, _) in pl.items()}
        ok = [s for s in spread.values() if np.isfinite(s)]
        limit = (
            max(config.COLOUR_SKY_SPREAD_MIN, config.COLOUR_SKY_SPREAD_FACTOR * np.median(ok))
            if ok
            else np.inf
        )
        bad = [f for f, s in spread.items() if s > limit]
        if not bad:
            break
        for f in bad:
            rejected.append(g[f][pick[f]].product_id)
            pick[f] += 1
            if pick[f] < len(g[f]):
                pl[f] = place(g[f][pick[f]].product_id)
            else:
                del pl[f], pick[f]
    return {f: (g[f][pick[f]], *pl[f]) for f in pl}, rejected


def shift_onto(ref: np.ndarray, mov: np.ndarray, valid: np.ndarray):
    """Phase-correlation shift that moves `mov` onto `ref`, measured only where
    both have data (soft-edged, so the shared boundary adds no structure).
    Returns (shifted image, (dx, dy, response)); dx, dy are nan when the shift
    was refused."""
    eroded = cv2.erode(valid.astype(np.uint8), np.ones((px(31), px(31)), np.uint8))
    taper = cv2.GaussianBlur(eroded.astype(np.float32), (0, 0), 8 * scale())

    def prep(x):
        lo, hi = np.percentile(x[valid], [5, 99.5])
        v = np.clip((x - lo) / (hi - lo + 1e-9), 0, 1).astype(np.float32)
        return (v - (v * taper).sum() / taper.sum()) * taper

    (dx, dy), resp = cv2.phaseCorrelate(prep(mov), prep(ref))
    limit = config.COLOUR_MAX_SHIFT_PX * scale()
    if abs(dx) > limit or abs(dy) > limit or resp < config.COLOUR_MIN_SHIFT_RESPONSE:
        return mov, (np.nan, np.nan, resp)
    m = np.float32([[1, 0, dx], [0, 1, dy]])
    size = mov.shape[::-1]
    shifted = cv2.warpAffine(mov, m, size, flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
    return shifted, (dx, dy, resp)


def refill(img: dict, patch: dict, radius: float) -> dict:
    """Rebuild each channel under its own repair-mask patches from the other channels.

    From each other channel g, the channel is predicted as mean + slope x (g -
    its mean), fitted by Gaussian-weighted least squares over the pixels where
    neither is patched (a guided filter with the patches held out). Inside the
    patch the predictions are evaluated on the other channels, which hold real
    data there when their patches fall elsewhere (each filter frame is pointed
    differently), and averaged, weighted towards the clean ones. Each prediction
    is already in this channel's units, so the weights can shift between
    channels without a step. Where all patches overlap, the archive's own
    smoothed data is used, but every channel then shares one shape, so the spot
    is not coloured. Needs two or more channels."""

    def blur(x):
        return cv2.GaussianBlur(x, (0, 0), max(radius, 3.0))

    def soften(m):
        return np.clip(cv2.GaussianBlur(m, (0, 0), max(radius / 5, 0.5)), 0, 1)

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
            var = blur(b * b * w) / W - mean_g**2
            eps = (0.02 * float(np.percentile(b, 99))) ** 2 + 1e-6
            c = np.clip(1 - 4 * patch[g], 0, 1) + 1e-3  # prefer clean, else any
            fit = fit + c * (mean_f + cov / (var + eps) * (b - mean_g))
            weight = weight + c
        out[f] = a * (1 - alpha) + fit / weight * alpha
    return out


def to_rgb(r, g, b, valid, sky, saturation: float) -> np.ndarray:
    """uint8 RGB: each channel less its own sky median, one shared white, one gamma."""
    stack = np.stack([r, g, b], axis=-1)
    black = np.array([np.median(c[sky]) if sky.mean() > 0.02 else 0.0 for c in (r, g, b)])
    lin = np.where(valid[..., None], stack - black, 0)
    white = np.percentile(lin[valid].max(axis=-1), config.COLOUR_WHITE_PERCENTILE)
    v = np.clip((lin - 0.01 * white) / (0.99 * white), 0, 1) ** config.COLOUR_GAMMA
    if saturation != 1.0:
        lum = v.mean(axis=-1, keepdims=True)
        v = np.clip(lum + saturation * (v - lum), 0, 1)
    return (v * 255).astype(np.uint8)


CAPTION_MIDDLE_CHARS = 11  # "span NN min", "dwell still", or blank


def caption_text(t, distance_km: float, speed_km_s: float, middle: str = "") -> str:
    """The caption, every field a fixed number of characters: UTC date and
    12-hour time, `middle` padded, speed to 5 significant figures (15-26 km/s in
    this film), distance in thousands of km."""
    return (
        f"{t:%m/%d/%Y %I:%M %p}   {middle:<{CAPTION_MIDDLE_CHARS}}   "
        f"{speed_km_s:6.3f} km/s   {distance_km / 1000:>7,.0f} thousand km"
    )


def caption(bgr: np.ndarray, text: str) -> None:
    """Burn `text` in bottom left, one character per fixed-width cell. Hershey
    glyphs are proportional (a space is half a digit), so drawn as one string a
    field that changes would shift everything after it. The Hershey comma is a
    dot at this size and reads as a decimal point, so it is drawn as a stroke
    from the baseline down and to the left."""
    font, size, thick = cv2.FONT_HERSHEY_SIMPLEX, 0.6 * scale(), px(1)
    pitch, x0, y = px(12), px(10), bgr.shape[0] - px(14)
    colour = tuple(reversed(config.COLOUR_CAPTION_RGB))
    for i, ch in enumerate(text):
        if ch == ",":
            cx = x0 + i * pitch + pitch // 2
            top, tail = (cx, y - px(1)), (cx - px(3), y + px(5))
            cv2.line(bgr, top, tail, colour, max(thick, px(2)), cv2.LINE_AA)
        elif ch != " ":
            w = cv2.getTextSize(ch, font, size, thick)[0][0]
            x = x0 + i * pitch + (pitch - w) // 2
            cv2.putText(bgr, ch, (x, y), font, size, colour, thick, cv2.LINE_AA)


def compose_group(g: dict, seq, place: Callable, masks: dict, telemetry: dict, note: str = ""):
    """One colour frame: (BGR uint8 image, record) or (None, why it was skipped).

    `place(pid)` -> (placed image, valid); `masks` maps "WAC"/"NAC" to that
    camera's repair mask; `telemetry` maps product_id -> (distance_km,
    speed_km_s), from `spice_geometry`; `note` is appended to the caption."""
    ch, rejected = choose(g, place)
    if ch is None:
        return None, "no reference channel"
    ref_name = "GREEN" if "GREEN" in ch else "ORANGE"
    if "BLUE" not in ch and "VIOLET" not in ch:
        return None, "no blue channel"
    valid = np.logical_and.reduce([m for _, _, m in ch.values()])
    img = {f: a for f, (_, a, _) in ch.items()}
    shifts = {f: None for f in img if f != ref_name}
    placed_patch = {
        f: placed_repair_mask(seq, s.product_id, masks[camera_of(s.instrument_name)])
        for f, (s, _, _) in ch.items()
    }
    patch = {f: m for f, (m, _) in placed_patch.items()}
    size = (config.COLOUR_CANVAS_PX, config.COLOUR_CANVAS_PX)
    for f in shifts:
        img[f], shifts[f] = shift_onto(img[ref_name], img[f], valid)
        if np.isfinite(shifts[f][0]):
            m = np.float32([[1, 0, shifts[f][0]], [0, 1, shifts[f][1]]])
            patch[f] = cv2.warpAffine(patch[f], m, size, flags=cv2.INTER_LINEAR)
    img = refill(img, patch, placed_patch[ref_name][1])
    k = np.ones((px(51), px(51)), np.uint8)  # room for the shifts
    valid = cv2.erode(valid.astype(np.uint8), k).astype(bool)
    if valid.mean() < config.COLOUR_MIN_OVERLAP:
        return None, "frames barely overlap"
    _, sky = subject_and_sky(img[ref_name], valid)
    g_o, g_b = config.COLOUR_G_FROM_O_AND_B
    if "BLUE" in img:
        B, bsrc = img["BLUE"], "B"
    else:
        B, bsrc = config.COLOUR_B_PER_V * img["VIOLET"], f"{config.COLOUR_B_PER_V:g}V"
    G, gsrc = (img["GREEN"], "G") if "GREEN" in img else (g_o * img["ORANGE"] + g_b * B, "synth")
    if "ORANGE" in img:
        R, rsrc = img["ORANGE"], "O"
    else:
        R, rsrc = G + config.COLOUR_R_FROM_G_MINUS_B * (G - B), "synth"
    used = {f: s for f, (s, _, _) in ch.items()}
    times = [s.t for s in used.values()]
    anchor = used[ref_name]
    span = (max(times) - min(times)).total_seconds() / 60
    dist, speed = telemetry[anchor.product_id]
    text = caption_text(anchor.t, dist, speed, f"span {span:2.0f} min")
    bgr = cv2.cvtColor(to_rgb(R, G, B, valid, sky, config.COLOUR_SATURATION), cv2.COLOR_RGB2BGR)
    caption(bgr, text + note)
    record = dict(
        anchor=anchor.product_id,
        t=anchor.t,
        r=rsrc,
        g=gsrc,
        b=bsrc,
        span_min=round(span, 1),
        rejected=" ".join(rejected),
        **{f"{f}_pid": s.product_id for f, s in used.items()},
        **{f"{f}_shift": f"{s[0]:+.2f},{s[1]:+.2f},{s[2]:.2f}" for f, s in shifts.items()},
    )
    return bgr, record


GROUP_COLUMNS = [
    "film_index",
    "anchor",
    "t",
    "r",
    "g",
    "b",
    "span_min",
    "rejected",
    *[f"{f}_pid" for f in FILTERS],
    *[f"{f}_shift" for f in FILTERS],
]


# --------------------------------------------------------------------------
# CLEAR fill
# --------------------------------------------------------------------------


def clear_candidates(meta: pd.DataFrame, film: set[str]) -> pd.DataFrame:
    """The film's CLEAR frames shorter than CLEAR_FILL_MAX_EXPOSURE_S, by time.
    (Long exposures are for the night side, and blow the rings out to white.)"""
    keep = (
        meta.product_id.isin(film)
        & (meta.filter_name == "CLEAR")
        & (meta.exposure_duration < config.CLEAR_FILL_MAX_EXPOSURE_S)
    )
    return meta[keep].sort_values("t")


def plan_clear_fill(colour: pd.DataFrame, clear: pd.DataFrame) -> pd.DataFrame:
    """The CLEAR frames that fill the colour film's gaps.

    `colour`: the rendered colour frames (t to the second, anchor), time-sorted
    with a fresh index. `clear`: the candidate CLEAR frames (product_id, t),
    time-sorted. A gap is a step further than CLEAR_FILL_GAP_FACTOR x the usual
    spacing there (the median of CLEAR_FILL_NEIGHBOURS steps) and more than
    CLEAR_FILL_MIN_GAP_MIN; inside it, CLEAR frames are thinned to that usual
    spacing, so the fill runs at the colour pace. Returns one row per chosen
    frame: gap, before, after (indices into `colour`), product_id, t, frac (how
    far through the gap)."""
    gap_min = colour.t.diff().dt.total_seconds() / 60
    usual = gap_min.rolling(config.CLEAR_FILL_NEIGHBOURS, center=True, min_periods=5).median()
    gaps = np.flatnonzero(
        (gap_min > config.CLEAR_FILL_GAP_FACTOR * usual) & (gap_min > config.CLEAR_FILL_MIN_GAP_MIN)
    )
    rows = []
    for i in gaps:
        t0, t1, step = colour.t[i - 1], colour.t[i], pd.Timedelta(minutes=float(usual[i]))
        cand = clear[(clear.t > t0 + step / 2) & (clear.t < t1 - step / 2)]
        last, kept = t0, []
        for _, r in cand.iterrows():
            if r.t - last >= 0.95 * step:
                kept.append(r)
                last = r.t
        rows += [
            dict(
                gap=f"{t0:%m-%d %H:%M} -> {t1:%m-%d %H:%M}",
                before=i - 1,
                after=i,
                product_id=r.product_id,
                t=r.t,
                frac=(r.t - t0) / (t1 - t0),
            )
            for r in kept
        ]
    return pd.DataFrame(rows, columns=["gap", "before", "after", "product_id", "t", "frac"])


def clear_tone(lin, valid, subj, white):
    """A CLEAR frame drawn the way a colour frame is: black at 0, gamma
    COLOUR_GAMMA, white at `white`. Where the vidicon clipped the lit crescent (a
    plateau: at least 3% of Saturn within 3% of its 99.7th percentile, the clip
    level c), the range from CLEAR_FILL_KNEE x c up to c is lifted smoothly so
    the plateau lands at CLEAR_FILL_TOP. Returns (uint8 grey, clipped?, c)."""

    def v(x):
        return np.clip((x - 0.01 * white) / (0.99 * white), 0, 1) ** config.COLOUR_GAMMA

    c = float(np.percentile(lin[subj], 99.7))
    clipped = (lin[subj] >= 0.97 * c).mean() >= 0.03
    y = v(lin)
    if clipped:
        top, knee = config.CLEAR_FILL_TOP, config.CLEAR_FILL_KNEE
        u = lin / c
        s = np.clip((u - knee) / (1 - knee), 0, 1)
        s = s * s * (3 - 2 * s)  # smoothstep
        y = np.where(u >= 1, top, np.clip(y + (top - v(c)) * s, 0, 1))
    return (np.where(valid, y, 0) * 255).astype(np.uint8), clipped, c
