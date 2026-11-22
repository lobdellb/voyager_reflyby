"""Where the archive painted over the camera's reseau marks and blemishes, in GEOMED pixels.

Usage (from the repo root): reseau_mask.py OUT_DIR WIDE|NARROW PRODUCT_ID PRODUCT_ID

Streams each product's archive and reads (in memory, exactly-named members only)
the RAW read-out, the CLEANED image (repairs made), RESLOC (mark positions in
RAW) and GEOMA (tie points, RAW -> GEOMED; despite its label, the output
positions are already in the 1000 px GEOMED's units: the centre mark maps to
500, 500).

- Reseau marks: GEOMA moves each mark to a fixed nominal position, the same in
  every frame of a camera. The painted area is ~9 RAW px (~11 GEOMED px) across.
- Blemishes: CLEANED also paints over ~5x5 RAW px repairs away from the marks.
  The ones in both products (within 3 RAW px) are the camera's fixed
  blemishes; each is carried to GEOMED by interpolating the tie points.

Writes OUT_DIR/<WIDE|NARROW>.npy: bool 1000x1000, a disc at each.
"""

import sys
import tarfile
from pathlib import Path

import cv2
import numpy as np
from scipy.interpolate import griddata

from voyager_flyby import db

RESEAU_R, BLEMISH_R = 7, 6  # GEOMED px
out, camera, pids = Path(sys.argv[1]), sys.argv[2], sys.argv[3:5]
conn = db.connect()


def table(text):
    return np.array([[float(v) for v in line.split(",")[1:]] for line in text.splitlines() if line.strip()])


def read(pid):
    arch = conn.execute("SELECT source_archive FROM image_metadata WHERE product_id = ?", (pid,)).fetchone()[0]
    stem = pid.removesuffix("_GEOMED")
    want = {f"{stem}_{k}" for k in ("RAW.IMG", "CLEANED.IMG", "RESLOC.TAB", "GEOMA.TAB")}
    got = {}
    with tarfile.open(Path("source_files") / arch, "r|gz") as tf:
        for m in tf:
            name = m.name.rsplit("/", 1)[-1]
            if m.isfile() and "/DATA/" in m.name and name in want:
                got[name] = tf.extractfile(m).read()
                if len(got) == len(want):
                    break
    raw = np.frombuffer(got[f"{stem}_RAW.IMG"][3 * 1024: 3 * 1024 + 800 * 1024], np.uint8).reshape(800, 1024)[:, 224:]
    cln = np.frombuffer(got[f"{stem}_CLEANED.IMG"][2 * 800: 2 * 800 + 800 * 800], np.uint8).reshape(800, 800)
    marks = table(got[f"{stem}_RESLOC.TAB"].decode())[:, :2]  # RAW line, sample (1-based)
    tie = np.unique(table(got[f"{stem}_GEOMA.TAB"].decode()), axis=0)  # out line, out sample, in line, in sample
    n, _, st, cen = cv2.connectedComponentsWithStats((raw != cln).astype(np.uint8), 8)
    rc = cen[1:, ::-1] + 1  # 1-based line, sample
    far = np.array([np.hypot(*(marks - p).T).min() > 8 for p in rc])
    return marks, tie, rc[(st[1:, cv2.CC_STAT_AREA] >= 9) & far]


(marks, tie, blem), (_, _, blem2) = read(pids[0]), read(pids[1])
is_mark = np.abs(tie[:, None, 2:] - marks[None]).sum(-1).min(1) < 0.01
nominal = np.unique(tie[is_mark, :2], axis=0)
fixed = np.array([p for p in blem if np.hypot(*(blem2 - p).T).min() < 3])
blem_geo = np.c_[griddata(tie[:, 2:], tie[:, 0], fixed), griddata(tie[:, 2:], tie[:, 1], fixed)]

mask = np.zeros((1000, 1000), np.uint8)
for (r, c), rad in [*((p, RESEAU_R) for p in nominal), *((p, BLEMISH_R) for p in blem_geo if np.isfinite(p).all())]:
    cv2.circle(mask, (int(round(c - 1)), int(round(r - 1))), rad, 1, -1)
np.save(out / f"{camera}.npy", mask.astype(bool))
print(f"{camera}: {len(nominal)} reseau marks, {len(fixed)} fixed blemishes "
      f"({len(blem)} and {len(blem2)} repairs in the two products); {mask.sum()} px masked")
for p in blem_geo:
    print(f"  blemish at GEOMED row {p[0] - 1:.0f}, col {p[1] - 1:.0f}")
