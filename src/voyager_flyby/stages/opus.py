"""Fetch, cache, and load OPUS geometry for every ingested product."""

from __future__ import annotations

import json
import os
import sqlite3
import tempfile
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import requests

from voyager_flyby import config
from voyager_flyby.db import mark_complete, transaction
from voyager_flyby.pipeline import BaseStage

OPUS_GEOMETRY_SCHEMA = """
CREATE TABLE IF NOT EXISTS opus_geometry (
  product_id                          TEXT PRIMARY KEY,
  phase_angle_deg                     REAL,
  sub_spacecraft_latitude_deg        REAL,
  sub_spacecraft_longitude_deg       REAL,
  ring_intercept_distance_km         REAL,
  opus_json                           TEXT NOT NULL
)
"""

OPUS_SEARCH_URL = "https://opus.pds-rings.seti.org/opus/api/data.json"
OPUS_METADATA_URL = "https://opus.pds-rings.seti.org/opus/api/metadata/{opus_id}.json"
OPUS_REQUEST_TIMEOUT = (5.0, 30.0)

_SATURN_CATEGORY = "Saturn Surface Geometry Constraints"
_RING_CATEGORY = "Ring Geometry Constraints"
_FIELD_LOCATIONS = {
    "phase_angle_deg": (_SATURN_CATEGORY, "SURFACEGEOsaturn_phase1"),
    "sub_spacecraft_latitude_deg": (
        _SATURN_CATEGORY,
        "SURFACEGEOsaturn_subobserverplanetographiclatitude1",
    ),
    "sub_spacecraft_longitude_deg": (
        _SATURN_CATEGORY,
        "SURFACEGEOsaturn_subobserverIAUlongitude1",
    ),
    "ring_intercept_distance_km": (
        _RING_CATEGORY,
        "RINGGEOringcenterdistance1",
    ),
}

type HttpGet = Callable[..., requests.Response]


class OpusError(RuntimeError):
    """Base error for OPUS fetch and response failures."""


class OpusFetchError(OpusError):
    """Raised when OPUS cannot be reached or returns an HTTP failure."""


class OpusResponseError(OpusError):
    """Raised when an OPUS response is empty or structurally invalid."""


@dataclass(frozen=True, slots=True)
class OpusGeometry:
    """Curated values parsed from one complete OPUS metadata response."""

    phase_angle_deg: float | None
    sub_spacecraft_latitude_deg: float | None
    sub_spacecraft_longitude_deg: float | None
    ring_intercept_distance_km: float | None


class OpusStage(BaseStage):
    """Per-product OPUS metadata stage with raw-file resumability."""

    name = "opus"
    depends_on = ("ingest",)
    stage_scoped = False

    def __init__(
        self,
        *,
        external_dir: Path | None = None,
        http_get: HttpGet = requests.get,
        request_timeout: tuple[float, float] = OPUS_REQUEST_TIMEOUT,
    ) -> None:
        base_dir = config.EXTERNAL_DIR if external_dir is None else external_dir
        self.raw_dir = base_dir / "opus"
        self.http_get = http_get
        self.request_timeout = request_timeout

    def setup(self, connection: sqlite3.Connection) -> None:
        """Create the OPUS geometry table."""
        connection.execute(OPUS_GEOMETRY_SCHEMA)

    def input_product_ids(self, connection: sqlite3.Connection) -> Iterable[str]:
        """Return every ingested metadata product, regardless of QC state."""
        rows = connection.execute(
            "SELECT product_id FROM image_metadata ORDER BY product_id"
        )
        return (row["product_id"] for row in rows)

    def artifact_is_present(
        self, connection: sqlite3.Connection, product_id: str
    ) -> bool:
        """A completion is valid only while its raw OPUS response remains."""
        del connection
        return self.raw_path(product_id).is_file()

    def process(
        self, connection: sqlite3.Connection, product_ids: Sequence[str]
    ) -> None:
        """Fetch missing raw responses, parse them, and load rows serially."""
        self.raw_dir.mkdir(parents=True, exist_ok=True)
        for product_id in product_ids:
            path = self.raw_path(product_id)
            if not path.is_file():
                payload = self._fetch_complete_metadata(product_id)
                _write_json_atomic(path, payload)
            payload = _read_json(path, product_id)
            geometry = parse_opus_metadata(payload)
            with transaction(connection):
                _upsert_geometry(connection, product_id, geometry, payload)
                mark_complete(connection, self.name, product_id)

    def raw_path(self, product_id: str) -> Path:
        """Return the configured raw JSON path for ``product_id``."""
        return self.raw_dir / f"{product_id}.json"

    def _fetch_complete_metadata(self, product_id: str) -> dict[str, Any]:
        search_product_id = _search_product_id(product_id)
        search_payload = self._request_json(
            OPUS_SEARCH_URL,
            product_id,
            params={"productid": search_product_id, "cols": "opusid", "limit": 2},
        )
        opus_id = _opus_id_from_search(search_payload, product_id)
        metadata_url = OPUS_METADATA_URL.format(opus_id=opus_id)
        payload = self._request_json(metadata_url, product_id)
        if not isinstance(payload, dict) or not payload:
            raise OpusResponseError(
                f"empty or invalid OPUS metadata response for {product_id!r}"
            )
        return payload

    def _request_json(
        self,
        url: str,
        product_id: str,
        *,
        params: Mapping[str, object] | None = None,
    ) -> Any:
        try:
            response = self.http_get(
                url,
                params=params,
                timeout=self.request_timeout,
            )
            response.raise_for_status()
        except requests.RequestException as error:
            raise OpusFetchError(
                f"OPUS request failed for {product_id!r}: {error}"
            ) from error
        try:
            return response.json()
        except (requests.JSONDecodeError, ValueError) as error:
            raise OpusResponseError(
                f"OPUS returned invalid JSON for {product_id!r}"
            ) from error


def parse_opus_metadata(payload: object) -> OpusGeometry:
    """Parse curated exact fields from a complete OPUS metadata response."""
    if not isinstance(payload, dict) or not payload:
        raise OpusResponseError("OPUS metadata response must be a non-empty object")

    values: dict[str, float | None] = {}
    for output_name, (category_name, field_name) in _FIELD_LOCATIONS.items():
        category = payload.get(category_name)
        if category is None:
            raw_value = None
        elif not isinstance(category, dict):
            raise OpusResponseError(
                f"OPUS category {category_name!r} must be an object"
            )
        else:
            raw_value = category.get(field_name)
        values[output_name] = _optional_float(raw_value, field_name)
    return OpusGeometry(**values)


def _search_product_id(product_id: str) -> str:
    suffix = "_GEOMED"
    if product_id.upper().endswith(suffix):
        return product_id[: -len(suffix)]
    return product_id


def _opus_id_from_search(payload: object, product_id: str) -> str:
    if not isinstance(payload, dict):
        raise OpusResponseError(
            f"invalid OPUS search response for {product_id!r}: expected object"
        )
    page = payload.get("page")
    available = payload.get("available")
    if available != 1 or not isinstance(page, list) or len(page) != 1:
        raise OpusResponseError(
            f"OPUS search for {product_id!r} returned {available!r} observations"
        )
    row = page[0]
    if (
        not isinstance(row, list)
        or len(row) != 1
        or not isinstance(row[0], str)
        or not row[0]
    ):
        raise OpusResponseError(
            f"OPUS search response for {product_id!r} has no valid OPUS ID"
        )
    return row[0]


def _optional_float(value: object, field_name: str) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool):
        raise OpusResponseError(f"invalid OPUS field {field_name}: {value!r}")
    try:
        return float(value)
    except (TypeError, ValueError) as error:
        raise OpusResponseError(
            f"invalid OPUS field {field_name}: {value!r}"
        ) from error


def _read_json(path: Path, product_id: str) -> object:
    try:
        with path.open(encoding="utf-8") as stream:
            return json.load(stream)
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise OpusResponseError(
            f"cannot parse cached OPUS response for {product_id!r}: {error}"
        ) from error


def _write_json_atomic(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as stream:
            temporary_path = Path(stream.name)
            json.dump(payload, stream, sort_keys=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary_path, path)
    except BaseException:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
        raise


def _upsert_geometry(
    connection: sqlite3.Connection,
    product_id: str,
    geometry: OpusGeometry,
    payload: object,
) -> None:
    connection.execute(
        """
        INSERT INTO opus_geometry (
          product_id, phase_angle_deg, sub_spacecraft_latitude_deg,
          sub_spacecraft_longitude_deg, ring_intercept_distance_km, opus_json
        ) VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT (product_id) DO UPDATE SET
          phase_angle_deg = excluded.phase_angle_deg,
          sub_spacecraft_latitude_deg = excluded.sub_spacecraft_latitude_deg,
          sub_spacecraft_longitude_deg = excluded.sub_spacecraft_longitude_deg,
          ring_intercept_distance_km = excluded.ring_intercept_distance_km,
          opus_json = excluded.opus_json
        """,
        (
            product_id,
            geometry.phase_angle_deg,
            geometry.sub_spacecraft_latitude_deg,
            geometry.sub_spacecraft_longitude_deg,
            geometry.ring_intercept_distance_km,
            json.dumps(payload, sort_keys=True),
        ),
    )
