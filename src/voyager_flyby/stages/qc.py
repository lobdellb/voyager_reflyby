"""Quality-control decisions for ingested Voyager image metadata."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from voyager_flyby import config, db, pipeline
from voyager_flyby.stages import ingest

STAGE = "qc"


class QCError(RuntimeError):
    """Raised when QC inputs cannot produce trustworthy decisions."""


def load_bad_product_ids(
    bad_images_json: str | Path | None = None,
) -> frozenset[str]:
    """Load and validate the curated bad-image list.

    The checked-in list predates the database and contains image filenames such
    as ``C3473306_GEOMED.IMG``.  The database join key is the corresponding
    product ID, so an optional case-insensitive ``.IMG`` suffix is removed.
    Bare product IDs are accepted unchanged.
    """
    path = Path(
        config.SATURN_BAD_IMAGES_JSON if bad_images_json is None else bad_images_json
    )
    try:
        raw: Any = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise QCError(f"cannot read Saturn bad-image list {path}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise QCError(f"invalid JSON in Saturn bad-image list {path}: {exc}") from exc

    if not isinstance(raw, list):
        raise QCError(f"Saturn bad-image list {path} must be a JSON list")

    product_ids: set[str] = set()
    for index, entry in enumerate(raw):
        if not isinstance(entry, str):
            raise QCError(
                f"Saturn bad-image list {path} entry {index} must be a string"
            )
        if not entry:
            raise QCError(
                f"Saturn bad-image list {path} entry {index} must not be empty"
            )
        product_id = entry[:-4] if entry.upper().endswith(".IMG") else entry
        if not product_id:
            raise QCError(
                f"Saturn bad-image list {path} entry {index} has no product ID"
            )
        product_ids.add(product_id)
    return frozenset(product_ids)


def eligible_product_ids(connection: sqlite3.Connection) -> tuple[str, ...]:
    """Return every ingested metadata product in deterministic order."""
    return ingest.eligible_product_ids(connection)


def run(
    *,
    bad_images_json: str | Path | None = None,
    connection: sqlite3.Connection | None = None,
    db_path: str | Path | None = None,
) -> tuple[str, ...]:
    """Apply QC to pending metadata rows and return processed product IDs.

    An ordinary repeat skips rows already marked complete.  Dirtying QC removes
    those markers, causing the affected rows to have all five columns recomputed
    from current metadata, configuration, and curated-list contents.
    """
    bad_product_ids = load_bad_product_ids(bad_images_json)
    owns_connection = connection is None
    if connection is None:
        connection = db.connect(db_path)

    try:
        eligible = eligible_product_ids(connection)

        def process(conn: sqlite3.Connection, product_id: str) -> None:
            _apply_decision(conn, product_id, bad_product_ids)

        return pipeline.run_pending(connection, STAGE, eligible, process)
    finally:
        if owns_connection:
            connection.close()


def _apply_decision(
    connection: sqlite3.Connection,
    product_id: str,
    bad_product_ids: Iterable[str],
) -> None:
    row = connection.execute(
        """
        SELECT target_name, image_time, image_lines, image_line_samples
        FROM image_metadata
        WHERE product_id = ?
        """,
        (product_id,),
    ).fetchone()
    if row is None:
        raise QCError(f"QC input disappeared for product {product_id!r}")

    is_hand_flagged_bad = int(product_id in bad_product_ids)
    is_saturn_target = int(row["target_name"] == "SATURN")
    has_image_time = int(row["image_time"] is not None)
    actual_shape = (row["image_lines"], row["image_line_samples"])
    is_expected_shape = int(actual_shape == tuple(config.INGEST_EXPECTED_SHAPE))
    is_used = int(
        not is_hand_flagged_bad
        and is_saturn_target
        and has_image_time
        and is_expected_shape
    )

    cursor = connection.execute(
        """
        UPDATE image_metadata
        SET is_hand_flagged_bad = ?,
            is_saturn_target = ?,
            has_image_time = ?,
            is_expected_shape = ?,
            is_used = ?
        WHERE product_id = ?
        """,
        (
            is_hand_flagged_bad,
            is_saturn_target,
            has_image_time,
            is_expected_shape,
            is_used,
            product_id,
        ),
    )
    if cursor.rowcount != 1:
        raise QCError(f"failed to update QC input for product {product_id!r}")


__all__ = [
    "QCError",
    "eligible_product_ids",
    "load_bad_product_ids",
    "run",
]
