"""Flicker score per non-CLEAR filter combination, from waterfall/hist.npy.

Score = median absolute step in Saturn's median grey level between consecutive
frames of the subset, per film phase. Same-filter steps are the noise floor.
"""

import csv
import itertools
import sys

import numpy as np
import pandas as pd

run, wf = sys.argv[1], sys.argv[2]
rows = pd.DataFrame(list(csv.DictReader(open(f"{run}/frames.csv"))))
h = np.load(f"{wf}/hist.npy").astype(float)
h[:, :20] = 0
cdf = np.cumsum(h, 1)
cdf /= np.maximum(cdf[:, -1:], 1)
rows["med"] = (cdf < 0.5).sum(1)
rows["frame"] = rows.frame.astype(int)
v = rows[rows.kind == "video"]
PHASES = {
    "approach 0-4000": (0, 4000),
    "pre-dwell 4000-5000": (4000, 5000),
    "departure 7300+": (7300, 99999),
}
base = sorted(set(v.filter_name) - {"CLEAR"})
out = []
for k in (1, 2, 3, 4, 5):
    for s in itertools.combinations(base, k):
        sub = v[v.filter_name.isin(s)]
        rec = {"filters": "+".join(s), "n": len(s)}
        for name, (a, b) in PHASES.items():
            p = sub[(sub.frame >= a) & (sub.frame < b)]
            step = p.med.diff().abs()
            rec[name] = step.median() if len(p) > 20 else np.nan
            rec[name + " >15"] = (step > 15).mean() if len(p) > 20 else np.nan
        out.append(rec)
d = pd.DataFrame(out)
pd.set_option("display.width", 200)
print(d.round(2).to_string(index=False))
