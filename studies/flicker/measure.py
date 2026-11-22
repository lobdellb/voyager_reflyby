"""Per-frame brightness stats of a rendered export, to see what drives flicker."""

import csv
import sys
from pathlib import Path

import numpy as np
from PIL import Image

run = Path(sys.argv[1])
out = Path(sys.argv[2])
rows = list(csv.DictReader(open(run / "frames.csv")))
imgs = sorted((run / "images").glob("*.png"))
assert len(imgs) == len(rows), (len(imgs), len(rows))
with open(out, "w", newline="") as fh:
    w = csv.writer(fh)
    w.writerow(
        ["frame", "product_id", "filter", "kind", "mean", "p50", "p99", "frac_white", "lit_mean"]
    )
    for r, p in zip(rows, imgs, strict=True):
        a = np.asarray(Image.open(p).convert("L").reduce(4), dtype=np.float32)
        lit = a[a > 20]
        w.writerow(
            [
                r["frame"],
                r["product_id"],
                r["filter_name"],
                r["kind"],
                f"{a.mean():.2f}",
                f"{np.percentile(a, 50):.1f}",
                f"{np.percentile(a, 99):.1f}",
                f"{(a >= 250).mean():.4f}",
                f"{lit.mean() if lit.size else 0:.2f}",
            ]
        )
