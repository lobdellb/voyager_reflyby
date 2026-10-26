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

`effective_geometry` itself lives in `export.py`, not here, even though this
module is where `register_override` is defined -- `export` is the actual
rendering authority (`run_export` applies it too, so a saved correction
shows up in the real film, not just this tool's own preview), and `export`
cannot import this module back without a cycle. Re-exported here
(`from voyager_flyby.export import effective_geometry`) so existing call
sites in this file keep working unchanged.
"""

from __future__ import annotations

import datetime as dt
import pickle
import sqlite3
from pathlib import Path

from voyager_flyby import config, db, export, geometry, jump_triage, register
from voyager_flyby.export import effective_geometry  # noqa: F401 -- re-exported, see below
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


# --------------------------------------------------------------------------
# checked-in backup (KI-44): data/inputs/register_overrides.json
# --------------------------------------------------------------------------

OVERRIDES_FORMAT = 1

OVERRIDES_UNITS = {
    "canvas_drow/canvas_dcol": (
        "canvas px (EXPORT_CANVAS_SIZE canvas), added to the frame's centre as "
        "delta/zoom_base source px; row positive = down, col positive = right. "
        "A DELTA on top of saturn_centered_scaled + register, not absolute."
    ),
    "rotation_delta_deg": "degrees, added to the base rotation_deg",
    "scale_factor": "multiplier on the base zoom (1.0 = unchanged)",
    "context.*": (
        "read-only snapshot of the frame's geometry when this file was written; "
        "NOT read back on import. Use it to tell whether the base geometry the "
        "delta was authored against has since changed."
    ),
}

_CONTEXT_SQL = """
SELECT m.image_time, m.instrument_name, m.filter_name,
       s.zoom AS base_zoom, s.center_row AS base_center_row, s.center_col AS base_center_col,
       s.rotation_deg AS base_rotation_deg, s.centering,
       r.drow AS register_drow, r.dcol AS register_dcol,
       r.canvas_drow AS register_canvas_drow, r.canvas_dcol AS register_canvas_dcol,
       r.status AS register_status, r.chain_id AS register_chain_id,
       r.agreement AS register_agreement,
       g.saturn_row AS spice_saturn_row, g.saturn_col AS spice_saturn_col,
       g.saturn_eq_radius_px, g.saturn_polar_radius_px, g.pole_pos_angle_deg,
       c.cog_row, c.cog_col,
       j.e AS jump_e, j.delta_e AS jump_delta_e
FROM image_metadata m
LEFT JOIN saturn_centered_scaled s USING (product_id)
LEFT JOIN register r USING (product_id)
LEFT JOIN spice_geometry g USING (product_id)
LEFT JOIN image_cog c USING (product_id)
LEFT JOIN register_jump j USING (product_id)
WHERE m.product_id = ?
"""


def _git_head() -> str | None:
    import subprocess

    try:
        return subprocess.run(
            ["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True
        ).stdout.strip()
    except Exception:
        return None


def export_overrides(conn: sqlite3.Connection, path: Path) -> int:
    """Write every `register_override` row, plus the context needed to judge it
    later, to a JSON file meant to be checked in. Returns the row count."""
    import json

    ensure_schema(conn)
    frames = export.select_frames(conn)
    order = {r["product_id"]: i for i, r in enumerate(frames)}
    entries = []
    for row in conn.execute("SELECT * FROM register_override ORDER BY product_id"):
        pid = row["product_id"]
        ctx = conn.execute(_CONTEXT_SQL, (pid,)).fetchone()
        context = {k: ctx[k] for k in ctx.keys()} if ctx is not None else {}
        if context.get("image_time") is not None:
            context["image_time"] = str(context["image_time"])
        i = order.get(pid)
        context["frame_number"] = i
        context["prior_product_id"] = frames[i - 1]["product_id"] if i else None
        entries.append({**{k: row[k] for k in row.keys()}, "context": context})
    entries.sort(key=lambda e: (e["context"].get("image_time") or "", e["product_id"]))
    doc = {
        "format": OVERRIDES_FORMAT,
        "what": "hand corrections from the annotation tool (`inv annotate-jumps`); "
        "table `register_override` in data/cache/voyager_cache.sqlite",
        "units": OVERRIDES_UNITS,
        "written_at": dt.datetime.now(dt.UTC).isoformat(),
        "git_head": _git_head(),
        "pipeline": {
            k: getattr(config, k)
            for k in (
                "EXPORT_CANVAS_SIZE",
                "EXPORT_SOURCE_SIZE",
                "EXPORT_FRAMERATE",
                "REGISTER_DRAG_HALFLIFE_S",
                "REGISTER_WHITENING_GAMMA",
                "REGISTER_MAX_OFFSET_PX",
                "REGISTER_ANCHOR_PRIOR_SIGMA",
                "REGISTER_ANCHOR_PRIOR_WEIGHT",
                "REGISTER_ANNOTATE_SEARCH_RADIUS_PX",
                "TILT_INBOUND_TARGET_PA_DEG",
                "TILT_OUTBOUND_TARGET_PA_DEG",
            )
        }
        | {
            "DWELL_WINDOW_START": config.DWELL_WINDOW_START.isoformat(),
            "DWELL_WINDOW_END": config.DWELL_WINDOW_END.isoformat(),
        },
        "count": len(entries),
        "overrides": entries,
    }
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, indent=1, sort_keys=False) + "\n")
    return len(entries)


def import_overrides(conn: sqlite3.Connection, path: Path) -> int:
    """Upsert every override in a file written by `export_overrides`. The
    `context` block is ignored. Returns the row count."""
    import json

    doc = json.loads(Path(path).read_text())
    if doc.get("format") != OVERRIDES_FORMAT:
        raise ValueError(f"{path}: unknown format {doc.get('format')!r}")
    ensure_schema(conn)
    for e in doc["overrides"]:
        conn.execute(
            f"INSERT OR REPLACE INTO register_override ({COLUMNS}) VALUES (?,?,?,?,?,?,?,?,?,?)",
            tuple(e[c.strip()] for c in COLUMNS.split(",")),
        )
    conn.commit()
    return len(doc["overrides"])
