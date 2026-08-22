"""Scale-continuity stage: per-frame zoom and paste offset.

Computes, for every is_used image, the scheduled output scale sigma and the
magnification z = plate_scale / sigma that keeps Saturn's apparent size
continuous across the narrow/wide camera transitions. See turns/5/build.md.

Why this is a stage rather than arithmetic inside the export: the export is
deliberately untracked and not resumable, but this schedule is deterministic
per image and worth having in the database. Storing it means the scaling is
inspectable in SQL, the export becomes a dumb consumer, and retuning
SCALE_Z_NA_CUT costs a mark-dirty and a few seconds instead of a re-render.

Rows are written for every is_used image, including those the export's
camera-by-date rule will not select. sigma carries no camera term, so z is well
defined for either camera at any instant, and having the counterfactual on hand
makes "what if we switched on a different date" answerable from a query.
"""

import sqlite3
from datetime import UTC

import numpy as np

from voyager_flyby import config, db, scale_schedule
from voyager_flyby.pipeline import Stage

COMMIT_EVERY = 200

SCHEMA = """
CREATE TABLE IF NOT EXISTS saturn_centered_scaled (
  product_id            TEXT PRIMARY KEY,
  regime                TEXT NOT NULL,
  theta_deg             REAL,
  output_scale_deg_px   REAL,
  zoom                  REAL,
  displayed_diameter_px REAL,
  scaled_saturn_col     REAL,
  scaled_saturn_row     REAL,
  centering             TEXT,
  rotation_deg          REAL,
  center_row            REAL,
  center_col            REAL,
  paste_col             INTEGER,
  paste_row             INTEGER,
  crop_window_px        INTEGER
)
"""

COLUMNS = (
    "product_id, regime, theta_deg, output_scale_deg_px, zoom, displayed_diameter_px, "
    "scaled_saturn_col, scaled_saturn_row, centering, rotation_deg, center_row, center_col, "
    "paste_col, paste_row, crop_window_px"
)


def _epoch(dt) -> float:
    return dt.astimezone(UTC).timestamp()


def theta_series(conn: sqlite3.Connection) -> tuple[np.ndarray, np.ndarray]:
    """(times, theta) for every is_used image with geometry, ordered by time.

    theta is Saturn's true angular DIAMETER in degrees -- camera-independent,
    which is what lets one schedule serve both cameras.
    """
    rows = conn.execute(
        """
        SELECT m.image_time, s.saturn_eq_radius_px, s.plate_scale_deg_px
        FROM image_metadata m JOIN spice_geometry s USING (product_id)
        WHERE m.is_used = 1 AND s.saturn_eq_radius_px IS NOT NULL
        ORDER BY m.image_time
        """
    ).fetchall()
    times = np.array([_epoch(r["image_time"]) for r in rows])
    theta = np.array([2.0 * r["saturn_eq_radius_px"] * r["plate_scale_deg_px"] for r in rows])
    return times, theta


def theta_anchors(times: np.ndarray, theta: np.ndarray) -> dict[str, float]:
    """Saturn's angular diameter at the five schedule epochs.

    Interpolated from the frame series rather than snapped to whichever frame
    happens to sit nearest an anchor, so the schedule does not move when the
    frame set changes.
    """
    if len(times) == 0:
        raise RuntimeError("no spice_geometry rows: run `inv spice` first")
    at = scale_schedule.interpolate_theta
    return {
        "start": float(theta[0]),
        "cut1": at(times, theta, _epoch(config.SCALE_REGIME_B_START)),
        "closest": at(times, theta, _epoch(config.SCALE_REGIME_B_END)),
        "cut2": at(times, theta, _epoch(config.SCALE_REGIME_C_END)),
        "end": float(theta[-1]),
    }


def compute_row(row, anchors: dict[str, float]) -> dict:
    """The full scaling record for one image."""
    if scale_schedule.is_passthrough(row["product_id"]):
        # Rendered exactly as captured, so its raw content can be judged.
        return passthrough_placement(row)
    regime = scale_schedule.regime_for(row["image_time"])
    theta = 2.0 * row["saturn_eq_radius_px"] * row["plate_scale_deg_px"]
    sigma = scale_schedule.output_scale(theta, regime, anchors)
    zoom = scale_schedule.zoom_for(sigma, scale_schedule.plate_scale_for(row["instrument_name"]))
    # The point that lands at the canvas centre: Saturn normally, the frame
    # centre inside a degraded-pointing window. Everything below derives from it,
    # so no centring-mode branch is needed downstream.
    center_row, center_col = scale_schedule.center_point(
        row["image_time"], row["saturn_row"], row["saturn_col"]
    )
    paste_row, paste_col = scale_schedule.scaled_paste_offset(zoom, center_row, center_col)
    r_lo, r_hi, c_lo, c_hi = scale_schedule.crop_window(zoom, center_row, center_col)
    return {
        "regime": regime,
        "theta_deg": theta,
        "output_scale_deg_px": sigma,
        "zoom": zoom,
        "displayed_diameter_px": scale_schedule.displayed_diameter_px(theta, sigma),
        "scaled_saturn_col": zoom * row["saturn_col"],
        "scaled_saturn_row": zoom * row["saturn_row"],
        "centering": scale_schedule.centering_for(row["image_time"]),
        "rotation_deg": scale_schedule.rotation_for(
            row["image_time"],
            row["pole_pos_angle_deg"],
            scale_schedule.centering_for(row["image_time"]),
        ),
        "center_row": center_row,
        "center_col": center_col,
        "paste_col": paste_col,
        "paste_row": paste_row,
        "crop_window_px": max(r_hi - r_lo, c_hi - c_lo),
    }


def passthrough_placement(row) -> dict:
    """Identity placement: unit zoom, frame-centred, unrotated."""
    fields = fallback_row()
    fields["centering"] = "passthrough"
    fields["regime"] = scale_schedule.regime_for(row["image_time"])
    if row["saturn_eq_radius_px"] is not None:
        fields["theta_deg"] = 2.0 * row["saturn_eq_radius_px"] * row["plate_scale_deg_px"]
    return fields


def fallback_row() -> dict:
    """No geometry: render source-centered at native scale, like saturn_centered."""
    offset = (config.EXPORT_CANVAS_SIZE - config.EXPORT_SOURCE_SIZE) // 2
    return {
        "regime": "A",
        "theta_deg": None,
        "output_scale_deg_px": None,
        "zoom": 1.0,
        "displayed_diameter_px": None,
        "scaled_saturn_col": None,
        "scaled_saturn_row": None,
        "centering": "source",
        "rotation_deg": 0.0,
        "center_row": (config.EXPORT_SOURCE_SIZE - 1) / 2.0,
        "center_col": (config.EXPORT_SOURCE_SIZE - 1) / 2.0,
        "paste_col": offset,
        "paste_row": offset,
        "crop_window_px": config.EXPORT_SOURCE_SIZE,
    }


class SaturnCenteredScaledStage(Stage):
    name = "saturn_centered_scaled"
    depends_on = ("ingest", "qc", "spice")

    def run(self, conn: sqlite3.Connection) -> None:
        conn.execute(SCHEMA)
        conn.commit()

        times, theta = theta_series(conn)
        anchors = theta_anchors(times, theta)
        print(
            "[scaled] theta anchors (deg): " + "  ".join(f"{k}={v:.4f}" for k, v in anchors.items())
        )
        a = scale_schedule.sigma_anchors()
        print(
            f"[scaled] sigma anchors (deg/px): start={a['start']:.6f} "
            f"cut={a['cut']:.6f} closest={a['closest']:.6f}  "
            f"(z_NA_cut={config.SCALE_Z_NA_CUT}, z_WA_cut="
            f"{a['cut'] and config.PLATE_SCALE_WA / a['cut']:.3f})"
        )

        done = db.done_ids(conn, self.name)
        rows = conn.execute(
            """
            SELECT m.product_id, m.image_time, m.instrument_name,
                   s.saturn_col, s.saturn_row, s.saturn_eq_radius_px, s.plate_scale_deg_px,
                   s.pole_pos_angle_deg
            FROM image_metadata m
            LEFT JOIN spice_geometry s USING (product_id)
            WHERE m.is_used = 1
            ORDER BY m.image_time
            """
        ).fetchall()
        pending = [r for r in rows if r["product_id"] not in done]
        print(f"[scaled] {len(pending)} pending of {len(rows)} is_used images")

        fallbacks = 0
        for i, row in enumerate(pending):
            if row["saturn_eq_radius_px"] is None or row["saturn_col"] is None:
                fields = fallback_row()
                fallbacks += 1
            else:
                fields = compute_row(row, anchors)
            names = COLUMNS.split(", ")
            conn.execute(
                f"INSERT OR REPLACE INTO saturn_centered_scaled ({COLUMNS}) "
                f"VALUES ({', '.join('?' * len(names))})",
                [row["product_id"]] + [fields[n] for n in names[1:]],
            )
            db.mark_done(conn, self.name, row["product_id"])
            if (i + 1) % COMMIT_EVERY == 0:
                conn.commit()
        conn.commit()
        if fallbacks:
            print(f"[scaled] {fallbacks} image(s) had no geometry; source-centered fallback")
        print(summary(conn))


SELECTED_CAMERA = {
    "A": config.INSTRUMENT_NA,
    "B": config.INSTRUMENT_WA,
    "C": config.INSTRUMENT_WA,
    "D": config.INSTRUMENT_NA,
}


def summary(conn: sqlite3.Connection) -> str:
    """Per-regime counts and ranges.

    Reported for the camera the export will actually select in each regime.
    Rows exist for the other camera too (they are well defined, and useful for
    "what if we switched elsewhere" queries), but mixing them here would show a
    zoom range spanning the 7.5x plate-scale gap and look like a defect.
    """
    tables = {r["name"] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if "saturn_centered_scaled" not in tables:
        return "[scaled] table does not exist yet"
    lines = ["[scaled] regime  cam      n     zoom range      displayed px range"]
    for regime in scale_schedule.REGIMES:
        cam = SELECTED_CAMERA[regime]
        r = conn.execute(
            """
            SELECT COUNT(*), MIN(zoom), MAX(zoom), MIN(displayed_diameter_px),
                   MAX(displayed_diameter_px)
            FROM saturn_centered_scaled JOIN image_metadata USING (product_id)
            WHERE regime = ? AND instrument_name = ?
            """,
            (regime, cam),
        ).fetchone()
        if r[0]:
            lines.append(
                f"[scaled]   {regime}     {'NA' if cam == config.INSTRUMENT_NA else 'WA'}  "
                f"{r[0]:5d}   {r[1]:6.3f} - {r[2]:6.3f}   {r[3]:8.0f} - {r[4]:9.0f}"
            )
    other = conn.execute("SELECT COUNT(*) FROM saturn_centered_scaled").fetchone()[0] - sum(
        conn.execute(
            "SELECT COUNT(*) FROM saturn_centered_scaled JOIN image_metadata USING (product_id) "
            "WHERE regime = ? AND instrument_name = ?",
            (rg, SELECTED_CAMERA[rg]),
        ).fetchone()[0]
        for rg in scale_schedule.REGIMES
    )
    lines.append(f"[scaled] plus {other} row(s) for the non-selected camera (counterfactual)")
    r = conn.execute(
        "SELECT MIN(rotation_deg), MAX(rotation_deg), "
        "SUM(rotation_deg = 0) FROM saturn_centered_scaled"
    ).fetchone()
    lines.append(f"[scaled] rotation: {r[0]:.1f} .. {r[1]:.1f} deg, {r[2]} row(s) unrotated")
    for mode in ("saturn", "source", "passthrough"):
        n = conn.execute(
            "SELECT COUNT(*) FROM saturn_centered_scaled WHERE centering = ?", (mode,)
        ).fetchone()[0]
        lines.append(f"[scaled] centering={mode}: {n} row(s)")
    for lo, hi in config.DEGRADED_POINTING_WINDOWS:
        lines.append(
            f"[scaled] degraded-pointing window {lo:%Y-%m-%d} .. {hi:%Y-%m-%d}: "
            f"{config.DEGRADED_POINTING_CAMERA.split(' - ')[-1].lower()}, source-centred"
        )
    return "\n".join(lines)
