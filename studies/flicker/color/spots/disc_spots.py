"""Big soft colour anomalies on Saturn's lit disc (diagnostic).

Usage: disc_spots.py PNG_DIR OUT_CSV
"""

import sys
from pathlib import Path

import cv2
import numpy as np
import pandas as pd

rows = []
for p in sorted(Path(sys.argv[1]).glob("colo*r_*.png")):  # color_ (prototype) or colour_
    a = cv2.GaussianBlur(cv2.imread(str(p)).astype(np.float32)[:-30], (0, 0), 2)
    lum = a.mean(axis=2)
    lit = cv2.erode((lum > 60).astype(np.uint8), np.ones((25, 25), np.uint8)).astype(bool)
    if lit.sum() < 5000:
        continue
    ratio = a / np.maximum(lum, 1)[..., None]  # colour, brightness removed
    bg = np.stack([cv2.blur(ratio[..., c], (61, 61)) for c in range(3)], -1)
    d = np.abs(ratio - bg).max(axis=2) * lit
    m = (d > 0.06).astype(np.uint8)
    n, lab, st, cen = cv2.connectedComponentsWithStats(m, 8)
    for k in range(1, n):
        area = st[k, cv2.CC_STAT_AREA]
        w, h = st[k, cv2.CC_STAT_WIDTH], st[k, cv2.CC_STAT_HEIGHT]
        if (
            40 <= area
            and w < 90
            and h < 90
            and area / (w * h) > 0.4
            and min(w, h) > 0.4 * max(w, h)
        ):
            ys, xs = np.nonzero(lab == k)
            rows.append(
                dict(
                    file=p.name,
                    x=int(cen[k, 0]),
                    y=int(cen[k, 1]),
                    area=int(area),
                    w=int(w),
                    h=int(h),
                    peak=float(d[ys, xs].max()),
                    rgb=tuple(int(v) for v in a[ys, xs].mean(0)[::-1]),
                )
            )
pd.DataFrame(rows).to_csv(sys.argv[2], index=False)
print(len(rows), "blobs in", len({r["file"] for r in rows}), "frames")
