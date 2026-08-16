"""PDS Ring-Moon Systems Node OPUS geometry stage."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

import requests

from voyager_flyby import config
from voyager_flyby.db import connect, mark_complete, transaction
from voyager_flyby.files import atomic_open
from voyager_flyby.pipeline import RunStats, Stage
from voyager_flyby.stages.ingest import ensure_schema as ensure_ingest_schema

OPUS_COLUMNS = (
    "opusid",
    "SURFACEGEOsaturn_centerphaseangle1",
    "SURFACEGEOsaturn_subobserverplanetographiclatitude1",
    "SURFACEGEOsaturn_subobserverIAUlongitude1",
    "RINGGEOringcenterdistance1",
)


class OpusStage(Stage):
    name = "opus"

    def __init__(
        self,
        *,
        external_dir: Path = config.EXTERNAL_DIR,
        session: requests.Session | None = None,
        url: str = config.OPUS_METADATA_URL,
        retries: int = config.HTTP_RETRIES,
    ) -> None:
        self.external_dir = Path(external_dir)
        self.session = session or requests.Session()
        self.url = url
        self.retries = retries

    def setup(self, connection: sqlite3.Connection) -> None:
        ensure_ingest_schema(connection)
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

    def input_product_ids(self, connection: sqlite3.Connection) -> set[str]:
        return {
            row["product_id"]
            for row in connection.execute("SELECT product_id FROM image_metadata")
        }

    def output_is_available(self, product_id: str) -> bool:
        return self.raw_path(product_id).is_file()

    def raw_path(self, product_id: str) -> Path:
        return self.external_dir / "opus" / f"{product_id}.json"

    def process_one(
        self,
        connection: sqlite3.Connection,
        product_id: str,
    ) -> None:
        path = self.raw_path(product_id)
        if path.is_file():
            raw_text = path.read_text(encoding="utf-8")
            payload = _validate_payload(json.loads(raw_text))
        else:
            payload, raw_text = self._fetch(product_id)
            with atomic_open(path, "w", encoding="utf-8") as handle:
                handle.write(raw_text)

        geometry = parse_geometry(payload)
        with transaction(connection):
            connection.execute(
                "DELETE FROM opus_geometry WHERE product_id = ?",
                (product_id,),
            )
            if geometry is not None:
                connection.execute(
                    """
                    INSERT INTO opus_geometry (
                        product_id, phase_angle_deg,
                        sub_spacecraft_latitude_deg,
                        sub_spacecraft_longitude_deg,
                        ring_intercept_distance_km, opus_json
                    )
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (product_id, *geometry, raw_text),
                )
            mark_complete(connection, self.name, product_id)

    def _fetch(self, product_id: str) -> tuple[dict[str, Any], str]:
        search_id = _search_product_id(product_id)
        params = {
            "productid": search_id,
            "qtype-productid": "begins",
            "cols": ",".join(OPUS_COLUMNS),
            "limit": 2,
        }
        last_error: requests.RequestException | None = None
        for _attempt in range(self.retries):
            try:
                response = self.session.get(
                    self.url,
                    params=params,
                    timeout=config.HTTP_TIMEOUT_SECONDS,
                )
                response.raise_for_status()
                payload = _validate_payload(response.json())
                return payload, response.text
            except requests.RequestException as error:
                last_error = error
        if last_error is not None:
            raise last_error
        raise RuntimeError("OPUS retries must be at least one")


def parse_geometry(
    payload: dict[str, Any],
) -> tuple[float | None, float | None, float | None, float | None] | None:
    page = payload["page"]
    if not page:
        return None
    if len(page) != 1:
        raise ValueError(f"OPUS product search returned {len(page)} observations")
    row = page[0]
    if not isinstance(row, list) or len(row) != len(OPUS_COLUMNS):
        raise ValueError("OPUS response row does not match requested columns")
    return tuple(_optional_float(value) for value in row[1:])  # type: ignore[return-value]


def run(
    *,
    db_path: Path = config.DB_PATH,
    external_dir: Path = config.EXTERNAL_DIR,
) -> RunStats:
    connection = connect(db_path)
    try:
        return OpusStage(external_dir=external_dir).run(connection)
    finally:
        connection.close()


def _validate_payload(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError("OPUS response is not a JSON object")
    page = value.get("page")
    if not isinstance(page, list):
        raise ValueError("OPUS response has no page list")
    if value.get("count") != len(page):
        raise ValueError("OPUS response count does not match page length")
    return value


def _search_product_id(product_id: str) -> str:
    search_id = product_id.partition("_")[0]
    if not search_id:
        raise ValueError(f"cannot derive OPUS search ID from {product_id!r}")
    return search_id


def _optional_float(value: Any) -> float | None:
    if value is None or value == "":
        return None
    return float(value)
