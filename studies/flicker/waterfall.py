"""Histogram waterfall of an export's rendered frames.

Usage: waterfall.py RUN_DIR OUT_DIR

One column per film frame (left to right in film order), one row per grey
level (0 at the bottom, 255 at the top), colour = how many pixels of that frame
have that level. A strip under each panel colours the column by filter.

  hist.npy               raw per-frame 256-bin histograms (frames x 256)
  waterfall_all.png      every pixel, log counts, each column scaled to its own max
  waterfall_lit.png      only levels >= 20 (Saturn and rings, not sky or black
                         margin), each column scaled to its own max, so the
                         *shape* shows independent of how big Saturn is
  waterfall_<F>.png      the lit panel for one filter's frames only
"""

import csv
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

run, out = Path(sys.argv[1]), Path(sys.argv[2])
out.mkdir(parents=True, exist_ok=True)
rows = list(csv.DictReader(open(run / "frames.csv")))
images = sorted((run / "images").glob("image_*.png"))
assert len(images) == len(rows), (len(images), len(rows))

hist_path = out / "hist.npy"
if hist_path.exists():
    hist = np.load(hist_path)
else:
    hist = np.zeros((len(rows), 256), np.int64)
    for i, p in enumerate(images):
        a = np.asarray(Image.open(p).convert("L").reduce(4))
        hist[i] = np.bincount(a.ravel(), minlength=256)
        if i % 500 == 0:
            print(f"hist {i}/{len(images)}", flush=True)
    np.save(hist_path, hist)

FILTER_RGB = {
    "BLUE": (60, 110, 255),
    "VIOLET": (170, 70, 230),
    "GREEN": (40, 190, 70),
    "CLEAR": (255, 255, 255),
    "ORANGE": (255, 140, 0),
    "UV": (230, 60, 160),
}
# black -> purple -> orange -> pale yellow ramp
ANCHORS = np.array(
    [[0, 0, 0], [60, 15, 110], [190, 55, 80], [250, 150, 30], [252, 250, 190]], float
)


def ramp(v):
    x = np.clip(v, 0, 1) * (len(ANCHORS) - 1)
    lo = np.floor(x).astype(int).clip(0, len(ANCHORS) - 2)
    t = (x - lo)[..., None]
    return (ANCHORS[lo] * (1 - t) + ANCHORS[lo + 1] * t).astype(np.uint8)


def panel(h, idx, title, path, lit):
    h = h[idx].astype(float)
    if lit:
        h[:, :20] = 0
    v = np.log1p(h)
    v /= np.maximum(v.max(axis=1, keepdims=True), 1e-9)
    img = ramp(v.T[::-1])  # rows = grey level, 255 at the top
    img = np.repeat(img, 2, axis=0)  # 512 px tall
    strip = np.array(
        [
            FILTER_RGB.get(rows[i]["filter_name"], (90, 90, 90))
            if rows[i]["kind"] == "video"
            else (90, 90, 90)
            for i in idx
        ],
        np.uint8,
    )
    strip = np.repeat(strip[None], 24, axis=0)
    canvas = Image.new("RGB", (img.shape[1], img.shape[0] + 24 + 40), (20, 20, 20))
    canvas.paste(Image.fromarray(img), (0, 40))
    canvas.paste(Image.fromarray(strip), (0, 40 + img.shape[0]))
    d = ImageDraw.Draw(canvas)
    key = "   ".join(f"{k}" for k in FILTER_RGB)
    d.text((8, 4), f"{title}   (x = film frame, y = grey level 0..255)", fill=(230, 230, 230))
    d.text((8, 20), f"strip: filter colour; grey = dwell. {key}", fill=(200, 200, 200))
    for n, i in enumerate(idx):  # tick every 500 film frames
        if int(rows[i]["frame"]) % 500 == 0:
            d.line([(n, 40), (n, 46)], fill=(255, 255, 255))
            d.text((n + 2, 46), rows[i]["frame"].lstrip("0") or "0", fill=(255, 255, 255))
    canvas.save(path)
    print(f"wrote {path} ({len(idx)} columns)", flush=True)


everything = list(range(len(rows)))
panel(
    hist,
    everything,
    "All pixels, log count, per-column scaled",
    out / "waterfall_all.png",
    lit=False,
)
panel(
    hist,
    everything,
    "Levels >= 20 only (Saturn/rings), log count, per-column scaled",
    out / "waterfall_lit.png",
    lit=True,
)
for f in FILTER_RGB:
    idx = [i for i, r in enumerate(rows) if r["kind"] == "video" and r["filter_name"] == f]
    panel(
        hist,
        idx,
        f"{f} only - levels >= 20, per-column scaled",
        out / f"waterfall_{f}.png",
        lit=True,
    )


def lit_percentiles(h, qs):
    """Per-frame grey level at each quantile of the levels >= 20."""
    h = h.astype(float).copy()
    h[:, :20] = 0
    cdf = np.cumsum(h, axis=1)
    cdf /= np.maximum(cdf[:, -1:], 1)
    return np.stack([(cdf < q).sum(axis=1) for q in qs], axis=1)


def dots(path, q, label, xscale=1):
    """Each film frame's lit-pixel percentile as a filter-coloured dot."""
    pct = lit_percentiles(hist, [q])[:, 0]
    w, ph, top = int(len(rows) * xscale) + 1, 512, 40
    canvas = Image.new("RGB", (w, ph + top + 24), (15, 15, 15))
    d = ImageDraw.Draw(canvas)
    for lvl in range(0, 256, 32):  # grey-level grid
        y = top + ph - 1 - lvl * 2
        d.line([(0, y), (w, y)], fill=(45, 45, 45))
        d.text((2, y - 12), str(lvl), fill=(120, 120, 120))
    for i, r in enumerate(rows):
        if r["kind"] != "video":
            continue
        x, y = int(i * xscale), top + ph - 1 - int(pct[i]) * 2
        d.rectangle([x, y - 1, x + 1, y], fill=FILTER_RGB.get(r["filter_name"], (90, 90, 90)))
        if int(r["frame"]) % 500 == 0:
            d.text((x + 2, top + ph + 6), r["frame"].lstrip("0") or "0", fill=(220, 220, 220))
    d.text(
        (8, 4),
        f"{label} grey level of pixels >= 20 (Saturn/rings), one dot per film frame, "
        "coloured by filter; separated colour bands = filter flicker",
        fill=(230, 230, 230),
    )
    d.text((8, 20), "   ".join(FILTER_RGB), fill=(200, 200, 200))
    canvas.save(path)
    print(f"wrote {path}", flush=True)


dots(out / "median_by_filter.png", 0.5, "Median", xscale=0.25)
dots(out / "median_by_filter_fullres.png", 0.5, "Median", xscale=1)
dots(out / "p95_by_filter.png", 0.95, "95th-percentile", xscale=0.25)
