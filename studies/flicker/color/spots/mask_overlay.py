"""Colour frame before | after, with every channel's patch discs outlined (diagnostic).
Usage: mask_overlay.py OUT BEFORE_PNG AFTER_PNG X Y HALF PID[:dx:dy]..."""

import sys

import cv2
import numpy as np

from voyager_flyby import config, db
from voyager_flyby.colour import placed_repair_mask
from voyager_flyby.placement import FrameSequence
from voyager_flyby.stages.repair_mask import load_masks

CANVAS = config.COLOUR_CANVAS_PX
WAC = load_masks()["WAC"]

out, before, after, x, y, half = sys.argv[1], sys.argv[2], sys.argv[3], *map(int, sys.argv[4:7])
seq = FrameSequence.load(db.connect())
masks = []
for spec in sys.argv[7:]:
    pid, *sh = spec.split(":")
    m, _ = placed_repair_mask(seq, pid, WAC)
    if sh:
        m = cv2.warpAffine(
            m, np.float32([[1, 0, float(sh[0])], [0, 1, float(sh[1])]]), (CANVAS, CANVAS)
        )
    masks.append(m)
tiles = []
for path in (before, after):
    a = np.pad(cv2.imread(path), ((half, half), (half, half), (0, 0)))[
        y : y + 2 * half, x : x + 2 * half
    ]
    a = cv2.resize(a, (480, 480), interpolation=cv2.INTER_CUBIC)
    for m in masks:
        mm = np.pad(m, half)[y : y + 2 * half, x : x + 2 * half]
        mm = cv2.resize((mm > 0.5).astype(np.uint8), (480, 480), interpolation=cv2.INTER_NEAREST)
        cnt, _ = cv2.findContours(mm, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
        cv2.drawContours(a, cnt, -1, (255, 255, 255), 1)
    tiles.append(a)
cv2.imwrite(out, np.hstack(tiles))
