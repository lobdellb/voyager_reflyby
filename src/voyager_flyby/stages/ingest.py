"""Ingest ISS GEOMED products from PDS volume archives."""

from __future__ import annotations

import logging
import sqlite3
import tarfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

import numpy as np

from voyager_flyby import config, db
from voyager_flyby.io.files import atomic_pickle
from voyager_flyby.io.pvl import ParsedLabel, parse_datetime, parse_float, parse_label
from voyager_flyby.io.vicar import decode_image

LOGGER = logging.getLogger(__name__)
STAGE = "ingest"

IMAGE_METADATA_SCHEMA = """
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


@dataclass(frozen=True)
class ProductLabel:
    product_id: str
    member_stem: str
    parsed: ParsedLabel


def setup(connection: sqlite3.Connection) -> None:
    connection.execute(IMAGE_METADATA_SCHEMA)
    connection.commit()


def image_path(product_id: str, images_dir: str | Path | None = None) -> Path:
    return Path(images_dir or config.IMAGES_DIR) / f"{product_id}.pkl"


def artifact_exists(product_id: str, images_dir: str | Path | None = None) -> bool:
    return image_path(product_id, images_dir).is_file()


def input_product_ids(connection: sqlite3.Connection) -> list[str]:
    if not db.table_exists(connection, "image_metadata"):
        return []
    return [
        row["product_id"]
        for row in connection.execute(
            "SELECT product_id FROM image_metadata ORDER BY product_id"
        )
    ]


def _is_data_label(member_name: str) -> bool:
    path = PurePosixPath(member_name)
    return (
        not path.is_absolute()
        and "DATA" in path.parts
        and "BROWSE" not in path.parts
        and path.suffix.upper() == ".LBL"
        and path.stem.upper().endswith("_GEOMED")
    )


def _is_matching_image(member_name: str, stems: set[str]) -> bool:
    path = PurePosixPath(member_name)
    return (
        not path.is_absolute()
        and "DATA" in path.parts
        and "BROWSE" not in path.parts
        and path.suffix.upper() == ".IMG"
        and path.stem in stems
    )


def _text_value(parsed: ParsedLabel, field: str) -> str | None:
    value = parsed.optional(field)
    return None if value is None else str(value)


def _upsert_label(
    connection: sqlite3.Connection,
    product: ProductLabel,
) -> None:
    parsed = product.parsed
    values = (
        product.product_id,
        _text_value(parsed, "IMAGE_ID"),
        _text_value(parsed, "TARGET_NAME"),
        str(parsed.required("INSTRUMENT_NAME")),
        _text_value(parsed, "FILTER_NAME"),
        parse_datetime(parsed.optional("IMAGE_TIME")),
        parse_float(parsed.optional("EXPOSURE_DURATION"), field="EXPOSURE_DURATION"),
        _text_value(parsed, "SCAN_MODE_ID"),
        _text_value(parsed, "GAIN_MODE_ID"),
        _text_value(parsed, "EDIT_MODE_ID"),
        parsed.json(),
    )
    connection.execute(
        """
        INSERT INTO image_metadata(
            product_id, image_id, target_name, instrument_name, filter_name,
            image_time, exposure_duration, scan_mode_id, gain_mode_id,
            edit_mode_id, pvl_json
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
        values,
    )


def _read_member(archive: tarfile.TarFile, member: tarfile.TarInfo) -> bytes:
    stream = archive.extractfile(member)
    if stream is None:
        raise ValueError(f"archive member is not a readable file: {member.name}")
    return stream.read()


def _label_pass(
    archive_path: Path,
    connection: sqlite3.Connection,
) -> dict[str, ProductLabel]:
    accepted: dict[str, ProductLabel] = {}
    try:
        with tarfile.open(archive_path, "r:gz") as archive:
            for member in archive:
                if not member.isfile() or not _is_data_label(member.name):
                    continue
                try:
                    parsed = parse_label(_read_member(archive, member))
                    product_id = str(parsed.required("PRODUCT_ID"))
                    instrument = str(parsed.required("INSTRUMENT_NAME"))
                except Exception as error:
                    raise ValueError(
                        f"{archive_path.name}:{member.name}: {error}"
                    ) from error
                if instrument not in {config.INSTRUMENT_NA, config.INSTRUMENT_WA}:
                    continue
                stem = PurePosixPath(member.name).stem
                if stem in accepted:
                    raise ValueError(
                        f"{archive_path.name}: duplicate GEOMED label stem {stem!r}"
                    )
                product = ProductLabel(product_id, stem, parsed)
                with connection:
                    _upsert_label(connection, product)
                accepted[stem] = product
    except (tarfile.TarError, OSError) as error:
        raise ValueError(f"could not read archive {archive_path}: {error}") from error
    return accepted


def _image_pass(
    archive_path: Path,
    products: dict[str, ProductLabel],
    connection: sqlite3.Connection,
    images_dir: str | Path,
) -> None:
    completed = db.completed_product_ids(connection, STAGE)
    pending = {
        stem: product
        for stem, product in products.items()
        if product.product_id not in completed
        or not artifact_exists(product.product_id, images_dir)
    }
    if not pending:
        return
    found: set[str] = set()
    try:
        with tarfile.open(archive_path, "r:gz") as archive:
            for member in archive:
                if not member.isfile() or not _is_matching_image(
                    member.name, set(pending)
                ):
                    continue
                stem = PurePosixPath(member.name).stem
                product = pending[stem]
                try:
                    image = decode_image(_read_member(archive, member))
                except Exception as error:
                    raise ValueError(
                        f"{archive_path.name}:{member.name}: {error}"
                    ) from error
                if image.dtype != np.float32:
                    raise AssertionError(
                        f"expected post-cast float32, got {image.dtype}"
                    )
                destination = image_path(product.product_id, images_dir)
                atomic_pickle(destination, image)
                with connection:
                    _upsert_label(connection, product)
                    connection.execute(
                        """
                        UPDATE image_metadata
                        SET image_lines = ?, image_line_samples = ?
                        WHERE product_id = ?
                        """,
                        (image.shape[0], image.shape[1], product.product_id),
                    )
                    db.mark_completed(connection, STAGE, product.product_id)
                found.add(stem)
    except (tarfile.TarError, OSError) as error:
        raise ValueError(f"could not read archive {archive_path}: {error}") from error
    missing = sorted(set(pending) - found)
    if missing:
        raise ValueError(
            f"{archive_path.name}: no matching .IMG for: {', '.join(missing)}"
        )


def run(
    *,
    db_path: str | Path | None = None,
    source_dir: str | Path | None = None,
    images_dir: str | Path | None = None,
) -> None:
    """Run ingest serially across every configured archive."""
    source = Path(source_dir or config.SOURCE_FILES_DIR)
    image_cache = Path(images_dir or config.IMAGES_DIR)
    archives = sorted(source.glob("*.tar.gz"))
    if not archives:
        raise FileNotFoundError(f"no .tar.gz archives found under {source}")
    connection = db.connect(db_path)
    try:
        setup(connection)
        for archive_path in archives:
            LOGGER.info("ingest labels: %s", archive_path.name)
            products = _label_pass(archive_path, connection)
            LOGGER.info(
                "ingest images: %s (%d ISS products)", archive_path.name, len(products)
            )
            _image_pass(archive_path, products, connection, image_cache)
    finally:
        connection.close()
