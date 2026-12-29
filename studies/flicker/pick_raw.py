"""Choose CLEAR frames (+ nearest non-CLEAR neighbours) per archive; write sample.csv."""

import csv
import sqlite3

import pandas as pd

rows = pd.DataFrame(
    list(csv.DictReader(open("output/export_saturn_stabilized_20261118_031919/frames.csv")))
)
rows = rows[rows.kind == "video"].copy()
rows["frame"] = rows.frame.astype(int)
m = pd.read_sql(
    "select product_id, source_archive, exposure_duration exp, scan_mode_id scan, "
    "instrument_name inst from image_metadata",
    sqlite3.connect("data/cache/voyager_cache.sqlite"),
)
d = rows.merge(m, on="product_id").sort_values("frame").reset_index(drop=True)
ARCH = [
    "VGISS_6101.tar.gz",
    "VGISS_6104.tar.gz",
    "VGISS_6107.tar.gz",
    "VGISS_6112.tar.gz",
    "VGISS_6116.tar.gz",
]
pick = []
for a in ARCH:
    cl = d[(d.filter_name == "CLEAR") & (d.source_archive == a)]
    for i in cl.index[:: max(1, len(cl) // 8)][:8]:
        pick.append((i, "clear"))
        # nearest two non-CLEAR film frames either side, same archive
        for j in (i - 1, i + 1, i - 2, i + 2):
            if 0 <= j < len(d) and d.filter_name[j] != "CLEAR" and d.source_archive[j] == a:
                pick.append((j, f"neighbour_of_{d.frame[i]}"))
s = d.loc[[i for i, _ in pick]].copy()
s["role"] = [r for _, r in pick]
s = s.drop_duplicates("product_id")
s.to_csv("scratch/flicker/raw/sample.csv", index=False)
print(s.groupby(["source_archive", "filter_name"]).size().unstack(fill_value=0))
