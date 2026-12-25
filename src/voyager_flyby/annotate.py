"""Core logic for the browser-based jump-correction annotation tool (turn 31).

Flask-free on purpose: `annotate_server.py` is the only thing that imports
Flask, so this module (and everything it touches -- `register`'s correlator,
`export`, `placement`, `geometry`) can be exercised by plain `pytest` without
a web layer, and a future headless re-run could import it directly.

**`register_override` stores a pin** (turn 35, brief §2.3): what a human
approves in the tool is "this source pixel sits at the canvas centre", so the
translation is an **absolute** centre in source px (`pin_center_row/col`),
which the composer uses whatever the base and the ORB position say beneath it
-- a re-solve cannot move a frame the user has placed. Rotation and scale stay
**deltas on the base** (`rotation_delta_deg`, `scale_factor`), because they
come from the schedule. Each row also stamps the geometry it was authored
against (`authored_base_*` from `saturn_centered_scaled`, the rotation fix and
ORB position since turn 40; `authored_register_*` on pins saved before turn
42), so a rotation or scale delta whose base later changes is listed for
review (`FrameSequence.override_review`) rather than silently re-applied.

**The tool itself still works in deltas** on top of the frame composed
`upto="position"` (`frame_context`): since turn 40 the film's base, rotation fix
and ORB position, so the rotation shown already carries the correction. The
conversion happens at the edges: `save_from_delta` turns the tool's delta into
a pin against the geometry the tool is displaying (`export.preview_transform`
of `frame_context(...)["current"]`), storing the rotation relative to the base
(the correction plus the edit), and `annotate_server._edit_state` turns a
stored pin back into a delta against the same geometry
(`placement.delta_from_pin`). Readers of a stored row's placement -- `prior.png`,
`auto_register` -- take the film's own composed geometry
(`FrameSequence.row(upto="override")`, `frame_context(...)["prior_final"]`).
`export.effective_geometry` is re-exported here for the candidate edit.

**Which frames it shows** (turn 40): `review_group`, the ORB solve's pinning
review (`orb_solve.review_kind`), in film order.

Before turn 35 the table stored deltas (`canvas_drow/dcol`) on top of base +
`register`. The one-off conversion to pins has been run, and its code was
removed on 2026-12-25 (`HISTORY.md`); `db.assert_schema` refuses a table in any
other shape.

Dropping `register_override` would destroy hours of hand-correction, so it is
deliberately absent from `tasks.py`'s `DERIVED`/`reset-derived` list -- it is
not a derived, recomputable table like every other one there. Its checked-in
backup (`KI-44`) is `export_overrides`/`import_overrides`.
"""

from __future__ import annotations

import datetime as dt
import math
import pickle
import sqlite3
from pathlib import Path

from voyager_flyby import config, db, export, geometry, placement, register
from voyager_flyby.export import effective_geometry  # noqa: F401 -- re-exported, see above
from voyager_flyby.placement import FrameSequence, Pin, Transform
from voyager_flyby.stages.ingest import pickle_path
from voyager_flyby.stages.qc import MARKED_BAD_FORMAT, load_marked_bad

_SCHEMA_TEMPLATE = """
CREATE TABLE {if_not_exists}{table} (
  product_id                  TEXT PRIMARY KEY,
  pin_center_row              REAL NOT NULL,  -- absolute, source px (brief §2.3)
  pin_center_col              REAL NOT NULL,
  rotation_delta_deg          REAL NOT NULL,  -- delta on base rotation
  scale_factor                REAL NOT NULL,  -- multiplier on base zoom
  auto_refined                INTEGER,
  e_at_flag                   REAL,
  delta_e_at_flag             REAL,
  attribution_at_flag         TEXT,
  authored_base_zoom          REAL,           -- stamps: the geometry this was authored against
  authored_base_rotation_deg  REAL,
  authored_base_center_row    REAL,
  authored_base_center_col    REAL,
  authored_register_drow      REAL,           -- register drow/dcol, source px
  authored_register_dcol      REAL,
  updated_at                  TEXT,
  authored_rotation_fix_deg   REAL,           -- turn 40: rotation_fix's correction
  authored_position_drow      REAL,           -- and orb_solve's drow/dcol, source px
  authored_position_dcol      REAL,
  authored_prior_product_id   TEXT,           -- the frame before it, as the tool showed it
  authored_prior_zoom         REAL,           -- when saved (its film placement, pin included)
  authored_prior_rotation_deg REAL,
  authored_prior_center_row   REAL,
  authored_prior_center_col   REAL
)
"""

SCHEMA = _SCHEMA_TEMPLATE.format(if_not_exists="IF NOT EXISTS ", table="register_override")

STAMP_COLUMNS = (
    "authored_base_zoom",
    "authored_base_rotation_deg",
    "authored_base_center_row",
    "authored_base_center_col",
    "authored_register_drow",
    "authored_register_dcol",
)

# Added in turn 40, when the ORB solve began placing the film. Appended in place
# (`db.ensure_columns`), hence after `updated_at`; NULL on pins saved before.
ALIGN_STAMP_COLUMNS = (
    "authored_rotation_fix_deg",
    "authored_position_drow",
    "authored_position_dcol",
)

ALL_STAMP_COLUMNS = (*STAMP_COLUMNS, *ALIGN_STAMP_COLUMNS)

# Added after turn 40's first pinning passes, also in place: what the pin was
# lined up against -- the frame before it, placed as the film placed it then
# (`frame_context`'s `prior_final`). `stale_pins` compares it with where that frame
# is now. NULL on pins saved before, and on the film's first frame.
PRIOR_STAMP_COLUMNS = (
    "authored_prior_product_id",
    "authored_prior_zoom",
    "authored_prior_rotation_deg",
    "authored_prior_center_row",
    "authored_prior_center_col",
)
PRIOR_STAMP_TYPES = dict.fromkeys(PRIOR_STAMP_COLUMNS, "REAL") | {
    "authored_prior_product_id": "TEXT"
}

# Columns a backup file may lack (it was written before they existed): NULL on import.
OPTIONAL_COLUMNS = (*ALIGN_STAMP_COLUMNS, *PRIOR_STAMP_COLUMNS)

COLUMN_NAMES = (
    "product_id",
    "pin_center_row",
    "pin_center_col",
    "rotation_delta_deg",
    "scale_factor",
    "auto_refined",
    "e_at_flag",
    "delta_e_at_flag",
    "attribution_at_flag",
    *STAMP_COLUMNS,
    "updated_at",
    *ALIGN_STAMP_COLUMNS,
    *PRIOR_STAMP_COLUMNS,
)

COLUMNS = ", ".join(COLUMN_NAMES)


def ensure_schema(conn: sqlite3.Connection) -> None:
    """Create `register_override` if it is not already there, then check its
    shape -- same order as every stage's own schema check, so a *stale*
    schema from before a column change is caught, not silently kept by
    `CREATE TABLE IF NOT EXISTS`."""
    conn.execute(SCHEMA)
    db.ensure_columns(conn, "register_override", dict.fromkeys(ALIGN_STAMP_COLUMNS, "REAL"))
    db.ensure_columns(conn, "register_override", PRIOR_STAMP_TYPES)
    db.assert_schema(conn, "register_override", COLUMNS)
    conn.commit()


def get_override(conn: sqlite3.Connection, product_id: str) -> sqlite3.Row | None:
    """The stored pin-form row, or None."""
    ensure_schema(conn)
    return conn.execute(
        "SELECT * FROM register_override WHERE product_id = ?", (product_id,)
    ).fetchone()


def _has_table(conn: sqlite3.Connection, name: str) -> bool:
    sql = "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?"
    return conn.execute(sql, (name,)).fetchone() is not None


def authored_stamps(conn: sqlite3.Connection, product_id: str) -> dict:
    """The frame's current base geometry, rotation correction and ORB position,
    as the `authored_*` stamp columns: what an override saved now is authored
    against. Raw stored values, NULLs included -- a stamp records, it does not
    interpret. (`authored_register_*` stay NULL: `register` was retired in turn
    42.)"""
    out = dict.fromkeys(ALL_STAMP_COLUMNS)
    if _has_table(conn, "saturn_centered_scaled"):
        s = conn.execute(
            "SELECT zoom, rotation_deg, center_row, center_col FROM saturn_centered_scaled "
            "WHERE product_id = ?",
            (product_id,),
        ).fetchone()
        if s is not None:
            out["authored_base_zoom"] = s["zoom"]
            out["authored_base_rotation_deg"] = s["rotation_deg"]
            out["authored_base_center_row"] = s["center_row"]
            out["authored_base_center_col"] = s["center_col"]
    if _has_table(conn, "rotation_fix"):
        r = conn.execute(
            "SELECT applied_delta_deg FROM rotation_fix WHERE product_id = ?", (product_id,)
        ).fetchone()
        if r is not None:
            out["authored_rotation_fix_deg"] = r["applied_delta_deg"]
    if _has_table(conn, "orb_solve"):
        r = conn.execute(
            "SELECT drow, dcol FROM orb_solve WHERE product_id = ?", (product_id,)
        ).fetchone()
        if r is not None:
            out["authored_position_drow"] = r["drow"]
            out["authored_position_dcol"] = r["dcol"]
    return out


_UPSERT = f"""
INSERT INTO register_override ({COLUMNS})
VALUES ({", ".join("?" for _ in COLUMN_NAMES)})
ON CONFLICT (product_id) DO UPDATE SET
  {", ".join(f"{c} = excluded.{c}" for c in COLUMN_NAMES[1:])}
"""


def save_override(
    conn: sqlite3.Connection,
    product_id: str,
    *,
    pin_center_row: float,
    pin_center_col: float,
    rotation_delta_deg: float,
    scale_factor: float,
    auto_refined: bool,
    e_at_flag: float | None,
    delta_e_at_flag: float | None,
    attribution_at_flag: str | None,
    stamps: dict,
    prior: dict | None = None,
) -> None:
    """Upsert the full pin-form row -- a save always replaces whatever was
    there, rather than composing with it (the frontend tracks the *total*
    correction). `stamps` holds every `ALL_STAMP_COLUMNS` key (`authored_stamps`
    builds it); `prior` every `PRIOR_STAMP_COLUMNS` key (`prior_stamps`), or
    None to store NULLs."""
    if set(stamps) != set(ALL_STAMP_COLUMNS):
        raise ValueError(f"stamps must have exactly {ALL_STAMP_COLUMNS}, got {sorted(stamps)}")
    prior = prior if prior is not None else dict.fromkeys(PRIOR_STAMP_COLUMNS)
    if set(prior) != set(PRIOR_STAMP_COLUMNS):
        raise ValueError(f"prior must have exactly {PRIOR_STAMP_COLUMNS}, got {sorted(prior)}")
    ensure_schema(conn)
    conn.execute(
        _UPSERT,
        (
            product_id,
            pin_center_row,
            pin_center_col,
            rotation_delta_deg,
            scale_factor,
            1 if auto_refined else 0,
            e_at_flag,
            delta_e_at_flag,
            attribution_at_flag,
            *(stamps[c] for c in STAMP_COLUMNS),
            dt.datetime.now(dt.UTC).isoformat(),
            *(stamps[c] for c in ALIGN_STAMP_COLUMNS),
            *(prior[c] for c in PRIOR_STAMP_COLUMNS),
        ),
    )
    conn.commit()


def prior_stamps(prior_final) -> dict:
    """The `PRIOR_STAMP_COLUMNS` for a pin lined up against `prior_final` (the
    frame before it as the film places it, `frame_context`); NULLs when there
    is none."""
    if prior_final is None:
        return dict.fromkeys(PRIOR_STAMP_COLUMNS)
    t = export.preview_transform(prior_final)
    return {
        "authored_prior_product_id": prior_final["product_id"],
        "authored_prior_zoom": t.zoom,
        "authored_prior_rotation_deg": t.rotation_deg,
        "authored_prior_center_row": t.center_row,
        "authored_prior_center_col": t.center_col,
    }


def placement_shift_px(a: Transform, b: Transform) -> float:
    """How far apart two placements of one frame put its pixels, in canvas px, at
    worst within half a canvas of the centre: the centre's move, a rotation's
    sweep at that radius, or a zoom change's stretch there, whichever is largest."""
    radius = config.EXPORT_CANVAS_SIZE / 2.0
    centre = a.zoom * math.hypot(a.center_row - b.center_row, a.center_col - b.center_col)
    turn = radius * math.radians(abs(a.rotation_deg - b.rotation_deg))
    stretch = radius * abs(a.zoom - b.zoom) / a.zoom
    return max(centre, turn, stretch)


def stale_pins(conn: sqlite3.Connection, seq: FrameSequence | None = None) -> dict[str, str]:
    """Pins whose frame-before has moved since the pin was lined up against it,
    {product_id: why}. A pin is absolute: re-pinning (or re-solving) the frame
    before it moves that frame and leaves this one where it was.

    * With a `PRIOR_STAMP_COLUMNS` record: stale when the frame before it is now
      a different frame (one was added or removed), or has moved more than
      ANNOTATE_STALE_PIN_PX (`placement_shift_px`).
    * Without one (saved before the record existed): stale when the frame before
      it was re-pinned later, or when the pin predates the ORB solve (no
      `authored_position_*` stamp; it was lined up against `register`). Such a
      pin whose unpinned frame-before has moved in a re-solve is not caught.

    Read-only; computed live, so a save shows up on the next call."""
    if not _has_table(conn, "register_override"):
        return {}
    pins = {r["product_id"]: r for r in conn.execute("SELECT * FROM register_override")}
    if not pins:
        return {}
    seq = seq if seq is not None else FrameSequence.load(conn)
    film = list(seq)
    out = {}
    for i, pid in enumerate(film):
        pin = pins.get(pid)
        if pin is None or i == 0:
            continue
        before = film[i - 1]
        keys = pin.keys()
        recorded = pin["authored_prior_product_id"] if "authored_prior_product_id" in keys else None
        if recorded is not None:
            if recorded != before:
                out[pid] = f"lined up against {recorded}; the frame before it is now {before}"
                continue
            then = Transform(*(pin[c] for c in PRIOR_STAMP_COLUMNS[1:]))
            now = export.preview_transform(seq.row(before, upto="override"))
            moved = placement_shift_px(then, now)
            if moved > config.ANNOTATE_STALE_PIN_PX:
                out[pid] = f"the frame before it has moved {moved:.0f} px since this pin was saved"
        elif before in pins and str(pins[before]["updated_at"]) > str(pin["updated_at"]):
            out[pid] = "the frame before it was re-pinned after this pin was saved"
        elif pin["authored_position_drow"] is None:
            out[pid] = "saved before the ORB solve placed the film (lined up against register)"
    return out


def save_from_delta(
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
) -> Pin:
    """The tool's save path (brief §2.3): its delta becomes a pin against the
    geometry the tool is displaying -- `frame_context(...)["current"]`,
    composed `upto="position"`, through `export.preview_transform` (the same
    construction the preview uses, so what is saved is exactly what was on
    screen) -- and is stored with the authored-against stamps. Returns the
    pin. Raises `ValueError` for a frame not in the film.

    The tool's rotation delta is relative to what it shows, which carries the
    rotation correction; the stored pin's is relative to the base, so the
    correction is added. A pin's set rotation replaces the correction in the
    film (`placement.compose`), so a frame saved with no rotation edit keeps
    exactly the rotation it was shown at. (A total within PIN_ROTATION_TOL_DEG of
    0 on a corrected frame reads as "not set" and keeps the correction instead:
    `KI-64`.)"""
    ctx = frame_context(conn, product_id)
    if ctx is None:
        raise ValueError(f"{product_id}: not in the export frame list")
    pin = placement.pin_from_delta(
        export.preview_transform(ctx["current"]),
        canvas_drow,
        canvas_dcol,
        ctx["rotation_fix_deg"] + (rotation_delta_deg or 0.0),
        scale_factor,
    )
    save_override(
        conn,
        product_id,
        pin_center_row=pin.center_row,
        pin_center_col=pin.center_col,
        rotation_delta_deg=pin.rotation_delta_deg,
        scale_factor=pin.scale_factor,
        auto_refined=auto_refined,
        e_at_flag=e_at_flag,
        delta_e_at_flag=delta_e_at_flag,
        attribution_at_flag=attribution_at_flag,
        stamps=authored_stamps(conn, product_id),
        prior=prior_stamps(ctx["prior_final"]),
    )
    return pin


# The solve's kinds (`orb_solve.REVIEW_KINDS`), plus `stale_pin`, which the tool
# computes live (`stale_pins`) rather than reading from the last solve.
SOLVE_REVIEW_KINDS = ("pin_conflict", "no_links", "loose_group", "few_links")
REVIEW_KINDS = ("stale_pin", *SOLVE_REVIEW_KINDS)


def review_group(conn: sqlite3.Connection, kind: str = "all") -> list[dict]:
    """The working group: film frames to look at, one `kind` of `REVIEW_KINDS`
    or `"all"`, in film order.

    `stale_pin` (`stale_pins`) is computed now, so re-pinning a frame puts the
    frame after it on the list at once if it was pinned against the old
    placement, and takes this one off. The others are the ORB solve's review,
    only as current as its last run (`inv orb-solve`); empty when it has not
    run. Under `"all"` a frame on both lists is listed once, as `stale_pin`.

    `has_override` is whether the frame was pinned *since* `orb_solve` last ran:
    a pin the solve already took into account does not count, since the frame is
    still listed despite it (every `pin_conflict` frame has one). Without a
    record of the solve's run, any pin counts. A `stale_pin` row never has one:
    saving the frame again takes it off the list instead.
    """
    if kind != "all" and kind not in REVIEW_KINDS:
        raise ValueError(f"unknown review kind {kind!r}; kinds are: all, {', '.join(REVIEW_KINDS)}")
    if not _has_table(conn, "orb_solve"):
        return []
    # read-only: `inv orb-review` calls this on a `mode=ro` connection
    solved_at = (
        conn.execute(
            "SELECT completed_at FROM pipeline_state WHERE stage = 'orb_solve' AND product_id = ''"
        ).fetchone()
        if _has_table(conn, "pipeline_state")
        else None
    )
    since = dt.datetime.fromisoformat(str(solved_at[0])) if solved_at else None
    pinned = (
        {
            pid
            for pid, updated_at in conn.execute(
                "SELECT product_id, updated_at FROM register_override"
            )
            if since is None or dt.datetime.fromisoformat(str(updated_at)) > since
        }
        if _has_table(conn, "register_override")
        else set()
    )
    stale = stale_pins(conn) if kind in ("all", "stale_pin") else {}
    rows = conn.execute(
        "SELECT product_id, frame_index, good_links, review_kind, review_note FROM orb_solve "
        "ORDER BY frame_index"
    )
    out = []
    for r in rows:
        pid = r["product_id"]
        if pid in stale:
            row_kind, note = "stale_pin", stale[pid]
        elif kind in ("all", r["review_kind"]) and r["review_kind"] is not None:
            row_kind, note = r["review_kind"], r["review_note"]
        else:
            continue
        if kind not in ("all", row_kind):
            continue
        out.append(
            {
                "product_id": pid,
                "frame_number": r["frame_index"],
                "good_links": r["good_links"],
                "review_kind": row_kind,
                "review_note": note,
                "has_override": pid in pinned and row_kind != "stale_pin",
            }
        )
    return out


def review_row(conn: sqlite3.Connection, product_id: str) -> sqlite3.Row | None:
    """The frame's `orb_solve` review columns, or None."""
    if not _has_table(conn, "orb_solve"):
        return None
    return conn.execute(
        "SELECT good_links, n_links, review_kind, review_note FROM orb_solve WHERE product_id = ?",
        (product_id,),
    ).fetchone()


def frame_context(conn: sqlite3.Connection, product_id: str) -> dict | None:
    """The frame and its predecessor from `placement.FrameSequence` -- the
    film's own frame list, not a re-derived query (`KI-33`):

    * `current`, `prior`: composed `upto="position"` (base, rotation fix, ORB
      position), the un-overridden geometry the tool overlays its candidate
      delta on;
    * `prior_final`: the predecessor as the film places it, its pin included
      (`upto="override"`), which is what the red panel and auto-register use;
    * `rotation_fix_deg`: the current frame's rotation correction, which the
      displayed rotation carries and a stored pin's rotation is relative to;
    * `frame_number`.

    `prior`/`prior_final` are `None` only for the very first frame."""
    seq = FrameSequence.load(conn)
    i = seq.index(product_id)
    if i is None:
        return None
    rows = seq.window(product_id, before=1, upto="position")
    prior = rows[0] if i > 0 else None
    return {
        "current": rows[-1],
        "prior": prior,
        "prior_final": (
            seq.row(prior["product_id"], upto="override") if prior is not None else None
        ),
        "rotation_fix_deg": seq.rotation_delta(product_id) or 0.0,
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

    Crops working patches (`register.working_patch`) around the human's manual
    placement and searches only `REGISTER_ANNOTATE_SEARCH_RADIUS_PX` about it
    (`register.constrained_shift`) -- the human has already picked roughly
    where Saturn is.

    The prior frame is taken at its *effective* placement: as the film places
    it, pin included (`frame_context(...)["prior_final"]`).

    Returns a `PairShift` whose `drow`/`dcol` are the **total** refined
    canvas offset (manual placement composed with the measured residual:
    `new = manual - residual`, because `constrained_shift` returns the negative
    of the second patch's content shift), ready to become the tool's new edit
    state directly.
    """
    ctx = frame_context(conn, product_id)
    if ctx is None or ctx["prior"] is None:
        raise ValueError(f"{product_id}: no prior frame to register against")
    current, prior = ctx["current"], ctx["prior"]
    prior_eff = ctx["prior_final"]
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

OVERRIDES_FORMAT = 2

OVERRIDES_UNITS = {
    "pin_center_row/pin_center_col": (
        "source px (EXPORT_SOURCE_SIZE image): the source pixel placed at the "
        "canvas centre. ABSOLUTE -- it is the frame's centre whatever "
        "saturn_centered_scaled and register say beneath it (a pin, brief §2.3)."
    ),
    "rotation_delta_deg": "degrees, a DELTA added to the base rotation_deg",
    "scale_factor": "a DELTA: multiplier on the base zoom (1.0 = unchanged)",
    "authored_*": (
        "the geometry this override was authored against: "
        "saturn_centered_scaled zoom / rotation_deg (degrees) / centre (source px), "
        "and (pins saved before turn 42) register drow/dcol (source px); "
        "authored_prior_*: the frame before it and its film placement (zoom, "
        "rotation_deg, centre in source px) when saved, for the stale-pin check. "
        "Read back on import. A rotation or scale delta whose base has since "
        "changed is listed for review."
    ),
    "context.*": (
        "read-only snapshot of the frame's geometry when this file was written; "
        "NOT read back on import."
    ),
}

_CONTEXT_SQL = """
SELECT m.image_time, m.instrument_name, m.filter_name,
       s.zoom AS base_zoom, s.center_row AS base_center_row, s.center_col AS base_center_col,
       s.rotation_deg AS base_rotation_deg, s.centering,
       g.saturn_row AS spice_saturn_row, g.saturn_col AS spice_saturn_col,
       g.saturn_eq_radius_px, g.saturn_polar_radius_px, g.pole_pos_angle_deg,
       c.cog_row, c.cog_col
FROM image_metadata m
LEFT JOIN saturn_centered_scaled s USING (product_id)
LEFT JOIN spice_geometry g USING (product_id)
LEFT JOIN image_cog c USING (product_id)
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
    """Write every `register_override` row (pin, deltas, stamps), plus the
    context needed to judge it later, to a JSON file meant to be checked in
    (format 2). Frame numbers come from `FrameSequence`, the film's own frame
    list. Returns the row count."""
    import json

    ensure_schema(conn)
    seq = FrameSequence.load(conn)
    entries = []
    for row in conn.execute("SELECT * FROM register_override ORDER BY product_id"):
        pid = row["product_id"]
        ctx = conn.execute(_CONTEXT_SQL, (pid,)).fetchone()
        context = {k: ctx[k] for k in ctx.keys()} if ctx is not None else {}
        if context.get("image_time") is not None:
            context["image_time"] = str(context["image_time"])
        i = seq.index(pid)
        context["frame_number"] = i
        context["prior_product_id"] = seq.rows[i - 1]["product_id"] if i else None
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
                "REGISTER_WHITENING_GAMMA",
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
    """Upsert every override in a file written by `export_overrides`, all or
    nothing. Format 2 only; its `context` is ignored. (Format 1, the pre-turn-35
    delta form, is no longer read: `HISTORY.md`.) Returns the row count."""
    import json

    doc = json.loads(Path(path).read_text())
    fmt = doc.get("format")
    if fmt == OVERRIDES_FORMAT:
        # files written before a column existed lack it (OPTIONAL_COLUMNS): NULL
        rows = [
            tuple(e[c] if c not in OPTIONAL_COLUMNS else e.get(c) for c in COLUMN_NAMES)
            for e in doc["overrides"]
        ]
    else:
        raise ValueError(f"{path}: unknown format {fmt!r}")
    ensure_schema(conn)
    try:
        conn.executemany(
            f"INSERT OR REPLACE INTO register_override ({COLUMNS}) "
            f"VALUES ({', '.join('?' for _ in COLUMN_NAMES)})",
            rows,
        )
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    return len(rows)


# --------------------------------------------------------------------------
# frames marked bad in the tool (turn 40): `qc` reads the file (and owns its
# format and loader) and flags each marked frame bad after `inv mark-dirty qc`.


def set_marked_bad(path: Path, product_id: str, bad: bool, info: dict | None = None) -> None:
    """Add (with `info` and the time) or remove one mark. The file is rewritten
    whole and swapped in by rename, so a crash leaves the old file or the new."""
    import json
    import os

    path = Path(path)
    marks = load_marked_bad(path)
    if bad:
        marks[product_id] = {
            **(info or {}),
            "marked_at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        }
    else:
        marks.pop(product_id, None)
    doc = {
        "format": MARKED_BAD_FORMAT,
        "description": (
            "Frames marked bad in the annotation tool (inv annotate-jumps). QC flags "
            "them bad after `inv mark-dirty qc`."
        ),
        "marks": dict(sorted(marks.items())),
    }
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(doc, indent=1) + "\n")
    os.replace(tmp, path)
