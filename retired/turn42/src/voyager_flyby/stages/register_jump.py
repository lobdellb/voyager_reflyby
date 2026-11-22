"""Per-frame registration-jump ranking: how far off-centre each frame ends up.

`register` chains frames onto their predecessors and drags the result gently
toward the brightness centre of gravity (see that module's docstring). This
stage adds nothing to that mechanism -- it only measures it, so frames can be
ranked by how visible a jump actually was and a human can decide, by eye,
where the real cutoff for a hand correction sits (`KI-32`).

Turn 20 (`turns/20/brief.md` §3-§4.1) derived the statistic this computes:
`e(t)`, the rendered distance between the canvas centre and the CoG drag
target, follows

    e(t) = (1 - alpha) * ( e(t-1) - shift(t) - Δtarget(t) )

so the *rise* in `e` -- not `|shift|` alone -- is what predicts a visible
on-screen lurch, and the rise splits into two separable causes: the
correlator's own `shift`, and the anchor (`Δtarget`, the CoG target itself
moving). Turn 20's own notebooks were never built; this is that design,
re-measured against the table as it stands after turn 21's clamp (`KI-35`),
which changed `e` itself -- every number in turn 20's brief predates it.

No image loads: everything here is arithmetic over `register`,
`saturn_centered_scaled` and `image_cog`, all already in the DB, so a full
run is a fraction of a second over the whole archive. That makes true
resume-from-the-middle (the reason `stages/register.py` reconstructs state
from its last committed row) unnecessary -- this instead just walks every
frame from the top on every run, cheaply, and skips only the DB write for
rows already recorded. `inv mark-dirty register_jump --product-id X` still
forces a specific row to be rewritten.
"""

import sqlite3

import numpy as np

from voyager_flyby import config, db, register
from voyager_flyby.pipeline import LOCATION_REASON, STAGE_SCOPED, Stage, film_ids
from voyager_flyby.stages.register import RegisterStage

SCHEMA = """
CREATE TABLE IF NOT EXISTS register_jump (
  product_id   TEXT PRIMARY KEY,
  e            REAL,
  delta_e      REAL,
  shift_px     REAL,
  dtarget_px   REAL,
  attribution  TEXT,
  in_register_canvas_drow REAL,
  in_register_canvas_dcol REAL,
  in_base_zoom            REAL
)
"""

# Consumed-input stamps (turn 35 brief §5.3): the `register` offset and the
# base zoom each row combined -- `e` mixes the two (`KI-45`'s second casualty).
# Added in place by `db.ensure_columns`, hence at the end.
STAMP_COLUMNS = {
    "in_register_canvas_drow": "REAL",
    "in_register_canvas_dcol": "REAL",
    "in_base_zoom": "REAL",
}

COLUMNS = (
    "product_id, e, delta_e, shift_px, dtarget_px, attribution, "
    "in_register_canvas_drow, in_register_canvas_dcol, in_base_zoom"
)

COMMIT_EVERY = 1000


def attribution(shift_px: float, dtarget_px: float) -> str:
    """'correlator' / 'anchor' / 'both', by relative share of the rise in `e`.

    Relative rather than an absolute px cutoff: turn 20 found the events this
    ranks span 100-1,000+ canvas px, where no single absolute threshold
    separates a correlator-caused jump from an anchor-caused one at both ends
    of that range. `total <= 0` (both terms zero) means nothing moved; call it
    `both` rather than dividing by zero -- it is never a ranked event anyway,
    since `delta_e` would be ~0 too.
    """
    total = shift_px + dtarget_px
    if total <= 0:
        return "both"
    ratio = shift_px / total
    if ratio > config.REGISTER_JUMP_CORRELATOR_RATIO:
        return "correlator"
    if ratio < config.REGISTER_JUMP_ANCHOR_RATIO:
        return "anchor"
    return "both"


class RegisterJumpStage(Stage):
    """Cheap (under a second); stamps the inputs it combined. `chained`
    because a row's `delta_e` is its `e` minus the previous frame's, so a
    recomputed frame invalidates the next one even when that one's own
    stamps still match -- and over-dirtying costs nothing here."""

    name = "register_jump"
    depends_on = ("register",)
    table = "register_jump"
    chained = True
    stamps = {
        "in_register_canvas_drow": ("register", "canvas_drow"),
        "in_register_canvas_dcol": ("register", "canvas_dcol"),
        "in_base_zoom": ("saturn_centered_scaled", "zoom"),
    }
    config_exclude = {
        "IMAGES_DIR": LOCATION_REASON,  # reached via stages.register; no image loads here
        "SOURCE_FILES_DIR": LOCATION_REASON,  # reached only via stages.ingest (pickle_path)
        # turn 40: placement.compose's override layer, reached via stages.register
        "PIN_ROTATION_TOL_DEG": "how compose applies a pin's rotation; no pin is applied here",
    }

    def pending(self, conn: sqlite3.Connection) -> set[str]:
        """Film frames without a completion row; `{""}` while the film's
        frame list cannot be built yet."""
        film = film_ids(conn)
        if film is None:
            return {STAGE_SCOPED}
        return set(film) - db.done_ids(conn, self.name)

    def scope(self, conn: sqlite3.Connection) -> set[str] | None:
        film = film_ids(conn)
        return set(film) if film is not None else None

    def run(self, conn: sqlite3.Connection) -> None:
        conn.execute(SCHEMA)
        db.ensure_columns(conn, "register_jump", STAMP_COLUMNS)
        db.assert_schema(conn, "register_jump", COLUMNS)
        conn.commit()

        # The exact frame list and order `register` itself chained over --
        # not a fresh query against `register` alone, which would silently
        # stop matching the moment the film's selection rules (camera cut,
        # excluded filters, dwell window) diverge from a plain time order.
        # Reusing the method itself, rather than re-deriving its query,
        # means the two can never drift apart (`KI-33`'s lesson).
        rows = RegisterStage().frames(conn)
        reg = {
            r["product_id"]: r
            for r in conn.execute(
                "SELECT product_id, canvas_drow, canvas_dcol, shift_drow, shift_dcol, "
                "status, chain_id FROM register"
            )
        }
        done = db.done_ids(conn, self.name)
        print(f"[register_jump] {len(rows)} frames; {len(done)} already recorded")

        prev: tuple[float | None, np.ndarray | None, int] | None = None
        counts: dict[str, int] = {}
        n_written = 0
        for row in rows:
            pid = row["product_id"]
            reg_row = reg[pid]  # register ran over this identical frame list
            zoom = row["zoom"] or 1.0
            target = register.drag_target(
                row["cog_row"], row["cog_col"], row["center_row"], row["center_col"], zoom
            )
            offset = np.array([reg_row["canvas_drow"], reg_row["canvas_dcol"]], dtype=float)
            e = float(np.hypot(*(offset - target))) if target is not None else None

            delta_e = shift_px = dtarget_px = None
            attrib = "n/a"
            same_chain = (
                reg_row["status"] != "seeded"
                and prev is not None
                and prev[2] == reg_row["chain_id"]
            )
            if same_chain and prev[0] is not None and e is not None:
                e_prev, target_prev, _ = prev
                delta_e = e - e_prev
                raw_shift = reg_row["shift_drow"]
                shift_for_ratio = (
                    float(np.hypot(reg_row["shift_drow"], reg_row["shift_dcol"]))
                    if raw_shift is not None
                    else 0.0
                )
                dtarget_px = float(np.hypot(*(target - target_prev)))
                attrib = attribution(shift_for_ratio, dtarget_px)
                # Stored NULL (not 0.0) when no shift was actually measured
                # (unmatched) -- 0.0 above is only the value fed to the ratio.
                shift_px = shift_for_ratio if raw_shift is not None else None

            counts[attrib] = counts.get(attrib, 0) + 1
            if pid not in done:
                conn.execute(
                    f"INSERT OR REPLACE INTO register_jump ({COLUMNS}) VALUES (?,?,?,?,?,?,?,?,?)",
                    (
                        pid,
                        e,
                        delta_e,
                        shift_px,
                        dtarget_px,
                        attrib,
                        # stamps: exactly the inputs combined above
                        reg_row["canvas_drow"],
                        reg_row["canvas_dcol"],
                        row["zoom"],
                    ),
                )
                db.mark_done(conn, self.name, pid)
                n_written += 1
                if n_written % COMMIT_EVERY == 0:
                    conn.commit()

            prev = (e, target, reg_row["chain_id"])
        conn.commit()

        for k, v in sorted(counts.items(), key=lambda kv: -kv[1]):
            print(f"[register_jump]   {k}: {v}")
        print(summary(conn))


def summary(conn: sqlite3.Connection) -> str:
    tables = {r["name"] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if "register_jump" not in tables:
        return "[register_jump] table does not exist yet"
    r = conn.execute("SELECT COUNT(*), COUNT(delta_e), MAX(delta_e) FROM register_jump").fetchone()
    if not r[0]:
        return "[register_jump] no rows"
    return f"[register_jump] {r[0]} row(s), {r[1]} with a ranked delta_e" + (
        f" (max {r[2]:.0f} canvas px)" if r[2] is not None else ""
    )
