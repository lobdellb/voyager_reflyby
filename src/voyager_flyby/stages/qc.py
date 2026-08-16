"""Quality-control stage for ingested image metadata."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from voyager_flyby import config
from voyager_flyby.db import connect, mark_complete, transaction
from voyager_flyby.pipeline import RunStats, Stage
from voyager_flyby.stages.ingest import ensure_schema as ensure_ingest_schema


class QcStage(Stage):
    name = "qc"

    def __init__(self, *, bad_images_path: Path = config.SATURN_BAD_IMAGES_JSON):
        self.bad_images_path = Path(bad_images_path)
        self._bad_product_ids: set[str] | None = None

    def setup(self, connection: sqlite3.Connection) -> None:
        ensure_ingest_schema(connection)
        self._bad_product_ids = _load_bad_product_ids(self.bad_images_path)

    def input_product_ids(self, connection: sqlite3.Connection) -> set[str]:
        return {
            row["product_id"]
            for row in connection.execute("SELECT product_id FROM image_metadata")
        }

    def process_one(
        self,
        connection: sqlite3.Connection,
        product_id: str,
    ) -> None:
        row = connection.execute(
            """
            SELECT product_id, target_name, image_time,
                   image_lines, image_line_samples
            FROM image_metadata
            WHERE product_id = ?
            """,
            (product_id,),
        ).fetchone()
        if row is None:
            raise KeyError(f"unknown image product {product_id}")
        if self._bad_product_ids is None:
            raise RuntimeError("QC stage has not been set up")

        hand_bad = int(product_id in self._bad_product_ids)
        saturn = int(row["target_name"] == "SATURN")
        has_time = int(row["image_time"] is not None)
        expected_shape = int(
            (row["image_lines"], row["image_line_samples"])
            == config.INGEST_EXPECTED_SHAPE
        )
        used = int(not hand_bad and saturn and has_time and expected_shape)
        with transaction(connection):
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
            mark_complete(connection, self.name, product_id)


def run(
    *,
    db_path: Path = config.DB_PATH,
    bad_images_path: Path = config.SATURN_BAD_IMAGES_JSON,
) -> RunStats:
    connection = connect(db_path)
    try:
        return QcStage(bad_images_path=bad_images_path).run(connection)
    finally:
        connection.close()


def _load_bad_product_ids(path: Path) -> set[str]:
    with path.open(encoding="utf-8") as handle:
        value = json.load(handle)
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ValueError(f"{path} must contain a JSON list of product ID strings")
    if len(value) != len(set(value)):
        raise ValueError(f"{path} contains duplicate product IDs")
    return set(value)
