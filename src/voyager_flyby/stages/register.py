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
  relocated to run boundaries rather than removed. Here the chain breaks in two
  places only, ten pairs in all;
* **it measures at output scale**, so the correction is in canvas pixels and the
  7.5x camera change is not a break;
* **the patch follows the chain**, not the prediction.

Turn 19 removed the two rules that used to refuse a measurement -- a cadence-gap
limit and an agreement threshold -- because a refused frame is aligned to nothing
and shows its full original jitter, which was the whole of what was still wrong
with the film (30% of approach frames, 28% of the wide-angle segment). What
replaces the agreement gate is agreement in a different job: the correlation
surface is searched whole and the coefficient *chooses* among its peaks rather
than vetoing the one the search happened to land on. A threshold survives only as
a last resort, for pairs that match at no shift at all.
"""

import datetime as dt
import pickle
import sqlite3
from pathlib import Path

import numpy as np

from voyager_flyby import config, db, register
from voyager_flyby.pipeline import LOCATION_REASON, STAGE_SCOPED, Stage, film_ids
from voyager_flyby.placement import FrameSequence
from voyager_flyby.stages.ingest import pickle_path

SCHEMA = """
CREATE TABLE IF NOT EXISTS register (
  product_id     TEXT PRIMARY KEY,
  drow           REAL,
  dcol           REAL,
  canvas_drow    REAL,
  canvas_dcol    REAL,
  shift_drow     REAL,
  shift_dcol     REAL,
  agreement      REAL,
  candidate_rank INTEGER,
  zoom_used      REAL,
  work_px        INTEGER,
  chain_id       INTEGER,
  status         TEXT,
  in_base_center_row REAL,
  in_base_center_col REAL
)
"""

# The consumed-input stamps (turn 35 brief §5.3): the base geometry each row
# was measured against. `zoom_used` predates them; the two centre columns were
# added in place by `db.ensure_columns`, which is why they sit at the end.
STAMP_COLUMNS = {"in_base_center_row": "REAL", "in_base_center_col": "REAL"}

COLUMNS = (
    "product_id, drow, dcol, canvas_drow, canvas_dcol, shift_drow, shift_dcol, "
    "agreement, candidate_rank, zoom_used, work_px, chain_id, status, "
    "in_base_center_row, in_base_center_col"
)

COMMIT_EVERY = 200


def chain_breaks(a, b) -> str | None:
    """Whether the chain must restart between these two frames.

    Two things break it, neither of them the camera:

    * the **dwell window**, where the video is cut anyway, so a discontinuity is
      invisible -- and which conveniently keeps the closest-approach frames,
      where Saturn overflows the frame and the centre of gravity stops meaning
      anything, out of the drag;
    * a change of **`centering`**, where the schedule switches between placing a
      frame on SPICE's prediction and placing it at the frame centre (inside a
      degraded-pointing window, or on a contradicted frame). The two frames are
      positioned by different rules, so their content does not correspond by
      construction and no correlator should be asked to bridge it.

    A camera change deliberately does **not** break it: after resampling to
    output scale the two cameras are directly comparable. The October cut is a
    break only because it coincides with the first instant of a degraded-pointing
    window -- measured, it correlates at -0.04 there, while the December cut,
    which has no such change, correlates at 0.55 and needs nothing.
    """
    ta = dt.datetime.fromisoformat(str(a["image_time"]))
    tb = dt.datetime.fromisoformat(str(b["image_time"]))
    if ta < config.DWELL_WINDOW_START <= tb or ta < config.DWELL_WINDOW_END <= tb:
        return "dwell window"
    if a["centering"] != b["centering"]:
        return "centering change"
    return None


class RegisterStage(Stage):
    """Frame-to-frame registration, tracked in `pipeline_state` like every
    other stage (turn 35, brief §5.1): `inv mark-dirty register` and
    `--cascade` reach it, and it resumes from the first film frame without a
    completion row.

    Each row stamps the base geometry it consumed (`zoom_used`,
    `in_base_center_row/col`). A stamp that no longer matches
    `saturn_centered_scaled` -- `KI-45`, where the schedule was recomputed
    under a finished `register` -- marks the row stale, and because the chain
    carries state forward (`chained`), the pipeline dirties from the earliest
    stale frame to the end of the film.
    """

    name = "register"
    # `cog` (the drag target and anchor read from `image_cog`) and `normalize`
    # (the film's frame list refuses frames without `histogram_norm`) were read
    # but undeclared until turn 35, so a config change in either never
    # cascaded here -- the same class of gap as `KI-45`.
    depends_on = ("ingest", "qc", "spice", "normalize", "cog", "saturn_centered_scaled")
    table = "register"
    expensive = True
    cost = "46 min for a full run"
    chained = True
    stamps = {
        "zoom_used": ("saturn_centered_scaled", "zoom"),
        "in_base_center_row": ("saturn_centered_scaled", "center_row"),
        "in_base_center_col": ("saturn_centered_scaled", "center_col"),
    }
    config_exclude = {
        "IMAGES_DIR": LOCATION_REASON,
        "SOURCE_FILES_DIR": LOCATION_REASON,  # reached only via stages.ingest (pickle_path)
        # turn 40: placement.compose's override layer; register reads upto="base"
        "PIN_ROTATION_TOL_DEG": "how compose applies a pin's rotation; register never applies pins",
    }

    def __init__(self, images_dir: Path | None = None):
        self.images_dir = Path(images_dir) if images_dir else config.IMAGES_DIR

    def pending(self, conn: sqlite3.Connection) -> set[str]:
        """Film frames (`FrameSequence`'s list) without a completion row;
        `{""}` while the film's frame list cannot be built yet."""
        film = film_ids(conn)
        if film is None:
            return {STAGE_SCOPED}
        return set(film) - db.done_ids(conn, self.name)

    def scope(self, conn: sqlite3.Connection) -> set[str] | None:
        """Only film frames' stamps matter: an orphan row (a frame since
        dropped from the film) is never read and never recomputed."""
        film = film_ids(conn)
        return set(film) if film is not None else None

    def frames(self, conn: sqlite3.Connection) -> list[dict]:
        """The sequence the export will actually render, in order, at **base**
        geometry.

        Taken from `placement.FrameSequence` rather than rebuilt, so the chain
        runs over exactly the frames that end up on screen -- the camera-by-date
        rule, the filter exclusions and the dwell cut all apply -- and cannot
        drift out of step with the film. Each row is composed `upto="base"`:
        this stage *produces* the `register` layer, so it must measure against
        the schedule's own centre and never read its own output back.
        """
        cog = {
            r["product_id"]: (r["cog_row"], r["cog_col"])
            for r in conn.execute("SELECT product_id, cog_row, cog_col FROM image_cog")
        }
        seq = FrameSequence.load(conn)
        out = []
        for pid in seq:
            d = seq.row(pid, upto="base")
            d["cog_row"], d["cog_col"] = cog.get(pid, (None, None))
            out.append(d)
        return out

    def run(self, conn: sqlite3.Connection) -> None:
        conn.execute(SCHEMA)
        db.ensure_columns(conn, "register", STAMP_COLUMNS)
        db.assert_schema(conn, "register", COLUMNS)
        conn.commit()

        rows = self.frames(conn)
        state_done = db.done_ids(conn, self.name)
        stored = {
            r["product_id"]: r
            for r in conn.execute("SELECT * FROM register WHERE status IS NOT NULL")
        }
        print(
            f"[register] {len(rows)} rendered frames; "
            f"{sum(r['product_id'] in state_done for r in rows)} recorded done"
        )

        # Resume at the first film frame without a completion row. Everything
        # after it is recomputed too, done or not: the chain carries state
        # forward, so a frame after a recomputed one is only valid if it is
        # recomputed as well (turn 35 brief §5.1). The frame before the start
        # must have a stored row to resume the chain from; if it somehow does
        # not, start earlier.
        start = 0
        while start < len(rows) and rows[start]["product_id"] in state_done:
            start += 1
        while start > 0 and rows[start - 1]["product_id"] not in stored:
            start -= 1
        if start >= len(rows):
            print("[register] nothing to do")
            print(summary(conn))
            return

        # Resume from the last committed frame's chain state, not from the top.
        state = None
        if start > 0:
            prev = stored[rows[start - 1]["product_id"]]
            state = {
                "offset": np.array([prev["canvas_drow"], prev["canvas_dcol"]], dtype=float),
                "chain_id": prev["chain_id"],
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
            shift_r = shift_c = agree = rank = None
            work = None

            # The CoG drag target, computed once and reused below both as the
            # correlator's anchor (KI-35) and by the drag itself -- previously
            # computed only for the drag, but the anchor needs the identical
            # quantity.
            target = register.drag_target(
                row["cog_row"], row["cog_col"], row["center_row"], row["center_col"], zoom
            )

            seed = state is None or chain_breaks(state["prev"], row) is not None
            if seed:
                offset = np.zeros(2)
                chain_id += 1
                status = "seeded"
            else:
                prev = state["prev"]
                prev_zoom = prev["zoom"] or 1.0
                work = register.work_size(prev_zoom, zoom)
                prev_centre = np.array(
                    [prev["center_row"], prev["center_col"]], dtype=float
                ) + state["offset"] / max(prev_zoom, 1e-6)
                # The candidate shift that would land the new offset exactly on
                # `target`: offset_new = state["offset"] - (dr, dc), so setting
                # offset_new = target gives (dr, dc) = state["offset"] - target.
                anchor = None
                if target is not None:
                    anchor = tuple(state["offset"] - target)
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
                    anchor=anchor,
                )
                agree, rank = res.agreement, res.rank
                if res.ok:
                    # The chain: this frame's offset is the previous one's, plus
                    # however far its content sits from the previous frame's.
                    shift_r, shift_c = res.drow, res.dcol
                    offset = state["offset"] - np.array([res.drow, res.dcol])
                    status = "chained"
                else:
                    # Nothing matched at any shift. Keeping the offset means this
                    # frame inherits SPICE's own step, since the offset is a
                    # correction relative to the prediction -- an error of median
                    # 9.6 px, against the several hundred canvas px the best
                    # candidate would have demanded.
                    offset = state["offset"].copy()
                    status = "unmatched"

            # The drag: pull the centre point toward the brightness centre of
            # gravity, slowly. It runs on every frame including unmatched ones,
            # so an offset that is being carried rather than measured is still
            # being pulled and cannot run away.
            if target is not None:
                offset = offset + alpha * (target - offset)

            # The clamp (KI-32/KI-35): a hard, radial ceiling on the offset's
            # magnitude, applied after the chain step and the drag both ran, so
            # it backstops a bad CoG jump as well as a bad correlation. Runs
            # unconditionally -- seeded and unmatched frames included -- same
            # as the drag above. Safety net only: it does not fix a loss of
            # lock, only bounds how far off-canvas one can push Saturn.
            mag = float(np.hypot(offset[0], offset[1]))
            if mag > config.REGISTER_MAX_OFFSET_PX:
                offset = offset * (config.REGISTER_MAX_OFFSET_PX / mag)

            counts[status] = counts.get(status, 0) + 1
            conn.execute(
                f"INSERT OR REPLACE INTO register ({COLUMNS}) "
                f"VALUES ({', '.join('?' * len(COLUMNS.split(', ')))})",
                (
                    row["product_id"],
                    float(offset[0] / max(zoom, 1e-6)),
                    float(offset[1] / max(zoom, 1e-6)),
                    float(offset[0]),
                    float(offset[1]),
                    shift_r,
                    shift_c,
                    agree,
                    rank,
                    zoom,
                    work,
                    chain_id,
                    status,
                    # stamps: the raw base centre this row was measured against
                    row["center_row"],
                    row["center_col"],
                ),
            )
            db.mark_done(conn, self.name, row["product_id"])  # same transaction as the row
            state = {"offset": offset, "chain_id": chain_id, "prev": row}
            if (i + 1) % COMMIT_EVERY == 0:
                conn.commit()
                print(f"[register]   {i + 1}/{len(rows)}", flush=True)
        conn.commit()

        for k, v in sorted(counts.items(), key=lambda kv: -kv[1]):
            print(f"[register]   {k}: {v}")
        print(summary(conn))


def backfill_state(conn: sqlite3.Connection) -> dict[str, int]:
    """One-off (turn 35, plan §5.6): give `register` the `pipeline_state`
    rows it never kept, and drop the dead `limb_fit` stage's rows (Q8).

    Before turn 35 `register` resumed from its own `status IS NOT NULL` and
    wrote no completion rows, which is why `mark-dirty --cascade` could not
    reach it (`KI-45`). This inserts one row per `register` row with a status:
    honest bookkeeping -- these rows *were* computed. Whether they are still
    *valid* is the stamps' job (`RegisterStage.stamps`), which on today's
    database flag them. Idempotent; one transaction.
    """
    if not db.table_exists(conn, "register"):
        inserted = 0
    else:
        before = len(db.done_ids(conn, "register"))
        conn.execute(
            "INSERT OR IGNORE INTO pipeline_state (stage, product_id, completed_at) "
            "SELECT 'register', product_id, ? FROM register WHERE status IS NOT NULL",
            (dt.datetime.now(dt.UTC),),
        )
        inserted = len(db.done_ids(conn, "register")) - before
    limb = conn.execute("DELETE FROM pipeline_state WHERE stage = 'limb_fit'").rowcount
    conn.commit()
    return {"register_rows_inserted": inserted, "limb_fit_rows_deleted": limb}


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
