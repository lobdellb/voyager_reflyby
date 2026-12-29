"""Map canvas (x, y) on the 1000 px canvas back to GEOMED (row, col) for each PID (diagnostic).
Usage: to_detector.py X Y PID..."""

import sys

import numpy as np

from voyager_flyby import config, db
from voyager_flyby.export import _place_saturn_stabilized, place_on_canvas
from voyager_flyby.placement import FrameSequence

x, y = int(sys.argv[1]), int(sys.argv[2])
seq = FrameSequence.load(db.connect())
rr, cc = np.mgrid[0:1000, 0:1000].astype(np.float32)
for pid in sys.argv[3:]:
    p = _place_saturn_stabilized(seq.row(pid, upto="override"))
    z = p.zoom * 1000 / config.EXPORT_CANVAS_SIZE

    def put(a, z=z, p=p):
        return place_on_canvas(
            a, z, p.rotation_deg, p.center_row, p.center_col, canvas=1000, fill=np.nan
        )

    print(pid, f"row {put(rr)[y, x]:.0f} col {put(cc)[y, x]:.0f}  zoom {z:.2f}")
