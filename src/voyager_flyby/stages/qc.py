"""Quality-control classification for ingested images."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from voyager_flyby import config, db
from voyager_flyby.stages import ingest

STAGE = "qc"


def setup(connection: sqlite3.Connection) -> None:
    ingest.setup(connection)


def input_product_ids(connection: sqlite3.Connection) -> list[str]:
    return ingest.input_product_ids(connection)


def _load_bad_images(path: str | Path) -> set[str]:
    try:
        value = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(f"could not load bad-image list {path}: {error}") from error
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ValueError(f"bad-image list {path} must be a JSON list of strings")
    return set(value)


def run(
    *,
    db_path: str | Path | None = None,
    bad_images_path: str | Path | None = None,
) -> None:
    """Classify every pending metadata row."""
    connection = db.connect(db_path)
    try:
        setup(connection)
        bad_images = _load_bad_images(bad_images_path or config.SATURN_BAD_IMAGES_JSON)
        completed = db.completed_product_ids(connection, STAGE)
        rows = connection.execute(
            """
            SELECT product_id, target_name, image_time,
                   image_lines, image_line_samples
            FROM image_metadata
            ORDER BY product_id
            """
        )
        for row in rows:
            product_id = row["product_id"]
            if product_id in completed:
                continue
            is_hand_flagged_bad = int(product_id in bad_images)
            is_saturn_target = int(row["target_name"] == "SATURN")
            has_image_time = int(row["image_time"] is not None)
            is_expected_shape = int(
                (row["image_lines"], row["image_line_samples"])
                == tuple(config.INGEST_EXPECTED_SHAPE)
            )
            is_used = int(
                not is_hand_flagged_bad
                and is_saturn_target
                and has_image_time
                and is_expected_shape
            )
            with connection:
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
                db.mark_completed(connection, STAGE, product_id)
    finally:
        connection.close()
