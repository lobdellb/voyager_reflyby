"""Archive ingest stage."""

from __future__ import annotations

import logging
import pickle
import sqlite3
import tarfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

import numpy as np

from voyager_flyby import config
from voyager_flyby.db import completed_product_ids, connect, mark_complete, transaction
from voyager_flyby.files import atomic_open
from voyager_flyby.io.pvl import (
    ParsedLabel,
    optional_datetime,
    optional_float,
    optional_string,
    parse_label,
    required_string,
)
from voyager_flyby.io.vicar import decode_vicar
from voyager_flyby.pipeline import RunStats

LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class LabelMetadata:
    product_id: str
    image_id: str | None
    target_name: str | None
    instrument_name: str
    filter_name: str | None
    image_time: object
    exposure_duration: float | None
    scan_mode_id: str | None
    gain_mode_id: str | None
    edit_mode_id: str | None
    pvl_json: str
    label_lines: int | None
    label_samples: int | None
    image_member_name: str


def ensure_schema(connection: sqlite3.Connection) -> None:
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS image_metadata (
            product_id TEXT PRIMARY KEY,
            image_id TEXT,
            target_name TEXT,
            instrument_name TEXT NOT NULL,
            filter_name TEXT,
            image_time TIMESTAMP,
            exposure_duration REAL,
            scan_mode_id TEXT,
            gain_mode_id TEXT,
            edit_mode_id TEXT,
            pvl_json TEXT NOT NULL,
            image_lines INTEGER,
            image_line_samples INTEGER,
            is_hand_flagged_bad INTEGER,
            is_saturn_target INTEGER,
            has_image_time INTEGER,
            is_expected_shape INTEGER,
            is_used INTEGER
        )
        """
    )
    connection.commit()


class IngestStage:
    """Two-pass streaming ingest over PDS archive volumes."""

    name = "ingest"

    def __init__(
        self,
        *,
        source_dir: Path = config.SOURCE_FILES_DIR,
        images_dir: Path = config.IMAGES_DIR,
    ) -> None:
        self.source_dir = Path(source_dir)
        self.images_dir = Path(images_dir)

    def run(self, connection: sqlite3.Connection) -> RunStats:
        ensure_schema(connection)
        archives = sorted(self.source_dir.glob("*.tar.gz"))
        if not archives:
            raise FileNotFoundError(
                f"no .tar.gz archives found under {self.source_dir}"
            )

        completed = completed_product_ids(connection, self.name)
        processed = 0
        skipped = 0
        for archive_path in archives:
            labels = self._label_pass(connection, archive_path)
            pending_by_member: dict[str, LabelMetadata] = {}
            for metadata in labels:
                pickle_path = self.pickle_path(metadata.product_id)
                if metadata.product_id in completed and pickle_path.is_file():
                    skipped += 1
                else:
                    pending_by_member[metadata.image_member_name] = metadata

            if not pending_by_member:
                continue
            seen = self._image_pass(
                connection,
                archive_path,
                pending_by_member,
            )
            missing = set(pending_by_member) - seen
            if missing:
                names = ", ".join(sorted(missing))
                raise FileNotFoundError(
                    f"{archive_path.name} has no matching image member(s): {names}"
                )
            for metadata in pending_by_member.values():
                completed.add(metadata.product_id)
            processed += len(seen)
        return RunStats(processed=processed, skipped=skipped)

    def pickle_path(self, product_id: str) -> Path:
        return self.images_dir / f"{product_id}.pkl"

    def _label_pass(
        self,
        connection: sqlite3.Connection,
        archive_path: Path,
    ) -> list[LabelMetadata]:
        accepted: list[LabelMetadata] = []
        with tarfile.open(archive_path, "r:gz") as archive:
            for member in archive:
                if not member.isfile() or not _is_data_geomed_label(member.name):
                    continue
                extracted = archive.extractfile(member)
                if extracted is None:
                    raise OSError(f"could not read {member.name}")
                label = parse_label(extracted.read())
                metadata = _metadata_from_label(label, member.name)
                if metadata.instrument_name not in {
                    config.INSTRUMENT_NA,
                    config.INSTRUMENT_WA,
                }:
                    continue
                accepted.append(metadata)

        with transaction(connection):
            for metadata in accepted:
                _upsert_label_metadata(connection, metadata)
        return accepted

    def _image_pass(
        self,
        connection: sqlite3.Connection,
        archive_path: Path,
        pending_by_member: dict[str, LabelMetadata],
    ) -> set[str]:
        seen: set[str] = set()
        with tarfile.open(archive_path, "r:gz") as archive:
            for member in archive:
                metadata = pending_by_member.get(member.name)
                if metadata is None:
                    continue
                extracted = archive.extractfile(member)
                if extracted is None:
                    raise OSError(f"could not read {member.name}")
                image, _header = decode_vicar(extracted)
                if image.dtype != np.float32:
                    raise TypeError(
                        f"expected post-cast dtype float32 for "
                        f"{metadata.product_id}, got {image.dtype}"
                    )
                if (
                    metadata.label_lines is not None
                    and (
                        metadata.label_lines,
                        metadata.label_samples,
                    )
                    != image.shape
                ):
                    LOGGER.debug(
                        "PDS/VICAR shape mismatch for %s: label=%sx%s, VICAR=%sx%s",
                        metadata.product_id,
                        metadata.label_lines,
                        metadata.label_samples,
                        *image.shape,
                    )

                pickle_path = self.pickle_path(metadata.product_id)
                with atomic_open(pickle_path, "wb") as handle:
                    pickle.dump(image, handle, protocol=5)
                with transaction(connection):
                    _upsert_label_metadata(
                        connection,
                        metadata,
                        image_shape=image.shape,
                    )
                    mark_complete(connection, self.name, metadata.product_id)
                seen.add(member.name)
        return seen


def run(
    *,
    db_path: Path = config.DB_PATH,
    source_dir: Path = config.SOURCE_FILES_DIR,
    images_dir: Path = config.IMAGES_DIR,
) -> RunStats:
    connection = connect(db_path)
    try:
        return IngestStage(source_dir=source_dir, images_dir=images_dir).run(connection)
    finally:
        connection.close()


def input_product_ids(
    connection: sqlite3.Connection,
) -> set[str]:
    ensure_schema(connection)
    return {
        row["product_id"]
        for row in connection.execute("SELECT product_id FROM image_metadata")
    }


def _is_data_geomed_label(member_name: str) -> bool:
    path = PurePosixPath(member_name)
    parts_upper = tuple(part.upper() for part in path.parts)
    return (
        "DATA" in parts_upper
        and "BROWSE" not in parts_upper
        and path.name.upper().endswith("_GEOMED.LBL")
    )


def _metadata_from_label(
    label: ParsedLabel,
    label_member_name: str,
) -> LabelMetadata:
    product_id = required_string(label, "PRODUCT_ID")
    instrument_name = required_string(label, "INSTRUMENT_NAME")
    image_object = label.module.get("IMAGE")
    label_lines = _object_int(image_object, "LINES")
    label_samples = _object_int(image_object, "LINE_SAMPLES")
    return LabelMetadata(
        product_id=product_id,
        image_id=optional_string(label, "IMAGE_ID"),
        target_name=optional_string(label, "TARGET_NAME"),
        instrument_name=instrument_name,
        filter_name=optional_string(label, "FILTER_NAME"),
        image_time=optional_datetime(label, "IMAGE_TIME"),
        exposure_duration=optional_float(label, "EXPOSURE_DURATION"),
        scan_mode_id=optional_string(label, "SCAN_MODE_ID"),
        gain_mode_id=optional_string(label, "GAIN_MODE_ID"),
        edit_mode_id=optional_string(label, "EDIT_MODE_ID"),
        pvl_json=label.json(),
        label_lines=label_lines,
        label_samples=label_samples,
        image_member_name=f"{label_member_name[:-4]}.IMG",
    )


def _object_int(value: object, key: str) -> int | None:
    if not isinstance(value, dict) and not hasattr(value, "get"):
        return None
    candidate = value.get(key)  # type: ignore[union-attr]
    if candidate is None:
        return None
    return int(candidate)


def _upsert_label_metadata(
    connection: sqlite3.Connection,
    metadata: LabelMetadata,
    *,
    image_shape: tuple[int, ...] | None = None,
) -> None:
    image_lines = image_shape[0] if image_shape is not None else None
    image_samples = image_shape[1] if image_shape is not None else None
    connection.execute(
        """
        INSERT INTO image_metadata (
            product_id, image_id, target_name, instrument_name, filter_name,
            image_time, exposure_duration, scan_mode_id, gain_mode_id,
            edit_mode_id, pvl_json, image_lines, image_line_samples
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
            image_lines = COALESCE(excluded.image_lines, image_metadata.image_lines),
            image_line_samples = COALESCE(
                excluded.image_line_samples,
                image_metadata.image_line_samples
            )
        """,
        (
            metadata.product_id,
            metadata.image_id,
            metadata.target_name,
            metadata.instrument_name,
            metadata.filter_name,
            metadata.image_time,
            metadata.exposure_duration,
            metadata.scan_mode_id,
            metadata.gain_mode_id,
            metadata.edit_mode_id,
            metadata.pvl_json,
            image_lines,
            image_samples,
        ),
    )
