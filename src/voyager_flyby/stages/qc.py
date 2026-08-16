"""Quality-control decisions over ingested metadata."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from voyager_flyby import config
from voyager_flyby.db import connect, record_completion

STAGE = "qc"


def setup(connection: sqlite3.Connection) -> None:
    from voyager_flyby.stages.ingest import setup as setup_ingest

    setup_ingest(connection)


def input_ids(connection: sqlite3.Connection) -> list[str]:
    setup(connection)
    rows = connection.execute(
        "SELECT product_id FROM image_metadata ORDER BY product_id"
    )
    return [row["product_id"] for row in rows]


def _bad_products() -> set[str]:
    path = Path(config.SATURN_BAD_IMAGES_JSON)
    with path.open(encoding="utf-8") as stream:
        values = json.load(stream)
    if not isinstance(values, list) or not all(
        isinstance(item, str) for item in values
    ):
        raise ValueError(f"{path} must contain a JSON list of product ID strings")
    return set(values)


def run() -> int:
    connection = connect()
    setup(connection)
    bad_products = _bad_products()
    processed = 0
    try:
        from voyager_flyby.pipeline import pending_ids

        for product_id in pending_ids(connection, STAGE):
            row = connection.execute(
                """
                SELECT target_name, image_time, image_lines, image_line_samples
                FROM image_metadata
                WHERE product_id = ?
                """,
                (product_id,),
            ).fetchone()
            hand_bad = int(product_id in bad_products)
            saturn = int(row["target_name"] == "SATURN")
            has_time = int(row["image_time"] is not None)
            expected_shape = int(
                (row["image_lines"], row["image_line_samples"])
                == config.INGEST_EXPECTED_SHAPE
            )
            used = int(not hand_bad and saturn and has_time and expected_shape)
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
                        hand_bad,
                        saturn,
                        has_time,
                        expected_shape,
                        used,
                        product_id,
                    ),
                )
                record_completion(connection, STAGE, product_id)
            processed += 1
    finally:
        connection.close()
    return processed
