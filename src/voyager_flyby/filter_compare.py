"""Six-pane, time-aligned filter-brightness comparison video (turn 24).

Not a pipeline stage: no new table, no `pipeline.py` wiring, nothing feeding
back into `register`/`export`/`normalize`. It reads what those stages have
already written and produces a diagnostic video, so the analysis-by-synthesis
renderer's photometric design can be informed by how BLUE/VIOLET/GREEN/
CLEAR/ORANGE/UV actually differ, rather than guessed at.

For each of a coarse spread of instants across the whole mission, the
nearest-in-time `is_used` frame of each of the six export filters is placed
and stretched exactly as `saturn_stabilized` renders it today (own
`saturn_centered_scaled`/`register` placement, own `histogram_norm` percentile
stretch -- brief.md turn 24, Q4: consistency with every other render in this
project, deliberately not a new normalization scheme). There is no staleness
cutoff (Q3): the nearest frame of a filter is used no matter how far away in
time, because this tool compares how filters render, not what Saturn looked
like at one precise moment.
"""

from __future__ import annotations

import bisect
import pickle
import sqlite3
import subprocess
from collections.abc import Sequence
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from voyager_flyby import config, export

# Fixed (filter, grid_row, grid_col) slots -- same position for the whole run,
# so a viewer can watch one corner of the frame across time rather than
# re-reading captions every frame.
GRID = [
    ("VIOLET", 0, 0),
    ("BLUE", 0, 1),
    ("GREEN", 0, 2),
    ("CLEAR", 1, 0),
    ("ORANGE", 1, 1),
    ("UV", 1, 2),
]
GRID_ROWS = 2
GRID_COLS = 3
CAPTION_PX = 28
HEADER_PX = 32


# --------------------------------------------------------------------------
# candidate frames and nearest-time matching
# --------------------------------------------------------------------------


def candidate_frames(conn: sqlite3.Connection, filter_name: str) -> list[sqlite3.Row]:
    """Every `is_used` frame of one filter with enough to place and stretch it.

    Ordered by `image_time` -- the order `nearest()` assumes. Mirrors
    `export.select_frames`'s column set and its register-correction join,
    minus every selection rule (camera, dwell window, date range, excluded
    filters): this tool wants the nearest frame of a given filter regardless
    of which camera the real film would have picked at that instant.

    `histogram_norm` is an inner join, unlike `select_frames`'s deliberate
    left join: this tool requires `normalize` to have already run (the
    calling task forces it), so a missing row here is a real gap worth
    surfacing loudly rather than a silently thinner candidate list.
    `saturn_centered_scaled` stays a left join with a placement fallback
    (see `_placement`) because a handful of `is_used` frames can legitimately
    lack it (no trusted pointing at all).
    """
    tables = {r["name"] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    centre = "s.center_row, s.center_col"
    joins = ""
    if "register" in tables:
        joins = " LEFT JOIN register r USING (product_id)"
        centre = (
            "s.center_row + COALESCE(r.drow, 0.0) AS center_row, "
            "s.center_col + COALESCE(r.dcol, 0.0) AS center_col"
        )
    return conn.execute(
        f"""
        SELECT m.product_id, m.image_time, m.filter_name, h.p01, h.p99,
               s.zoom, s.rotation_deg, s.centering, {centre}
        FROM image_metadata m
        JOIN histogram_norm h USING (product_id)
        LEFT JOIN saturn_centered_scaled s USING (product_id){joins}
        WHERE m.is_used = 1 AND m.filter_name = ?
        ORDER BY m.image_time ASC
        """,
        (filter_name,),
    ).fetchall()


def mission_instants(
    conn: sqlite3.Connection, filters: Sequence[str], step_hours: float
) -> list[datetime]:
    """A fixed-interval spread of instants from the first to the last used
    frame of any of `filters`, `step_hours` apart."""
    placeholders = ",".join("?" * len(filters))
    lo, hi = conn.execute(
        'SELECT MIN(image_time) AS "lo [TIMESTAMP]", MAX(image_time) AS "hi [TIMESTAMP]" '
        f"FROM image_metadata WHERE is_used = 1 AND filter_name IN ({placeholders})",
        tuple(filters),
    ).fetchone()
    if lo is None:
        return []
    step = timedelta(hours=step_hours)
    out, t = [], lo
    while t <= hi:
        out.append(t)
        t += step
    return out


def nearest(
    rows: list[sqlite3.Row], times: list[datetime], instant: datetime
) -> sqlite3.Row | None:
    """The candidate whose `image_time` is closest to `instant`.

    No staleness cap (brief.md Q3) -- this always returns the nearest frame
    that exists, no matter how far away in time. `times` is
    `[r["image_time"] for r in rows]`, built once per filter by the caller.
    """
    if not rows:
        return None
    i = bisect.bisect_left(times, instant)
    if i == 0:
        return rows[0]
    if i == len(rows):
        return rows[-1]
    before, after = rows[i - 1], rows[i]
    return before if (instant - before["image_time"]) <= (after["image_time"] - instant) else after


# --------------------------------------------------------------------------
# placement and pane rendering
# --------------------------------------------------------------------------


def _placement(row: sqlite3.Row) -> export.Placement:
    """`saturn_stabilized` if the frame has one, else `export`'s own
    source-centered fallback -- the same rule `export.py` applies when a
    recipe returns `None`, so a pane never goes blank for a frame that simply
    lacks trusted pointing."""
    keys = row.keys()
    if "zoom" in keys and row["zoom"] is not None and row["center_row"] is not None:
        rot = row["rotation_deg"] if "rotation_deg" in keys else None
        return export.Placement(
            float(row["zoom"]), float(rot or 0.0), row["center_row"], row["center_col"]
        )
    return export.place_basic(row)


def render_pane(image: np.ndarray, row: sqlite3.Row, pane_px: int) -> Image.Image:
    """One frame, placed and stretched exactly as `saturn_stabilized` renders
    it today -- just at pane resolution, not the full 2000px export canvas."""
    p = _placement(row)
    v = export.place_on_canvas(
        image,
        p.zoom,
        p.rotation_deg,
        p.center_row,
        p.center_col,
        canvas=pane_px,
        fill=row["p01"] or 0.0,
    )
    return Image.fromarray(export.rescale(v, row["p01"], row["p99"]), "L").convert("RGB")


# --------------------------------------------------------------------------
# grid composition
# --------------------------------------------------------------------------


def compose_grid(
    panes: dict[str, tuple[Image.Image, sqlite3.Row | None]],
    pane_px: int,
    instant: datetime,
) -> Image.Image:
    """2 rows x 3 cols, filter fixed to the same slot every frame, each pane
    captioned with its filter and the actual source timestamp."""
    w = pane_px * GRID_COLS
    h = HEADER_PX + (pane_px + CAPTION_PX) * GRID_ROWS
    sheet = Image.new("RGB", (w, h), "#181818")
    d = ImageDraw.Draw(sheet)
    d.text((8, 6), f"nominal instant: {instant.isoformat()}", fill="#ffe")
    for name, gr, gc in GRID:
        x, y = gc * pane_px, HEADER_PX + gr * (pane_px + CAPTION_PX)
        img, row = panes[name]
        sheet.paste(img, (x, y))
        if row is None:
            d.text((x + 6, y + pane_px + 4), f"{name}: no frame", fill="#f66")
        else:
            stale = "" if row["centering"] in (None, "saturn") else f"  ({row['centering']})"
            ts = row["image_time"].isoformat(sep=" ", timespec="minutes")
            d.text((x + 6, y + pane_px + 4), f"{name}  {ts}{stale}", fill="#ffe")
    return sheet


# --------------------------------------------------------------------------
# orchestration
# --------------------------------------------------------------------------


def run(
    conn: sqlite3.Connection,
    out_dir: Path,
    step_hours: float | None = None,
    pane_px: int | None = None,
    limit: int | None = None,
) -> Path:
    step_hours = step_hours if step_hours is not None else config.FILTER_COMPARE_STEP_HOURS
    pane_px = pane_px if pane_px is not None else config.FILTER_COMPARE_PANE_PX
    filters = config.FILTER_COMPARE_FILTERS

    per_filter = {f: candidate_frames(conn, f) for f in filters}
    times = {f: [r["image_time"] for r in rows] for f, rows in per_filter.items()}
    instants = mission_instants(conn, filters, step_hours)
    if limit:
        instants = instants[:limit]
    if not instants:
        raise RuntimeError("filter-compare: no is_used frames found for the configured filters")

    images_dir = out_dir / "images"
    images_dir.mkdir(parents=True, exist_ok=True)

    for n, instant in enumerate(instants, 1):
        panes: dict[str, tuple[Image.Image, sqlite3.Row | None]] = {}
        for f in filters:
            row = nearest(per_filter[f], times[f], instant)
            if row is None:
                panes[f] = (Image.new("RGB", (pane_px, pane_px), "#000"), None)
                continue
            pkl = config.IMAGES_DIR / f"{row['product_id']}.pkl"
            image = pickle.loads(pkl.read_bytes()).astype(np.float32)
            panes[f] = (render_pane(image, row, pane_px), row)
        sheet = compose_grid(panes, pane_px, instant)
        sheet.save(images_dir / f"frame_{n:05d}.png")
        if n % 25 == 0 or n == len(instants):
            print(f"[filter-compare] {n}/{len(instants)}")

    exe = export.ffmpeg_exe()
    video = out_dir / "video.mp4"
    cmd = [
        exe,
        "-y",
        "-framerate",
        str(config.FILTER_COMPARE_FRAMERATE),
        "-i",
        str(images_dir / "frame_%05d.png"),
        *config.EXPORT_FFMPEG_ARGS,
        str(video),
    ]
    print(f"[filter-compare] {' '.join(cmd)}")
    subprocess.run(cmd, check=True)
    print(f"[filter-compare] {len(instants)} instants -> {video}")
    return out_dir
