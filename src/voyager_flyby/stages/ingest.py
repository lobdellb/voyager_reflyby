"""Two-pass ingestion of Voyager ISS GEOMED archive products."""

from __future__ import annotations

import os
import pickle
import sqlite3
import tarfile
import tempfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

import numpy as np

from voyager_flyby import config
from voyager_flyby.db import (
    connect,
    delete_completion,
    is_complete,
    record_completion,
)
from voyager_flyby.io import pvl, vicar

STAGE = "ingest"


@dataclass(frozen=True)
class ArchiveProduct:
    product_id: str
    image_member: str
    metadata: dict[str, Any]


def setup(connection: sqlite3.Connection) -> None:
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS image_metadata (
            product_id           TEXT PRIMARY KEY,
            image_id             TEXT,
            target_name          TEXT,
            instrument_name      TEXT NOT NULL,
            filter_name          TEXT,
            image_time           TIMESTAMP,
            exposure_duration    REAL,
            scan_mode_id         TEXT,
            gain_mode_id         TEXT,
            edit_mode_id         TEXT,
            pvl_json             TEXT NOT NULL,
            image_lines          INTEGER,
            image_line_samples   INTEGER,
            is_hand_flagged_bad  INTEGER,
            is_saturn_target     INTEGER,
            has_image_time       INTEGER,
            is_expected_shape    INTEGER,
            is_used              INTEGER
        )
        """
    )
    connection.commit()


def _archives() -> list[Path]:
    root = Path(config.SOURCE_FILES_DIR)
    if not root.is_dir():
        raise FileNotFoundError(f"source archive directory does not exist: {root}")
    return sorted(root.glob("*.tar.gz"))


def _is_data_geomed_label(member: tarfile.TarInfo) -> bool:
    if not member.isfile():
        return False
    path = PurePosixPath(member.name)
    return (
        "DATA" in path.parts
        and path.suffix.upper() == ".LBL"
        and path.stem.upper().endswith("_GEOMED")
    )


def _read_member(archive: tarfile.TarFile, member: tarfile.TarInfo) -> bytes:
    stream = archive.extractfile(member)
    if stream is None:
        raise OSError(f"could not read archive member {member.name}")
    return stream.read()


def _scan_archive(archive_path: Path) -> list[ArchiveProduct]:
    products: list[ArchiveProduct] = []
    seen: set[str] = set()
    with tarfile.open(archive_path, mode="r:gz") as archive:
        members = sorted(
            (member for member in archive if _is_data_geomed_label(member)),
            key=lambda member: member.name,
        )
        for member in members:
            try:
                label = pvl.parse(_read_member(archive, member))
                product_id = pvl.require_text(label, "PRODUCT_ID")
                instrument = pvl.require_text(label, "INSTRUMENT_NAME")
            except pvl.PvlError as error:
                raise pvl.PvlError(f"{archive_path}:{member.name}: {error}") from error

            if instrument not in {config.INSTRUMENT_NA, config.INSTRUMENT_WA}:
                continue
            if product_id in seen:
                raise ValueError(f"{archive_path}: duplicate PRODUCT_ID {product_id!r}")
            seen.add(product_id)

            image_member = str(PurePosixPath(member.name).with_suffix(".IMG"))
            products.append(
                ArchiveProduct(
                    product_id=product_id,
                    image_member=image_member,
                    metadata={
                        "product_id": product_id,
                        "image_id": pvl.optional_text(label, "IMAGE_ID"),
                        "target_name": pvl.optional_text(label, "TARGET_NAME"),
                        "instrument_name": instrument,
                        "filter_name": pvl.optional_text(label, "FILTER_NAME"),
                        "image_time": pvl.optional_datetime(label, "IMAGE_TIME"),
                        "exposure_duration": pvl.optional_float(
                            label,
                            "EXPOSURE_DURATION",
                        ),
                        "scan_mode_id": pvl.optional_text(label, "SCAN_MODE_ID"),
                        "gain_mode_id": pvl.optional_text(label, "GAIN_MODE_ID"),
                        "edit_mode_id": pvl.optional_text(label, "EDIT_MODE_ID"),
                        "pvl_json": label.json_text,
                    },
                )
            )
    return products


def input_ids(connection: sqlite3.Connection) -> list[str]:
    del connection
    return [
        product.product_id
        for archive_path in _archives()
        for product in _scan_archive(archive_path)
    ]


def _pickle_image(product_id: str, image: np.ndarray) -> None:
    directory = Path(config.IMAGES_DIR)
    directory.mkdir(parents=True, exist_ok=True)
    destination = directory / f"{product_id}.pkl"
    descriptor, temporary_name = tempfile.mkstemp(
        dir=directory,
        prefix=f".{product_id}.",
        suffix=".tmp",
    )
    try:
        with os.fdopen(descriptor, "wb") as stream:
            pickle.dump(image, stream, protocol=5)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary_name, destination)
    except BaseException:
        Path(temporary_name).unlink(missing_ok=True)
        raise


def _upsert(
    connection: sqlite3.Connection,
    product: ArchiveProduct,
    image: np.ndarray,
) -> None:
    values = product.metadata | {
        "image_lines": int(image.shape[0]),
        "image_line_samples": int(image.shape[1]),
    }
    connection.execute(
        """
        INSERT INTO image_metadata (
            product_id, image_id, target_name, instrument_name, filter_name,
            image_time, exposure_duration, scan_mode_id, gain_mode_id,
            edit_mode_id, pvl_json, image_lines, image_line_samples
        )
        VALUES (
            :product_id, :image_id, :target_name, :instrument_name, :filter_name,
            :image_time, :exposure_duration, :scan_mode_id, :gain_mode_id,
            :edit_mode_id, :pvl_json, :image_lines, :image_line_samples
        )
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
            pvl_json = excluded.pvl_json,
            image_lines = excluded.image_lines,
            image_line_samples = excluded.image_line_samples,
            is_hand_flagged_bad = NULL,
            is_saturn_target = NULL,
            has_image_time = NULL,
            is_expected_shape = NULL,
            is_used = NULL
        """,
        values,
    )


def run() -> int:
    connection = connect()
    setup(connection)
    processed = 0
    try:
        from voyager_flyby.pipeline import effectively_complete

        for archive_path in _archives():
            products = _scan_archive(archive_path)
            pending = [
                product
                for product in products
                if not effectively_complete(connection, STAGE, product.product_id)
            ]
            if not pending:
                continue
            with connection:
                for product in pending:
                    if is_complete(connection, STAGE, product.product_id):
                        delete_completion(connection, STAGE, product.product_id)
            with tarfile.open(archive_path, mode="r:gz") as archive:
                for product in pending:
                    try:
                        member = archive.getmember(product.image_member)
                    except KeyError as error:
                        raise FileNotFoundError(
                            f"{archive_path}: missing {product.image_member}"
                        ) from error
                    image = vicar.decode(_read_member(archive, member))
                    if image.dtype != np.float32:
                        raise AssertionError(
                            f"{product.product_id}: expected float32, got {image.dtype}"
                        )
                    _pickle_image(product.product_id, image)
                    with connection:
                        _upsert(connection, product, image)
                        record_completion(connection, STAGE, product.product_id)
                    processed += 1
    finally:
        connection.close()
    return processed
