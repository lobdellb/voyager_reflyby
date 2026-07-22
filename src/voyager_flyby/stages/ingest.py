"""Ingest PDS labels and VICAR image products from source archives."""

from __future__ import annotations

import json
import logging
import os
import pickle
import sqlite3
import tarfile
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from voyager_flyby import config, db, pipeline
from voyager_flyby.io import pvl, vicar

STAGE = "ingest"
LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class LabelRecord:
    product_id: str
    image_name: str
    metadata: dict[str, Any]


def setup(connection: sqlite3.Connection) -> None:
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS image_metadata (
            product_id TEXT PRIMARY KEY,
            image_id TEXT NOT NULL,
            target_name TEXT NOT NULL,
            instrument_name TEXT NOT NULL,
            filter_name TEXT NOT NULL,
            image_time TIMESTAMP NOT NULL,
            exposure_duration REAL NOT NULL,
            scan_mode_id TEXT NOT NULL,
            gain_mode_id TEXT NOT NULL,
            edit_mode_id TEXT NOT NULL,
            pvl_json TEXT NOT NULL,
            is_hand_flagged_bad INTEGER,
            is_saturn_target INTEGER,
            is_used INTEGER
        )
        """
    )


def _load_exclusions() -> dict[str, str]:
    try:
        value = json.loads(config.INGEST_EXCLUSIONS_JSON.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise RuntimeError(
            f"cannot read ingest exclusions {config.INGEST_EXCLUSIONS_JSON}: {error}"
        ) from error
    if not isinstance(value, dict) or any(
        not isinstance(product_id, str)
        or not product_id
        or not isinstance(reason, str)
        or not reason
        for product_id, reason in value.items()
    ):
        raise ValueError(
            f"{config.INGEST_EXCLUSIONS_JSON} must contain a JSON object mapping "
            "product IDs to non-empty reasons"
        )
    return value


def input_ids(connection: sqlite3.Connection) -> list[str]:
    setup(connection)
    exclusions = _load_exclusions()
    products: set[str] = set()
    for archive_path in sorted(config.SOURCE_FILES_DIR.glob("*.tar.gz")):
        try:
            with tarfile.open(archive_path, "r:gz") as archive:
                products.update(_labels(archive, exclusions))
        except Exception as error:
            raise RuntimeError(
                f"failed to scan archive {archive_path}: {error}"
            ) from error
    return sorted(products)


def _image_reference(label: dict[str, Any], product_id: str) -> str:
    pointer = label.get("^IMAGE")
    if isinstance(pointer, list) and pointer:
        return str(pointer[0])
    if isinstance(pointer, str):
        return pointer
    return product_id


def _record(
    label: dict[str, Any], exclusions: Mapping[str, str] | None = None
) -> LabelRecord | None:
    product_id = str(pvl.required(label, "PRODUCT_ID"))
    if not Path(product_id).stem.endswith("_GEOMED"):
        return None
    if exclusions and product_id in exclusions:
        LOGGER.warning("skipping %s: %s", product_id, exclusions[product_id])
        return None
    instrument = str(pvl.required(label, "INSTRUMENT_NAME"))
    if instrument not in {config.INSTRUMENT_NA, config.INSTRUMENT_WA}:
        return None
    image_time = pvl.required(label, "IMAGE_TIME")
    if str(image_time).strip().upper() == "UNK":
        LOGGER.warning("skipping %s because IMAGE_TIME is UNK", product_id)
        return None
    metadata = {
        "product_id": product_id,
        "image_id": str(pvl.required(label, "IMAGE_ID")),
        "target_name": str(pvl.required(label, "TARGET_NAME")),
        "instrument_name": instrument,
        "filter_name": str(pvl.required(label, "FILTER_NAME")),
        "image_time": pvl.parse_utc(image_time, "IMAGE_TIME"),
        "exposure_duration": pvl.quantity_seconds(
            pvl.required(label, "EXPOSURE_DURATION")
        ),
        "scan_mode_id": str(pvl.required(label, "SCAN_MODE_ID")),
        "gain_mode_id": str(pvl.required(label, "GAIN_MODE_ID")),
        "edit_mode_id": str(pvl.required(label, "EDIT_MODE_ID")),
        "pvl_json": json.dumps(label, sort_keys=True),
    }
    return LabelRecord(
        product_id, Path(_image_reference(label, product_id)).name, metadata
    )


def _labels(
    archive: tarfile.TarFile, exclusions: Mapping[str, str]
) -> dict[str, LabelRecord]:
    records: dict[str, LabelRecord] = {}
    for member in archive:
        if not member.isfile() or not member.name.upper().endswith(".LBL"):
            continue
        member_path = Path(member.name)
        if "DATA" not in {part.upper() for part in member_path.parts}:
            continue
        if not member_path.stem.endswith("_GEOMED"):
            continue
        extracted = archive.extractfile(member)
        if extracted is None:
            raise RuntimeError(f"cannot extract label {member.name}")
        try:
            record = _record(pvl.parse(extracted.read()), exclusions)
        except Exception as error:
            raise RuntimeError(f"{archive.name}:{member.name}: {error}") from error
        if record is None:
            continue
        previous = records.get(record.product_id)
        if previous is not None and previous != record:
            raise RuntimeError(
                f"{archive.name}: conflicting labels for {record.product_id}"
            )
        records[record.product_id] = record
    return records


def _write_pickle(image: np.ndarray, target: Path) -> None:
    temporary = pipeline.atomic_path(target)
    try:
        with temporary.open("wb") as handle:
            pickle.dump(image, handle, protocol=5)
            handle.flush()
            os.fsync(handle.fileno())
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)


def _upsert(connection: sqlite3.Connection, record: LabelRecord) -> None:
    values = record.metadata
    connection.execute(
        """
        INSERT INTO image_metadata(
            product_id, image_id, target_name, instrument_name, filter_name,
            image_time, exposure_duration, scan_mode_id, gain_mode_id,
            edit_mode_id, pvl_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(product_id) DO UPDATE SET
            image_id = excluded.image_id,
            target_name = excluded.target_name,
            instrument_name = excluded.instrument_name,
            filter_name = excluded.filter_name,
            image_time = excluded.image_time,
            exposure_duration = excluded.exposure_duration,
            scan_mode_id = excluded.scan_mode_id,
            gain_mode_id = excluded.gain_mode_id,
            edit_mode_id = excluded.edit_mode_id,
            pvl_json = excluded.pvl_json
        """,
        tuple(
            values[key]
            for key in (
                "product_id",
                "image_id",
                "target_name",
                "instrument_name",
                "filter_name",
                "image_time",
                "exposure_duration",
                "scan_mode_id",
                "gain_mode_id",
                "edit_mode_id",
                "pvl_json",
            )
        ),
    )


def _ingest_archive(
    connection: sqlite3.Connection,
    path: Path,
    exclusions: Mapping[str, str],
) -> int:
    try:
        with tarfile.open(path, "r:gz") as archive:
            records = _labels(archive, exclusions)
    except Exception as error:
        raise RuntimeError(f"failed to scan archive {path}: {error}") from error

    pending = set(pipeline.pending_ids(connection, STAGE, sorted(records)))
    if not pending:
        return 0
    matched: set[str] = set()
    try:
        with tarfile.open(path, "r:gz") as archive:
            by_name = {
                record.image_name: record
                for record in records.values()
                if record.product_id in pending
            }
            for member in archive:
                if not member.isfile():
                    continue
                record = by_name.get(Path(member.name).name)
                if record is None:
                    continue
                if record.product_id in matched:
                    raise RuntimeError(
                        f"duplicate IMG members for {record.product_id}: {member.name}"
                    )
                extracted = archive.extractfile(member)
                if extracted is None:
                    raise RuntimeError(f"cannot extract image {member.name}")
                image = vicar.decode(extracted.read()).astype(np.float32, copy=False)
                expected = (config.EXPORT_SOURCE_SIZE, config.EXPORT_SOURCE_SIZE)
                if image.shape != expected or image.dtype != np.float32:
                    raise RuntimeError(
                        f"{record.product_id}: expected float32 {expected}, "
                        f"got {image.dtype} {image.shape}"
                    )
                _write_pickle(image, config.IMAGES_DIR / f"{record.product_id}.pkl")
                with db.transaction(connection):
                    _upsert(connection, record)
                    db.mark_complete(connection, STAGE, record.product_id)
                matched.add(record.product_id)
    except Exception as error:
        raise RuntimeError(f"failed to ingest archive {path}: {error}") from error
    missing = pending - matched
    if missing:
        raise RuntimeError(f"{path}: missing IMG members for {sorted(missing)}")
    return len(matched)


def run(connection: sqlite3.Connection) -> int:
    setup(connection)
    config.IMAGES_DIR.mkdir(parents=True, exist_ok=True)
    exclusions = _load_exclusions()
    processed = 0
    for archive_path in sorted(config.SOURCE_FILES_DIR.glob("*.tar.gz")):
        processed += _ingest_archive(connection, archive_path, exclusions)
    return processed
