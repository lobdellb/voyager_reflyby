"""Frame-to-frame registration: chain each frame onto the one before it.

Each frame is aligned to its predecessor by correlation, so consecutive frames
match **by construction** -- which is where smoothness comes from, and it holds
even when an individual correlation is mediocre, because a wrong-but-consistent
alignment still looks smooth. It only drifts. The drift is then bled off by
pulling Saturn's brightness centre of gravity gently back toward the centre of
frame, with a configurable half-life.

SPICE seeds the chain and gives each search a starting point. It does not define
each frame's position, because it cannot: measured over 120 consecutive
narrow-angle pairs its own frame-to-frame disagreement runs to a p90 of 40 px
and a max of 81, on a Saturn 205 px across (`KI-5`'s "~11 px" is the median).

Three things distinguish this from the turn-17 attempt, which measured a
residual against SPICE and high-passed it within short runs
(`turns/18/brief.md` §5):

* **it never resets.** Turn 17 restarted the alignment at every uncomparable
  pair -- 4,546 of them, giving runs of median length 3 -- so the jitter was
  relocated to run boundaries rather than removed. Here a failed correlation
  *holds* the offset and the drag keeps working;
* **it measures at output scale**, so the correction is in canvas pixels and the
  7.5x camera change is not a break;
* **the patch follows the chain**, not the prediction.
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
  product_id   TEXT PRIMARY KEY,
  drow         REAL,
  dcol         REAL,
  canvas_drow  REAL,
  canvas_dcol  REAL,
  shift_drow   REAL,
  shift_dcol   REAL,
  agreement    REAL,
  zoom_used    REAL,
  chain_id     INTEGER,
  blind_frames INTEGER,
  status       TEXT
)
"""

COLUMNS = (
    "product_id, drow, dcol, canvas_drow, canvas_dcol, shift_drow, shift_dcol, "
    "agreement, zoom_used, chain_id, blind_frames, status"
)

COMMIT_EVERY = 200


def _gap_minutes(a, b) -> float:
    t0 = dt.datetime.fromisoformat(str(a))
    t1 = dt.datetime.fromisoformat(str(b))
    return abs((t1 - t0).total_seconds()) / 60.0


def chain_breaks(a, b) -> str | None:
    """Whether the chain must restart between these two frames.

    Exactly one thing breaks it: the dwell window, where the video is cut
    anyway, so a discontinuity is invisible -- and which conveniently keeps the
    closest-approach frames, where Saturn overflows the frame and the centre of
    gravity stops meaning anything, out of the drag.

    A camera change deliberately does **not** break it: after resampling to
    output scale the two cameras are directly comparable.
    """
    ta = dt.datetime.fromisoformat(str(a["image_time"]))
    tb = dt.datetime.fromisoformat(str(b["image_time"]))
    if ta < config.DWELL_WINDOW_START <= tb or ta < config.DWELL_WINDOW_END <= tb:
        return "dwell window"
    return None


class RegisterStage(Stage):
    name = "register"
    depends_on = ("ingest", "qc", "spice", "saturn_centered_scaled")

    def __init__(self, images_dir: Path | None = None):
        self.images_dir = Path(images_dir) if images_dir else config.IMAGES_DIR

    def frames(self, conn: sqlite3.Connection) -> list[dict]:
        """The sequence the export will actually render, in order.

        Taken from `export.select_frames` rather than rebuilt, so the chain runs
        over exactly the frames that end up on screen -- the camera-by-date rule,
        the filter exclusions and the dwell cut all apply -- and cannot drift out
        of step with the film.
        """
        from voyager_flyby import export

        cog = {
            r["product_id"]: (r["cog_row"], r["cog_col"])
            for r in conn.execute("SELECT product_id, cog_row, cog_col FROM image_cog")
        }
        # The *raw* centre, read straight from the schedule. It must NOT come
        # from `export.select_frames`, whose query is
        #     center_row + COALESCE(register.drow, 0.0)
        # -- so once this table has rows the stage would read back its own
        # output and add the offset on top of itself. `select_frames` is used
        # only for *which* frames and in *what order*.
        raw = {
            r["product_id"]: (r["center_row"], r["center_col"])
            for r in conn.execute(
                "SELECT product_id, center_row, center_col FROM saturn_centered_scaled"
            )
        }
        out = []
        for r in export.select_frames(conn):
            d = dict(r)
            d["center_row"], d["center_col"] = raw.get(
                r["product_id"], (r["center_row"], r["center_col"])
            )
            d["cog_row"], d["cog_col"] = cog.get(r["product_id"], (None, None))
            out.append(d)
        return out

    def run(self, conn: sqlite3.Connection) -> None:
        conn.execute(SCHEMA)
        db.assert_schema(conn, "register", COLUMNS)
        conn.commit()

        rows = self.frames(conn)
        done = {
            r["product_id"]: r
            for r in conn.execute("SELECT * FROM register WHERE status IS NOT NULL")
        }
        print(f"[register] {len(rows)} rendered frames; {len(done)} already chained")

        start = 0
        while start < len(rows) and rows[start]["product_id"] in done:
            start += 1
        if start >= len(rows):
            print("[register] nothing to do")
            print(summary(conn))
            return

        # Resume from the last committed frame's chain state, not from the top.
        state = None
        if start > 0:
            prev = done[rows[start - 1]["product_id"]]
            state = {
                "offset": np.array([prev["canvas_drow"], prev["canvas_dcol"]], dtype=float),
                "chain_id": prev["chain_id"],
                "blind": prev["blind_frames"],
                "prev": rows[start - 1],
            }
            print(f"[register] resuming at frame {start} in chain {prev['chain_id']}")

        alpha = register.drag_alpha(config.REGISTER_DRAG_HALFLIFE_S, config.EXPORT_FRAMERATE)
        cache: dict[str, np.ndarray] = {}

        def image(pid):
            if pid not in cache:
                with open(pickle_path(self.images_dir, pid), "rb") as f:
                    cache[pid] = pickle.load(f)
                while len(cache) > 2:
                    cache.pop(next(iter(cache)))
            return cache[pid]

        counts: dict[str, int] = {}
        chain_id = 0 if state is None else state["chain_id"]

        for i in range(start, len(rows)):
            row = rows[i]
            zoom = row["zoom"] or 1.0
            centre = np.array([row["center_row"], row["center_col"]], dtype=float)
            shift_r = shift_c = agree = None

            seed = state is None or chain_breaks(state["prev"], row) is not None
            if seed:
                offset = np.zeros(2)
                chain_id += 1
                blind = 0
                status = "seeded"
            else:
                prev = state["prev"]
                prev_zoom = prev["zoom"] or 1.0
                res = None
                if _gap_minutes(prev["image_time"], row["image_time"]) <= (
                    config.REGISTER_MAX_GAP_MINUTES
                ):
                    prev_centre = np.array(
                        [prev["center_row"], prev["center_col"]], dtype=float
                    ) + state["offset"] / max(prev_zoom, 1e-6)
                    res = register.measure_chain_step(
                        image(prev["product_id"]),
                        image(row["product_id"]),
                        prev_zoom,
                        zoom,
                        (prev_centre[0], prev_centre[1]),
                        (
                            centre[0] + state["offset"][0] / max(zoom, 1e-6),
                            centre[1] + state["offset"][1] / max(zoom, 1e-6),
                        ),
                    )
                agree = res.agreement if res is not None else None
                if res is not None and res.ok:
                    # The chain: this frame's offset is the previous one's, plus
                    # however far its content sits from the previous frame's.
                    shift_r, shift_c = res.drow, res.dcol
                    offset = state["offset"] - np.array([res.drow, res.dcol])
                    blind = 0
                    status = "chained"
                else:
                    blind = state["blind"] + 1
                    offset = state["offset"].copy()
                    status = "held"
                    if blind > config.REGISTER_MAX_BLIND_FRAMES:
                        offset = np.zeros(2)
                        chain_id += 1
                        blind = 0
                        status = "reseeded"

            # The drag: pull the centre point toward the brightness centre of
            # gravity, slowly. It runs on every frame including held ones, which
            # is what makes holding safe -- a held offset is still being pulled,
            # so it cannot run away.
            if row["cog_row"] is not None:
                target = (np.array([row["cog_row"], row["cog_col"]], dtype=float) - centre) * zoom
                offset = offset + alpha * (target - offset)

            counts[status] = counts.get(status, 0) + 1
            conn.execute(
                f"INSERT OR REPLACE INTO register ({COLUMNS}) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    row["product_id"],
                    float(offset[0] / max(zoom, 1e-6)),
                    float(offset[1] / max(zoom, 1e-6)),
                    float(offset[0]),
                    float(offset[1]),
                    shift_r,
                    shift_c,
                    agree,
                    zoom,
                    chain_id,
                    blind,
                    status,
                ),
            )
            state = {"offset": offset, "chain_id": chain_id, "blind": blind, "prev": row}
            if (i + 1) % COMMIT_EVERY == 0:
                conn.commit()
                print(f"[register]   {i + 1}/{len(rows)}", flush=True)
        conn.commit()

        for k, v in sorted(counts.items(), key=lambda kv: -kv[1]):
            print(f"[register]   {k}: {v}")
        print(summary(conn))


def summary(conn: sqlite3.Connection) -> str:
    tables = {r["name"] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if "register" not in tables:
        return "[register] table does not exist yet"
    r = conn.execute(
        "SELECT COUNT(*), AVG(ABS(canvas_drow)), AVG(ABS(canvas_dcol)), "
        "MAX(ABS(canvas_drow)), MAX(ABS(canvas_dcol)), COUNT(DISTINCT chain_id) FROM register"
    ).fetchone()
    if not r[0]:
        return "[register] no rows"
    return (
        f"[register] {r[0]} frame(s) in {r[5]} chain(s); mean |offset| "
        f"({r[1]:.1f}, {r[2]:.1f}) canvas px, max ({r[3]:.0f}, {r[4]:.0f})"
    )
