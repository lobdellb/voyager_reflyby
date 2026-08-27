"""Frame-to-frame registration: the residual pointing error, per image.

Measures what SPICE got wrong frame to frame and stores a correction to Saturn's
predicted position. The export adds it when it selects the centre point, so
nothing downstream needs a branch -- the same property that let turn 14 add a
centring mode without touching the renderer.

Three structural choices, each answering a measured failure
(`turns/17/brief.md` §8, `voyager_flyby.register`):

* **Residual, not absolute.** Patches are cut about each frame's own predicted
  Saturn position, so a perfect prediction measures (0, 0) and the search can be
  bounded.
* **Runs, not one long chain.** A pair is only comparable if the camera, the
  cadence, the roll and the centring mode all allow it; a break starts a new
  run. Errors cannot propagate across a break.
* **Integrate, then high-pass.** Within a run the pairwise residuals integrate
  to a per-frame error, and a running mean is subtracted from it. The fast part
  (jitter) is corrected; the slow part (drift) stays with SPICE, which is the
  absolute reference. Chaining alone drifts without bound -- that is what the
  previous attempt did, and why it needed the brightness centroid to pull Saturn
  back (`KI-6`, dropped here).
"""

import datetime as dt
import pickle
import sqlite3
from pathlib import Path

import numpy as np

from voyager_flyby import config, db, register
from voyager_flyby.pipeline import Stage
from voyager_flyby.stages.ingest import pickle_path

SCHEMA = """
CREATE TABLE IF NOT EXISTS register (
  product_id     TEXT PRIMARY KEY,
  pair_drow      REAL,
  pair_dcol      REAL,
  pair_ok        INTEGER,
  pair_reason    TEXT,
  peak           REAL,
  agreement      REAL,
  gap_minutes    REAL,
  drow           REAL,
  dcol           REAL,
  raw_drow       REAL,
  raw_dcol       REAL,
  run_id         INTEGER,
  status         TEXT
)
"""

COLUMNS = (
    "product_id, pair_drow, pair_dcol, pair_ok, pair_reason, peak, agreement, "
    "gap_minutes, drow, dcol, raw_drow, raw_dcol, run_id, status"
)

COMMIT_EVERY = 200


def _gap_minutes(a, b) -> float:
    t0 = dt.datetime.fromisoformat(str(a))
    t1 = dt.datetime.fromisoformat(str(b))
    return abs((t1 - t0).total_seconds()) / 60.0


def pair_breaks(a: sqlite3.Row, b: sqlite3.Row) -> str | None:
    """Why these two frames cannot be compared, or None if they can.

    Every one of these is a case where a correlation would return a number that
    does not mean what it looks like.
    """
    if a["instrument_name"] != b["instrument_name"]:
        return "camera change"
    if a["centering"] != b["centering"]:
        return "centring change"
    if a["centering"] == "contradicted" or b["centering"] == "contradicted":
        return "contradicted pointing"
    gap = _gap_minutes(a["image_time"], b["image_time"])
    if gap > config.REGISTER_MAX_GAP_MINUTES:
        return f"gap {gap:.0f} min"
    for r in (a, b):
        if (
            r["saturn_eq_radius_px"] is None
            or r["saturn_eq_radius_px"] < config.REGISTER_MIN_RADIUS_PX
        ):
            return "saturn too small"
    if a["pole_pos_angle_deg"] is not None and b["pole_pos_angle_deg"] is not None:
        d = abs((b["pole_pos_angle_deg"] - a["pole_pos_angle_deg"] + 180.0) % 360.0 - 180.0)
        if d > config.REGISTER_MAX_ROTATION_DELTA_DEG:
            return f"roll step {d:.1f} deg"
    return None


def patch_centre(row: sqlite3.Row) -> tuple[float, float]:
    """Where to cut the patch: the predicted position, or the frame centre where
    the prediction is refused (a degraded-pointing window)."""
    if row["centering"] == "saturn":
        return row["saturn_row"], row["saturn_col"]
    half = (config.EXPORT_SOURCE_SIZE - 1) / 2.0
    return half, half


class RegisterStage(Stage):
    name = "register"
    depends_on = ("ingest", "qc", "spice", "saturn_centered_scaled")

    def __init__(self, images_dir: Path | None = None):
        self.images_dir = Path(images_dir) if images_dir else config.IMAGES_DIR

    def run(self, conn: sqlite3.Connection) -> None:
        conn.execute(SCHEMA)
        db.assert_schema(conn, "register", COLUMNS)
        conn.commit()

        # Ordered by camera first, then time. The two cameras are interleaved
        # minute by minute -- ordering by time alone made 8,449 of 14,467
        # adjacent pairs a camera change, which is not a comparable pair, and
        # left 63% of frames in runs too short to register.
        rows = conn.execute(
            """
            SELECT m.product_id, m.image_time, m.instrument_name,
                   s.saturn_row, s.saturn_col, s.saturn_eq_radius_px, s.pole_pos_angle_deg,
                   c.centering
            FROM image_metadata m
            LEFT JOIN spice_geometry s USING (product_id)
            LEFT JOIN saturn_centered_scaled c USING (product_id)
            WHERE m.is_used = 1
            ORDER BY m.instrument_name, m.image_time, m.product_id
            """
        ).fetchall()
        self._measure_pairs(conn, rows)
        self._resolve_runs(conn, rows)
        print(summary(conn))

    def _measure_pairs(self, conn: sqlite3.Connection, rows: list[sqlite3.Row]) -> None:
        """Phase 1: the per-pair correlation, which is all of the cost.

        Written and committed as it goes, and skipped for pairs already done, so
        the stage is resumable like every other one. It was not, originally --
        everything was held in memory and written at the end, so a run killed
        part-way lost the lot. Ten minutes of sweep, twice.
        """
        done = db.done_ids(conn, self.name)
        pending = [i for i in range(1, len(rows)) if rows[i]["product_id"] not in done]
        print(f"[register] {len(rows)} is_used images; {len(pending)} pair(s) to measure")
        if rows and rows[0]["product_id"] not in done:
            conn.execute(
                "INSERT OR IGNORE INTO register (product_id, pair_ok, pair_reason) "
                "VALUES (?, 0, 'first frame')",
                (rows[0]["product_id"],),
            )
            db.mark_done(conn, self.name, rows[0]["product_id"])

        cache: dict[str, np.ndarray] = {}

        def image(pid):
            """Keep the last two frames: every frame is used by two pairs."""
            if pid not in cache:
                with open(pickle_path(self.images_dir, pid), "rb") as f:
                    cache[pid] = pickle.load(f)
                while len(cache) > 2:
                    cache.pop(next(iter(cache)))
            return cache[pid]

        for n, i in enumerate(pending):
            a, b = rows[i - 1], rows[i]
            why = pair_breaks(a, b)
            drow = dcol = peak = agree = None
            gap = _gap_minutes(a["image_time"], b["image_time"])
            if why is None:
                res = register.measure_pair(
                    image(a["product_id"]),
                    image(b["product_id"]),
                    patch_centre(a),
                    patch_centre(b),
                    b["saturn_eq_radius_px"],
                    max_shift=(
                        config.REGISTER_MAX_SEARCH_PX
                        if a["centering"] == "saturn"
                        else config.REGISTER_WIDE_SEARCH_PX
                    ),
                )
                drow, dcol, peak, agree = res.drow, res.dcol, res.peak, res.agreement
                why = None if res.ok else res.reason
            conn.execute(
                "INSERT OR REPLACE INTO register (product_id, pair_drow, pair_dcol, pair_ok, "
                "pair_reason, peak, agreement, gap_minutes) VALUES (?,?,?,?,?,?,?,?)",
                (b["product_id"], drow, dcol, 1 if why is None else 0, why, peak, agree, gap),
            )
            db.mark_done(conn, self.name, b["product_id"])
            if (n + 1) % COMMIT_EVERY == 0:
                conn.commit()
                print(f"[register]   {n + 1}/{len(pending)}", flush=True)
        conn.commit()

    def _resolve_runs(self, conn: sqlite3.Connection, rows: list[sqlite3.Row]) -> None:
        """Phase 2: integrate each run, high-pass it, and write the correction.

        Cheap and re-derivable, so it runs every time from the stored pairwise
        measurements. That means the smoothing window can be retuned without
        re-measuring anything.
        """
        pairs = {
            r["product_id"]: r
            for r in conn.execute(
                "SELECT product_id, pair_drow, pair_dcol, pair_ok, pair_reason FROM register"
            )
        }
        refusals: dict[str, int] = {}
        run_id = 0
        applied = 0
        members: list[sqlite3.Row] = []
        shifts: list[tuple[float, float]] = []

        def close():
            nonlocal run_id, applied
            if len(members) < 2:
                for m in members:
                    conn.execute(
                        "UPDATE register SET drow=0, dcol=0, status='run too short' "
                        "WHERE product_id=?",
                        (m["product_id"],),
                    )
                return
            e = np.zeros((len(members), 2))
            for i, (dr, dc) in enumerate(shifts):
                e[i + 1] = e[i] - np.array((dr, dc))
            corr = np.column_stack(
                [
                    register.smooth_correction(e[:, 0], config.REGISTER_SMOOTH_FRAMES),
                    register.smooth_correction(e[:, 1], config.REGISTER_SMOOTH_FRAMES),
                ]
            )
            # A correction far larger than the error being corrected is the run
            # having wandered, not a discovery: SPICE carries ~11 px frame to
            # frame and ~30 px absolute. Refuse the whole run rather than clamp
            # -- a clamped value is a number nobody measured, and zeroing single
            # frames inside a run would put a step between them and their
            # neighbours.
            worst = float(np.abs(corr).max()) if corr.size else 0.0
            if worst > config.REGISTER_MAX_APPLIED_PX:
                for m in members:
                    conn.execute(
                        "UPDATE register SET drow=0, dcol=0, status=? WHERE product_id=?",
                        (f"run excursion {worst:.0f}px", m["product_id"]),
                    )
                return
            for m, (dr, dc), (rr, rc) in zip(members, corr, e, strict=True):
                conn.execute(
                    "UPDATE register SET drow=?, dcol=?, raw_drow=?, raw_dcol=?, run_id=?, "
                    "status='applied' WHERE product_id=?",
                    (float(dr), float(dc), float(rr), float(rc), run_id, m["product_id"]),
                )
            applied += len(members)
            run_id += 1

        for i, row in enumerate(rows):
            p = pairs.get(row["product_id"])
            joins = i > 0 and p is not None and p["pair_ok"]
            if joins:
                members.append(row)
                shifts.append((p["pair_drow"], p["pair_dcol"]))
            else:
                if p is not None and p["pair_reason"]:
                    refusals[p["pair_reason"]] = refusals.get(p["pair_reason"], 0) + 1
                close()
                members, shifts = [row], []
        close()
        conn.commit()

        print(
            f"[register] {applied} of {len(rows)} frames corrected "
            f"({100 * applied / max(len(rows), 1):.1f}%), {run_id} run(s)"
        )
        for why, n in sorted(refusals.items(), key=lambda kv: -kv[1])[:8]:
            print(f"[register]   break: {why}: {n}")


def summary(conn: sqlite3.Connection) -> str:
    tables = {r["name"] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if "register" not in tables:
        return "[register] table does not exist yet"
    r = conn.execute(
        "SELECT COUNT(*), AVG(ABS(drow)), AVG(ABS(dcol)), MAX(ABS(drow)), MAX(ABS(dcol)) "
        "FROM register WHERE status = 'applied'"
    ).fetchone()
    if not r[0]:
        return "[register] no corrections applied"
    return (
        f"[register] applied to {r[0]} frame(s); mean |correction| "
        f"({r[1]:.2f}, {r[2]:.2f}) px, max ({r[3]:.1f}, {r[4]:.1f}) px"
    )
