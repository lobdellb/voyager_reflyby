"""The trial's own SQLite file. The pipeline database is never written to."""

from __future__ import annotations

import json
import sqlite3

from orb_trial import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS frames (
    idx INTEGER PRIMARY KEY, product_id TEXT, image_time TEXT, camera TEXT, filter_name TEXT,
    zoom REAL, rotation_deg REAL, center_row REAL, center_col REAL,
    register_drow REAL, register_dcol REAL, has_pin INTEGER,
    pin_center_row REAL, pin_center_col REAL, pin_rotation_delta REAL, pin_scale REAL,
    cog_row REAL, cog_col REAL
);
CREATE TABLE IF NOT EXISTS features (
    idx INTEGER PRIMARY KEY, n_keypoints INTEGER, valid_fraction REAL, view_h INTEGER,
    view_w INTEGER, seconds REAL
);
CREATE TABLE IF NOT EXISTS blemish_stats (
    camera TEXT PRIMARY KEY, n_frames INTEGER, n_bins_flagged INTEGER,
    keypoints_total INTEGER, keypoints_flagged INTEGER
);
CREATE TABLE IF NOT EXISTS links (
    i INTEGER, j INTEGER, offset_frames INTEGER, n_kp_i INTEGER, n_kp_j INTEGER,
    n_matches INTEGER, n_inliers INTEGER, n_runner_up INTEGER, tol_px REAL,
    d_row REAL, d_col REAL, inlier_mad_px REAL, spread_px REAL, source_shift_px REAL,
    fit_rot_deg REAL, fit_scale REAL, base_drot_deg REAL, base_dlogzoom REAL,
    same_camera INTEGER, same_filter INTEGER, seconds REAL,
    PRIMARY KEY (i, j)
);
CREATE TABLE IF NOT EXISTS link_chunks_done (start_i INTEGER PRIMARY KEY);
CREATE TABLE IF NOT EXISTS solutions (
    variant TEXT, idx INTEGER, y_row REAL, y_col REAL, x_row REAL, x_col REAL,
    center_row REAL, center_col REAL, n_links INTEGER, n_good_links INTEGER,
    n_rejected_links INTEGER, max_residual_px REAL, component INTEGER,
    PRIMARY KEY (variant, idx)
);
CREATE TABLE IF NOT EXISTS link_results (
    variant TEXT, i INTEGER, j INTEGER, used INTEGER, why_unused TEXT, base_weight REAL,
    robust_weight REAL, residual_px REAL,
    PRIMARY KEY (variant, i, j)
);
CREATE TABLE IF NOT EXISTS solve_summary (
    variant TEXT PRIMARY KEY, n_links_used INTEGER, n_components INTEGER,
    n_isolated_frames INTEGER, seconds REAL, held_out TEXT
);
-- err_orb_*: the solve's error. The name stays for SIFT, so ORB's database stays readable.
CREATE TABLE IF NOT EXISTS pin_eval (
    idx INTEGER PRIMARY KEY, fold INTEGER, err_base REAL, err_register REAL,
    err_orb_no_pins REAL, err_orb_held_out REAL, n_good_links_held_out INTEGER,
    queue_rank_pct_held_out REAL, rotation_or_scale_pin INTEGER
);
CREATE TABLE IF NOT EXISTS review_queue (
    variant TEXT, idx INTEGER, score REAL, rank INTEGER,
    PRIMARY KEY (variant, idx)
);
CREATE TABLE IF NOT EXISTS frame_scores (
    idx INTEGER, placement TEXT, ncc REAL, edge_ncc REAL, overlap_fraction REAL,
    PRIMARY KEY (idx, placement)
);
CREATE TABLE IF NOT EXISTS run_info (key TEXT PRIMARY KEY, value TEXT);
"""


def connect() -> sqlite3.Connection:
    config.ROOT.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(config.DB_PATH, timeout=120)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def set_info(conn: sqlite3.Connection, key: str, value) -> None:
    conn.execute(
        "INSERT OR REPLACE INTO run_info (key, value) VALUES (?, ?)", (key, json.dumps(value))
    )
    conn.commit()


def get_info(conn: sqlite3.Connection, key: str, default=None):
    row = conn.execute("SELECT value FROM run_info WHERE key = ?", (key,)).fetchone()
    return json.loads(row["value"]) if row else default
