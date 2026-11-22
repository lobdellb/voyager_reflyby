"""Each channel before/after colour.refill, around (x, y).

Usage: refill_debug.py OUT X Y PID[:dx:dy]... (first = reference)
"""

import sys

import cv2
import numpy as np

from voyager_flyby import config, db
from voyager_flyby.colour import placed, placed_repair_mask, refill
from voyager_flyby.placement import FrameSequence
from voyager_flyby.stages.repair_mask import load_masks

CANVAS = config.COLOUR_CANVAS_PX
WAC = load_masks()["WAC"]

out, x, y = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
conn = db.connect()
seq = FrameSequence.load(conn)
flt = dict(conn.execute("SELECT product_id, filter_name FROM image_metadata").fetchall())
em = dict(conn.execute("SELECT product_id, edit_mode_id FROM image_metadata").fetchall())
img, patch = {}, {}
for spec in sys.argv[4:]:
    pid, *sh = spec.split(":")
    a, _ = placed(seq, em, pid, config.IMAGES_DIR)
    m, rad = placed_repair_mask(seq, pid, WAC)
    if sh:
        M = np.float32([[1, 0, float(sh[0])], [0, 1, float(sh[1])]])
        a = cv2.warpAffine(
            a, M, (CANVAS, CANVAS), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE
        )
        m = cv2.warpAffine(m, M, (CANVAS, CANVAS))
    img[pid], patch[pid] = a, m
new = refill(img, patch, rad)
rows = []
for pid in img:
    c0, c1 = img[pid][y - 50 : y + 50, x - 50 : x + 50], new[pid][y - 50 : y + 50, x - 50 : x + 50]
    lo, hi = np.percentile(c0, [1, 99.5])
    t = []
    for c in (c0, c1):
        g = cv2.cvtColor(
            cv2.resize(np.clip((c - lo) / (hi - lo) * 255, 0, 255).astype(np.uint8), (300, 300)),
            cv2.COLOR_GRAY2BGR,
        )
        for q, col in ((patch[p], (255, 0, 255) if p == pid else (0, 200, 0)) for p in img):
            mm = cv2.resize(
                (q[y - 50 : y + 50, x - 50 : x + 50] > 0.5).astype(np.uint8),
                (300, 300),
                interpolation=cv2.INTER_NEAREST,
            )
            cnt, _ = cv2.findContours(mm, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
            cv2.drawContours(g, cnt, -1, col, 1)
        cv2.putText(g, pid[:8] + " " + flt[pid], (5, 18), 0, 0.5, (255, 0, 255), 1)
        t.append(g)
    rows.append(np.hstack(t))
cv2.imwrite(out, np.vstack(rows))
