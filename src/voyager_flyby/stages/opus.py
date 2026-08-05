"""Fetch, cache, and load OPUS geometry for ingested products."""

from __future__ import annotations

import json
import os
import sqlite3
import tempfile
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import quote

import requests

from voyager_flyby import config, db, pipeline

STAGE = "opus"
OPUS_API_ROOT = "https://opus.pds-rings.seti.org/opus/api"
REQUEST_TIMEOUT_SECONDS = (10.0, 30.0)

# Verified against the live OPUS metadata API on 2026-08-04. OPUS qualifies
# surface fields with the selected target and ring fields with their category.
GEOMETRY_FIELDS: dict[str, tuple[str, str]] = {
    "phase_angle_deg": (
        "Saturn Surface Geometry Constraints",
        "SURFACEGEOsaturn_phase1",
    ),
    "sub_spacecraft_latitude_deg": (
        "Saturn Surface Geometry Constraints",
        "SURFACEGEOsaturn_subobserverplanetographiclatitude1",
    ),
    "sub_spacecraft_longitude_deg": (
        "Saturn Surface Geometry Constraints",
        "SURFACEGEOsaturn_subobserverIAUlongitude1",
    ),
    "ring_intercept_distance_km": (
        "Ring Geometry Constraints",
        "RINGGEOringcenterdistance1",
    ),
}

RequestGet = Callable[..., Any]


class OpusError(RuntimeError):
    """Raised when OPUS data cannot be fetched, associated, or parsed."""


@dataclass(frozen=True)
class OpusGeometry:
    """The curated geometry values extracted from one full OPUS response."""

    product_id: str
    phase_angle_deg: float | None
    sub_spacecraft_latitude_deg: float | None
    sub_spacecraft_longitude_deg: float | None
    ring_intercept_distance_km: float | None
    opus_json: str


def setup_schema(connection: sqlite3.Connection) -> None:
    """Create the OPUS output table, idempotently."""
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS opus_geometry (
            product_id TEXT PRIMARY KEY,
            phase_angle_deg REAL,
            sub_spacecraft_latitude_deg REAL,
            sub_spacecraft_longitude_deg REAL,
            ring_intercept_distance_km REAL,
            opus_json TEXT NOT NULL
        )
        """
    )
    connection.commit()


def eligible_product_ids(connection: sqlite3.Connection) -> tuple[str, ...]:
    """Return every ingested product ID in deterministic order."""
    try:
        rows = connection.execute(
            "SELECT product_id FROM image_metadata ORDER BY product_id"
        )
    except sqlite3.OperationalError as exc:
        if "no such table" not in str(exc).lower():
            raise
        raise OpusError("cannot run OPUS before ingest creates image_metadata") from exc
    return tuple(str(row["product_id"]) for row in rows)


def cache_path(product_id: str, external_dir: str | Path | None = None) -> Path:
    """Return the durable raw-response path for ``product_id``."""
    _validate_product_id(product_id)
    root = Path(config.EXTERNAL_DIR if external_dir is None else external_dir)
    return root / "opus" / f"{product_id}.json"


def fetch(
    product_id: str,
    *,
    external_dir: str | Path | None = None,
    request_get: RequestGet | None = None,
    timeout: tuple[float, float] = REQUEST_TIMEOUT_SECONDS,
    api_root: str = OPUS_API_ROOT,
) -> Path:
    """Fetch and cache one full OPUS metadata response.

    OPUS indexes the underlying observation as a raw PDS product rather than as
    the GEOMED derivative ingested by this pipeline. The first request resolves
    that observation to an OPUS ID; the second retrieves its complete metadata.
    Existing cache files are deliberately left untouched.
    """
    path = cache_path(product_id, external_dir)
    if path.is_file():
        return path

    get = requests.get if request_get is None else request_get
    observation_id = _observation_product_id(product_id)
    search_url = f"{api_root.rstrip('/')}/data.json"
    search = _request_json(
        get,
        search_url,
        product_id,
        timeout,
        params={
            "productid": observation_id,
            "qtype-productid": "begins",
            "cols": "opusid,productid",
            "limit": 10,
        },
    )
    opus_id = _opus_id_from_search(search, product_id)

    metadata_url = f"{api_root.rstrip('/')}/metadata/{quote(opus_id, safe='')}.json"
    metadata = _request_json(get, metadata_url, product_id, timeout)
    geometry = parse_response(metadata, product_id)
    _atomic_write_json(path, json.loads(geometry.opus_json))
    return path


def parse_response(
    response: str | bytes | bytearray | Mapping[str, Any], product_id: str
) -> OpusGeometry:
    """Validate and extract curated values from a full OPUS response."""
    payload = _json_object(response, product_id)
    _validate_association(payload, product_id)

    values = {
        column: _optional_float(payload, category, field, product_id)
        for column, (category, field) in GEOMETRY_FIELDS.items()
    }
    return OpusGeometry(
        product_id=product_id,
        phase_angle_deg=values["phase_angle_deg"],
        sub_spacecraft_latitude_deg=values["sub_spacecraft_latitude_deg"],
        sub_spacecraft_longitude_deg=values["sub_spacecraft_longitude_deg"],
        ring_intercept_distance_km=values["ring_intercept_distance_km"],
        opus_json=json.dumps(payload, sort_keys=True, separators=(",", ":")),
    )


def parse_and_load(
    product_id: str,
    *,
    connection: sqlite3.Connection,
    external_dir: str | Path | None = None,
) -> OpusGeometry:
    """Parse one cached response and atomically upsert output plus state."""
    path = cache_path(product_id, external_dir)
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise OpusError(
            f"cannot read OPUS cache for {product_id} at {path}: {exc}"
        ) from exc
    geometry = parse_response(raw, product_id)

    with connection:
        connection.execute(
            """
            INSERT INTO opus_geometry (
                product_id,
                phase_angle_deg,
                sub_spacecraft_latitude_deg,
                sub_spacecraft_longitude_deg,
                ring_intercept_distance_km,
                opus_json
            ) VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(product_id) DO UPDATE SET
                phase_angle_deg = excluded.phase_angle_deg,
                sub_spacecraft_latitude_deg = excluded.sub_spacecraft_latitude_deg,
                sub_spacecraft_longitude_deg = excluded.sub_spacecraft_longitude_deg,
                ring_intercept_distance_km = excluded.ring_intercept_distance_km,
                opus_json = excluded.opus_json
            """,
            (
                geometry.product_id,
                geometry.phase_angle_deg,
                geometry.sub_spacecraft_latitude_deg,
                geometry.sub_spacecraft_longitude_deg,
                geometry.ring_intercept_distance_km,
                geometry.opus_json,
            ),
        )
        db.record_completion(connection, STAGE, product_id)
    return geometry


def run(
    *,
    external_dir: str | Path | None = None,
    connection: sqlite3.Connection | None = None,
    db_path: str | Path | None = None,
    request_get: RequestGet | None = None,
    timeout: tuple[float, float] = REQUEST_TIMEOUT_SECONDS,
    api_root: str = OPUS_API_ROOT,
) -> tuple[str, ...]:
    """Fetch and load every pending ingested product, serially."""
    owns_connection = connection is None
    if connection is None:
        connection = db.connect(db_path)
    try:
        setup_schema(connection)
        eligible = eligible_product_ids(connection)
        pending = pipeline.pending_inputs(
            connection,
            STAGE,
            eligible,
            artifact_exists=lambda product_id: cache_path(
                product_id, external_dir
            ).is_file(),
        )
        for product_id in pending:
            fetch(
                product_id,
                external_dir=external_dir,
                request_get=request_get,
                timeout=timeout,
                api_root=api_root,
            )
            parse_and_load(
                product_id,
                connection=connection,
                external_dir=external_dir,
            )
        return pending
    finally:
        if owns_connection:
            connection.close()


def _validate_product_id(product_id: str) -> None:
    if not product_id or PurePosixPath(product_id).name != product_id:
        raise OpusError(f"unsafe product_id for OPUS cache filename: {product_id!r}")


def _observation_product_id(product_id: str) -> str:
    _validate_product_id(product_id)
    suffix = "_GEOMED"
    if not product_id.upper().endswith(suffix):
        raise OpusError(
            f"cannot associate non-GEOMED product {product_id!r} "
            "with an OPUS observation"
        )
    return product_id[: -len(suffix)]


def _request_json(
    get: RequestGet,
    url: str,
    product_id: str,
    timeout: tuple[float, float],
    *,
    params: Mapping[str, Any] | None = None,
) -> Mapping[str, Any]:
    try:
        response = get(url, params=params, timeout=timeout)
        response.raise_for_status()
    except requests.RequestException as exc:
        raise OpusError(
            f"OPUS request failed for {product_id} at {url}: {exc}"
        ) from exc
    try:
        payload = response.json()
    except (requests.JSONDecodeError, ValueError) as exc:
        raise OpusError(
            f"OPUS returned malformed JSON for {product_id} at {url}: {exc}"
        ) from exc
    if not isinstance(payload, Mapping):
        raise OpusError(
            f"OPUS returned {type(payload).__name__}, not an object, "
            f"for {product_id} at {url}"
        )
    return payload


def _opus_id_from_search(search: Mapping[str, Any], product_id: str) -> str:
    page = search.get("page")
    if not isinstance(page, list):
        raise OpusError(f"OPUS search response for {product_id} has no result page")
    matches: list[str] = []
    for row in page:
        if not isinstance(row, list) or len(row) < 2:
            raise OpusError(
                f"OPUS search response for {product_id} has a malformed row"
            )
        opus_id, returned_product = row[:2]
        if (
            isinstance(opus_id, str)
            and isinstance(returned_product, str)
            and _associated_product(returned_product, product_id)
        ):
            matches.append(opus_id)
    if len(matches) != 1:
        raise OpusError(
            f"OPUS search for {product_id} produced {len(matches)} associated "
            "observations; expected exactly one"
        )
    return matches[0]


def _json_object(
    response: str | bytes | bytearray | Mapping[str, Any], product_id: str
) -> dict[str, Any]:
    if isinstance(response, Mapping):
        return dict(response)
    try:
        decoded = json.loads(response)
    except (json.JSONDecodeError, UnicodeDecodeError, TypeError) as exc:
        raise OpusError(f"malformed cached OPUS JSON for {product_id}: {exc}") from exc
    if not isinstance(decoded, dict):
        raise OpusError(f"cached OPUS response for {product_id} is not an object")
    return decoded


def _validate_association(payload: Mapping[str, Any], product_id: str) -> None:
    category = payload.get("PDS Constraints")
    if not isinstance(category, Mapping):
        raise OpusError(f"OPUS response for {product_id} lacks PDS Constraints")
    returned_product = category.get("productid")
    if not isinstance(returned_product, str) or not _associated_product(
        returned_product, product_id
    ):
        raise OpusError(
            f"OPUS response product {returned_product!r} is not associated "
            f"with requested product {product_id!r}"
        )


def _associated_product(returned_product: str, product_id: str) -> bool:
    requested_observation = _observation_product_id(product_id).upper()
    filename = returned_product.replace("\\", "/").rsplit("/", 1)[-1]
    stem = filename.rsplit(".", 1)[0].upper()
    return stem == requested_observation or stem.startswith(f"{requested_observation}_")


def _optional_float(
    payload: Mapping[str, Any],
    category_name: str,
    field_name: str,
    product_id: str,
) -> float | None:
    category = payload.get(category_name)
    if category is None:
        return None
    if not isinstance(category, Mapping):
        raise OpusError(
            f"OPUS category {category_name!r} for {product_id} is not an object"
        )
    value = category.get(field_name)
    if value is None:
        return None
    if isinstance(value, bool):
        raise OpusError(f"OPUS field {field_name!r} for {product_id} is not numeric")
    try:
        return float(value)
    except (TypeError, ValueError) as exc:
        raise OpusError(
            f"OPUS field {field_name!r} for {product_id} is not numeric: {value!r}"
        ) from exc


def _atomic_write_json(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            prefix=f".{path.name}.",
            suffix=".tmp",
            dir=path.parent,
            delete=False,
        ) as output:
            temporary_path = Path(output.name)
            json.dump(payload, output, sort_keys=True, separators=(",", ":"))
            output.write("\n")
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary_path, path)
        temporary_path = None
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


__all__ = [
    "GEOMETRY_FIELDS",
    "OPUS_API_ROOT",
    "OpusError",
    "OpusGeometry",
    "cache_path",
    "eligible_product_ids",
    "fetch",
    "parse_and_load",
    "parse_response",
    "run",
    "setup_schema",
]
