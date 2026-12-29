"""Rank colour frames by small, strongly off-colour blobs (diagnostic, off to the side).
Usage: find_spots.py PNG_DIR OUT_CSV"""

import sys
from pathlib import Path

import cv2
import numpy as np
import pandas as pd

rows = []
for p in sorted(Path(sys.argv[1]).glob("color_*.png")):
    a = cv2.imread(str(p)).astype(np.float32)[:-30]  # drop caption strip
    lum = a.mean(axis=2)
    chroma = a - lum[..., None]  # per-channel departure from grey
    bg = cv2.medianBlur(np.clip(chroma + 128, 0, 255).astype(np.uint8), 31).astype(np.float32) - 128
    d = np.abs(chroma - bg).max(axis=2) * (lum > 15)  # local colour anomaly, on lit pixels
    m = (d > 40).astype(np.uint8)
    n, lab, st, cen = cv2.connectedComponentsWithStats(m, 8)
    for k in range(1, n):
        area = st[k, cv2.CC_STAT_AREA]
        if 6 <= area <= 2000:
            ys, xs = np.nonzero(lab == k)
            rows.append(
                dict(
                    file=p.name,
                    x=int(cen[k, 0]),
                    y=int(cen[k, 1]),
                    area=int(area),
                    w=int(st[k, cv2.CC_STAT_WIDTH]),
                    h=int(st[k, cv2.CC_STAT_HEIGHT]),
                    peak=float(d[ys, xs].max()),
                    rgb=tuple(int(v) for v in a[ys, xs].mean(axis=0)[::-1]),
                )
            )
pd.DataFrame(rows).to_csv(sys.argv[2], index=False)
print(len(rows), "blobs in", len({r["file"] for r in rows}), "frames")
