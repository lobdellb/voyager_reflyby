"""Before/after crops of colour frames.

Usage: before_after.py OUT_PNG BEFORE_DIR AFTER_DIR HALF FILE:X:Y...
"""

import sys

import cv2
import numpy as np

out, bdir, adir, half = sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4])
rows = []
for spec in sys.argv[5:]:
    f, x, y = spec.split(":")
    x, y = int(x), int(y)
    pair = []
    for d, lab in ((bdir, "before"), (adir, "after")):
        a = np.pad(cv2.imread(f"{d}/{f}"), ((half, half), (half, half), (0, 0)))[
            y : y + 2 * half, x : x + 2 * half
        ]
        a = cv2.resize(a, (360, 360), interpolation=cv2.INTER_CUBIC)
        cv2.putText(a, f"{f[6:19]} {lab}", (5, 18), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 0, 255), 1)
        pair.append(a)
    rows.append(np.hstack(pair))
cols = [np.vstack(rows[i::2]) if len(rows[i::2]) == len(rows[0::2]) else None for i in (0, 1)]
cv2.imwrite(
    out,
    np.hstack([c for c in cols if c is not None])
    if all(c is not None for c in cols)
    else np.vstack(rows),
)
