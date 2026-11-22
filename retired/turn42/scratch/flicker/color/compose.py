"""Colour composites from temporally adjacent filter frames (off to the side).

Usage (from the repo root): compose.py OUT_DIR [sample N | all]

Groups: every GREEN frame is an anchor (and every ORANGE frame with no GREEN
within MAX_DT, for the late-Oct/early-Nov wide-angle B-V-O cycle). Each anchor
takes, per other filter, the nearest frame from the same camera within MAX_DT.
Channels:
    R = ORANGE     else G + 0.29 (G - B)    (departure: no ORANGE)
    G = GREEN      else 0.775 O + 0.225 B   (B-V-O cycle: no GREEN)
    B = BLUE       else 1.45 x VIOLET       (Saturn's B/V ratio, measured)
The fallbacks interpolate linearly in wavelength (O 591, G 566, B 480 nm) and
are marked "synth" in the label.

GEOMED DN are calibrated reflectance with the same scale factor
(REFLECTANCE_SCALING_FACTOR 0.0003345) for every colour filter, so the
channels share one white point and the colour is not white-balanced by hand.
Black is each channel's own median sky level (some frames sit 100-200 DN
below zero).

Bad frames: a frame whose sky is not flat (a background step or a band of bad
lines) is replaced by the next-nearest frame of that filter, or dropped. The
test is the spread (p95 - p5) of 20 px sky-block medians as a fraction of
Saturn's median, flagged at 3x the group's median spread and at least 0.05;
good approach frames sit under 0.02, bad ones at 0.2-4.

Alignment: each channel is placed exactly as the film places it (the composed
override-level transform, at half the canvas size), then shifted onto the
reference (GREEN, else ORANGE) by phase correlation over the shared area.

Reseau patches (KI-18): each channel's painted-over reseau marks are rebuilt
from the other channels (common.refill) before the channels are combined.

Modes: sample N (evenly spaced groups), range T0 T1 (anchors in [T0, T1)), all.
"""

import sys
from pathlib import Path

import cv2
import numpy as np
import pandas as pd

from voyager_flyby import db
from voyager_flyby.placement import FrameSequence

sys.path.insert(0, str(Path(__file__).parent))
from common import CANVAS, MIN_OVERLAP, refill, reseau, sky_spread, subject_and_sky  # noqa: E402
from common import placed as _placed  # noqa: E402

MAX_DT = 20 * 60  # s; one approach B-O-G-U-V cycle is ~28 min
B_PER_V = 1.45
FILTERS = ("ORANGE", "GREEN", "BLUE", "VIOLET")
RUN = Path("output/export_saturn_stabilized_20261118_031919")

out = Path(sys.argv[1])
mode = sys.argv[2] if len(sys.argv) > 2 else "sample"
out.mkdir(parents=True, exist_ok=True)
conn = db.connect()
seq = FrameSequence.load(conn)
film_frame = dict(pd.read_csv(RUN / "frames.csv").query("kind == 'video'")[["product_id", "frame"]].values)

d = pd.DataFrame([dict(r) for r in conn.execute(
    "SELECT product_id, filter_name, instrument_name, image_time, edit_mode_id FROM image_metadata WHERE is_used = 1")])
d = d[d.product_id.isin(set(seq))].copy()
d["t"] = pd.to_datetime(d.image_time, utc=True, format="ISO8601")
d = d.sort_values("t").reset_index(drop=True)
edit_mode = dict(zip(d.product_id, d.edit_mode_id))


def candidates(row, filt, k=3):
    """Up to k frames of `filt` from row's camera within MAX_DT, nearest first."""
    c = d[(d.instrument_name == row.instrument_name) & (d.filter_name == filt)]
    dt = (c.t - row.t).abs().dt.total_seconds()
    return [c.loc[i] for i in dt[dt <= MAX_DT].sort_values().index[:k]]


groups = []
for _, a in d[d.filter_name.isin(["GREEN", "ORANGE"])].iterrows():
    if a.filter_name == "ORANGE" and candidates(a, "GREEN"):
        continue
    g = {f: candidates(a, f) for f in FILTERS}
    if g["BLUE"] or g["VIOLET"]:
        groups.append(g)
print(f"{len(groups)} colour groups", flush=True)
if mode == "sample":
    n = int(sys.argv[3]) if len(sys.argv) > 3 else 24
    groups = [groups[i] for i in np.linspace(0, len(groups) - 1, n).round().astype(int)]
elif mode == "range":
    t0, t1 = (pd.Timestamp(x, tz="UTC") for x in sys.argv[3:5])
    groups = [g for g in groups if t0 <= (g["GREEN"] or g["ORANGE"])[0].t < t1]


def placed(pid):
    return _placed(seq, edit_mode, pid)


def choose(g):
    """Place the nearest frame of each filter; swap out frames with a bad sky."""
    pick = {f: 0 for f in FILTERS if g[f]}
    pl = {f: placed(g[f][0].product_id) for f in pick}
    rejected = []
    for _ in range(3):
        valid = np.logical_and.reduce([m for _, m in pl.values()])
        ref = "GREEN" if "GREEN" in pl else "ORANGE" if "ORANGE" in pl else None
        if ref is None:
            return None, rejected
        subj, sky = subject_and_sky(pl[ref][0], valid)
        spread = {f: sky_spread(a, subj, sky) for f, (a, _) in pl.items()}
        ok = [s for s in spread.values() if np.isfinite(s)]
        limit = max(0.05, 3 * np.median(ok)) if ok else np.inf
        bad = [f for f, s in spread.items() if s > limit]
        if not bad:
            break
        for f in bad:
            rejected.append(g[f][pick[f]].product_id)
            pick[f] += 1
            if pick[f] < len(g[f]):
                pl[f] = placed(g[f][pick[f]].product_id)
            else:
                del pl[f], pick[f]
    return {f: (g[f][pick[f]], *pl[f]) for f in pl}, rejected


def shift_onto(ref, mov, valid):
    """Phase-correlation shift that moves `mov` onto `ref`, measured only where
    both have data (soft-edged, so the shared boundary adds no structure)."""
    taper = cv2.GaussianBlur(cv2.erode(valid.astype(np.uint8), np.ones((31, 31), np.uint8)).astype(np.float32),
                             (0, 0), 8)

    def prep(x):
        lo, hi = np.percentile(x[valid], [5, 99.5])
        v = np.clip((x - lo) / (hi - lo + 1e-9), 0, 1).astype(np.float32)
        return (v - (v * taper).sum() / taper.sum()) * taper
    (dx, dy), resp = cv2.phaseCorrelate(prep(mov), prep(ref))
    if abs(dx) > 25 or abs(dy) > 25 or resp < 0.05:
        return mov, (np.nan, np.nan, resp)
    m = np.float32([[1, 0, dx], [0, 1, dy]])
    return cv2.warpAffine(mov, m, (CANVAS, CANVAS), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE), (dx, dy, resp)


def to_rgb(r, g, b, valid, sky, enhance=1.0):
    stack = np.stack([r, g, b], axis=-1)
    black = np.array([np.median(c[sky]) if sky.mean() > 0.02 else 0.0 for c in (r, g, b)])
    lin = np.where(valid[..., None], stack - black, 0)
    white = np.percentile(lin[valid].max(axis=-1), 99.7)
    v = np.clip((lin - 0.01 * white) / (0.99 * white), 0, 1) ** 0.6  # one curve for all channels keeps the hue
    if enhance != 1.0:
        lum = v.mean(axis=-1, keepdims=True)
        v = np.clip(lum + enhance * (v - lum), 0, 1)
    return (v * 255).astype(np.uint8)


csv_path = out / "groups.csv"
for k, g in enumerate(groups):
    first = g["GREEN"][0] if g["GREEN"] else g["ORANGE"][0]
    if (out / "enhanced" / f"color_{first.t:%Y%m%d_%H%M%S}_{first.product_id}.png").exists():
        continue  # resume
    try:
        ch, rejected = choose(g)
    except Exception as e:  # one odd group must not end a 30-minute run
        print(f"[{k + 1}/{len(groups)}] {first.product_id}: skipped, {type(e).__name__}: {e}", flush=True)
        continue
    if ch is None:
        continue
    ref_name = "GREEN" if "GREEN" in ch else "ORANGE"
    if "BLUE" not in ch and "VIOLET" not in ch:
        continue
    valid = np.logical_and.reduce([m for _, _, m in ch.values()])
    img = {f: a for f, (_, a, _) in ch.items()}
    shifts = {f: None for f in img if f != ref_name}
    placed_patch = {f: reseau(seq, s.product_id, "WIDE" in s.instrument_name) for f, (s, _, _) in ch.items()}
    patch = {f: m for f, (m, _) in placed_patch.items()}
    for f in shifts:
        img[f], shifts[f] = shift_onto(img[ref_name], img[f], valid)
        if np.isfinite(shifts[f][0]):
            m = np.float32([[1, 0, shifts[f][0]], [0, 1, shifts[f][1]]])
            patch[f] = cv2.warpAffine(patch[f], m, (CANVAS, CANVAS), flags=cv2.INTER_LINEAR)
    img = refill(img, patch, placed_patch[ref_name][1])
    valid = cv2.erode(valid.astype(np.uint8), np.ones((51, 51), np.uint8)).astype(bool)  # room for the shifts
    if valid.mean() < MIN_OVERLAP:
        print(f"[{k + 1}/{len(groups)}] {first.product_id}: skipped, frames barely overlap", flush=True)
        continue
    _, sky = subject_and_sky(img[ref_name], valid)
    B, bsrc = (img["BLUE"], "B") if "BLUE" in img else (B_PER_V * img["VIOLET"], "1.45V")
    G, gsrc = (img["GREEN"], "G") if "GREEN" in img else (0.775 * img["ORANGE"] + 0.225 * B, "synth")
    R, rsrc = (img["ORANGE"], "O") if "ORANGE" in img else (G + 0.29 * (G - B), "synth")
    used = {f: s for f, (s, _, _) in ch.items()}
    times = [s.t for s in used.values()]
    anchor = used[ref_name]
    frame = film_frame.get(anchor.product_id, -1)
    span = (max(times) - min(times)).total_seconds() / 60
    tag = f"{anchor.t:%Y%m%d_%H%M%S}_{anchor.product_id}"
    caption = f"{anchor.t:%Y-%m-%d %H:%M} UT   R={rsrc} G={gsrc} B={bsrc}   span {span:.0f} min"
    for name, enh in (("natural", 1.0), ("enhanced", 2.5)):
        rgb = cv2.cvtColor(to_rgb(R, G, B, valid, sky, enh), cv2.COLOR_RGB2BGR)
        cv2.putText(rgb, caption, (10, CANVAS - 14), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (200, 200, 200), 1, cv2.LINE_AA)
        (out / name).mkdir(exist_ok=True)
        cv2.imwrite(str(out / name / f"color_{tag}.png"), rgb)
    row = (dict(film_frame=frame, anchor=anchor.product_id, t=anchor.t, r=rsrc, g=gsrc, b=bsrc,
                     span_min=round(span, 1), rejected=" ".join(rejected),
                     **{f"{f}_pid": s.product_id for f, s in used.items()},
                     **{f"{f}_shift": f"{s[0]:+.2f},{s[1]:+.2f},{s[2]:.2f}" for f, s in shifts.items()}))
    cols = ["film_frame", "anchor", "t", "r", "g", "b", "span_min", "rejected",
            *[f"{f}_pid" for f in FILTERS], *[f"{f}_shift" for f in FILTERS]]
    pd.DataFrame([row]).reindex(columns=cols).to_csv(csv_path, mode="a", header=not csv_path.exists(), index=False)
    print(f"[{k + 1}/{len(groups)}] film {frame} {caption}" + (f"  rejected {rejected}" if rejected else ""),
          flush=True)
