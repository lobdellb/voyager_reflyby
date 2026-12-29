"""Demo: find Saturn + rings from the pixels alone, outline it in green.

Usage: mask_demo.py OUT_DIR

For a spread of film frames, works on the source GEOMED array (before any
placement), so no registration is involved:

  1. ignore missing data: pixels <= the normalizer's pedestal floor, exact-zero
     padding, the 20 px border, all eroded 5 px so the seam where the real
     image starts doesn't become a blob;
  2. blur lightly (sigma 2 px) so noise and reseau patches don't fragment it;
  3. threshold at sky + 8% of (bright - sky), and at least 5 sigma of the
     noise: sky = 5th percentile, bright = 99.5th percentile;
  4. drop small blobs (stars, hot pixels, small moons): keep components of at
     least 2% of the largest one's area;
  5. close (15 px) and fill holes, so the Cassini division, the ring shadow
     and dark belts count as inside.

Each tile is the frame as the film stretches it today (histogram_norm), with
the mask outline in green and the normalizer's current SPICE circle (2.27
equatorial radii, used for the white point) in magenta.
"""

import csv
import pickle
import sys
from pathlib import Path

import cv2
import numpy as np

from voyager_flyby import config, db
from voyager_flyby.export import rescale
from voyager_flyby.saturn_mask import saturn_mask

out = Path(sys.argv[1])
out.mkdir(parents=True, exist_ok=True)
RUN = Path("output/export_saturn_stabilized_20261118_031919")
rows = [r for r in csv.DictReader(open(RUN / "frames.csv")) if r["kind"] == "video"]
by_frame = {int(r["frame"]): r for r in rows}
# every ~450 film frames, plus the stretches the charts flagged
targets = list(range(0, 9225, 450)) + [4500, 4800, 5600, 5800, 6000, 7400, 8600, 9100]
picked = []
for t in sorted(set(targets)):
    near = min(by_frame, key=lambda f: abs(f - t))
    if by_frame[near] not in picked:
        picked.append(by_frame[near])

conn = db.connect()


tiles = []
for r in picked:
    pid = r["product_id"]
    img = pickle.loads((config.REPO_ROOT / "data/cache/images" / f"{pid}.pkl").read_bytes()).astype(
        np.float32
    )
    p01, p99 = conn.execute(
        "SELECT p01, p99 FROM histogram_norm WHERE product_id=?", (pid,)
    ).fetchone()
    geo = conn.execute(
        "SELECT saturn_row, saturn_col, saturn_eq_radius_px FROM spice_geometry WHERE product_id=?",
        (pid,),
    ).fetchone()
    mask, thr = saturn_mask(img)
    tile = cv2.cvtColor(rescale(img, p01, p99), cv2.COLOR_GRAY2BGR)
    if geo and geo[2]:
        rad = int(config.NORMALIZE_SUBJECT_RADII * geo[2])
        if rad < 20000:
            cv2.circle(tile, (int(geo[1]), int(geo[0])), rad, (255, 0, 255), 2)
    contours, _ = cv2.findContours(mask.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    cv2.drawContours(tile, contours, -1, (0, 255, 0), 3)
    lit = img[mask]
    label = f"frame {int(r['frame'])}  {r['filter_name']}  {pid[:8]}  mask {mask.mean():.0%}" + (
        f"  med {np.median(rescale(lit, p01, p99)):.0f}/255" if lit.size else ""
    )
    tile = cv2.resize(tile, (500, 500), interpolation=cv2.INTER_AREA)
    cv2.rectangle(tile, (0, 0), (500, 22), (0, 0, 0), -1)
    cv2.putText(
        tile, label, (4, 16), cv2.FONT_HERSHEY_SIMPLEX, 0.42, (255, 255, 255), 1, cv2.LINE_AA
    )
    tiles.append(tile)
    cv2.imwrite(str(out / f"mask_{int(r['frame']):05d}_{pid}.png"), tile)

cols = 5
while len(tiles) % cols:
    tiles.append(np.zeros_like(tiles[0]))
sheet = np.vstack([np.hstack(tiles[i : i + cols]) for i in range(0, len(tiles), cols)])
cv2.imwrite(str(out / "mask_contact_sheet.png"), sheet)
print(f"{len(picked)} frames -> {out / 'mask_contact_sheet.png'}")
