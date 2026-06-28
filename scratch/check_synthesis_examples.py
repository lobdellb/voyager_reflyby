"""Spot-check that data/synthesis_examples/*.jpg match render_saturn_model output."""
import re
from pathlib import Path
import numpy as np
from PIL import Image
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from voyager_flyby.synthesis import render_saturn_model
from voyager_flyby import config

EX_DIR = Path(__file__).resolve().parent.parent / "data/synthesis_examples"

# Fixed params per tasks.py:245-247
W, H = 400, 400
R = 80.0
XC, YC = 200.0, 200.0

# Parse filenames like: ex_017_inc0_roll0_az180_ph30.jpg  or  ex_005_inc0_roll0_az-45_ph30_trunc.jpg
PAT = re.compile(r"ex_(\d+)_inc(-?\d+)_roll(-?\d+)_az(-?\d+)_ph(-?\d+)(_trunc)?\.jpg")

def render_for(name):
    m = PAT.match(name)
    if not m:
        return None, None
    idx, inc, roll, az, ph, trunc = m.groups()
    idx = int(idx)
    inc, roll, az, ph = map(int, (inc, roll, az, ph))

    # Truncation logic from tasks.py:260-267 — every 5th image gets random box
    # using np.random.randint at generation time. We can't reproduce the random
    # values, but for non-_trunc we know full extent.
    if trunc:
        # Can't reproduce; will detect by checking for hard zero borders below.
        tl, tr, tt, tb = None, None, None, None
    else:
        tl, tr, tt, tb = 0.0, 400.0, 0.0, 400.0

    return (idx, inc, roll, az, ph, trunc is not None,
            tl, tr, tt, tb)

def render_image(params_tuple):
    idx, inc, roll, az, ph, is_trunc, tl, tr, tt, tb = params_tuple
    if is_trunc:
        tl, tr, tt, tb = 0.0, 400.0, 0.0, 400.0  # render untruncated for comparison
    params = [XC, YC, R,
              np.radians(inc), np.radians(roll),
              np.radians(az), np.radians(ph),
              tl, tr, tt, tb]
    img_arr = render_saturn_model(params, W, H, config=config)
    img_8bit = (np.clip(img_arr, 0.0, 1.0) * 255.0).astype(np.uint8)
    return img_8bit

def load_jpg_gray(path):
    img = Image.open(path).convert("L")
    return np.array(img)

def stats(arr):
    return {
        "shape": arr.shape,
        "min": int(arr.min()),
        "max": int(arr.max()),
        "mean": float(arr.mean()),
        "nonzero_frac": float((arr > 0).mean()),
    }

# Pick a varied set of indices to inspect
sample_names = [
    # face-on rings, varying phase/azimuth
    "ex_001_inc0_roll0_az-135_ph30.jpg",
    "ex_004_inc0_roll0_az-45_ph10.jpg",
    "ex_017_inc0_roll0_az180_ph30.jpg",
    # 45° tilt
    "ex_481_inc45_roll0_az-135_ph30.jpg",
    # nearly edge-on
    "ex_801_inc85_roll0_az-135_ph30.jpg",
    # high phase angle (sun on the side)
    "ex_003_inc0_roll0_az-135_ph80.jpg",
    # a truncation case
    "ex_000_inc0_roll0_az-135_ph10_trunc.jpg",
]

# Find files that actually exist with these patterns (some indexes may differ)
existing = sorted(EX_DIR.glob("ex_*.jpg"))
print(f"Total files: {len(existing)}")

print("\n=== Per-image comparison (rendered vs jpg) ===\n")
for nm in sample_names:
    path = EX_DIR / nm
    if not path.exists():
        # Try to find any file matching the same params signature
        sig = nm.split('_trunc')[0].split('.jpg')[0]
        candidates = list(EX_DIR.glob(f"ex_*_{sig.split('_', 2)[-1]}*.jpg"))
        if candidates:
            path = candidates[0]
            nm = path.name
        else:
            print(f"[skip] {nm} not found")
            continue

    parsed = render_for(nm)
    if parsed is None:
        print(f"[skip] {nm} did not parse")
        continue

    rendered = render_image(parsed)
    loaded = load_jpg_gray(path)

    print(f"--- {nm} ---")
    print(f"  parsed: inc={parsed[1]} roll={parsed[2]} az={parsed[3]} ph={parsed[4]} trunc={parsed[5]}")
    print(f"  rendered: {stats(rendered)}")
    print(f"  jpg     : {stats(loaded)}")

    if not parsed[5]:  # not truncated — should match closely
        diff = np.abs(rendered.astype(int) - loaded.astype(int))
        print(f"  diff: mean={diff.mean():.2f}  max={diff.max()}  p95={np.percentile(diff, 95):.1f}")
        # JPEG compression is usually mean abs diff < 5 for smooth images
        if diff.mean() < 8.0:
            print(f"  ✓ MATCH (within JPEG noise)")
        else:
            print(f"  ✗ MISMATCH (large diff)")
    else:
        # For truncated images, just check that black borders exist
        border_thickness = 50
        top_border = loaded[:border_thickness, :].mean()
        left_border = loaded[:, :border_thickness].mean()
        print(f"  truncated borders: top mean={top_border:.1f}, left mean={left_border:.1f}")
        # Compare interior to a known untruncated render of the same params
        interior_jpg = loaded[120:280, 120:280]
        interior_render = rendered[120:280, 120:280]
        diff = np.abs(interior_jpg.astype(int) - interior_render.astype(int))
        print(f"  interior diff: mean={diff.mean():.2f} max={diff.max()}")
    print()

# Also sanity-check structural properties:
print("\n=== Structural checks ===\n")

# 1. Face-on rings (inc=0) should produce a circular ring annulus
nm = "ex_017_inc0_roll0_az180_ph30.jpg"
loaded = load_jpg_gray(EX_DIR / nm)
# Find the ring annulus by looking at distance-from-center
ys, xs = np.indices(loaded.shape)
d = np.sqrt((xs - 200)**2 + (ys - 200)**2)
# Inner ring at r=1.11*R=88.8, outer ring at r=2.27*R=181.6
ring_band = (d > 90) & (d < 180)
non_ring_band = (d > 200) & (d < 260)  # outside outer ring (should be sky)
print(f"face-on rings ({nm}):")
print(f"  ring-band pixels (90 < r < 180): mean intensity = {loaded[ring_band].mean():.1f}")
print(f"  outside-rings   (200 < r < 260): mean intensity = {loaded[non_ring_band].mean():.1f}")
print(f"  ✓ rings brighter than sky' if ring > sky else ' ✗ FAIL'")

# 2. Edge-on rings (inc=85) should be ~thin horizontal line, not a full annulus
nm_edge = "ex_801_inc85_roll0_az-135_ph30.jpg"
if (EX_DIR / nm_edge).exists():
    loaded_edge = load_jpg_gray(EX_DIR / nm_edge)
    # Ring extent in y should be small
    bright = loaded_edge > 30
    if bright.any():
        y_extent = np.where(bright.any(axis=1))[0]
        y_span = y_extent.max() - y_extent.min()
        x_extent = np.where(bright.any(axis=0))[0]
        x_span = x_extent.max() - x_extent.min()
        print(f"\nedge-on rings ({nm_edge}):")
        print(f"  bright pixel extent: y span = {y_span}, x span = {x_span}")
        print(f"  expect x_span >> y_span for edge-on")
