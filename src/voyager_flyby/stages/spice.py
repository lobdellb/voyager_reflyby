"""SPICE geometry stage: kernel capture + per-image geometry.

Fetch: NAIF kernels (~40 MB) are downloaded to data/external/spice/ once. The
fetch is skipped when a file exists, and a missing file overrides a "done"
pipeline_state row -- the same rule opus and horizons follow for their raw
responses. Every kernel gets a spice_kernels row (size, sha256, fetched_at) so
a result is traceable to the exact inputs that produced it; kernels are
versioned files that can be superseded upstream.

Compute: for every is_used image, the camera C-matrix (ckgp) plus Saturn's
state vector (spkezr) yield where Saturn falls in the frame, how big it is,
which way the Sun is, how the rings are tilted and rolled, and where we're
heading. Curated columns land in spice_geometry alongside the raw C-matrix and
state vectors, so adding a derived field later never means re-running against
kernels.

Two things worth knowing before editing this module (turns/3/about_spice.md):

  * The C-kernel ids are -31001/-31002. The *instrument* kernels use
    -31101/-31102 and will not work with ckgp.
  * The C-kernel holds discrete records sampled at shutter close, with no
    interpolation. SPICE_CK_TOLERANCE_SEC is deliberately wide (800 s) so
    nothing is discarded; pointing_dt_s records how stale the record actually
    was, and downstream filters on that (KI-7). Evaluating at mid-exposure
    instead of shutter close changes predictions by ~0.0004 px and risks
    snapping to a neighbouring image's record -- don't.
"""

import hashlib
import json
import sqlite3
import time
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import requests
import spiceypy as sp

from voyager_flyby import config, db, spice_geom
from voyager_flyby.pipeline import LOCATION_REASON, Stage

CONNECT_RETRIES = 5  # transient connection failures only; HTTP errors fail hard
COMMIT_EVERY = 200

SCHEMA_GEOMETRY = """
CREATE TABLE IF NOT EXISTS spice_geometry (
  product_id             TEXT PRIMARY KEY,
  has_pointing           INTEGER NOT NULL,
  pointing_dt_s          REAL,
  saturn_col             REAL,
  saturn_row             REAL,
  saturn_eq_radius_px    REAL,
  saturn_polar_radius_px REAL,
  distance_km            REAL,
  speed_km_s             REAL,
  phase_angle_deg        REAL,
  sub_sc_lat_deg         REAL,
  sub_sc_lon_deg         REAL,
  ring_opening_deg       REAL,
  solar_ring_opening_deg REAL,
  ring_pos_angle_deg     REAL,
  pole_pos_angle_deg     REAL,
  sun_pos_angle_deg      REAL,
  velocity_col           REAL,
  velocity_row           REAL,
  boresight_ra_deg       REAL,
  boresight_dec_deg      REAL,
  plate_scale_deg_px     REAL,
  cmatrix_json           TEXT,
  state_json             TEXT
)
"""

SCHEMA_KERNELS = """
CREATE TABLE IF NOT EXISTS spice_kernels (
  filename    TEXT PRIMARY KEY,
  url         TEXT NOT NULL,
  bytes       INTEGER NOT NULL,
  sha256      TEXT NOT NULL,
  fetched_at  TIMESTAMP NOT NULL
)
"""

COLUMNS = (
    "product_id, has_pointing, pointing_dt_s, saturn_col, saturn_row, "
    "saturn_eq_radius_px, saturn_polar_radius_px, distance_km, speed_km_s, "
    "phase_angle_deg, sub_sc_lat_deg, sub_sc_lon_deg, ring_opening_deg, "
    "solar_ring_opening_deg, ring_pos_angle_deg, pole_pos_angle_deg, "
    "sun_pos_angle_deg, velocity_col, velocity_row, boresight_ra_deg, "
    "boresight_dec_deg, plate_scale_deg_px, cmatrix_json, state_json"
)

# furnsh is process-global; guard against reloading on repeated run() calls
# within one process (e.g. `inv run-all`).
_FURNISHED: set[str] = set()


def kernel_url(rel_path: str) -> str:
    return f"{config.SPICE_NAIF_BASE}/{rel_path}"


def kernel_path(rel_path: str, base: Path | None = None) -> Path:
    return (base or config.SPICE_DIR) / Path(rel_path).name


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _pixel_or_nan(cmat, vec, scale) -> tuple[float, float]:
    px = spice_geom.project_to_pixel(cmat, vec, scale)
    return (float("nan"), float("nan")) if px is None else px


def compute_geometry(
    cmat,
    et: float,
    plate_scale: float,
    saturn_radii_km: tuple[float, float, float],
) -> dict:
    """All derived geometry for one image, given its pointing and epoch.

    Split out from the stage loop so it can be exercised directly against
    known epochs in the integration tests.
    """
    eq_km, _, polar_km = saturn_radii_km
    cmat = np.asarray(cmat, dtype=float)

    state, _ = sp.spkezr(
        str(config.SPICE_TARGET_ID),
        et,
        config.SPICE_REF_FRAME,
        config.SPICE_ABCORR,
        str(config.SPICE_SC_ID),
    )
    pos = np.asarray(state[:3], dtype=float)  # Saturn as seen from the spacecraft
    vel = np.asarray(state[3:], dtype=float)  # Saturn's motion relative to us
    distance = float(np.linalg.norm(pos))

    rot = np.asarray(sp.pxform(config.SPICE_SATURN_FRAME, config.SPICE_REF_FRAME, et), dtype=float)
    pole = np.ascontiguousarray(rot[:, 2])

    sun_from_saturn = np.asarray(
        sp.spkpos(
            str(config.SPICE_SUN_ID),
            et,
            config.SPICE_REF_FRAME,
            config.SPICE_ABCORR,
            str(config.SPICE_TARGET_ID),
        )[0],
        dtype=float,
    )
    sun_from_sc = np.asarray(
        sp.spkpos(
            str(config.SPICE_SUN_ID),
            et,
            config.SPICE_REF_FRAME,
            config.SPICE_ABCORR,
            str(config.SPICE_SC_ID),
        )[0],
        dtype=float,
    )

    col, row = _pixel_or_nan(cmat, pos, plate_scale)
    eq_radius_px = spice_geom.angular_radius_px(eq_km, distance, plate_scale)
    sub_lat = float(np.degrees(np.arcsin(np.dot(-pos / distance, pole))))
    # sub-spacecraft longitude: the sub-point expressed in Saturn body coordinates
    sub_body = rot.T @ (-pos)
    sub_lon = float(np.degrees(np.arctan2(sub_body[1], sub_body[0])) % 360.0)

    # Position angles are measured with a short arm that scales with range, so it
    # always subtends the same small angle (~0.006 deg) regardless of how large
    # Saturn appears. A fixed-length arm (e.g. one Saturn radius) would subtend
    # tens of degrees near closest approach, where the arctan projection is no
    # longer locally linear -- that made ring_pos_angle and pole_pos_angle drift
    # up to 3 deg from their exact 90 deg separation on the biggest frames.
    arm_km = distance * 1.0e-4

    def _pa(direction) -> float:
        direction = np.asarray(direction, dtype=float)
        direction = direction / np.linalg.norm(direction)
        tip_col, tip_row = _pixel_or_nan(cmat, pos + arm_km * direction, plate_scale)
        return spice_geom.position_angle(col, row, tip_col, tip_row)

    ring_major = np.cross(pole, pos)
    boresight = cmat.T @ np.array([0.0, 0.0, 1.0])
    # the spacecraft's own heading is the negative of Saturn's relative motion
    vel_col, vel_row = _heading_pixel(cmat, -vel, distance, plate_scale)

    return {
        "saturn_col": col,
        "saturn_row": row,
        "saturn_eq_radius_px": eq_radius_px,
        "saturn_polar_radius_px": spice_geom.projected_polar_radius_px(
            eq_radius_px, eq_km, polar_km, sub_lat
        ),
        "distance_km": distance,
        "speed_km_s": float(np.linalg.norm(vel)),
        "phase_angle_deg": spice_geom.angle_between(sun_from_saturn, -pos),
        "sub_sc_lat_deg": sub_lat,
        "sub_sc_lon_deg": sub_lon,
        # positive = observer north of the ring plane
        "ring_opening_deg": 90.0 - spice_geom.angle_between(pole, -pos),
        "solar_ring_opening_deg": 90.0 - spice_geom.angle_between(pole, sun_from_saturn),
        "ring_pos_angle_deg": _pa(ring_major),
        "pole_pos_angle_deg": _pa(pole),
        "sun_pos_angle_deg": _pa(sun_from_sc - pos),
        "velocity_col": vel_col,
        "velocity_row": vel_row,
        "boresight_ra_deg": float(np.degrees(np.arctan2(boresight[1], boresight[0])) % 360.0),
        "boresight_dec_deg": float(np.degrees(np.arcsin(boresight[2]))),
        "plate_scale_deg_px": plate_scale,
        "cmatrix_json": json.dumps([round(v, 12) for v in cmat.ravel().tolist()]),
        "state_json": json.dumps(
            {
                "saturn_pos_km": pos.tolist(),
                "saturn_vel_km_s": vel.tolist(),
                "sun_from_saturn_km": sun_from_saturn.tolist(),
                "sun_from_sc_km": sun_from_sc.tolist(),
                "saturn_pole_j2000": pole.tolist(),
            }
        ),
    }


def _heading_pixel(cmat, direction, distance, plate_scale) -> tuple[float, float]:
    """Pixel a direction from the spacecraft points at, projected out to ~Saturn's range.

    The flight direction usually falls outside the frame -- the camera pointed at
    Saturn, not along the track -- which is expected, not an error.
    """
    direction = np.asarray(direction, dtype=float)
    direction = direction / np.linalg.norm(direction)
    return _pixel_or_nan(cmat, direction * distance, plate_scale)


def coverage_summary(conn: sqlite3.Connection) -> str:
    """Human-readable pointing coverage. Shared by the stage, `inv status`, the notebook."""
    tables = {r["name"] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if "spice_geometry" not in tables:
        return "spice pointing coverage: (spice_geometry does not exist yet)"
    total = conn.execute("SELECT COUNT(*) FROM image_metadata WHERE is_used = 1").fetchone()[0]
    rows = conn.execute("SELECT COUNT(*) FROM spice_geometry").fetchone()[0]
    if total == 0:
        return "spice pointing coverage: no is_used images"

    def n(where: str) -> int:
        return conn.execute(f"SELECT COUNT(*) FROM spice_geometry WHERE {where}").fetchone()[0]

    fresh = n(f"has_pointing = 1 AND ABS(pointing_dt_s) <= {config.SPICE_FRESH_SEC}")
    near = n(
        f"has_pointing = 1 AND ABS(pointing_dt_s) > {config.SPICE_FRESH_SEC}"
        f" AND ABS(pointing_dt_s) <= {config.SPICE_NEAR_SEC}"
    )
    far = n(f"has_pointing = 1 AND ABS(pointing_dt_s) > {config.SPICE_NEAR_SEC}")
    none = n("has_pointing = 0")

    def pct(x: int) -> str:
        return f"{x:6d} ({100.0 * x / total:5.1f}%)"

    return "\n".join(
        [
            f"spice pointing coverage: {rows} rows for {total} is_used images",
            f"  |dt| <= {config.SPICE_FRESH_SEC:g}s : {pct(fresh)}   fresh (own shutter close)",
            f"  |dt| <= {config.SPICE_NEAR_SEC:g}s : {pct(near)}   near",
            f"  |dt| >  {config.SPICE_NEAR_SEC:g}s : {pct(far)}   borrowed from a "
            "neighbouring observation (KI-7)",
            f"  no pointing   : {pct(none)}",
        ]
    )


class SpiceStage(Stage):
    name = "spice"
    depends_on = ("ingest", "qc")
    table = "spice_geometry"
    config_exclude = {
        "SPICE_DIR": LOCATION_REASON,
        # Where missing kernels are downloaded from. Which kernels are used is
        # SPICE_KERNELS (fingerprinted), and each file's sha256 is recorded in
        # spice_kernels.
        "SPICE_NAIF_BASE": "download mirror for missing kernels; SPICE_KERNELS names the files",
    }

    def __init__(self, spice_dir: Path | None = None):
        self.spice_dir = Path(spice_dir) if spice_dir else config.SPICE_DIR

    def kernel_files(self) -> list[Path]:
        return [kernel_path(rel, self.spice_dir) for rel in config.SPICE_KERNELS]

    def run(self, conn: sqlite3.Connection) -> None:
        conn.execute(SCHEMA_GEOMETRY)
        conn.execute(SCHEMA_KERNELS)
        conn.commit()

        self.fetch_kernels(conn)
        self.furnish()

        ticks_per_sec = _ticks_per_second()
        tol_ticks = config.SPICE_CK_TOLERANCE_SEC * ticks_per_sec
        radii = tuple(sp.bodvrd("SATURN", "RADII", 3)[1])

        done = db.done_ids(conn, self.name)
        rows = conn.execute(
            """
            SELECT product_id, image_time, instrument_name, pvl_json
            FROM image_metadata WHERE is_used = 1 ORDER BY image_time
            """
        ).fetchall()
        pending = [r for r in rows if r["product_id"] not in done]
        print(f"[spice] {len(pending)} pending of {len(rows)} is_used images")

        for i, row in enumerate(pending):
            self._process(conn, row, tol_ticks, radii)
            if (i + 1) % COMMIT_EVERY == 0:
                conn.commit()
                print(f"[spice] {i + 1}/{len(pending)} done")
        conn.commit()
        print(coverage_summary(conn))

    def _process(self, conn, row, tol_ticks: float, radii) -> None:
        product_id = row["product_id"]
        instrument = row["instrument_name"]
        ck_id = config.SPICE_CK_ID.get(instrument)
        if ck_id is None:
            raise ValueError(f"{product_id}: no C-kernel id for instrument {instrument!r}")

        image_time = row["image_time"]
        et = sp.utc2et(image_time.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%f"))
        sclk = sp.sce2c(config.SPICE_SC_ID, et)

        try:
            cmat, clkout = sp.ckgp(ck_id, sclk, tol_ticks, config.SPICE_REF_FRAME)
        except sp.utils.exceptions.SpiceyError:
            self._write(conn, product_id, {"has_pointing": 0, "pointing_dt_s": None})
            return

        plate_scale = json.loads(row["pvl_json"])["IMAGE"]["HORIZONTAL_PIXEL_FOV"]
        fields = compute_geometry(cmat, et, plate_scale, radii)
        # signed: negative means the record precedes the image
        fields["pointing_dt_s"] = float(sp.sct2e(config.SPICE_SC_ID, clkout) - et)
        fields["has_pointing"] = 1
        self._write(conn, product_id, fields)

    def _write(self, conn: sqlite3.Connection, product_id: str, fields: dict) -> None:
        names = COLUMNS.split(", ")
        values = [product_id] + [_clean(fields.get(n)) for n in names[1:]]
        conn.execute(
            f"INSERT OR REPLACE INTO spice_geometry ({COLUMNS}) "
            f"VALUES ({', '.join('?' * len(names))})",
            values,
        )
        db.mark_done(conn, self.name, product_id)

    def fetch_kernels(self, conn: sqlite3.Connection) -> None:
        self.spice_dir.mkdir(parents=True, exist_ok=True)
        session = requests.Session()
        for rel in config.SPICE_KERNELS:
            path = kernel_path(rel, self.spice_dir)
            url = kernel_url(rel)
            if not path.exists():
                print(f"[spice] fetching {path.name}")
                self._download(session, url, path)
            digest = _sha256(path)
            prior = conn.execute(
                "SELECT sha256 FROM spice_kernels WHERE filename = ?", (path.name,)
            ).fetchone()
            if prior is not None and prior["sha256"] != digest:
                # Kernels are versioned files and NAIF can supersede them. Config
                # changes never auto-dirty a stage here, so say so and let the
                # operator decide (`inv mark-dirty spice`).
                print(
                    f"[spice] WARNING: {path.name} changed on disk since it was recorded "
                    f"({prior['sha256'][:12]} -> {digest[:12]}). Existing spice_geometry rows "
                    "were computed with the old kernel; `inv mark-dirty spice` to recompute."
                )
            conn.execute(
                "INSERT OR REPLACE INTO spice_kernels "
                "(filename, url, bytes, sha256, fetched_at) VALUES (?, ?, ?, ?, ?)",
                (path.name, url, path.stat().st_size, digest, datetime.now(UTC)),
            )
        conn.commit()

    def _download(self, session: requests.Session, url: str, path: Path) -> None:
        for attempt in range(CONNECT_RETRIES):
            try:
                resp = session.get(url, timeout=300, stream=True)
                break
            except (requests.ConnectionError, requests.Timeout) as exc:
                if attempt == CONNECT_RETRIES - 1:
                    raise
                wait = 2 ** (attempt + 1)
                print(f"[spice] {path.name}: {exc.__class__.__name__}, retrying in {wait}s")
                time.sleep(wait)
        resp.raise_for_status()
        tmp = path.with_suffix(path.suffix + ".tmp")
        with open(tmp, "wb") as f:
            for chunk in resp.iter_content(1 << 20):
                f.write(chunk)
        tmp.rename(path)

    def furnish(self) -> None:
        for path in self.kernel_files():
            key = str(path)
            if key not in _FURNISHED:
                sp.furnsh(key)
                _FURNISHED.add(key)

    def missing_kernels(self) -> list[Path]:
        return [p for p in self.kernel_files() if not p.exists()]


def _ticks_per_second() -> float:
    """Spacecraft clock ticks per second, derived rather than hardcoded."""
    et = sp.utc2et("1980-11-10T00:00:00.000000")
    return sp.sce2c(config.SPICE_SC_ID, et + 1.0) - sp.sce2c(config.SPICE_SC_ID, et)


def _clean(value):
    """NaN is not meaningful in the DB; store NULL instead."""
    if isinstance(value, float) and np.isnan(value):
        return None
    return value
