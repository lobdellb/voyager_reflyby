"""Ingest GEOMED Voyager ISS products from PDS ``.tar.gz`` volumes."""

from __future__ import annotations

import logging
import os
import pickle
import re
import sqlite3
import tarfile
import tempfile
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, BinaryIO

import numpy as np
from numpy.typing import NDArray

from voyager_flyby import config
from voyager_flyby.db import mark_complete, transaction
from voyager_flyby.io.pvl import JsonValue, PvlLabel, PvlValueError, parse_label
from voyager_flyby.io.vicar import decode_vicar
from voyager_flyby.pipeline import BaseStage

LOGGER = logging.getLogger(__name__)

IMAGE_METADATA_SCHEMA = """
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

_SAFE_PRODUCT_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")


class IngestError(RuntimeError):
    """Raised when an archive cannot be ingested without ambiguity."""


@dataclass(frozen=True, slots=True)
class _LabelRecord:
    product_id: str
    archive_path: Path
    label_member: str
    image_member_key: str
    metadata: dict[str, Any]


class IngestStage(BaseStage):
    """Two-pass ingest stage for GEOMED ISS archive members."""

    name = "ingest"
    depends_on: tuple[str, ...] = ()
    stage_scoped = False

    def __init__(
        self,
        *,
        source_files_dir: Path | None = None,
        images_dir: Path | None = None,
    ) -> None:
        self.source_files_dir = (
            config.SOURCE_FILES_DIR if source_files_dir is None else source_files_dir
        )
        self.images_dir = config.IMAGES_DIR if images_dir is None else images_dir
        self._catalog: dict[str, _LabelRecord] | None = None

    def setup(self, connection: sqlite3.Connection) -> None:
        """Create the metadata table owned by ingest."""
        connection.execute(IMAGE_METADATA_SCHEMA)

    def input_product_ids(self, connection: sqlite3.Connection) -> Iterable[str]:
        """Perform label pass 1 and return accepted product IDs."""
        del connection
        self._catalog = self._discover_labels()
        return self._catalog.keys()

    def artifact_is_present(
        self, connection: sqlite3.Connection, product_id: str
    ) -> bool:
        """A completed product remains valid only while its pickle exists."""
        del connection
        return self.image_path(product_id).is_file()

    def process(
        self, connection: sqlite3.Connection, product_ids: Sequence[str]
    ) -> None:
        """Perform image pass 2 for pending products, one archive at a time."""
        catalog = (
            self._catalog if self._catalog is not None else self._discover_labels()
        )
        requested = set(product_ids)
        unknown = sorted(requested - catalog.keys())
        if unknown:
            raise IngestError(f"unknown ingest product IDs: {unknown!r}")

        by_archive: dict[Path, list[_LabelRecord]] = defaultdict(list)
        for product_id in sorted(requested):
            by_archive[catalog[product_id].archive_path].append(catalog[product_id])

        self.images_dir.mkdir(parents=True, exist_ok=True)
        for archive_path in sorted(by_archive):
            records = by_archive[archive_path]
            LOGGER.info("decoding %d product(s) from %s", len(records), archive_path)
            self._process_archive(connection, archive_path, records)

    def image_path(self, product_id: str) -> Path:
        """Return the configured pickle path for a canonical product ID."""
        return self.images_dir / f"{product_id}.pkl"

    def _discover_labels(self) -> dict[str, _LabelRecord]:
        catalog: dict[str, _LabelRecord] = {}
        archives = tuple(sorted(self.source_files_dir.rglob("*.tar.gz")))
        for archive_path in archives:
            LOGGER.info("scanning labels in %s", archive_path)
            with tarfile.open(archive_path, mode="r:gz") as archive:
                for member in archive:
                    if not member.isfile() or not _is_data_geomed_label(member.name):
                        continue
                    stream = archive.extractfile(member)
                    if stream is None:
                        raise IngestError(
                            f"cannot read label member {member.name!r} "
                            f"in {archive_path}"
                        )
                    label = parse_label(stream)
                    instrument = label.get("INSTRUMENT_NAME")
                    if instrument not in (config.INSTRUMENT_NA, config.INSTRUMENT_WA):
                        continue
                    label.require_fields()
                    record = _record_from_label(
                        label,
                        archive_path=archive_path,
                        label_member=member.name,
                    )
                    previous = catalog.get(record.product_id)
                    if previous is not None:
                        raise IngestError(
                            f"duplicate product_id {record.product_id!r}: "
                            f"{previous.archive_path}:{previous.label_member} and "
                            f"{archive_path}:{member.name}"
                        )
                    catalog[record.product_id] = record
        return catalog

    def _process_archive(
        self,
        connection: sqlite3.Connection,
        archive_path: Path,
        records: Sequence[_LabelRecord],
    ) -> None:
        records_by_member = {record.image_member_key: record for record in records}
        matches: dict[str, list[tarfile.TarInfo]] = {
            member_key: [] for member_key in records_by_member
        }
        with tarfile.open(archive_path, mode="r:gz") as archive:
            for member in archive:
                key = _member_key(member.name)
                if member.isfile() and key in matches:
                    matches[key].append(member)

            for member_key, record in records_by_member.items():
                image_members = matches[member_key]
                if len(image_members) != 1:
                    raise IngestError(
                        f"expected exactly one IMG for {record.product_id!r} in "
                        f"{archive_path}, found {len(image_members)}"
                    )

            for record in records:
                image_member = matches[record.image_member_key][0]
                stream = archive.extractfile(image_member)
                if stream is None:
                    raise IngestError(
                        f"cannot read image member {image_member.name!r} "
                        f"in {archive_path}"
                    )
                self._store_product(connection, record, stream)

    def _store_product(
        self,
        connection: sqlite3.Connection,
        record: _LabelRecord,
        stream: BinaryIO,
    ) -> None:
        image = decode_vicar(stream).astype(np.float32, copy=False)
        if image.dtype != np.float32:
            raise IngestError(
                f"post-cast dtype for {record.product_id!r} is {image.dtype}, "
                "expected float32"
            )
        image = np.ascontiguousarray(image)
        final_path = self.image_path(record.product_id)
        _write_pickle_atomic(final_path, image)

        metadata = {**record.metadata}
        metadata["image_lines"], metadata["image_line_samples"] = image.shape
        with transaction(connection):
            _upsert_metadata(connection, metadata)
            mark_complete(connection, self.name, record.product_id)
        LOGGER.info("ingested %s", record.product_id)


def _is_data_geomed_label(member_name: str) -> bool:
    path = PurePosixPath(member_name)
    parts = tuple(part.upper() for part in path.parts)
    return (
        "DATA" in parts[:-1]
        and path.suffix.upper() == ".LBL"
        and path.stem.upper().endswith("_GEOMED")
    )


def _member_key(member_name: str) -> str:
    return PurePosixPath(member_name).as_posix().casefold()


def _record_from_label(
    label: PvlLabel,
    *,
    archive_path: Path,
    label_member: str,
) -> _LabelRecord:
    product_id = label.require("PRODUCT_ID")
    instrument = label.require("INSTRUMENT_NAME")
    if not isinstance(product_id, str) or not _SAFE_PRODUCT_ID.fullmatch(product_id):
        raise IngestError(f"unsafe or invalid PRODUCT_ID: {product_id!r}")
    if not isinstance(instrument, str):
        raise IngestError(f"invalid INSTRUMENT_NAME for {product_id!r}: {instrument!r}")

    label_path = PurePosixPath(label_member)
    image_member = label_path.with_suffix(".IMG")
    metadata: dict[str, Any] = {
        "product_id": product_id,
        "image_id": _optional_text(label, "IMAGE_ID"),
        "target_name": _optional_text(label, "TARGET_NAME"),
        "instrument_name": instrument,
        "filter_name": _optional_text(label, "FILTER_NAME"),
        "image_time": label.get_datetime("IMAGE_TIME"),
        "exposure_duration": label.get_float("EXPOSURE_DURATION"),
        "scan_mode_id": _optional_text(label, "SCAN_MODE_ID"),
        "gain_mode_id": _optional_text(label, "GAIN_MODE_ID"),
        "edit_mode_id": _optional_text(label, "EDIT_MODE_ID"),
        "pvl_json": label.to_json(sort_keys=True),
    }
    return _LabelRecord(
        product_id=product_id,
        archive_path=archive_path,
        label_member=label_member,
        image_member_key=_member_key(image_member.as_posix()),
        metadata=metadata,
    )


def _optional_text(label: PvlLabel, field: str) -> str | None:
    value: JsonValue | None = label.get(field)
    if value is None:
        return None
    if not isinstance(value, str):
        raise PvlValueError(f"invalid {field}: {value!r}")
    return value


def _write_pickle_atomic(path: Path, image: NDArray[np.float32]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as stream:
            temporary_path = Path(stream.name)
            pickle.dump(image, stream, protocol=5)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary_path, path)
    except BaseException:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
        raise


def _upsert_metadata(connection: sqlite3.Connection, metadata: dict[str, Any]) -> None:
    connection.execute(
        """
        INSERT INTO image_metadata (
          product_id, image_id, target_name, instrument_name, filter_name,
          image_time, exposure_duration, scan_mode_id, gain_mode_id,
          edit_mode_id, pvl_json, image_lines, image_line_samples
        ) VALUES (
          :product_id, :image_id, :target_name, :instrument_name, :filter_name,
          :image_time, :exposure_duration, :scan_mode_id, :gain_mode_id,
          :edit_mode_id, :pvl_json, :image_lines, :image_line_samples
        )
        ON CONFLICT (product_id) DO UPDATE SET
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
          image_line_samples = excluded.image_line_samples
        """,
        metadata,
    )
