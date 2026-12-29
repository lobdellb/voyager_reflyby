"""Crop each filter frame of a colour group, as placed on the 1000 px canvas, around (x, y).
Usage: channels.py OUT_PNG X Y PID... (diagnostic)"""

import sys

import cv2
import numpy as np

from voyager_flyby import config, db
from voyager_flyby.colour import placed
from voyager_flyby.placement import FrameSequence

out, x, y, pids = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), sys.argv[4:]
conn = db.connect()
seq = FrameSequence.load(conn)
em = dict(conn.execute("SELECT product_id, edit_mode_id FROM image_metadata").fetchall())
filt = dict(conn.execute("SELECT product_id, filter_name FROM image_metadata").fetchall())
tiles = []
for pid in pids:
    img, _ = placed(seq, em, pid, config.IMAGES_DIR)
    c = img[y - 60 : y + 60, x - 60 : x + 60]
    lo, hi = np.percentile(c, [1, 99.5])
    t = cv2.resize(
        np.clip((c - lo) / (hi - lo) * 255, 0, 255).astype(np.uint8),
        (360, 360),
        interpolation=cv2.INTER_CUBIC,
    )
    t = cv2.cvtColor(t, cv2.COLOR_GRAY2BGR)
    cv2.putText(
        t, f"{pid[:8]} {filt[pid]}", (5, 20), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 0, 255), 2
    )
    tiles.append(t)
cv2.imwrite(out, np.hstack(tiles))
