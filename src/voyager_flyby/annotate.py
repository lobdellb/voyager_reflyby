"""Core logic for the browser-based jump-correction annotation tool (turn 31).

Flask-free on purpose: `annotate_server.py` is the only thing that imports
Flask, so this module (and everything it touches -- `register`, `jump_triage`,
`export`, `geometry`) can be exercised by plain `pytest` without a web layer,
and a future headless re-run could import it directly.

`register_override`'s position/rotation/scale columns are **deltas on top of**
`register`'s already-corrected centre and `saturn_centered_scaled`'s
`rotation_deg`/`zoom` -- not absolute replacements. This is the same
one-way-dependency idiom `export.select_frames` already uses for `register`
itself (`center_row + COALESCE(register.drow, 0.0)`): a frame's effective
geometry is always "upstream value plus an optional correction," composable
with a plain fallback, and nothing upstream has to know this table exists.
Dropping `register_override` would destroy hours of hand-correction, so it is
deliberately absent from `tasks.py`'s `DERIVED`/`reset-derived` list -- it is
not a derived, recomputable table like every other one there.
"""

from __future__ import annotations

import datetime as dt
import pickle
import sqlite3
from pathlib import Path

from voyager_flyby import config, db, export, geometry, jump_triage, register
from voyager_flyby.stages.ingest import pickle_path

SCHEMA = """
CREATE TABLE IF NOT EXISTS register_override (
  product_id         TEXT PRIMARY KEY,
  canvas_drow         REAL,
  canvas_dcol         REAL,
  rotation_delta_deg  REAL,
  scale_factor        REAL,
  auto_refined        INTEGER,
  e_at_flag           REAL,
  delta_e_at_flag     REAL,
  attribution_at_flag TEXT,
  updated_at          TEXT
)
"""

COLUMNS = (
    "product_id, canvas_drow, canvas_dcol, rotation_delta_deg, scale_factor, "
    "auto_refined, e_at_flag, delta_e_at_flag, attribution_at_flag, updated_at"
)


def ensure_schema(conn: sqlite3.Connection) -> None:
    """Create `register_override` if it is not already there, then check its
    shape -- same order as every stage's own schema check, so a *stale*
    schema from before a column change is caught, not silently kept by
    `CREATE TABLE IF NOT EXISTS`."""
    conn.execute(SCHEMA)
    db.assert_schema(conn, "register_override", COLUMNS)
    conn.commit()


def get_override(conn: sqlite3.Connection, product_id: str) -> sqlite3.Row | None:
    ensure_schema(conn)
    return conn.execute(
        "SELECT * FROM register_override WHERE product_id = ?", (product_id,)
    ).fetchone()


def save_override(
    conn: sqlite3.Connection,
    product_id: str,
    *,
    canvas_drow: float,
    canvas_dcol: float,
    rotation_delta_deg: float,
    scale_factor: float,
    auto_refined: bool,
    e_at_flag: float | None,
    delta_e_at_flag: float | None,
    attribution_at_flag: str | None,
) -> None:
    """Upsert the full override row -- the frontend tracks the *total*
    correction state (not an incremental delta), so a save always replaces
    whatever was there, rather than composing with it."""
    ensure_schema(conn)
    conn.execute(
        f"""
        INSERT INTO register_override ({COLUMNS})
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT (product_id) DO UPDATE SET
          canvas_drow = excluded.canvas_drow,
          canvas_dcol = excluded.canvas_dcol,
          rotation_delta_deg = excluded.rotation_delta_deg,
          scale_factor = excluded.scale_factor,
          auto_refined = excluded.auto_refined,
          e_at_flag = excluded.e_at_flag,
          delta_e_at_flag = excluded.delta_e_at_flag,
          attribution_at_flag = excluded.attribution_at_flag,
          updated_at = excluded.updated_at
        """,
        (
            product_id,
            canvas_drow,
            canvas_dcol,
            rotation_delta_deg,
            scale_factor,
            1 if auto_refined else 0,
            e_at_flag,
            delta_e_at_flag,
            attribution_at_flag,
            dt.datetime.now(dt.UTC).isoformat(),
        ),
    )
    conn.commit()


def effective_geometry(base_row: sqlite3.Row, override_row: sqlite3.Row | None) -> dict:
    """`base_row`'s placement (as `export.select_frames` computed it),
    adjusted by `override_row`'s deltas if there is one. The one place this
    arithmetic happens -- rendering and auto-register both go through it, so
    there is one formula, not two that can drift (`KI-33`)."""
    zoom = base_row["zoom"] or 1.0
    center_row = base_row["center_row"]
    center_col = base_row["center_col"]
    rotation_deg = base_row["rotation_deg"] or 0.0
    if override_row is not None:
        canvas_drow = override_row["canvas_drow"] or 0.0
        canvas_dcol = override_row["canvas_dcol"] or 0.0
        center_row = center_row + canvas_drow / max(zoom, 1e-6)
        center_col = center_col + canvas_dcol / max(zoom, 1e-6)
        rotation_deg = rotation_deg + (override_row["rotation_delta_deg"] or 0.0)
        scale_factor = override_row["scale_factor"]
        zoom = zoom * (scale_factor if scale_factor is not None else 1.0)
    return {
        "center_row": center_row,
        "center_col": center_col,
        "zoom": zoom,
        "rotation_deg": rotation_deg,
    }


def ranked_group(conn: sqlite3.Connection, lower_pct: float, upper_pct: float) -> list[dict]:
    """The working group: `jump_triage.ranked_jumps`'s full worst-first list
    (unlike `jump_triage.candidates`, not pre-filtered to the three canned
    bands -- the whole point of this tool is a *live-adjustable* range),
    sliced by **count**, not a continuous percentile value -- same convention
    as `jump_triage.band_for_rank`, for the same reason (unambiguous at ties).
    `lower_pct`/`upper_pct` are in `[0, 100]`; lower inclusive, upper exclusive.
    """
    ranked = jump_triage.ranked_jumps(conn)
    n = len(ranked)
    lo = round(n * lower_pct / 100.0)
    hi = round(n * upper_pct / 100.0)
    out = []
    for rank0, c in enumerate(ranked[lo:hi], start=lo):
        pid = c["product_id"]
        out.append(
            {
                "product_id": pid,
                "rank0": rank0,
                "e": c["e"],
                "delta_e": c["delta_e"],
                "attribution": c["attribution"],
                "has_override": get_override(conn, pid) is not None,
            }
        )
    return out


def frame_context(conn: sqlite3.Connection, product_id: str) -> dict | None:
    """`{current, prior, frame_number}` from `export.select_frames` -- the
    identical frame list/order `register`/`register_jump` themselves walked,
    not a re-derived query (`KI-33`). `prior` is `None` only for the very
    first frame, which should never be in a ranked group (its `delta_e` is
    null, excluded by `jump_triage.candidates`) but is guarded rather than
    assumed, same discipline as `jump_triage.run`'s own lookup."""
    frames = export.select_frames(conn)
    index_by_pid = {r["product_id"]: i for i, r in enumerate(frames)}
    i = index_by_pid.get(product_id)
    if i is None:
        return None
    return {
        "current": frames[i],
        "prior": frames[i - 1] if i > 0 else None,
        "frame_number": i,
    }


def ellipse_canvas_points(frame_row: sqlite3.Row) -> list[tuple[float, float]] | None:
    """The predicted limb ellipse for one frame, in canvas px, placed exactly
    as `export.place_on_canvas` would place the image itself -- *without* any
    override applied, since the override is the correction the tool is
    building, tracked and re-applied by the frontend as its edit state, not
    baked into this baseline.

    `None` when `spice_geometry` has nothing for this frame (no radius/pole
    data) -- nothing to draw, not a zero-size ellipse.
    """
    if frame_row["saturn_col"] is None or frame_row["saturn_eq_radius_px"] is None:
        return None
    points = geometry.limb_ellipse_points(
        frame_row["saturn_col"],
        frame_row["saturn_row"],
        frame_row["saturn_eq_radius_px"],
        frame_row["saturn_polar_radius_px"],
        frame_row["pole_pos_angle_deg"] or 0.0,
    )
    zoom = frame_row["zoom"] or 1.0
    rotation_deg = frame_row["rotation_deg"] or 0.0
    center_row, center_col = frame_row["center_row"], frame_row["center_col"]
    half = config.EXPORT_CANVAS_SIZE / 2.0
    out = []
    for col, row in points:
        dx = (col - center_col) * zoom
        dy = (row - center_row) * zoom
        ox, oy = export.rotate_relative(dx, dy, rotation_deg)
        out.append((half + ox, half + oy))
    return out


def auto_register(
    conn: sqlite3.Connection,
    images_dir: Path,
    product_id: str,
    manual_canvas_drow: float,
    manual_canvas_dcol: float,
) -> register.PairShift:
    """Sub-pixel-refine a manual placement against the prior frame's content.

    Crops working patches exactly as `register.measure_chain_step` does, but
    around the human's manual placement rather than the chain's own
    prediction, and searches only `REGISTER_ANNOTATE_SEARCH_RADIUS_PX` about
    it (`register.constrained_shift`) rather than the whole surface -- the
    human has already picked roughly where Saturn is.

    Returns a `PairShift` whose `drow`/`dcol` are the **total** refined
    canvas offset (manual placement composed with the measured residual,
    same sign convention as `register`'s own chain: `new = manual - residual`
    -- `select_shift` returns the negative of the second patch's content
    shift), ready to become the tool's new edit state directly.
    """
    ctx = frame_context(conn, product_id)
    if ctx is None or ctx["prior"] is None:
        raise ValueError(f"{product_id}: no prior frame to register against")
    current, prior = ctx["current"], ctx["prior"]

    prior_eff = effective_geometry(prior, get_override(conn, prior["product_id"]))
    cur_zoom = current["zoom"] or 1.0
    work = register.work_size(prior_eff["zoom"], cur_zoom)

    with open(pickle_path(images_dir, prior["product_id"]), "rb") as f:
        prior_image = pickle.load(f)
    with open(pickle_path(images_dir, product_id), "rb") as f:
        image = pickle.load(f)

    a = register.prepare_working(
        *register.working_patch(
            prior_image, prior_eff["zoom"], prior_eff["center_row"], prior_eff["center_col"], work
        )
    )
    cur_center_row = current["center_row"] + manual_canvas_drow / max(cur_zoom, 1e-6)
    cur_center_col = current["center_col"] + manual_canvas_dcol / max(cur_zoom, 1e-6)
    b = register.prepare_working(
        *register.working_patch(image, cur_zoom, cur_center_row, cur_center_col, work)
    )

    per = config.REGISTER_CANVAS_PER_WORK_PX
    radius_work = config.REGISTER_ANNOTATE_SEARCH_RADIUS_PX / per
    res = register.constrained_shift(a, b, 0.0, 0.0, radius_work)
    return res._replace(
        drow=manual_canvas_drow - res.drow * per,
        dcol=manual_canvas_dcol - res.dcol * per,
    )
