"""Is CLEAR washed out because the sensor saturated, or because of our stretch?

Usage (from the repo root): clear_saturation.py OUT_DIR

For each product in raw/sample.csv whose _RAW.IMG was extracted:
  * RAW: the 800x800 8-bit vidicon read-out (224 prefix bytes per 1024-byte
    line stripped). DN 255 is the top of the ADC, so a pixel at 255 is clipped
    for certain; Saturn is found with saturn_mask on the RAW itself.
  * GEOMED (what the film uses): fraction of Saturn's pixels at or above the
    film's white point (histogram_norm.p99), i.e. drawn as pure white today.

Writes OUT_DIR/saturation.csv, prints a summary per phase x filter, and draws
OUT_DIR/clear_panels.png: for sampled CLEAR frames, four panels --
  RAW with DN 255 in red | film stretch today | white point at Saturn's max
  (nothing clipped) | same, with a local-contrast curve (CLAHE) inside Saturn,
  the strongest "is there any structure left" probe.
"""

import csv
import pickle
import sys
from pathlib import Path

import cv2
import numpy as np
import pandas as pd

from voyager_flyby import config, db  # noqa: E402
from voyager_flyby.export import rescale  # noqa: E402
from voyager_flyby.saturn_mask import saturn_mask

HERE = Path(__file__).parent
out = Path(sys.argv[1])
out.mkdir(parents=True, exist_ok=True)
conn = db.connect()


def read_raw(path):
    b = path.read_bytes()
    lines = np.frombuffer(b[3 * 1024 : 3 * 1024 + 800 * 1024], np.uint8).reshape(800, 1024)
    return lines[:, 224:]


PHASE = {
    "VGISS_6101.tar.gz": "1 approach NA (Aug-Sep)",
    "VGISS_6104.tar.gz": "2 approach NA (Oct)",
    "VGISS_6107.tar.gz": "3 late approach NA (Nov)",
    "VGISS_6112.tar.gz": "4 encounter WA",
    "VGISS_6116.tar.gz": "5 departure WA",
}
recs, panels = [], []
sample = list(csv.DictReader(open(HERE / "raw/sample.csv")))
for r in sample:
    rid = r["product_id"].removesuffix("_GEOMED")
    rawp = HERE / "raw" / f"{rid}_RAW.IMG"
    if not rawp.exists():
        continue
    raw = read_raw(rawp)
    rmask, _ = saturn_mask(raw.astype(np.float32))
    geo = pickle.loads(
        (config.REPO_ROOT / "data/cache/images" / f"{r['product_id']}.pkl").read_bytes()
    )
    geo = geo.astype(np.float32)
    gmask, _ = saturn_mask(geo)
    p01, p99 = conn.execute(
        "SELECT p01, p99 FROM histogram_norm WHERE product_id=?", (r["product_id"],)
    ).fetchone()
    rv, gv = raw[rmask], geo[gmask]
    recs.append(
        {
            "phase": PHASE[r["source_archive"]],
            "filter": r["filter_name"],
            "frame": int(r["frame"]),
            "product_id": r["product_id"],
            "exp_s": float(r["exp"]),
            "raw_sat255": (rv >= 255).mean() if rv.size else np.nan,
            "raw_ge250": (rv >= 250).mean() if rv.size else np.nan,
            "raw_p50": np.median(rv) if rv.size else np.nan,
            "raw_max": rv.max() if rv.size else np.nan,
            "film_white": (gv >= p99).mean() if gv.size else np.nan,
        }
    )
    if (
        r["filter_name"] == "CLEAR"
        and gv.size
        and len([p for p in panels if p[0] == r["source_archive"]]) < 2
    ):
        red = cv2.cvtColor(raw, cv2.COLOR_GRAY2BGR)
        red[raw >= 255] = (0, 0, 255)
        a = cv2.resize(red, (400, 400), interpolation=cv2.INTER_NEAREST)
        b = rescale(geo, p01, p99)
        top = float(np.percentile(gv, 99.9))
        c = rescale(geo, p01, top)
        clahe = cv2.createCLAHE(clipLimit=3.0, tileGridSize=(8, 8)).apply(c)
        d = np.where(gmask, clahe, c).astype(np.uint8)
        tiles = [a] + [
            cv2.resize(
                cv2.cvtColor(x, cv2.COLOR_GRAY2BGR), (400, 400), interpolation=cv2.INTER_AREA
            )
            for x in (b, c, d)
        ]
        names = ["RAW, red = DN 255", "film today", "white pt = Saturn max", "+ local contrast"]
        for t, n in zip(tiles, names, strict=True):
            cv2.rectangle(t, (0, 0), (400, 20), (0, 0, 0), -1)
            cv2.putText(
                t, n, (4, 15), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (255, 255, 255), 1, cv2.LINE_AA
            )
        cv2.putText(
            tiles[0],
            f"frame {r['frame']}  {rid}  {r['exp']}s  sat {recs[-1]['raw_sat255']:.0%}",
            (4, 392),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.45,
            (0, 255, 255),
            1,
            cv2.LINE_AA,
        )
        panels.append((r["source_archive"], np.hstack(tiles)))

d = pd.DataFrame(recs)
d.to_csv(out / "saturation.csv", index=False)
pd.set_option("display.width", 200)
print(
    "Saturn's pixels: RAW at DN 255 (clipped at the sensor/ADC), RAW >= 250, and film-white today"
)
print(
    d.groupby(["phase", "filter"])
    .agg(
        n=("frame", "size"),
        exp_s=("exp_s", "median"),
        raw_sat255=("raw_sat255", "median"),
        raw_ge250=("raw_ge250", "median"),
        raw_p50=("raw_p50", "median"),
        film_white=("film_white", "median"),
    )
    .round(3)
    .to_string()
)
if panels:
    cv2.imwrite(str(out / "clear_panels.png"), np.vstack([p for _, p in panels]))
    print(f"wrote {out / 'clear_panels.png'} ({len(panels)} CLEAR frames)")
