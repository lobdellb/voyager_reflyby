"""Quality-control flags for ingested image metadata."""

from __future__ import annotations

import json
import sqlite3

from voyager_flyby import config, db, pipeline
from voyager_flyby.stages import ingest

STAGE = "qc"


def setup(connection: sqlite3.Connection) -> None:
    ingest.setup(connection)


def input_ids(connection: sqlite3.Connection) -> list[str]:
    setup(connection)
    return [
        row["product_id"]
        for row in connection.execute(
            "SELECT product_id FROM image_metadata ORDER BY product_id"
        )
    ]


def _bad_products() -> set[str]:
    with config.SATURN_BAD_IMAGES_JSON.open(encoding="utf-8") as handle:
        values = json.load(handle)
    if not isinstance(values, list) or not all(
        isinstance(value, str) for value in values
    ):
        raise ValueError("SATURN_BAD_IMAGES_JSON must contain a list of strings")
    return set(values)


def run(connection: sqlite3.Connection) -> int:
    setup(connection)
    pending = pipeline.pending_ids(connection, STAGE, input_ids(connection))
    bad = _bad_products()
    processed = 0
    for product_id in pending:
        row = connection.execute(
            "SELECT target_name FROM image_metadata WHERE product_id = ?",
            (product_id,),
        ).fetchone()
        hand_bad = int(product_id in bad)
        saturn = int(row["target_name"] == "SATURN")
        used = int(not hand_bad and saturn)
        with db.transaction(connection):
            connection.execute(
                """
                UPDATE image_metadata SET
                    is_hand_flagged_bad = ?, is_saturn_target = ?, is_used = ?
                WHERE product_id = ?
                """,
                (hand_bad, saturn, used, product_id),
            )
            db.mark_complete(connection, STAGE, product_id)
        processed += 1
    return processed
