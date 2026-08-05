"""Quality-control decisions for ingested image metadata."""

from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Iterable, Sequence
from pathlib import Path

from voyager_flyby import config
from voyager_flyby.db import mark_complete, transaction
from voyager_flyby.pipeline import BaseStage

_SAFE_PRODUCT_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")


class QcError(ValueError):
    """Raised when quality-control inputs are invalid."""


class QcStage(BaseStage):
    """Set explicit inclusion flags for every ingested metadata row."""

    name = "qc"
    depends_on = ("ingest",)
    stage_scoped = False

    def __init__(self, *, bad_images_path: Path | None = None) -> None:
        self.bad_images_path = (
            config.SATURN_BAD_IMAGES_JSON
            if bad_images_path is None
            else bad_images_path
        )

    def input_product_ids(self, connection: sqlite3.Connection) -> Iterable[str]:
        """Return every ingested product ID in deterministic order."""
        rows = connection.execute(
            "SELECT product_id FROM image_metadata ORDER BY product_id"
        )
        return (row["product_id"] for row in rows)

    def process(
        self, connection: sqlite3.Connection, product_ids: Sequence[str]
    ) -> None:
        """Recalculate the full metadata table and mark every row complete."""
        del product_ids  # Any pending product triggers the specified full-table pass.
        bad_product_ids = _load_bad_product_ids(self.bad_images_path)
        rows = connection.execute(
            """
            SELECT product_id, target_name, image_time,
                   image_lines, image_line_samples
            FROM image_metadata
            ORDER BY product_id
            """
        ).fetchall()
        expected_lines, expected_samples = config.INGEST_EXPECTED_SHAPE

        with transaction(connection):
            for row in rows:
                product_id = row["product_id"]
                is_hand_flagged_bad = int(product_id in bad_product_ids)
                is_saturn_target = int(row["target_name"] == "SATURN")
                has_image_time = int(row["image_time"] is not None)
                is_expected_shape = int(
                    (row["image_lines"], row["image_line_samples"])
                    == (expected_lines, expected_samples)
                )
                is_used = int(
                    not is_hand_flagged_bad
                    and is_saturn_target
                    and has_image_time
                    and is_expected_shape
                )
                connection.execute(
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
                mark_complete(connection, self.name, product_id)


def _load_bad_product_ids(path: Path) -> frozenset[str]:
    """Load, canonicalize, and validate the curated bad-image list."""
    try:
        values = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise QcError(f"cannot load bad-image list {path}: {error}") from error

    if not isinstance(values, list):
        raise QcError("bad-image list must be a JSON list")

    canonical_ids: set[str] = set()
    for index, value in enumerate(values):
        if not isinstance(value, str):
            raise QcError(f"bad-image entry {index} must be a string")
        canonical = value.removesuffix(".IMG")
        if not _SAFE_PRODUCT_ID.fullmatch(canonical):
            raise QcError(f"invalid bad-image product ID at entry {index}: {value!r}")
        if canonical in canonical_ids:
            raise QcError(f"duplicate bad-image product ID: {canonical!r}")
        canonical_ids.add(canonical)
    return frozenset(canonical_ids)
