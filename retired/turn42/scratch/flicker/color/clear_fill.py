"""Grey CLEAR frames for the gaps in the colour film (off to the side).

Usage (from the repo root): clear_fill.py COLOR_DIR OUT_DIR [sample N]

Gaps: two consecutive colour frames (the PNGs in COLOR_DIR, named by UTC time)
further apart than GAP_FACTOR x the usual spacing there (the median of the 20
neighbouring gaps) and more than MIN_GAP. Inside a gap, the film's CLEAR frames
are thinned to that usual spacing, so the fill runs at the colour pace. Long
exposures (MAX_EXPOSURE_S and up, meant for the night side) are left out: they
blow the rings out to white.

Tone: the colour frames' black (median sky) and gamma 0.6. White is the colour
white of the neighbouring colour frames. GEOMED DN times the label's
REFLECTANCE_SCALING_FACTOR is reflectance, and CLEAR's factor is 10x smaller
than the colour filters', so CLEAR is converted to colour DN first; then rings
and night side come out as bright as in the colour frames next to them. The
vidicon clips the lit crescent in most CLEAR frames, leaving a plateau (at
least 3% of Saturn's pixels within 3% of its 99.7th percentile, the clip level
c; on the departure c is ~7% of the colour white, the rings 0.2-0.5 c). For those,
the range from KNEE x c up to c is lifted smoothly so the plateau lands at TOP
rather than full white and the gradient into it is stretched.
"""

import json
import sys
from pathlib import Path

import cv2
import numpy as np
import pandas as pd

from voyager_flyby import db
from voyager_flyby.placement import FrameSequence

sys.path.insert(0, str(Path(__file__).parent))
from common import CANVAS, MIN_OVERLAP, placed, sky_spread, subject_and_sky  # noqa: E402

RUN = Path("output/export_saturn_stabilized_20261118_031919")  # film frame list (CLEAR candidates)
GAP_FACTOR, MIN_GAP_MIN, NEIGHBOURS = 2.5, 60, 21
TOP = 0.9  # where the clipped plateau lands (230/255)
KNEE = 0.5  # the lift starts here (x clip); 0.75 speckles the plateau, 0.35 lifts the rings
MAX_EXPOSURE_S = 10.0
MAX_SKY_SPREAD = 0.1  # good frames < 0.02, dropout bands 0.2-4 (compose.py)

color_dir, out = Path(sys.argv[1]), Path(sys.argv[2])
sample = int(sys.argv[4]) if len(sys.argv) > 4 and sys.argv[3] == "sample" else None
(out / "frames").mkdir(parents=True, exist_ok=True)
conn = db.connect()
seq = FrameSequence.load(conn)

meta = pd.DataFrame([dict(r) for r in conn.execute(
    "SELECT product_id, filter_name, image_time, edit_mode_id, exposure_duration, pvl_json FROM image_metadata")])
meta["scale"] = [json.loads(j)["IMAGE"]["REFLECTANCE_SCALING_FACTOR"] for j in meta.pvl_json]
scale = dict(zip(meta.product_id, meta.scale, strict=True))
meta["t"] = pd.to_datetime(meta.image_time, utc=True, format="ISO8601")
edit_mode = dict(zip(meta.product_id, meta.edit_mode_id, strict=True))
film = set(pd.read_csv(RUN / "frames.csv").query("kind == 'video'").product_id)
clear = meta[meta.product_id.isin(film) & (meta.filter_name == "CLEAR")
             & (meta.exposure_duration < MAX_EXPOSURE_S)].sort_values("t")

col = pd.DataFrame({"path": sorted(color_dir.glob("color_*.png"))})
col["t"] = pd.to_datetime([p.name[6:21] for p in col.path], format="%Y%m%d_%H%M%S", utc=True)
col["anchor"] = [p.name[22:-4] for p in col.path]
col = col.sort_values("t").reset_index(drop=True)
gap_min = col.t.diff().dt.total_seconds() / 60
usual = gap_min.rolling(NEIGHBOURS, center=True, min_periods=5).median()


def placed_with_masks(pid):
    img, valid = placed(seq, edit_mode, pid)
    subj, sky = subject_and_sky(img, valid)
    black = float(np.median(img[sky])) if sky.mean() > 0.02 else 0.0
    return img - black, valid, subj, sky


white_cache = {}


def colour_white(i):
    """The white point colour frame i was drawn with, approximated by its
    reference channel's 99.7th percentile above black (compose.to_rgb)."""
    if i not in white_cache:
        lin, valid, _, _ = placed_with_masks(col.anchor[i])
        white_cache[i] = float(np.percentile(lin[valid], 99.7))
    return white_cache[i]


def tone(lin, valid, subj, white):
    v = lambda x: np.clip((x - 0.01 * white) / (0.99 * white), 0, 1) ** 0.6  # noqa: E731
    c = float(np.percentile(lin[subj], 99.7))
    clipped = (lin[subj] >= 0.97 * c).mean() >= 0.03
    y = v(lin)
    if clipped:
        u = lin / c
        s = np.clip((u - KNEE) / (1 - KNEE), 0, 1)
        s = s * s * (3 - 2 * s)  # smoothstep
        y = np.where(u >= 1, TOP, np.clip(y + (TOP - v(c)) * s, 0, 1))
    return (np.where(valid, y, 0) * 255).astype(np.uint8), clipped, c


rows = []
gaps = np.flatnonzero((gap_min > GAP_FACTOR * usual) & (gap_min > MIN_GAP_MIN))
for i in gaps:
    t0, t1, step = col.t[i - 1], col.t[i], pd.Timedelta(minutes=float(usual[i]))
    cand = clear[(clear.t > t0 + step / 2) & (clear.t < t1 - step / 2)]
    last, kept = t0, []
    for _, r in cand.iterrows():
        if r.t - last >= 0.95 * step:
            kept.append(r)
            last = r.t
    rows += [dict(gap=f"{t0:%m-%d %H:%M} -> {t1:%m-%d %H:%M}", before=i - 1, after=i, product_id=r.product_id,
                  t=r.t, frac=(r.t - t0) / (t1 - t0)) for r in kept]
plan = pd.DataFrame(rows)
print(f"{len(gaps)} gaps; {plan.gap.nunique()} have CLEAR frames; {len(plan)} CLEAR frames chosen", flush=True)
print(plan.groupby("gap", sort=False).size().to_string(), flush=True)
if sample:
    plan = plan.iloc[np.linspace(0, len(plan) - 1, sample).round().astype(int)]

log = []
for k, r in enumerate(plan.itertuples()):
    png = out / "frames" / f"clear_{r.t:%Y%m%d_%H%M%S}_{r.product_id}.png"
    if png.exists():
        continue
    lin, valid, subj, sky = placed_with_masks(r.product_id)
    lin = lin * scale[r.product_id] / scale[col.anchor[r.before]]  # into the colour frames' DN
    spread = sky_spread(lin, subj, sky) if subj.any() else np.inf
    if valid.mean() < MIN_OVERLAP or not subj.any() or spread > MAX_SKY_SPREAD:
        print(f"[{k + 1}/{len(plan)}] {r.product_id}: skipped (sky spread {spread:.3f})", flush=True)
        log.append(dict(product_id=r.product_id, t=r.t, skipped=True, spread=spread))
        continue
    white = (1 - r.frac) * colour_white(r.before) + r.frac * colour_white(r.after)
    g, clipped, c = tone(lin, valid, subj, max(white, 0))
    if not clipped:  # nothing clipped: draw it the way a colour frame is drawn, to its own top
        g, _, c = tone(lin, valid, subj, float(np.percentile(lin[valid], 99.7)))
    rgb = cv2.cvtColor(g, cv2.COLOR_GRAY2BGR)
    cv2.putText(rgb, f"{r.t:%Y-%m-%d %H:%M} UT   CLEAR (colour gap)", (10, CANVAS - 14),
                cv2.FONT_HERSHEY_SIMPLEX, 0.6, (200, 200, 200), 1, cv2.LINE_AA)
    cv2.imwrite(str(png), rgb)
    log.append(dict(product_id=r.product_id, t=r.t, skipped=False, spread=round(spread, 4), clipped=clipped,
                    clip_dn=round(c), white_dn=round(white), gap=r.gap))
    print(f"[{k + 1}/{len(plan)}] {r.t:%Y-%m-%d %H:%M} {r.product_id} clipped={clipped} c={c:.0f} W={white:.0f}",
          flush=True)
pd.DataFrame(log).to_csv(out / "clear_frames.csv", mode="a", header=not (out / "clear_frames.csv").exists(),
                         index=False)
