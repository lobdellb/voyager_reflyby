"""Every film frame's position from its ORB links, in one least-squares fit (turn 40).

One unknown per frame, in rotated canvas px (`align.solve`): each usable link says
how far apart two frames are, each hand pin says where its frame is (weight
ALIGN_PIN_WEIGHT), and a very weak pull toward the centre of brightness keeps
anything unlinked from floating away. Because pins are inside the fit, a pin also
moves every frame linked to it (its rotation and scale do not: `KI-43`).

The stored position is the film's **position layer** (`placement`): a delta in
canvas px at base zoom, unrotated, as `register`'s was. Each row also holds the
pinning review (`align.review`): good links, the linked group, and a review kind
with a note, which `inv orb-review`, the annotation tool and `inv export --triage`
read.

A whole-film stage: it re-runs whenever its inputs change, which includes every
saved pin, and takes under two seconds.
"""

from __future__ import annotations

import sqlite3
import time

import numpy as np

from voyager_flyby import align, db, orb
from voyager_flyby.pipeline import STAGE_SCOPED, WholeFilmStage
from voyager_flyby.stages.orb_common import (
    effective_rotations,
    film_frames,
    frames_digest,
    pins,
    pins_digest,
    rotation_fix,
    sql_digest,
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS orb_solve (
  product_id        TEXT PRIMARY KEY,
  frame_index       INTEGER NOT NULL,
  y_row             REAL NOT NULL,   -- rotated canvas px
  y_col             REAL NOT NULL,
  canvas_drow       REAL NOT NULL,   -- the position layer: canvas px at base zoom, unrotated
  canvas_dcol       REAL NOT NULL,
  drow              REAL NOT NULL,   -- the same in source px
  dcol              REAL NOT NULL,
  rotation_deg      REAL NOT NULL,   -- the rotation the frame was solved (and is rendered) at
  pinned            INTEGER NOT NULL,
  n_links           INTEGER NOT NULL,  -- usable links touching the frame
  good_links        INTEGER NOT NULL,  -- of those, with a final robust weight over 0.5
  component         INTEGER NOT NULL,  -- linked group over good links
  component_size    INTEGER NOT NULL,
  component_pinned  INTEGER NOT NULL,
  pin_link_px       REAL,              -- pinned frames: median final residual of its links
  review_kind       TEXT,              -- pin_conflict | no_links | loose_group | few_links
  review_note       TEXT
)
"""

COLUMNS = (
    "product_id, frame_index, y_row, y_col, canvas_drow, canvas_dcol, drow, dcol, rotation_deg, "
    "pinned, n_links, good_links, component, component_size, component_pinned, pin_link_px, "
    "review_kind, review_note"
)

LINKS_SQL = (
    "SELECT product_id, product_id_b, n_inliers, n_runner_up, d_row, d_col FROM orb_links "
    "ORDER BY product_id, product_id_b"
)

REVIEW_KINDS = ("pin_conflict", "no_links", "loose_group", "few_links")


def x_from_center(center_rc: tuple[float, float], base) -> np.ndarray:
    """The register-style canvas delta that would put `center_rc` at the canvas centre."""
    return np.array(
        [(center_rc[0] - base.center_row) * base.zoom, (center_rc[1] - base.center_col) * base.zoom]
    )


class OrbSolveStage(WholeFilmStage):
    name = "orb_solve"
    depends_on = ("orb_links", "cog")
    table = "orb_solve"

    def inputs_digest(self, conn: sqlite3.Connection) -> str | None:
        links = sql_digest(conn, "orb_links", LINKS_SQL)
        if links is None or not db.table_exists(conn, "rotation_fix"):
            return None
        try:
            frames = film_frames(conn)
        except RuntimeError:
            return None
        pin = pins(conn)
        rot = effective_rotations(frames, rotation_fix(conn), pin)
        return orb.digest(
            frames_digest(frames), links, pins_digest(pin), orb.to_blob(rot, np.float64)
        )

    def run(self, conn: sqlite3.Connection) -> None:
        if not self.pending(conn):
            print("[orb_solve] up to date", flush=True)
            return
        conn.execute(SCHEMA)
        db.assert_schema(conn, "orb_solve", COLUMNS)
        conn.commit()
        digest = self.inputs_digest(conn)
        if digest is None:
            raise RuntimeError("orb_solve: orb_links or rotation_fix is missing")
        t0 = time.monotonic()
        frames = film_frames(conn)
        n = len(frames)
        index = {f.product_id: f.index for f in frames}
        pin = pins(conn)
        rot = effective_rotations(frames, rotation_fix(conn), pin)

        li, lj, ld, lw, n_rows = [], [], [], [], 0
        for r in conn.execute(LINKS_SQL):
            n_rows += 1
            i, j = index.get(r["product_id"]), index.get(r["product_id_b"])
            if i is None or j is None or r["d_row"] is None:
                continue
            if not align.link_is_usable(r["n_inliers"], r["n_runner_up"]):
                continue
            li.append(i)
            lj.append(j)
            ld.append((r["d_row"], r["d_col"]))
            lw.append(align.link_weight(r["n_inliers"]))
        links = align.Links(
            i=np.array(li, dtype=int),
            j=np.array(lj, dtype=int),
            d=np.array(ld, dtype=float).reshape(-1, 2),
            weight=np.array(lw, dtype=float),
        )
        anchors = {
            f.index: orb.to_rotated(
                x_from_center((pin[f.product_id].center_row, pin[f.product_id].center_col), f.base),
                rot[f.index],
            )
            for f in frames
            if f.product_id in pin
        }
        prior = {
            f.index: orb.to_rotated(x_from_center(f.cog, f.base), rot[f.index])
            for f in frames
            if f.cog is not None
        }
        result = align.solve(n, links, anchors, prior)
        rev = align.review(n, links, result, anchors, prior)

        rows = []
        for f in frames:
            k = f.index
            y = result.y[k]
            x = orb.from_rotated(y, rot[k])
            z = max(f.base.zoom, orb.MIN_ZOOM)
            rows.append(
                (
                    f.product_id,
                    k,
                    float(y[0]),
                    float(y[1]),
                    float(x[0]),
                    float(x[1]),
                    float(x[0] / z),
                    float(x[1] / z),
                    float(rot[k]),
                    int(k in anchors),
                    int(rev.n_links[k]),
                    int(rev.good_links[k]),
                    int(rev.component[k]),
                    int(rev.component_size[k]),
                    int(rev.component_pinned[k]),
                    rev.pin_link_px.get(k),
                    rev.kind[k],
                    rev.note[k],
                )
            )
        conn.execute("DELETE FROM orb_solve")
        conn.executemany(f"INSERT INTO orb_solve ({COLUMNS}) VALUES ({','.join('?' * 18)})", rows)
        db.mark_done(conn, self.name, STAGE_SCOPED)
        db.record_inputs(conn, self.name, digest)
        conn.commit()
        kinds = {kind: sum(1 for k in rev.kind if k == kind) for kind in REVIEW_KINDS}
        median = float(np.median(result.residual_px)) if len(result.residual_px) else 0.0
        print(
            f"[orb_solve] {n} frames, {len(links.i)}/{n_rows} links usable, "
            f"{len(anchors)} pins, median residual {median:.2f} px, "
            f"{int((rev.good_links == 0).sum())} frames with no good link; review: "
            + ", ".join(f"{k} {v}" for k, v in kinds.items())
            + f" ({time.monotonic() - t0:.1f}s)",
            flush=True,
        )
