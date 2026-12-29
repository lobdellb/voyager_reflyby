"""OPUS geometry stage: fetch + parse-and-load, per product.

Fetch: for each product_id in image_metadata, GET the PDS Ring-Moon Systems
Node OPUS metadata API and save the raw JSON verbatim to
data/external/opus/{product_id}.json. Idempotent: the fetch is skipped when
the raw file already exists; a missing raw file overrides a "done"
pipeline_state row (the product is re-fetched and re-loaded).

Parse-and-load: read each raw JSON and upsert the curated columns into
opus_geometry, preserving the full response in opus_json so a new field
never requires a re-fetch.

OPUS identifies observations by opusid (e.g. "vg-iss-1-s-c3250013"), derived
here from the label's INSTRUMENT_HOST_NAME + MISSION_PHASE_NAME + the
product's C-number. Field slugs below were verified against a live OPUS
response during implementation (build.md's approximate names in comments).
"""

import json
import sqlite3
import time
from pathlib import Path
from typing import Any

import requests

from voyager_flyby import config, db
from voyager_flyby.pipeline import LOCATION_REASON, Stage, all_products_pending, listdir

OPUS_METADATA_URL = "https://opus.pds-rings.seti.org/opus/api/metadata/{opus_id}.json"
CONNECT_RETRIES = 5  # transient connection failures only; HTTP errors fail hard

# curated column -> OPUS field slug (build.md approximate name in comment)
#
# NOTE on the "1"/"2" suffixes: OPUS reports most geometry as a RANGE over the
# image footprint, where ...1 is the lower bound and ...2 the upper -- not a
# value and a spare. phase_angle_deg therefore uses centerphaseangle1 (the value
# at Saturn's disc centre, a true scalar), not phase1 (the footprint minimum,
# low by a median of 0.09 deg and up to 4.56 deg). See KI-1. The two
# sub-spacecraft slugs below are genuine scalars: ...1 == ...2 in every sampled
# image, so they need no equivalent treatment.
FIELD_MAP = {
    "phase_angle_deg": "SURFACEGEOsaturn_centerphaseangle1",  # KI-1: was ...phase1
    # "sub_observer_planetographic_latitude1"
    "sub_spacecraft_latitude_deg": "SURFACEGEOsaturn_subobserverplanetographiclatitude1",
    # "sub_observer_iau_longitude1"
    "sub_spacecraft_longitude_deg": "SURFACEGEOsaturn_subobserverIAUlongitude1",
    "ring_intercept_distance_km": "RINGGEOringcenterdistance1",  # "ring_center_distance"
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS opus_geometry (
  product_id                     TEXT PRIMARY KEY,
  phase_angle_deg                REAL,
  sub_spacecraft_latitude_deg    REAL,
  sub_spacecraft_longitude_deg   REAL,
  ring_intercept_distance_km     REAL,
  opus_json                      TEXT
)
"""


def opus_id_for(product_id: str, pvl_json: str) -> str:
    """Derive the OPUS opusid, e.g. ("C3250013_GEOMED", ...) -> "vg-iss-1-s-c3250013"."""
    label = json.loads(pvl_json)
    host = str(label.get("INSTRUMENT_HOST_NAME", ""))  # "VOYAGER 1"
    if not host.startswith("VOYAGER "):
        raise ValueError(f"{product_id}: unexpected INSTRUMENT_HOST_NAME {host!r}")
    craft = host.removeprefix("VOYAGER ").strip()
    phase_name = str(label.get("MISSION_PHASE_NAME", ""))  # "SATURN ENCOUNTER"
    if not phase_name:
        raise ValueError(f"{product_id}: no MISSION_PHASE_NAME in label")
    phase = phase_name.split()[0][0].lower()  # saturn -> s, jupiter -> j
    cnum = product_id.removesuffix("_GEOMED").lower()
    return f"vg-iss-{craft}-{phase}-{cnum}"


def parse_response(raw: str) -> dict[str, float | None]:
    """Extract the curated columns from a raw OPUS metadata response."""
    data: dict[str, dict[str, Any]] = json.loads(raw)
    flat: dict[str, Any] = {}
    for category in data.values():
        for slug, value in category.items():
            flat.setdefault(slug, value)
    out: dict[str, float | None] = {}
    for column, slug in FIELD_MAP.items():
        value = flat.get(slug)  # OPUS serializes numbers as strings; null for n/a
        try:
            out[column] = float(value) if value not in (None, "") else None
        except (TypeError, ValueError):
            out[column] = None
    return out


class OpusStage(Stage):
    name = "opus"
    depends_on = ("ingest",)
    table = "opus_geometry"
    expensive = True
    cost = "network: one OPUS request per product without a cached response"
    config_exclude = {"EXTERNAL_DIR": LOCATION_REASON}

    def __init__(self, external_dir: Path | None = None):
        base = Path(external_dir) if external_dir else config.EXTERNAL_DIR
        self.raw_dir = base / "opus"

    def pending(self, conn: sqlite3.Connection) -> set[str]:
        """Every product without a done row *and* a raw response on disk (a
        missing raw file overrides "done", as `run` treats it)."""
        return all_products_pending(conn, self.name, listdir(self.raw_dir), ".json")

    def raw_path(self, product_id: str) -> Path:
        return self.raw_dir / f"{product_id}.json"

    def run(self, conn: sqlite3.Connection) -> None:
        conn.execute(SCHEMA)
        conn.commit()
        self.raw_dir.mkdir(parents=True, exist_ok=True)

        done = {pid for pid in db.done_ids(conn, self.name) if self.raw_path(pid).exists()}
        rows = conn.execute("SELECT product_id, pvl_json FROM image_metadata").fetchall()
        pending = [r for r in rows if r["product_id"] not in done]
        print(f"[opus] {len(pending)} pending of {len(rows)} products")

        session = requests.Session()
        for i, row in enumerate(pending):
            product_id = row["product_id"]
            raw_file = self.raw_path(product_id)
            if not raw_file.exists():
                self._fetch(session, product_id, row["pvl_json"], raw_file)
            self._load(conn, product_id, raw_file.read_text())
            db.mark_done(conn, self.name, product_id)
            conn.commit()
            if (i + 1) % 100 == 0:
                print(f"[opus] {i + 1}/{len(pending)} done")

    def _fetch(
        self, session: requests.Session, product_id: str, pvl_json: str, raw_file: Path
    ) -> None:
        opus_id = opus_id_for(product_id, pvl_json)
        url = OPUS_METADATA_URL.format(opus_id=opus_id)
        # A ~17k-request stage shouldn't die on a transient network blip: retry
        # connection-level failures with backoff. HTTP error statuses (4xx/5xx)
        # still stop the run, per the fail-hard rule.
        for attempt in range(CONNECT_RETRIES):
            try:
                resp = session.get(url, timeout=60)
                break
            except (requests.ConnectionError, requests.Timeout) as exc:
                if attempt == CONNECT_RETRIES - 1:
                    raise
                wait = 2 ** (attempt + 1)
                print(f"[opus] {product_id}: {exc.__class__.__name__}, retrying in {wait}s")
                time.sleep(wait)
        resp.raise_for_status()
        tmp = raw_file.with_suffix(".json.tmp")
        tmp.write_text(resp.text)
        tmp.rename(raw_file)

    def _load(self, conn: sqlite3.Connection, product_id: str, raw: str) -> None:
        fields = parse_response(raw)
        conn.execute(
            """
            INSERT OR REPLACE INTO opus_geometry (
              product_id, phase_angle_deg, sub_spacecraft_latitude_deg,
              sub_spacecraft_longitude_deg, ring_intercept_distance_km, opus_json
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                product_id,
                fields["phase_angle_deg"],
                fields["sub_spacecraft_latitude_deg"],
                fields["sub_spacecraft_longitude_deg"],
                fields["ring_intercept_distance_km"],
                raw,
            ),
        )
