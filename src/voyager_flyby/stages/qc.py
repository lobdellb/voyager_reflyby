"""QC stage: mutates image_metadata, setting the three QC columns.

- is_hand_flagged_bad: membership in the hand-curated bad-images JSON
  (entries there may carry a trailing ".IMG"; they are normalized on load).
- is_saturn_target: target_name == "SATURN", strictly — no rings, moons, sky.
- is_used: not hand-flagged AND Saturn target. Downstream stages filter on it.

The whole table is cheap, so QC processes every row not yet recorded done;
marking the stage dirty re-runs it over everything.
"""

import json
import sqlite3
from pathlib import Path

from voyager_flyby import config, db
from voyager_flyby.pipeline import Stage


def load_bad_list(path: Path) -> set[str]:
    entries = json.loads(path.read_text())
    if not isinstance(entries, list):
        raise ValueError(f"{path}: expected a JSON list of product_id strings")
    return {str(e).removesuffix(".IMG") for e in entries}


class QcStage(Stage):
    name = "qc"
    depends_on = ("ingest",)

    def __init__(self, bad_images_json: Path | None = None):
        self.bad_images_json = (
            Path(bad_images_json) if bad_images_json else config.SATURN_BAD_IMAGES_JSON
        )

    def run(self, conn: sqlite3.Connection) -> None:
        bad = load_bad_list(self.bad_images_json)
        done = db.done_ids(conn, self.name)
        rows = conn.execute("SELECT product_id, target_name FROM image_metadata").fetchall()
        pending = [r for r in rows if r["product_id"] not in done]
        for row in pending:
            product_id = row["product_id"]
            is_bad = 1 if product_id in bad else 0
            is_saturn = 1 if row["target_name"] == "SATURN" else 0
            is_used = 1 if (not is_bad) and is_saturn else 0
            conn.execute(
                """
                UPDATE image_metadata
                SET is_hand_flagged_bad = ?, is_saturn_target = ?, is_used = ?
                WHERE product_id = ?
                """,
                (is_bad, is_saturn, is_used, product_id),
            )
            db.mark_done(conn, self.name, product_id)
        conn.commit()
        print(f"[qc] processed {len(pending)} rows ({len(rows) - len(pending)} already done)")
