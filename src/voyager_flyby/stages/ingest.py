"""Two-pass ingestion of Voyager PDS archives.

The PDS label records metadata, while the embedded VICAR label is authoritative
for the image byte layout.  This stage deliberately records readable oddities;
whether an image is useful is decided later by QC.
"""

from __future__ import annotations

import json
import os
import pickle
import sqlite3
import tarfile
import tempfile
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

import numpy as np

from voyager_flyby import config, db, pipeline
from voyager_flyby.io import pvl, vicar

STAGE = "ingest"


class IngestError(RuntimeError):
    """Raised when archive structure cannot support a complete ingest."""


@dataclass(frozen=True)
class _Product:
    product_id: str
    archive_path: Path
    label_member: str
    image_member: str
    metadata: dict[str, Any]


def setup_schema(connection: sqlite3.Connection) -> None:
    """Create the ingest-owned metadata table, idempotently."""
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


def image_path(product_id: str, images_dir: str | Path | None = None) -> Path:
    """Return the final pickle path for one product."""
    if not product_id or PurePosixPath(product_id).name != product_id:
        raise IngestError(f"unsafe PRODUCT_ID for image filename: {product_id!r}")
    root = config.IMAGES_DIR if images_dir is None else Path(images_dir)
    return Path(root) / f"{product_id}.pkl"


def eligible_product_ids(connection: sqlite3.Connection) -> tuple[str, ...]:
    """Return ingested product IDs in deterministic order."""
    setup_schema(connection)
    rows = connection.execute(
        "SELECT product_id FROM image_metadata ORDER BY product_id"
    )
    return tuple(str(row["product_id"]) for row in rows)


def run(
    *,
    source_files_dir: str | Path | None = None,
    images_dir: str | Path | None = None,
    connection: sqlite3.Connection | None = None,
    db_path: str | Path | None = None,
) -> tuple[str, ...]:
    """Ingest all configured ``.tar.gz`` volumes and return processed IDs.

    Archives and members are considered in lexical order.  Labels are parsed
    and matched in pass one; only after that catalog succeeds are pending image
    members decoded in pass two.
    """
    source_root = Path(
        config.SOURCE_FILES_DIR if source_files_dir is None else source_files_dir
    )
    image_root = Path(config.IMAGES_DIR if images_dir is None else images_dir)
    archives = tuple(sorted(source_root.glob("*.tar.gz"), key=lambda path: path.name))

    owns_connection = connection is None
    if connection is None:
        connection = db.connect(db_path)
    try:
        setup_schema(connection)
        products = _collect_products(archives)
        pending = pipeline.pending_inputs(
            connection,
            STAGE,
            products,
            artifact_exists=lambda product_id: image_path(
                product_id, image_root
            ).is_file(),
        )
        pending_set = set(pending)

        for archive_path in archives:
            archive_products = tuple(
                product
                for product in products.values()
                if product.archive_path == archive_path
                and product.product_id in pending_set
            )
            if archive_products:
                _decode_archive(archive_path, archive_products, image_root, connection)
        return pending
    finally:
        if owns_connection:
            connection.close()


def _collect_products(archives: Iterable[Path]) -> dict[str, _Product]:
    products: dict[str, _Product] = {}
    for archive_path in archives:
        try:
            with tarfile.open(archive_path, mode="r:gz") as archive:
                members = tuple(
                    sorted(archive.getmembers(), key=lambda member: member.name)
                )
                image_members = _image_members_by_stem(members)
                for member in members:
                    if not member.isfile() or not _is_data_label(member.name):
                        continue
                    stem = PurePosixPath(member.name).stem
                    if not stem.endswith("_GEOMED"):
                        continue
                    parsed = _read_label(archive, member, archive_path)
                    raw_product_id = _required_text(parsed, "PRODUCT_ID", member.name)
                    product_id = _canonical_product_id(raw_product_id)
                    instrument_name = _required_text(
                        parsed, "INSTRUMENT_NAME", member.name
                    )
                    if product_id != stem:
                        raise IngestError(
                            f"{archive_path}:{member.name}: PRODUCT_ID {product_id!r} "
                            f"does not match label filename {stem!r}"
                        )
                    if instrument_name not in {
                        config.INSTRUMENT_NA,
                        config.INSTRUMENT_WA,
                    }:
                        continue
                    if product_id in products:
                        previous = products[product_id]
                        raise IngestError(
                            f"duplicate PRODUCT_ID {product_id!r} in "
                            f"{previous.archive_path}:{previous.label_member} and "
                            f"{archive_path}:{member.name}"
                        )
                    matching_images = image_members.get(product_id, ())
                    if not matching_images:
                        raise IngestError(
                            f"{archive_path}:{member.name}: missing matching DATA/ "
                            f"image {product_id}.IMG"
                        )
                    if len(matching_images) > 1:
                        raise IngestError(
                            f"{archive_path}:{member.name}: multiple matching DATA/ "
                            f"images for {product_id!r}"
                        )
                    products[product_id] = _Product(
                        product_id=product_id,
                        archive_path=archive_path,
                        label_member=member.name,
                        image_member=matching_images[0],
                        metadata=_metadata(parsed, product_id, instrument_name),
                    )
        except (tarfile.TarError, OSError) as exc:
            raise IngestError(f"cannot read archive {archive_path}: {exc}") from exc
    return dict(sorted(products.items()))


def _decode_archive(
    archive_path: Path,
    products: tuple[_Product, ...],
    image_root: Path,
    connection: sqlite3.Connection,
) -> None:
    try:
        archive = tarfile.open(archive_path, mode="r:gz")
    except (tarfile.TarError, OSError) as exc:
        raise IngestError(f"cannot read archive {archive_path}: {exc}") from exc
    with archive:
        for product in sorted(products, key=lambda item: item.product_id):
            try:
                member = archive.getmember(product.image_member)
                extracted = archive.extractfile(member)
                if extracted is None:
                    location = f"{archive_path}:{product.image_member}"
                    raise IngestError(f"{location}: image is not a file")
                with extracted:
                    image = vicar.read_image(extracted)
            except (KeyError, tarfile.TarError, OSError, vicar.VicarError) as exc:
                raise IngestError(
                    f"cannot decode {archive_path}:{product.image_member}: {exc}"
                ) from exc
            if image.dtype != np.float32:
                raise IngestError(
                    f"{product.product_id}: VICAR decoder returned impossible "
                    f"dtype {image.dtype}; expected float32"
                )
            _persist_product(connection, product, image, image_root)


def _persist_product(
    connection: sqlite3.Connection,
    product: _Product,
    image: np.ndarray,
    image_root: Path,
) -> None:
    final_path = image_path(product.product_id, image_root)
    try:
        _atomic_pickle(image, final_path)
    except OSError as exc:
        raise IngestError(
            f"cannot persist image pickle for {product.product_id}: {exc}"
        ) from exc
    values = {
        **product.metadata,
        "image_lines": int(image.shape[0]),
        "image_line_samples": int(image.shape[1]),
    }
    columns = tuple(values)
    assignments = ", ".join(
        f"{column} = excluded.{column}" for column in columns if column != "product_id"
    )
    placeholders = ", ".join("?" for _ in columns)
    with connection:
        connection.execute(
            f"""
            INSERT INTO image_metadata ({", ".join(columns)})
            VALUES ({placeholders})
            ON CONFLICT(product_id) DO UPDATE SET {assignments}
            """,  # noqa: S608 - column names are a fixed internal tuple
            tuple(values[column] for column in columns),
        )
        db.record_completion(connection, STAGE, product.product_id)


def _atomic_pickle(image: np.ndarray, final_path: Path) -> None:
    final_path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            prefix=f".{final_path.name}.",
            suffix=".tmp",
            dir=final_path.parent,
            delete=False,
        ) as output:
            temporary_path = Path(output.name)
            pickle.dump(image, output, protocol=5)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary_path, final_path)
        temporary_path = None
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def _metadata(
    parsed: pvl.ParsedLabel, product_id: str, instrument_name: str
) -> dict[str, Any]:
    return {
        "product_id": product_id,
        "image_id": pvl.get_text(parsed, "IMAGE_ID"),
        "target_name": pvl.get_text(parsed, "TARGET_NAME"),
        "instrument_name": instrument_name,
        "filter_name": pvl.get_text(parsed, "FILTER_NAME"),
        "image_time": pvl.get_datetime(parsed, "IMAGE_TIME"),
        "exposure_duration": pvl.get_number(parsed, "EXPOSURE_DURATION"),
        "scan_mode_id": pvl.get_text(parsed, "SCAN_MODE_ID"),
        "gain_mode_id": pvl.get_text(parsed, "GAIN_MODE_ID"),
        "edit_mode_id": pvl.get_text(parsed, "EDIT_MODE_ID"),
        "pvl_json": json.dumps(parsed, sort_keys=True, separators=(",", ":")),
    }


def _canonical_product_id(raw_product_id: str) -> str:
    """Return the archive-member stem used as the pipeline's product key."""
    if raw_product_id.casefold().endswith(".img"):
        return raw_product_id[:-4]
    return raw_product_id


def _required_text(parsed: pvl.ParsedLabel, field_name: str, member_name: str) -> str:
    try:
        value = pvl.get_text(parsed, field_name)
    except TypeError as exc:
        raise IngestError(
            f"{member_name}: required PVL field {field_name} is not text"
        ) from exc
    if value is None or not value.strip():
        raise IngestError(f"{member_name}: missing required PVL field {field_name}")
    return value


def _read_label(
    archive: tarfile.TarFile, member: tarfile.TarInfo, archive_path: Path
) -> pvl.ParsedLabel:
    extracted = archive.extractfile(member)
    if extracted is None:
        raise IngestError(f"{archive_path}:{member.name}: label is not a file")
    try:
        with extracted:
            return pvl.parse_label(extracted.read())
    except (OSError, pvl.PVLParseError) as exc:
        raise IngestError(
            f"cannot parse label {archive_path}:{member.name}: {exc}"
        ) from exc


def _image_members_by_stem(
    members: Iterable[tarfile.TarInfo],
) -> dict[str, tuple[str, ...]]:
    collected: dict[str, list[str]] = {}
    for member in members:
        if not member.isfile() or not _is_data_image(member.name):
            continue
        stem = PurePosixPath(member.name).stem
        collected.setdefault(stem, []).append(member.name)
    return {stem: tuple(names) for stem, names in collected.items()}


def _is_data_label(name: str) -> bool:
    path = PurePosixPath(name)
    return path.suffix.upper() == ".LBL" and "DATA" in path.parts[:-1]


def _is_data_image(name: str) -> bool:
    path = PurePosixPath(name)
    return path.suffix.upper() == ".IMG" and "DATA" in path.parts[:-1]


__all__ = [
    "IngestError",
    "eligible_product_ids",
    "image_path",
    "run",
    "setup_schema",
]
