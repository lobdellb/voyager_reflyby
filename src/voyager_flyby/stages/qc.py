"""QC stage: set usability flags on image_metadata."""

from __future__ import annotations

import json
import logging
import sqlite3
from pathlib import Path

from voyager_flyby import config, db
from voyager_flyby.pipeline import register_stage

logger = logging.getLogger(__name__)

STAGE = "qc"


def load_bad_list(path: Path | None = None) -> set[str]:
    p = Path(path) if path else config.SATURN_BAD_IMAGES_JSON
    with open(p, encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, list):
        raise ValueError(f"bad images JSON must be a list, got {type(data)}")
    return {str(x) for x in data}


def evaluate_row(
    *,
    product_id: str,
    target_name: str | None,
    image_time: object,
    image_lines: int | None,
    image_line_samples: int | None,
    bad_list: set[str],
    expected_shape: tuple[int, int] = config.INGEST_EXPECTED_SHAPE,
) -> dict[str, int]:
    is_hand_flagged_bad = 1 if product_id in bad_list else 0
    is_saturn_target = 1 if target_name == "SATURN" else 0
    has_image_time = 1 if image_time is not None else 0
    is_expected_shape = (
        1
        if (
            image_lines is not None
            and image_line_samples is not None
            and (image_lines, image_line_samples) == expected_shape
        )
        else 0
    )
    is_used = (
        1
        if (not is_hand_flagged_bad and is_saturn_target and has_image_time and is_expected_shape)
        else 0
    )
    return {
        "is_hand_flagged_bad": is_hand_flagged_bad,
        "is_saturn_target": is_saturn_target,
        "has_image_time": has_image_time,
        "is_expected_shape": is_expected_shape,
        "is_used": is_used,
    }


@register_stage(STAGE, depends_on=("ingest",))
def run(
    conn: sqlite3.Connection,
    *,
    bad_list_path: Path | None = None,
) -> dict:
    db.ensure_schema(conn)
    bad_list = load_bad_list(bad_list_path)
    done = db.completed_product_ids(conn, STAGE)
    rows = conn.execute(
        """
        SELECT product_id, target_name, image_time, image_lines, image_line_samples
        FROM image_metadata
        """
    ).fetchall()

    n = 0
    for row in rows:
        pid = row["product_id"]
        if pid in done:
            continue
        flags = evaluate_row(
            product_id=pid,
            target_name=row["target_name"],
            image_time=row["image_time"],
            image_lines=row["image_lines"],
            image_line_samples=row["image_line_samples"],
            bad_list=bad_list,
        )
        conn.execute(
            """
            UPDATE image_metadata SET
                is_hand_flagged_bad = :is_hand_flagged_bad,
                is_saturn_target = :is_saturn_target,
                has_image_time = :has_image_time,
                is_expected_shape = :is_expected_shape,
                is_used = :is_used
            WHERE product_id = :product_id
            """,
            {**flags, "product_id": pid},
        )
        db.mark_completed(conn, STAGE, pid)
        n += 1

    conn.commit()
    logger.info("qc processed %d rows", n)
    return {"processed": n}
