"""Re-encode an export's rendered PNGs as filter subsets (no re-render).

Usage: filter_videos.py RUN_DIR OUT_DIR [singles|combos]

singles (default): OUT_DIR/no_clear.mp4 (every film frame except CLEAR video
  frames; the hand-built dwell section is kept whole) and OUT_DIR/only_<F>.mp4.
combos: OUT_DIR/combos/<F1>+<F2>[+...].mp4 for every pair, every "all but one"
  four-filter set, then every triple of the non-CLEAR filters, in that order
  (most informative first). Video frames only, no dwell.

Each subset's PNGs are streamed to ffmpeg over stdin (the shared folder refuses
symlinks) and encoded with the film's own settings. Existing outputs are
skipped, so a re-run resumes.
"""

import csv
import itertools
import subprocess
import sys
from pathlib import Path

from voyager_flyby import config
from voyager_flyby.export import ffmpeg_exe

run, out = Path(sys.argv[1]), Path(sys.argv[2])
mode = sys.argv[3] if len(sys.argv) > 3 else "singles"
rows = list(csv.DictReader(open(run / "frames.csv")))
images = sorted((run / "images").glob("image_*.png"))
assert len(images) == len(rows), (len(images), len(rows))


def video_frames(keep):
    return [i for i, r in enumerate(rows) if r["kind"] == "video" and r["filter_name"] in keep]


def encode(video, idx):
    if video.exists():
        print(f"{video.name}: exists, skipped", flush=True)
        return
    video.parent.mkdir(parents=True, exist_ok=True)
    part = video.with_suffix(".part.mp4")
    cmd = [
        ffmpeg_exe(),
        "-y",
        "-loglevel",
        "error",
        "-f",
        "image2pipe",
        "-c:v",
        "png",
        "-framerate",
        str(config.EXPORT_FRAMERATE),
        "-i",
        "-",
        *config.EXPORT_FFMPEG_ARGS,
        str(part),
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    for i in idx:
        proc.stdin.write(images[i].read_bytes())
    proc.stdin.close()
    assert proc.wait() == 0, f"ffmpeg failed on {video}"
    part.rename(video)
    print(
        f"{video.name}: {len(idx)} frames, {len(idx) / config.EXPORT_FRAMERATE:.0f} s", flush=True
    )


filters = sorted({r["filter_name"] for r in rows if r["kind"] == "video"})
if mode == "singles":
    encode(
        out / "no_clear.mp4",
        [
            i
            for i, r in enumerate(rows)
            if not (r["kind"] == "video" and r["filter_name"] == "CLEAR")
        ],
    )
    for f in filters:
        encode(out / f"only_{f}.mp4", video_frames({f}))
elif mode == "combos":
    base = [f for f in filters if f != "CLEAR"]
    sets = (
        list(itertools.combinations(base, 2))
        + list(itertools.combinations(base, len(base) - 1))
        + list(itertools.combinations(base, 3))
    )
    for s in sets:
        encode(out / "combos" / ("+".join(s) + ".mp4"), video_frames(set(s)))
else:
    sys.exit(f"unknown mode {mode}")
