"""Where the archive painted over each camera's reseau marks and fixed blemishes (turn 42).

The CLEANED step of the archive's processing repaints ~9 RAW px around each of
the camera's 202 reseau marks, and ~5x5 RAW px over a dozen fixed blemishes per
camera; GEOMED carries those patches. In a colour composite they show as
coloured spots, one channel at a time (`KI-18`), so the colour film rebuilds
them from the other channels (`colour.refill`). This stage finds them.

For each camera it reads two products' RAW read-out, CLEANED image, RESLOC
table (mark positions in RAW) and GEOMA table (tie points, RAW -> GEOMED; despite
its label, the output positions are already in the 1000 px GEOMED's units: the
centre mark maps to 500, 500). Only those exactly-named members are read, in
memory: archive contents are untrusted.

- **Reseau marks**: GEOMA moves each mark to a fixed nominal position, the same
  in every frame of a camera.
- **Blemishes**: changed components (RAW != CLEANED) of at least
  `REPAIR_BLEMISH_MIN_AREA_RAW_PX`, away from the marks, seen in both products
  within `REPAIR_BLEMISH_MATCH_RAW_PX`; each is carried to GEOMED by
  interpolating the tie points.

Writes a disc per repair to `REPAIR_MASK_DIR/<WAC|NAC>.npy` (bool, 1000x1000)
and the discs to the `repair_mask` table.
"""

from __future__ import annotations

import hashlib
import sqlite3
import tarfile
from pathlib import Path

import cv2
import numpy as np
from scipy.interpolate import griddata

from voyager_flyby import config, db
from voyager_flyby.pipeline import LOCATION_REASON, STAGE_SCOPED, WholeFilmStage

SCHEMA = """
CREATE TABLE IF NOT EXISTS repair_mask (
  camera  TEXT NOT NULL,     -- WAC | NAC
  kind    TEXT NOT NULL,     -- reseau | blemish
  row     REAL NOT NULL,     -- GEOMED px, 0-based
  col     REAL NOT NULL,
  radius  INTEGER NOT NULL   -- GEOMED px
)
"""
COLUMNS = "camera, kind, row, col, radius"
SIZE = 1000  # GEOMED px
CAMERAS = ("WAC", "NAC")


def camera_of(instrument_name: str) -> str:
    return "WAC" if instrument_name == config.INSTRUMENT_WA else "NAC"


def _table(text: str) -> np.ndarray:
    return np.array(
        [[float(v) for v in line.split(",")[1:]] for line in text.splitlines() if line.strip()]
    )


def read_product(archive: Path, product_id: str):
    """(mark positions, tie points, changed components) for one product.

    Marks: RESLOC (RAW line, sample; 1-based). Tie points: unique GEOMA rows
    (out line, out sample, in line, in sample). Changed components: centroids
    (RAW line, sample; 1-based) of RAW != CLEANED regions of at least
    `REPAIR_BLEMISH_MIN_AREA_RAW_PX`, further than
    `REPAIR_BLEMISH_MIN_MARK_DIST_RAW_PX` from every mark."""
    stem = product_id.removesuffix("_GEOMED")
    want = {f"{stem}_{k}" for k in ("RAW.IMG", "CLEANED.IMG", "RESLOC.TAB", "GEOMA.TAB")}
    got = {}
    with tarfile.open(archive, "r|gz") as tf:
        for m in tf:
            name = m.name.rsplit("/", 1)[-1]
            if m.isfile() and "/DATA/" in m.name and name in want:
                got[name] = tf.extractfile(m).read()
                if len(got) == len(want):
                    break
    missing = want - set(got)
    if missing:
        raise RuntimeError(f"{archive.name}: no {sorted(missing)}")
    raw_bytes = got[f"{stem}_RAW.IMG"][3 * 1024 : 3 * 1024 + 800 * 1024]
    raw = np.frombuffer(raw_bytes, np.uint8).reshape(800, 1024)[:, 224:]  # 224 prefix bytes
    cln_bytes = got[f"{stem}_CLEANED.IMG"][2 * 800 : 2 * 800 + 800 * 800]
    cln = np.frombuffer(cln_bytes, np.uint8).reshape(800, 800)
    marks = _table(got[f"{stem}_RESLOC.TAB"].decode())[:, :2]
    tie = np.unique(_table(got[f"{stem}_GEOMA.TAB"].decode()), axis=0)
    n, _, st, cen = cv2.connectedComponentsWithStats((raw != cln).astype(np.uint8), 8)
    rc = cen[1:, ::-1] + 1  # 1-based line, sample
    far = np.array(
        [np.hypot(*(marks - p).T).min() > config.REPAIR_BLEMISH_MIN_MARK_DIST_RAW_PX for p in rc]
    )
    big = st[1:, cv2.CC_STAT_AREA] >= config.REPAIR_BLEMISH_MIN_AREA_RAW_PX
    return marks, tie, rc[big & far] if len(rc) else rc


def build_mask(marks, tie, blemishes_a, blemishes_b) -> tuple[np.ndarray, list[tuple]]:
    """The mask and its discs [(kind, row, col, radius)], GEOMED px, 0-based.

    Reseau discs sit at the GEOMA outputs of the tie points whose input is a
    RESLOC mark. A blemish is kept when the other product has one within
    `REPAIR_BLEMISH_MATCH_RAW_PX`, and is carried to GEOMED by interpolating the
    tie points (dropped where it falls outside them)."""
    is_mark = np.abs(tie[:, None, 2:] - marks[None]).sum(-1).min(1) < 0.01
    nominal = np.unique(tie[is_mark, :2], axis=0)
    match = config.REPAIR_BLEMISH_MATCH_RAW_PX
    fixed = np.array(
        [
            p
            for p in blemishes_a
            if len(blemishes_b) and np.hypot(*(blemishes_b - p).T).min() < match
        ]
    ).reshape(-1, 2)
    if len(fixed):
        geo = np.c_[griddata(tie[:, 2:], tie[:, 0], fixed), griddata(tie[:, 2:], tie[:, 1], fixed)]
    else:
        geo = np.zeros((0, 2))
    discs = [("reseau", r - 1, c - 1, config.REPAIR_RESEAU_RADIUS_PX) for r, c in nominal]
    discs += [
        ("blemish", r - 1, c - 1, config.REPAIR_BLEMISH_RADIUS_PX)
        for r, c in geo
        if np.isfinite(r) and np.isfinite(c)
    ]
    mask = np.zeros((SIZE, SIZE), np.uint8)
    for _, r, c, rad in discs:
        cv2.circle(mask, (int(round(c)), int(round(r))), rad, 1, -1)
    return mask.astype(bool), discs


def mask_path(camera: str, directory: Path | None = None) -> Path:
    return Path(directory or config.REPAIR_MASK_DIR) / f"{camera}.npy"


def load_masks(directory: Path | None = None) -> dict[str, np.ndarray]:
    """Both cameras' masks, as the stage wrote them."""
    return {cam: np.load(mask_path(cam, directory)) for cam in CAMERAS}


class RepairMaskStage(WholeFilmStage):
    name = "repair_mask"
    depends_on = ("ingest",)
    table = "repair_mask"
    config_exclude = {
        "REPAIR_MASK_DIR": LOCATION_REASON,
        "SOURCE_FILES_DIR": LOCATION_REASON,
    }

    def __init__(self, source_dir: Path | None = None, out_dir: Path | None = None):
        self.source_dir = Path(source_dir) if source_dir else config.SOURCE_FILES_DIR
        self.out_dir = Path(out_dir) if out_dir else config.REPAIR_MASK_DIR

    def _archives(self, conn: sqlite3.Connection) -> dict[str, str] | None:
        pids = [p for pair in config.REPAIR_MASK_PRODUCTS.values() for p in pair]
        if not db.table_exists(conn, "image_metadata"):
            return None
        marks = ", ".join("?" * len(pids))
        q = f"SELECT product_id, source_archive FROM image_metadata WHERE product_id IN ({marks})"
        found = dict(conn.execute(q, pids).fetchall())
        return found if len(found) == len(pids) else None

    def inputs_digest(self, conn: sqlite3.Connection) -> str | None:
        archives = self._archives(conn)
        if archives is None:
            return None
        text = "\n".join(f"{p}:{a}" for p, a in sorted(archives.items()))
        return hashlib.sha256(text.encode()).hexdigest()

    def pending(self, conn: sqlite3.Connection) -> set[str]:
        if not all(mask_path(c, self.out_dir).exists() for c in CAMERAS):
            return {STAGE_SCOPED}
        return super().pending(conn)

    def run(self, conn: sqlite3.Connection) -> None:
        if not self.pending(conn):
            print("[repair_mask] up to date", flush=True)
            return
        archives = self._archives(conn)
        if archives is None:
            raise RuntimeError("repair_mask: a REPAIR_MASK_PRODUCTS product is not ingested")
        conn.executescript(SCHEMA)
        db.assert_schema(conn, "repair_mask", COLUMNS)
        self.out_dir.mkdir(parents=True, exist_ok=True)
        rows = []
        for instrument, (pid_a, pid_b) in config.REPAIR_MASK_PRODUCTS.items():
            camera = camera_of(instrument)
            marks, tie, blem_a = read_product(self.source_dir / archives[pid_a], pid_a)
            _, _, blem_b = read_product(self.source_dir / archives[pid_b], pid_b)
            mask, discs = build_mask(marks, tie, blem_a, blem_b)
            np.save(mask_path(camera, self.out_dir), mask)
            rows += [(camera, *d) for d in discs]
            kinds = [d[0] for d in discs]
            print(
                f"[repair_mask] {camera}: {kinds.count('reseau')} reseau marks, "
                f"{kinds.count('blemish')} fixed blemishes ({len(blem_a)} and {len(blem_b)} "
                f"repairs in the two products); {int(mask.sum())} px masked",
                flush=True,
            )
        conn.execute("DELETE FROM repair_mask")
        conn.executemany(f"INSERT INTO repair_mask ({COLUMNS}) VALUES (?, ?, ?, ?, ?)", rows)
        db.mark_done(conn, self.name, STAGE_SCOPED)
        db.record_inputs(conn, self.name, self.inputs_digest(conn))
        conn.commit()
