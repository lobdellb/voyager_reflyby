"""Interleave colour composites and CLEAR gap frames by UTC time and encode a video.

Usage (from the repo root): merge_video.py OUT_MP4 FPS DIR...

Every PNG in each DIR is named <kind>_<YYYYmmdd_HHMMSS>_<product_id>.png. They are
listed in time order in sequence.csv and in an ffmpeg concat list next to OUT_MP4
(no links or copies: output/ is a shared folder that refuses symlinks).
"""

import subprocess
import sys
from pathlib import Path

out, fps, dirs = Path(sys.argv[1]), sys.argv[2], [Path(a) for a in sys.argv[3:]]
pngs = sorted((p for d in dirs for p in d.glob("*.png")), key=lambda p: p.name.split("_", 1)[1])
out.parent.mkdir(parents=True, exist_ok=True)
concat = out.with_suffix(".concat.txt")
with open(out.parent / "sequence.csv", "w") as f, open(concat, "w") as c:
    f.write("frame,kind,utc,product_id\n")
    for i, p in enumerate(pngs):
        kind, day, hms, pid = p.stem.split("_", 3)
        f.write(f"{i},{kind},{day}_{hms},{pid}\n")
        c.write(f"file '{p.resolve()}'\nduration {1 / float(fps)}\n")
    c.write(f"file '{pngs[-1].resolve()}'\n")  # concat drops the last entry's duration
subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(concat),
                "-r", fps,
                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "18", str(out)], check=True)
print(f"{out}: {len(pngs)} frames at {fps} fps = {len(pngs) / float(fps):.0f} s")
