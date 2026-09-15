"""Correlator-independent limb fit: where the pixels themselves say Saturn is.

`turns/22/brief.md` -- an experiment, not (yet) a pipeline input. `register`
finds a frame's offset relative to its neighbour; this instead measures a
frame's centre relative to itself, straight from Saturn's own limb, so a
truncated or severely-mispointed frame need never resemble its neighbour to
be fit. Nothing downstream reads this table yet.

Row selection is `export.select_frames`, deduplicated by product -- every
frame that would appear in the rendered film, once per distinct source image
regardless of how many output frames (e.g. a dwell hold) repeat it.
"""

import pickle
import sqlite3
from pathlib import Path

from voyager_flyby import config, db, limb_fit
from voyager_flyby.pipeline import Stage
from voyager_flyby.stages.ingest import pickle_path

SCHEMA = """
CREATE TABLE IF NOT EXISTS image_limb (
  product_id            TEXT PRIMARY KEY,
  status                TEXT NOT NULL,
  fitted_row            REAL,
  fitted_col            REAL,
  predicted_row         REAL,
  predicted_col         REAL,
  correction_px         REAL,
  n_used                INTEGER,
  n_rejected            INTEGER,
  arc_coverage_deg      REAL,
  residual_px           REAL,
  observed_rotation_deg REAL,
  rotation_residual_deg REAL
)
"""

COLUMNS = (
    "product_id, status, fitted_row, fitted_col, predicted_row, predicted_col, "
    "correction_px, n_used, n_rejected, arc_coverage_deg, residual_px, "
    "observed_rotation_deg, rotation_residual_deg"
)

COMMIT_EVERY = 200


def _wrap_deg(delta: float) -> float:
    """Wrap a rotation difference to (-180, 180] -- 350 deg off is 10, not 350."""
    return ((delta + 180.0) % 360.0) - 180.0


def no_spice_row(predicted_row: float | None, predicted_col: float | None) -> dict:
    return {
        "status": "no_spice",
        "fitted_row": None,
        "fitted_col": None,
        "predicted_row": predicted_row,
        "predicted_col": predicted_col,
        "correction_px": None,
        "n_used": None,
        "n_rejected": None,
        "arc_coverage_deg": None,
        "residual_px": None,
        "observed_rotation_deg": None,
        "rotation_residual_deg": None,
    }


def fit_row(image, row) -> dict:
    """The full `image_limb` record for one image with usable SPICE geometry."""
    predicted_row, predicted_col = row["saturn_row"], row["saturn_col"]
    a, b, pole_pa = (
        row["saturn_eq_radius_px"],
        row["saturn_polar_radius_px"],
        row["pole_pos_angle_deg"],
    )
    detections = limb_fit.detect_edge_points(image, predicted_row, predicted_col, a, b, pole_pa)
    result = limb_fit.fit_center(detections, predicted_row, predicted_col, a, b, pole_pa)

    rotation, rotation_residual = None, None
    if result.status == "fit":
        rotation = limb_fit.observed_rotation_deg(
            result.used_detections, result.fitted_row, result.fitted_col
        )
        if rotation is not None and pole_pa is not None:
            # observed_rotation_deg is mod-180 (axis, not direction); wrap the
            # comparison the same way before taking a signed residual.
            rotation_residual = _wrap_deg(rotation - (pole_pa % 180.0))

    correction_px = None
    if result.status == "fit":
        correction_px = (
            (result.fitted_row - predicted_row) ** 2 + (result.fitted_col - predicted_col) ** 2
        ) ** 0.5

    return {
        "status": result.status,
        "fitted_row": result.fitted_row if result.status == "fit" else None,
        "fitted_col": result.fitted_col if result.status == "fit" else None,
        "predicted_row": predicted_row,
        "predicted_col": predicted_col,
        "correction_px": correction_px,
        "n_used": result.n_used,
        "n_rejected": result.n_rejected,
        "arc_coverage_deg": result.arc_coverage_deg,
        "residual_px": result.residual_px if result.status == "fit" else None,
        "observed_rotation_deg": rotation,
        "rotation_residual_deg": rotation_residual,
    }


class LimbFitStage(Stage):
    name = "limb_fit"
    depends_on = ("ingest", "qc", "spice")

    def __init__(self, images_dir: Path | None = None):
        self.images_dir = Path(images_dir) if images_dir else config.IMAGES_DIR

    def frames(self, conn: sqlite3.Connection) -> list[dict]:
        """Every frame the film would show, one row per distinct product.

        `export.select_frames` already returns one row per `image_metadata`
        product (the dwell hold's on-screen repeats come from a separate
        splice, not from repeated rows here), so no explicit de-duplication
        is needed beyond taking its rows as given.
        """
        from voyager_flyby import export

        geometry = {
            r["product_id"]: r
            for r in conn.execute(
                "SELECT product_id, saturn_row, saturn_col, saturn_eq_radius_px, "
                "saturn_polar_radius_px, pole_pos_angle_deg FROM spice_geometry"
            )
        }
        out = []
        seen = set()
        for r in export.select_frames(conn):
            if r["product_id"] in seen:
                continue
            seen.add(r["product_id"])
            d = dict(r)
            geo = geometry.get(r["product_id"])
            for field in (
                "saturn_row",
                "saturn_col",
                "saturn_eq_radius_px",
                "saturn_polar_radius_px",
                "pole_pos_angle_deg",
            ):
                d[field] = geo[field] if geo is not None else None
            out.append(d)
        return out

    def run(self, conn: sqlite3.Connection) -> None:
        conn.execute(SCHEMA)
        db.assert_schema(conn, "image_limb", COLUMNS)
        conn.commit()

        rows = self.frames(conn)
        done = db.done_ids(conn, self.name)
        pending = [r for r in rows if r["product_id"] not in done]
        print(f"[limb_fit] {len(pending)} pending of {len(rows)} frames")

        no_spice = 0
        for i, row in enumerate(pending):
            has_geometry = (
                row["saturn_eq_radius_px"] is not None
                and row["saturn_polar_radius_px"] is not None
                and row["saturn_col"] is not None
                and row["saturn_row"] is not None
                and row["pole_pos_angle_deg"] is not None
            )
            if not has_geometry:
                fields = no_spice_row(row["saturn_row"], row["saturn_col"])
                no_spice += 1
            else:
                with open(pickle_path(self.images_dir, row["product_id"]), "rb") as f:
                    image = pickle.load(f)
                fields = fit_row(image, row)

            names = COLUMNS.split(", ")
            conn.execute(
                f"INSERT OR REPLACE INTO image_limb ({COLUMNS}) "
                f"VALUES ({', '.join('?' * len(names))})",
                [row["product_id"]] + [fields[n] for n in names[1:]],
            )
            db.mark_done(conn, self.name, row["product_id"])
            if (i + 1) % COMMIT_EVERY == 0:
                conn.commit()
                print(f"[limb_fit] {i + 1}/{len(pending)}")
        conn.commit()
        if no_spice:
            print(f"[limb_fit] {no_spice} image(s) had no usable SPICE geometry; status=no_spice")
        print(summary(conn))


def summary(conn: sqlite3.Connection) -> str:
    tables = {r["name"] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if "image_limb" not in tables:
        return "[limb_fit] table does not exist yet"
    lines = ["[limb_fit] status counts:"]
    for status in ("fit", "insufficient_arc", "no_spice"):
        n = conn.execute("SELECT COUNT(*) FROM image_limb WHERE status = ?", (status,)).fetchone()[
            0
        ]
        lines.append(f"[limb_fit]   {status}: {n}")
    r = conn.execute(
        "SELECT MIN(correction_px), MAX(correction_px), AVG(correction_px) "
        "FROM image_limb WHERE status = 'fit'"
    ).fetchone()
    if r[0] is not None:
        lines.append(f"[limb_fit] correction_px: min={r[0]:.2f} max={r[1]:.2f} mean={r[2]:.2f}")
    r = conn.execute(
        "SELECT MIN(residual_px), MAX(residual_px), AVG(residual_px) "
        "FROM image_limb WHERE status = 'fit'"
    ).fetchone()
    if r[0] is not None:
        lines.append(f"[limb_fit] residual_px: min={r[0]:.2f} max={r[1]:.2f} mean={r[2]:.2f}")
    r = conn.execute(
        "SELECT MIN(rotation_residual_deg), MAX(rotation_residual_deg), "
        "AVG(ABS(rotation_residual_deg)) "
        "FROM image_limb WHERE rotation_residual_deg IS NOT NULL"
    ).fetchone()
    if r[0] is not None:
        lines.append(
            f"[limb_fit] rotation_residual_deg: min={r[0]:.1f} max={r[1]:.1f} mean(|.|)={r[2]:.1f}"
        )
    return "\n".join(lines)
