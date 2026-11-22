"""Every knob in the frame checks, and where the results live."""

import os
from pathlib import Path

from voyager_flyby import config as pipeline_config

ROOT = Path(
    os.environ.get("FRAME_CHECKS_ROOT", pipeline_config.REPO_ROOT / "data/cache/frame_checks")
)
DB_PATH = ROOT / "frame_checks.sqlite"
MATCHES_DIR = ROOT / "matches"
VIDEO_DIR = ROOT / "video"
ROTATION_DIR = ROOT / "rotation"
GALLERY_DIR = ROOT / "gallery"

WORKERS = 2

# --- the inlier comparison ---
INLIER_SETTINGS = (8, 5)
INLIER_MOVED_PX = 5.0  # a frame this far apart between the settings is reported, canvas px
PANE_PX = 640
FPS = 30

# --- the preparation comparison: the trial as it was against the trial run with ORB_TRIAL_PREP ---
PREP_ROOTS = {
    "plain": pipeline_config.REPO_ROOT / "data/cache/orb_trial",
    "denoise": pipeline_config.REPO_ROOT / "data/cache/orb_denoise_trial",
}
PREP_VIDEO_GAMMA = 0.5  # the trial videos' brightness: dark misalignment shows, unlike the film's
PREP_REPORT_PX = (10.0, 25.0)  # stretches apart by at least these are listed

# --- dense matching ---
DENSE_OFFSETS = (1, 2, 3, 4, 5, 6, 7, 8, 10, 13, 16)
RANSAC_ROUNDS = 2000
RANSAC_TOL_PX = 6.0  # canvas px, for the similarity fit that does not assume a rotation
MIN_ROTATION_INLIERS = 15
MIN_ROTATION_SPREAD_PX = 60.0  # a rotation from a tight clump of points means nothing
# Zoom comes from a trustworthy schedule, so a fit needing a big scale change is a false fit.
# On frames 4100-4300, fits off by over 15 deg had scale 0-0.7 (10th to 90th percentile).
MAX_ROTATION_SCALE_ERROR = 0.03

# --- rotation ---
# Two pulls toward the schedule. Detection uses a strong one: with the weak one, small biases in the
# fits add up along the chain into slow drifts of 1-2 deg that the ring long axis does not confirm
# (10 such "episodes" on the full film). Inside a detected episode the weak one measures the size,
# since a strong pull shrinks real errors (pinned frames read about -1.6 deg at 0.1, -2.3 at 0.001).
ROTATION_DETECT_PRIOR_WEIGHT = 0.1
ROTATION_PRIOR_WEIGHT = 1.0e-3
ROTATION_ROBUST_SCHEDULE_DEG = (8.0, 4.0, 2.0, 1.0, 0.5)
ROTATION_ROUNDS_PER_C = 3
ROTATION_FLAG_DEG = 0.75  # solved error at or above this counts as affected
ROTATION_MIN_LINKS = 3  # a frame needs this many usable measurements to be corrected
EPISODE_MIN_FRAMES = 5
EPISODE_MERGE_GAP = 15
DELTA_SMOOTH_FRAMES = 5  # median window within one filter; raw per-frame noise would add wobble
RING_AXIS_MIN_ELONGATION = 1.5
EPISODE_CONTEXT_FRAMES = 40
EPISODE_VIDEO_FPS = 10

# --- indicators ---
SUPPORT_MAX_CANDIDATES = 6000
SUPPORT_MIN_PEAK = 8  # a competing position needs this many agreeing matches to count
SUPPORT_MIN_NEIGHBOURS = 2  # and they must come from more than one neighbouring frame
SUPPORT_OFF_PEAK_TOLS = 2.0  # how many tolerances away counts as a different position
UNSUPPORTED_BELOW = 5  # fewer matches than this at the solved position is "no image evidence"
LOOP_BAD_PX = 15.0
INCONSISTENT_FRACTION = 0.3  # share of a frame's links or loops that must be off
INCONSISTENT_MIN_COUNT = 3
UNSTABLE_PX = 15.0
UNCERTAIN_PX = 15.0
BOOTSTRAP_ROUNDS = 100
BOOTSTRAP_KEEP = 0.7
BOOTSTRAP_SEED = 39
PIN_KEEP = 0.8

# --- planted errors ---
PLANT_SEED = 3939
PLANT_FRAMES = 400
PLANT_OFFSETS_PX = (5, 10, 25, 50, 100, 200)

# --- gallery ---
STILL_PX = 1000
TOP_PER_INDICATOR = 40
COMBINED_TOP = 80
CONTROL_FRAMES = 60
OVERLAY_GAMMA = 0.7
