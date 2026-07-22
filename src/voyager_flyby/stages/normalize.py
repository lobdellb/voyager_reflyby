"""Low-fidelity histogram percentile normalization stage."""

from __future__ import annotations

import sqlite3

from voyager_flyby import db, images, pipeline
from voyager_flyby.stages import ingest

STAGE = "normalize"


def setup(connection: sqlite3.Connection) -> None:
    ingest.setup(connection)
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS histogram_norm (
            product_id TEXT PRIMARY KEY,
            p01 REAL NOT NULL,
            p99 REAL NOT NULL,
            FOREIGN KEY(product_id) REFERENCES image_metadata(product_id)
        )
        """
    )


def input_ids(connection: sqlite3.Connection) -> list[str]:
    setup(connection)
    return [
        row["product_id"]
        for row in connection.execute(
            """
            SELECT product_id FROM image_metadata
            WHERE is_used = 1 ORDER BY product_id
            """
        )
    ]


def run(connection: sqlite3.Connection) -> int:
    setup(connection)
    pending = pipeline.pending_ids(connection, STAGE, input_ids(connection))
    for product_id in pending:
        p01, p99 = images.thresholds(images.load(product_id))
        with db.transaction(connection):
            connection.execute(
                """
                INSERT INTO histogram_norm(product_id, p01, p99) VALUES (?, ?, ?)
                ON CONFLICT(product_id) DO UPDATE SET
                    p01 = excluded.p01, p99 = excluded.p99
                """,
                (product_id, p01, p99),
            )
            db.mark_complete(connection, STAGE, product_id)
    return len(pending)
