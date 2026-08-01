"""OPUS geometry stage: fetch + parse-and-load."""

from __future__ import annotations

import json
import logging
import sqlite3
from pathlib import Path
from typing import Any

import requests

from voyager_flyby import config, db
from voyager_flyby.pipeline import register_stage

logger = logging.getLogger(__name__)

STAGE = "opus"

# Field map verified against OPUS API responses for VGISS products.
# Full response is stored in opus_json so remapping is cheap.
OPUS_FIELD_MAP = {
    "phase_angle_deg": ("phase1", "phase_angle1"),
    "sub_spacecraft_latitude_deg": (
        "sub_observer_planetographic_latitude1",
        "subobserver_planetographic_latitude1",
    ),
    "sub_spacecraft_longitude_deg": (
        "sub_observer_iau_longitude1",
        "subobserver_iau_longitude1",
    ),
    "ring_intercept_distance_km": (
        "ring_center_distance",
        "ring_intercept_radius1",
    ),
}


def _opus_json_path(product_id: str, external_dir: Path) -> Path:
    return external_dir / "opus" / f"{product_id}.json"


def _first_present(data: dict[str, Any], keys: tuple[str, ...]) -> Any:
    for k in keys:
        if k in data and data[k] is not None:
            return data[k]
    return None


def _as_float(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, (list, tuple)):
        if not value:
            return None
        value = value[0]
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def parse_opus_payload(payload: dict[str, Any] | list[Any]) -> dict[str, Any]:
    """Extract curated columns from an OPUS API JSON payload.

    Accepts either a raw dict of fields, or a typical OPUS wrapper with
    ``data`` / ``page`` structures. Also accepts a list of field dicts.
    """
    data = _unwrap_opus(payload)
    out: dict[str, Any] = {}
    for col, keys in OPUS_FIELD_MAP.items():
        out[col] = _as_float(_first_present(data, keys))
    return out


def _unwrap_opus(payload: dict[str, Any] | list[Any]) -> dict[str, Any]:
    if isinstance(payload, list):
        if not payload:
            return {}
        first = payload[0]
        return first if isinstance(first, dict) else {}
    if not isinstance(payload, dict):
        return {}
    # Common shapes
    if "phase1" in payload or "ring_center_distance" in payload:
        return payload
    data = payload.get("data")
    if isinstance(data, list) and data:
        item = data[0]
        if isinstance(item, dict):
            # sometimes {product_id: {fields}}
            if len(item) == 1:
                inner = next(iter(item.values()))
                if isinstance(inner, dict):
                    return inner
            return item
    if isinstance(data, dict):
        # {product_id: {fields}} or flat fields
        for v in data.values():
            if isinstance(v, dict):
                return v
        return data
    return payload


def fetch_opus_json(
    product_id: str,
    *,
    session: requests.Session | None = None,
    base_url: str = config.OPUS_API_BASE,
) -> dict[str, Any]:
    """Fetch OPUS metadata for one product.

    Uses the data.json endpoint with opusid derived from the product id.
    Voyager ISS OPUS ids look like ``vg-iss-1-s-c3473306`` (approximate);
    we query by filename / product first.
    """
    sess = session or requests.Session()
    # Query by productid / primaryfilespec style identifiers
    stem = product_id.removesuffix(".IMG").removesuffix(".img")
    url = f"{base_url}/data.json"
    params = {
        "productid": stem,
        "cols": (
            "phase1,"
            "sub_observer_planetographic_latitude1,"
            "sub_observer_iau_longitude1,"
            "ring_center_distance"
        ),
    }
    resp = sess.get(url, params=params, timeout=60)
    if resp.status_code != 200:
        # Fallback: search by filename fragment
        params = {
            "qtype-primaryfilespec": "contains",
            "primaryfilespec": stem,
            "cols": params["cols"],
        }
        resp = sess.get(url, params=params, timeout=60)
    resp.raise_for_status()
    return resp.json()


def load_opus_file(path: Path) -> dict[str, Any]:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


@register_stage(STAGE, depends_on=("ingest",))
def run(
    conn: sqlite3.Connection,
    *,
    external_dir: Path | None = None,
    fetch: bool = True,
    session: requests.Session | None = None,
) -> dict:
    db.ensure_schema(conn)
    ext = Path(external_dir) if external_dir else config.EXTERNAL_DIR
    opus_dir = ext / "opus"
    opus_dir.mkdir(parents=True, exist_ok=True)

    done = db.completed_product_ids(conn, STAGE)
    rows = conn.execute("SELECT product_id FROM image_metadata").fetchall()
    n_fetch = 0
    n_load = 0
    sess = session or requests.Session()

    for row in rows:
        pid = row["product_id"]
        if pid in done:
            continue
        path = _opus_json_path(pid, ext)
        if not path.is_file():
            if not fetch:
                logger.warning("missing OPUS JSON for %s and fetch=False; skip", pid)
                continue
            payload = fetch_opus_json(pid, session=sess)
            path.write_text(json.dumps(payload), encoding="utf-8")
            n_fetch += 1
        else:
            payload = load_opus_file(path)

        fields = parse_opus_payload(payload)
        conn.execute(
            """
            INSERT INTO opus_geometry (
                product_id, phase_angle_deg, sub_spacecraft_latitude_deg,
                sub_spacecraft_longitude_deg, ring_intercept_distance_km, opus_json
            ) VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(product_id) DO UPDATE SET
                phase_angle_deg = excluded.phase_angle_deg,
                sub_spacecraft_latitude_deg = excluded.sub_spacecraft_latitude_deg,
                sub_spacecraft_longitude_deg = excluded.sub_spacecraft_longitude_deg,
                ring_intercept_distance_km = excluded.ring_intercept_distance_km,
                opus_json = excluded.opus_json
            """,
            (
                pid,
                fields["phase_angle_deg"],
                fields["sub_spacecraft_latitude_deg"],
                fields["sub_spacecraft_longitude_deg"],
                fields["ring_intercept_distance_km"],
                json.dumps(payload),
            ),
        )
        db.mark_completed(conn, STAGE, pid)
        n_load += 1

    conn.commit()
    logger.info("opus fetch=%d load=%d", n_fetch, n_load)
    return {"fetched": n_fetch, "loaded": n_load}
