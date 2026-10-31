"""QC stage: mutates image_metadata, setting the three QC columns.

- is_hand_flagged_bad: the hand review's verdict in
  data/inputs/image_quality_labels.json. A product absent from that file is NOT
  flagged -- absence means "nothing known against it", and the great majority of
  the archive has never been looked at.
- is_saturn_target: target_name == "SATURN", strictly -- no rings, moons, sky.
- is_used: not hand-flagged AND Saturn target. Downstream stages filter on it.

The labels file replaced a flat list of product ids (`saturn_bad_images.json`,
deleted in turn 11). Every entry in that list was rendered, reviewed and given a
verdict, a reason and a note, so the labels are a strict superset; keeping both
only let them drift, which they had. See KI-17.

`verdict` describes the SOURCE, not whether a frame renders well. The KI-16
frames have pristine sources and wrong pointing: they are labelled good, they
stay is_used, and they render blank until the pointing is fixed. Broken geometry
gets its own mechanism rather than borrowing this one.

The whole table is cheap, so QC processes every row not yet recorded done;
marking the stage dirty re-runs it over everything.
"""

import json
import sqlite3
from pathlib import Path

from voyager_flyby import config, db
from voyager_flyby.pipeline import LOCATION_REASON, Stage, all_products_pending


def load_labels(path: Path) -> dict[str, dict]:
    """The hand verdicts, keyed by product_id."""
    doc = json.loads(path.read_text())
    if not isinstance(doc, dict) or not isinstance(doc.get("labels"), dict):
        raise ValueError(f"{path}: expected a JSON object with a 'labels' object")
    return doc["labels"]


def bad_ids(labels: dict[str, dict]) -> set[str]:
    """Products the hand review rejected outright."""
    return {pid for pid, v in labels.items() if v.get("verdict") == "bad"}


class QcStage(Stage):
    name = "qc"
    depends_on = ("ingest",)
    table = None  # mutates image_metadata's QC columns; no table of its own
    config_exclude = {
        # The labels file's *contents* are the real input and are not
        # fingerprinted: edit it, then `inv mark-dirty qc`, as before turn 35.
        "IMAGE_QUALITY_LABELS_JSON": LOCATION_REASON,
    }

    def __init__(self, labels_json: Path | None = None):
        self.labels_json = Path(labels_json) if labels_json else config.IMAGE_QUALITY_LABELS_JSON

    def pending(self, conn: sqlite3.Connection) -> set[str]:
        """Every image_metadata row not yet recorded done -- not is_used minus
        done, since this stage is what *sets* is_used."""
        return all_products_pending(conn, self.name)

    def run(self, conn: sqlite3.Connection) -> None:
        labels = load_labels(self.labels_json)
        bad = bad_ids(labels)
        done = db.done_ids(conn, self.name)
        rows = conn.execute("SELECT product_id, target_name FROM image_metadata").fetchall()
        pending = [r for r in rows if r["product_id"] not in done]
        flagged = 0
        for row in pending:
            product_id = row["product_id"]
            is_bad = 1 if product_id in bad else 0
            flagged += is_bad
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
        # Print the match, not just the flag count: a mis-keyed labels file would
        # otherwise flag nothing and look like a clean run.
        known = {r["product_id"] for r in rows}
        print(
            f"[qc] labels: {len(labels)} product(s), {len(bad)} bad; "
            f"{len(set(labels) & known)} matched a row in image_metadata; "
            f"{flagged} row(s) flagged this pass"
        )
