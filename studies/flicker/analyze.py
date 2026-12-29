"""Split frame-to-frame brightness change into same-filter vs filter-change pairs."""

import sys

import numpy as np
import pandas as pd

d = pd.read_csv(sys.argv[1])
d = d[d.kind == "video"].reset_index(drop=True)
for col in ["mean", "lit_mean", "p99"]:
    # each frame vs the median of its +-15 neighbours: what flickers, not what drifts
    local = d[col].rolling(31, center=True, min_periods=5).median()
    d[col + "_rel"] = d[col] / local.replace(0, np.nan)
    step = d[col].diff().abs()
    same = d["filter"].eq(d["filter"].shift())
    print(
        f"{col}: median |step| same filter {step[same].median():.2f}, "
        f"filter change {step[~same].median():.2f}  (pairs {same.sum()} / {(~same).sum()})"
    )
print("\nper-filter brightness relative to local median (lit_mean), median and IQR:")
g = d.groupby("filter")["lit_mean_rel"]
print(
    pd.DataFrame(
        {"median": g.median(), "p25": g.quantile(0.25), "p75": g.quantile(0.75), "n": g.size()}
    ).round(3)
)
print("\nsame, mean (overall frame incl. sky):")
g = d.groupby("filter")["mean_rel"]
print(
    pd.DataFrame({"median": g.median(), "p25": g.quantile(0.25), "p75": g.quantile(0.75)}).round(3)
)
r = d["lit_mean_rel"]
print(
    f"\nframes >15% off local median: {(abs(r - 1) > 0.15).mean():.1%}; "
    f">30%: {(abs(r - 1) > 0.30).mean():.1%}"
)
