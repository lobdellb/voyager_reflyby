"""Every knob in the trial, and where its results live."""

import os
from pathlib import Path

from voyager_flyby import config as pipeline_config

# ORB_TRIAL_ROOT points a run elsewhere, so a small pilot cannot mix with the real results
ROOT = Path(os.environ.get("ORB_TRIAL_ROOT", pipeline_config.REPO_ROOT / "data/cache/orb_trial"))
DB_PATH = ROOT / "orb_trial.sqlite"
FEATURES_DIR = ROOT / "features"
BLEMISH_DIR = ROOT / "blemishes"
VIDEO_DIR = ROOT / "video"
REPORT_DIR = ROOT / "report"
INSPECT_DIR = ROOT / "inspect"

PIPELINE_DB: Path = pipeline_config.DB_PATH
IMAGES_DIR: Path = pipeline_config.IMAGES_DIR
CANVAS = pipeline_config.EXPORT_CANVAS_SIZE

WORKERS = 2

# --- the view keypoints are detected on (frames.py) ---
VIEW_REACH_PX = 1100  # how far from the base centre the view extends, canvas px
STRETCH_PERCENTILES = (1.0, 99.8)
PEDESTAL_FLOOR_DN = pipeline_config.NORMALIZE_PEDESTAL_FLOOR_DN
EDGE_ERODE_SOURCE_PX = 15  # ignore this close to the frame's padding

# --- step 1 ---
DETECTOR = "ORB"  # or "SIFT": the rest of the trial does not care
MAX_FEATURES = 4000
# OpenCV's default of 20 finds almost nothing here (median 18 keypoints a frame). Measured on
# 150 random consecutive pairs, linked / within 10 px of the current film: threshold 20 gave
# 30 / 29, 5 gave 116 / 112, 3 gave 131 / 125, 2 gave 135 / 128 at more cost.
FAST_THRESHOLD = 3

# --- step 2 ---
BLEMISH_BIN_PX = 4
# A blemish is a small spike over its surroundings. Comparing a bin with its neighbourhood, not
# with an absolute share of frames, matters: Saturn sits in much the same part of the frame for
# the whole mission, so an absolute threshold flags the planet itself and deletes its keypoints.
BLEMISH_MIN_FRAME_FRACTION = 0.01
BLEMISH_NEIGHBOURHOOD_BINS = 15
BLEMISH_OVER_NEIGHBOURHOOD = 3.0

# --- step 3 ---
LINK_OFFSETS = (1, 2, 3, 5, 8)
RATIO = 0.8  # for SIFT, 0.75 is the customary value
VOTE_TOL_PX = 3.0
VOTE_TOL_PER_ZOOM = 1.5  # a source pixel is `zoom` canvas px, so allow for that
MAX_VOTE_MATCHES = 800
SOURCE_STATIC_PX = 1.5  # inliers moved less than this in source px: possibly artifact

# --- step 4 ---
MIN_INLIERS = 8
MIN_INLIER_RATIO_OVER_RUNNER_UP = 1.5
INLIER_WEIGHT_SATURATES_AT = 50
PIN_WEIGHT = 1.0e4
COG_LAMBDA = 1.0e-3  # stiffness of the pull toward the CoG target
RIDGE = 1.0e-8  # keeps a frame with no links and no CoG at its base position
ROBUST_C_SCHEDULE_PX = (200.0, 100.0, 50.0, 25.0, 12.0, 6.0)  # Cauchy scale, tightening
ROBUST_ROUNDS_PER_C = 3
LAMBDA_SWEEP = (1.0e-2, 1.0e-4, 1.0e-5)
N_FOLDS = 5
FOLD_SEED = 37

# --- step 5 ---
GOOD_LINK_WEIGHT = 0.5  # a link whose final robust weight is above this counts as accepted
PIN_ERROR_BAD_PX = 10.0

# --- step 6 ---
RENDER_PANE_PX = 640
RENDER_FPS = 30
RENDER_GAMMA = 0.5


def fingerprint() -> dict:
    """The knobs a stored result depends on. A result made with other knobs is refused."""
    return {
        "view": [VIEW_REACH_PX, list(STRETCH_PERCENTILES), EDGE_ERODE_SOURCE_PX],
        "detector": [DETECTOR, MAX_FEATURES, FAST_THRESHOLD],
    }
