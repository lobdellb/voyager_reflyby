"""Coverage chart for the colour series: what time it spans and how densely.

Usage (from the repo root): coverage.py COLOR_DIR LOG OUT_PNG

Top panel: frames per day -- colour frames (stacked by how the channels were
made) against the black-and-white film's frames as a grey outline.
Bottom panel: time from each colour frame to the next (log scale).
"""

import re
import sys
from collections import Counter
from pathlib import Path

import numpy as np
import pandas as pd
from PIL import Image, ImageDraw

from voyager_flyby.export import _load_font

color_dir, log, out = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
RUN = Path("output/export_saturn_stabilized_20261118_031919")

# recipe per colour frame: the log caption has the minute, the filename the second
recipe = {}
for line in log.read_text().splitlines():
    m = re.search(r"(\d{4}-\d\d-\d\d \d\d:\d\d) UT\s+R=(\S+) G=(\S+) B=(\S+)", line)
    if m:
        r, g = m.group(2), m.group(3)
        recipe[m.group(1)] = (
            "red extrapolated"
            if r == "synth"
            else "green interpolated"
            if g == "synth"
            else "O, G, B measured"
        )
times = sorted(
    pd.to_datetime(
        re.match(r"color_(\d{8}_\d{6})", p.name).group(1), format="%Y%m%d_%H%M%S", utc=True
    )
    for p in (color_dir / "natural").glob("color_*.png")
)
kinds = [recipe.get(t.strftime("%Y-%m-%d %H:%M"), "O, G, B measured") for t in times]
film = pd.read_csv(RUN / "frames.csv").query("kind == 'video'")
clear = sorted(
    pd.to_datetime(film[film.filter_name == "CLEAR"].image_time, utc=True, format="ISO8601")
)

KINDS = {
    "O, G, B measured": (42, 120, 214),
    "green interpolated": (235, 104, 52),
    "red extrapolated": (27, 175, 122),
}
CLEAR_RGB = (176, 174, 166)
INK, MUTED, GRID, SURF = (40, 40, 38), (110, 110, 104), (226, 225, 220), (252, 252, 250)
t0, t1 = pd.Timestamp("1980-08-22", tz="UTC"), pd.Timestamp("1980-12-17", tz="UTC")
ENCOUNTER = pd.Timestamp("1980-11-12 23:46", tz="UTC")

W, H, L, R = 1800, 1110, 110, 40
P1, P2 = (150, 540), (690, 1010)  # panel y-ranges (top, bottom)
img = Image.new("RGB", (W, H), SURF)
d = ImageDraw.Draw(img)
f_title, f_lab, f_small = _load_font(30), _load_font(20), _load_font(17)


def x(t):
    return L + (t - t0).total_seconds() / (t1 - t0).total_seconds() * (W - L - R)


# CLEAR-only stretch: no colour possible
gap0 = max(t for t in times if t < pd.Timestamp("1980-11-25", tz="UTC"))
gap1 = min(t for t in times if t > pd.Timestamp("1980-11-25", tz="UTC"))
for top, bot in (P1, P2):
    d.rectangle([x(gap0), top, x(gap1), bot], fill=(238, 237, 232))
    d.line([x(ENCOUNTER), top, x(ENCOUNTER), bot], fill=MUTED, width=1)
ticks = [t for t in pd.date_range(t0, t1, freq="D") if t.day in (1, 8, 15, 22)]
for top, bot in (P1, P2):
    for t in ticks:
        d.line(
            [x(t), top, x(t), bot],
            fill=(205, 204, 198) if t.day == 1 else GRID,
            width=2 if t.day == 1 else 1,
        )
    for t in ticks:
        d.line([x(t), bot, x(t), bot + 6], fill=MUTED)
        d.text(
            (x(t), bot + 10),
            t.strftime("%b %-d"),
            font=f_small,
            fill=INK if t.day == 1 else MUTED,
            anchor="mt",
        )
n_fill = sum(gap0 < t < gap1 for t in clear)
d.text(
    (x(gap0) + 8, P1[0] + 8),
    f"no colour {gap0:%b %-d} - {gap1:%b %-d}:\nCLEAR fill\n{n_fill:,} frames\n"
    f"= {n_fill / 10 / 60:.0f}:{n_fill / 10 % 60:02.0f} at 10 fps",
    font=f_small,
    fill=INK,
)
d.text(
    (x(ENCOUNTER) - 6, P1[0] + 6),
    "closest approach\nNov 12, 23:46 UT",
    font=f_small,
    fill=INK,
    anchor="ra",
    align="right",
)


# panel 1: frames per day
days = pd.date_range(t0, t1, freq="D")
col_by_day = {
    k: Counter(t.floor("D") for t, kk in zip(times, kinds, strict=True) if kk == k) for k in KINDS
}
clear_by_day = Counter(t.floor("D") for t in clear)
ymax = 180


def y1(v):
    return P1[1] - min(v, ymax) / ymax * (P1[1] - P1[0])


for v in range(0, ymax + 1, 30):
    d.line([L, y1(v), W - R, y1(v)], fill=GRID)
    d.text((L - 12, y1(v)), str(v), font=f_small, fill=MUTED, anchor="rm")
bw = x(days[1]) - x(days[0])
for day in days:
    base = 0
    for k, rgb in KINDS.items():
        n = col_by_day[k].get(day, 0)
        if n:
            d.rectangle([x(day) + 1, y1(base + n) + 1, x(day) + bw - 1, y1(base)], fill=rgb)
            base += n
    n = clear_by_day.get(day, 0)
    if n:
        d.rectangle([x(day) + 1, y1(base + n) + 1, x(day) + bw - 1, y1(base)], fill=CLEAR_RGB)
d.text(
    (L, P1[0] - 32),
    "Frames per day (colour composites stacked under CLEAR film frames)",
    font=f_lab,
    fill=INK,
)

# panel 2: gap to next colour frame, log minutes
gaps = np.array([(b - a).total_seconds() / 60 for a, b in zip(times, times[1:], strict=False)])
lo, hi = np.log10(2), np.log10(20000)


def y2(m):
    return P2[1] - (np.log10(np.clip(m, 2, 20000)) - lo) / (hi - lo) * (P2[1] - P2[0])


for m, lab in (
    (5, "5 min"),
    (30, "30 min"),
    (120, "2 h"),
    (720, "12 h"),
    (2880, "2 days"),
    (14400, "10 days"),
):
    d.line([L, y2(m), W - R, y2(m)], fill=GRID)
    d.text((L - 12, y2(m)), lab, font=f_small, fill=MUTED, anchor="rm")
cgaps = [(b - a).total_seconds() / 60 for a, b in zip(clear, clear[1:], strict=False)]
for t, gmin in zip(clear, cgaps, strict=False):
    cx, cy = x(t), y2(gmin)
    d.ellipse([cx - 3, cy - 3, cx + 3, cy + 3], fill=CLEAR_RGB)
for t, k, gmin in zip(times, kinds, gaps, strict=False):
    cx, cy = x(t), y2(gmin)
    d.ellipse([cx - 4, cy - 4, cx + 4, cy + 4], fill=KINDS[k], outline=SURF, width=1)
d.text(
    (L, P2[0] - 32),
    "Time from each frame to the next of its kind (log scale)",
    font=f_lab,
    fill=INK,
)


# title + legend
d.text(
    (L, 20),
    f"Coverage: {len(times):,} colour frames and {len(clear):,} CLEAR frames, "
    "Aug 23 - Dec 15, 1980",
    font=f_title,
    fill=INK,
)
lx = L
for k, rgb in KINDS.items():
    d.rectangle([lx, 66, lx + 16, 82], fill=rgb)
    label = f"{k} ({kinds.count(k)})"
    d.text((lx + 24, 74), label, font=f_small, fill=INK, anchor="lm")
    lx += 24 + d.textlength(label, font=f_small) + 36
d.rectangle([lx, 66, lx + 16, 82], fill=CLEAR_RGB)
d.text(
    (lx + 24, 74),
    f"CLEAR (white) film frames ({len(clear):,})",
    font=f_small,
    fill=INK,
    anchor="lm",
)
img.save(out)
print(f"wrote {out}; {len(times)} colour frames; median gap by month:")
s = pd.Series(gaps, index=[t.strftime("%Y-%m") for t in times[:-1]])
print(s.groupby(level=0).median().round(1).to_string())
