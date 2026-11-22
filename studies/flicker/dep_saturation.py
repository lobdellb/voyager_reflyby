"""How saturated is each departure frame, measured on the RAW read-out?

Usage (from the repo root): dep_saturation.py OUT_CSV ARCHIVE...

Streams each archive once. For every is_used product in it, reads its _RAW.IMG
in memory (nothing is written to disk), finds Saturn with saturn_mask on the
RAW, and records how much of Saturn sits at DN 255 (the top of the ADC) and
whether Saturn's mask touches the frame edge (Saturn cropped by the field).
Archive contents are untrusted: only exactly-named members are read.
"""

import csv
import sys
import tarfile
from pathlib import Path

import numpy as np

from voyager_flyby import db  # noqa: E402
from voyager_flyby.saturn_mask import saturn_mask

out_csv, archives = Path(sys.argv[1]), sys.argv[2:]
conn = db.connect()
EDGE = 30  # px from the RAW frame edge; the mask is already 25 px inside it

done = set()
if out_csv.exists():
    done = {r["product_id"] for r in csv.DictReader(open(out_csv))}
f = open(out_csv, "a", newline="")
cols = [
    "product_id",
    "image_time",
    "cam",
    "filter",
    "exp_s",
    "archive",
    "mask_px",
    "sat255",
    "ge250",
    "p50",
    "p99",
    "max",
    "edge",
]
w = csv.DictWriter(f, cols)
if not done:
    w.writeheader()

for arch in archives:
    rows = conn.execute(
        "SELECT product_id, image_time, instrument_name, filter_name, exposure_duration "
        "FROM image_metadata "
        "WHERE source_archive=? AND is_used=1",
        (arch,),
    ).fetchall()
    want = {
        pid.removesuffix("_GEOMED"): (pid, t, "WA" if "WIDE" in inst else "NA", flt, exp)
        for pid, t, inst, flt, exp in rows
        if pid not in done
    }
    n = 0
    with tarfile.open(Path("source_files") / arch, "r|gz") as tf:
        for m in tf:
            name = m.name.rsplit("/", 1)[-1]
            if not (m.isfile() and name.endswith("_RAW.IMG")):
                continue
            rid = name[: -len("_RAW.IMG")]
            if rid not in want:
                continue
            b = tf.extractfile(m).read()
            raw = np.frombuffer(b[3 * 1024 : 3 * 1024 + 800 * 1024], np.uint8).reshape(800, 1024)[
                :, 224:
            ]
            mask, _ = saturn_mask(raw.astype(np.float32))
            v = raw[mask]
            pid, t, cam, flt, exp = want.pop(rid)
            rec = dict(
                product_id=pid,
                image_time=t,
                cam=cam,
                filter=flt,
                exp_s=exp,
                archive=arch,
                mask_px=int(v.size),
            )
            if v.size:
                ys, xs = np.nonzero(mask)
                rec.update(
                    sat255=round(float((v >= 255).mean()), 5),
                    ge250=round(float((v >= 250).mean()), 5),
                    p50=float(np.median(v)),
                    p99=float(np.percentile(v, 99)),
                    max=int(v.max()),
                    edge=int(
                        ys.min() < EDGE
                        or xs.min() < EDGE
                        or ys.max() >= 800 - EDGE
                        or xs.max() >= 800 - EDGE
                    ),
                )
            w.writerow(rec)
            n += 1
            if not want:
                break
    f.flush()
    print(f"{arch}: {n} measured, {len(want)} RAW not found", flush=True)
