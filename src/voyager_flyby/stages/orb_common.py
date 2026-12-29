"""What the ORB alignment stages share (turn 40): the film's frames with what they
need, the stored keypoints, and digests of other stages' rows.

It reads no config itself; through `orb` and `placement` every ORB stage's
fingerprint covers the keys of the whole `orb` module. That over-covers (a
detector setting is also in `orb_solve`'s fingerprint), which costs nothing: a
change there cascades to every later ORB stage anyway.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass

import numpy as np

from voyager_flyby import db, orb, placement
from voyager_flyby.placement import Pin, Transform


@dataclass(frozen=True)
class FilmFrame:
    index: int
    product_id: str
    base: Transform  # rotation NULL read as 0
    camera: str  # "NAC" | "WAC"
    filter_name: str | None
    cog: tuple[float, float] | None  # source px


def film_frames(conn: sqlite3.Connection) -> list[FilmFrame]:
    """The film's frames in film order (`placement.FrameSequence`), with base geometry.

    Raises if a film frame has no base: every ORB stage needs one.
    """
    seq = placement.FrameSequence.load(conn)
    cogs = {}
    if db.table_exists(conn, "image_cog"):
        cogs = {
            r["product_id"]: (r["cog_row"], r["cog_col"])
            for r in conn.execute("SELECT product_id, cog_row, cog_col FROM image_cog")
            if r["cog_row"] is not None and r["cog_col"] is not None
        }
    out = []
    for i, row in enumerate(seq.rows):
        pid = row["product_id"]
        base = seq.transform(pid, upto="base")
        if base is None:
            raise RuntimeError(f"{pid}: film frame has no saturn_centered_scaled geometry")
        out.append(
            FilmFrame(
                index=i,
                product_id=pid,
                base=base._replace(rotation_deg=base.rotation_deg or 0.0),
                camera="NAC" if "NARROW" in (row["instrument_name"] or "") else "WAC",
                filter_name=row["filter_name"],
                cog=cogs.get(pid),
            )
        )
    return out


def pins(conn: sqlite3.Connection) -> dict[str, Pin]:
    """Every hand pin, by product id."""
    return placement.pins_from_rows(placement.load_override_rows(conn), placement.load_base(conn))


def rotation_fix(conn: sqlite3.Connection) -> dict[str, float]:
    """`rotation_fix`'s applied correction by product id (empty before it runs)."""
    if not db.table_exists(conn, "rotation_fix"):
        return {}
    return {
        r[0]: r[1] or 0.0
        for r in conn.execute("SELECT product_id, applied_delta_deg FROM rotation_fix")
    }


def effective_rotations(
    frames: list[FilmFrame], fix: dict[str, float], pin: dict[str, Pin]
) -> np.ndarray:
    """The rotation each frame is rendered at (`placement.effective_rotation`)."""
    return np.array(
        [
            placement.effective_rotation(
                f.base.rotation_deg, fix.get(f.product_id), pin.get(f.product_id)
            )
            for f in frames
        ]
    )


def load_keypoints(conn: sqlite3.Connection, product_id: str) -> orb.Keypoints:
    r = conn.execute(
        "SELECT source_rc, response, octave, descriptors FROM orb_features WHERE product_id = ?",
        (product_id,),
    ).fetchone()
    if r is None:
        raise RuntimeError(f"{product_id}: no orb_features row")
    return orb.Keypoints(
        orb.from_blob(r["source_rc"], np.float32, 2),
        orb.from_blob(r["response"], np.float32),
        orb.from_blob(r["octave"], np.int16),
        orb.from_blob(r["descriptors"], np.uint8, orb.DESCRIPTOR_BYTES),
    )


def load_source_rc(conn: sqlite3.Connection, product_id: str) -> np.ndarray:
    r = conn.execute(
        "SELECT source_rc FROM orb_features WHERE product_id = ?", (product_id,)
    ).fetchone()
    if r is None:
        raise RuntimeError(f"{product_id}: no orb_features row")
    return orb.from_blob(r[0], np.float32, 2)


def kept_mask(blob: bytes, n: int) -> np.ndarray:
    return np.unpackbits(np.frombuffer(blob, dtype=np.uint8), count=n).astype(bool)


def sql_digest(conn: sqlite3.Connection, table: str, sql: str, params=()) -> str | None:
    """A digest of a query's rows, or None when `table` does not exist yet."""
    if not db.table_exists(conn, table):
        return None
    return orb.digest(*(repr(tuple(r)) for r in conn.execute(sql, params)))


def frames_digest(frames: list[FilmFrame]) -> str:
    """The film list, with each frame's base geometry, camera, filter and CoG."""
    return orb.digest(
        *(repr((f.product_id, tuple(f.base), f.camera, f.filter_name, f.cog)) for f in frames)
    )


def pins_digest(pin: dict[str, Pin]) -> str:
    return orb.digest(*(repr((k, tuple(v))) for k, v in sorted(pin.items())))
