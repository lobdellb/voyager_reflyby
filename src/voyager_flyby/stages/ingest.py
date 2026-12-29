"""Ingest stage: PDS .tar.gz archives -> image_metadata rows + pickled arrays.

Two passes per archive (each pass streams the whole tarball — gzip has no
random access):

- Pass 1 reads every DATA/**/*.LBL, keeps ISS GEOMED products only, and
  upserts one image_metadata row per product.
- Pass 2 reads every DATA/**/*.IMG for known products, decodes VICAR,
  and pickles a float32 (1000, 1000) array per product.

product_id is the PVL PRODUCT_ID with its trailing ".IMG" stripped
(e.g. "C2783018_GEOMED") and is the join key across the whole database.

Any unrecoverable error fails the whole stage and stops the run: no partial
ingest, no error column. Fix the offending file (or exclude the archive
upstream) and re-run. One deliberate exception: GEOMED products whose VICAR
data is not 1000x1000 (the dataset contains e.g. 800x800 reduced-readout
frames whose labels still claim 1000x1000) are rejected with a warning and
never enter the DB — they are a known product variant, not corruption.

Resumability: a pipeline_state('ingest', product_id) row is written in the
same transaction as the pickle write (metadata was upserted by Pass 1; the
product only counts as done once its pickle exists). A missing pickle on
disk overrides "done". As a fast path, an archive is skipped without being
opened when image_metadata already has rows from it and none are pending —
this is what the extra `source_archive` column is for.
"""

import pickle
import sqlite3
import tarfile
from datetime import datetime
from pathlib import Path

import numpy as np

from voyager_flyby import config, db
from voyager_flyby.io import pvl, vicar
from voyager_flyby.pipeline import LOCATION_REASON, Stage, all_products_pending, listdir

PICKLE_PROTOCOL = 5

SCHEMA = """
CREATE TABLE IF NOT EXISTS image_metadata (
  product_id           TEXT PRIMARY KEY,
  image_id             TEXT,
  target_name          TEXT,
  instrument_name      TEXT,
  filter_name          TEXT,
  image_time           TIMESTAMP,
  exposure_duration    REAL,
  scan_mode_id         TEXT,
  gain_mode_id         TEXT,
  edit_mode_id         TEXT,
  pvl_json             TEXT,
  source_archive       TEXT,
  is_hand_flagged_bad  INTEGER,
  is_saturn_target     INTEGER,
  is_used              INTEGER
)
"""


# The per-archive completeness check queries image_metadata by source_archive,
# once per archive on every single pipeline run. Without this index that is a
# full scan of the largest table in the database (pvl_json makes each row fat),
# so ~22 archives cost several gigabytes of reads and minutes of wall clock
# before any stage does real work. Not a schema change in the sense that needs a
# drop-and-rebuild: an index changes no stored value.
INDEXES = (
    "CREATE INDEX IF NOT EXISTS idx_image_metadata_source_archive "
    "ON image_metadata(source_archive)",
)


class IngestError(RuntimeError):
    pass


def pickle_path(images_dir: Path, product_id: str) -> Path:
    return images_dir / f"{product_id}.pkl"


def _is_data_member(name: str, suffix: str) -> bool:
    return "/DATA/" in name and name.endswith(suffix)


def _product_id_from_member(name: str, suffix: str) -> str:
    return Path(name).name.removesuffix(suffix)


class IngestStage(Stage):
    name = "ingest"
    depends_on = ()
    table = "image_metadata"
    expensive = True
    cost = "90 min for a full run"
    config_exclude = {
        "IMAGES_DIR": LOCATION_REASON,
        "SOURCE_FILES_DIR": LOCATION_REASON,
    }

    def __init__(self, source_dir: Path | None = None, images_dir: Path | None = None):
        self.source_dir = Path(source_dir) if source_dir else config.SOURCE_FILES_DIR
        self.images_dir = Path(images_dir) if images_dir else config.IMAGES_DIR

    def pending(self, conn: sqlite3.Connection) -> set[str]:
        """Products discovered so far without a done row *and* a pickle on disk
        (a missing pickle overrides "done", as `run` treats it). Archives not
        yet scanned contribute nothing until read; an empty image_metadata
        means the whole stage is pending."""
        return all_products_pending(conn, self.name, listdir(self.images_dir), ".pkl")

    def run(self, conn: sqlite3.Connection) -> None:
        conn.execute(SCHEMA)
        for statement in INDEXES:
            conn.execute(statement)
        conn.commit()
        self.images_dir.mkdir(parents=True, exist_ok=True)

        archives = sorted(self.source_dir.glob("*.tar.gz"))
        if not archives:
            raise IngestError(f"no .tar.gz archives found under {self.source_dir}")

        for archive in archives:
            done = self._done_with_pickles(conn)
            if self._archive_complete(conn, archive.name, done):
                print(f"[ingest] {archive.name}: complete, skipping")
                continue
            n_meta = self._pass1_labels(conn, archive, done)
            done = self._done_with_pickles(conn)
            n_pickled = self._pass2_images(conn, archive, done)
            print(f"[ingest] {archive.name}: {n_meta} labels upserted, {n_pickled} images pickled")
            self._warn_if_incomplete(conn, archive.name)

    # -- resumability -------------------------------------------------------

    def _done_with_pickles(self, conn: sqlite3.Connection) -> set[str]:
        """'done' per pipeline_state, minus products whose pickle is missing on disk."""
        return {
            pid
            for pid in db.done_ids(conn, self.name)
            if pickle_path(self.images_dir, pid).exists()
        }

    def _archive_complete(
        self, conn: sqlite3.Connection, archive_name: str, done: set[str]
    ) -> bool:
        rows = conn.execute(
            "SELECT product_id FROM image_metadata WHERE source_archive = ?", (archive_name,)
        ).fetchall()
        return bool(rows) and all(r["product_id"] in done for r in rows)

    def _warn_if_incomplete(self, conn: sqlite3.Connection, archive_name: str) -> None:
        done = self._done_with_pickles(conn)
        missing = [
            r["product_id"]
            for r in conn.execute(
                "SELECT product_id FROM image_metadata WHERE source_archive = ?", (archive_name,)
            )
            if r["product_id"] not in done
        ]
        if missing:
            print(
                f"[ingest] WARNING: {archive_name} has {len(missing)} products with metadata "
                f"but no pickle (no .IMG seen?): {missing[:5]}{'...' if len(missing) > 5 else ''}"
            )

    # -- pass 1: labels ------------------------------------------------------

    def _pass1_labels(self, conn: sqlite3.Connection, archive: Path, done: set[str]) -> int:
        count = 0
        with tarfile.open(archive, "r|gz") as tf:
            for member in tf:
                if not _is_data_member(member.name, ".LBL"):
                    continue
                product_id = _product_id_from_member(member.name, ".LBL")
                if not product_id.endswith("_GEOMED") or product_id in done:
                    continue
                label = pvl.parse_label(tf.extractfile(member).read())
                if label.get("INSTRUMENT_NAME") not in (
                    config.INSTRUMENT_NA,
                    config.INSTRUMENT_WA,
                ):
                    continue
                self._upsert_metadata(conn, product_id, label, archive.name, member.name)
                count += 1
        conn.commit()
        return count

    def _upsert_metadata(
        self,
        conn: sqlite3.Connection,
        product_id: str,
        label: dict,
        archive_name: str,
        member_name: str,
    ) -> None:
        pvl_pid = str(label.get("PRODUCT_ID", "")).removesuffix(".IMG")
        if pvl_pid != product_id:
            raise IngestError(
                f"{member_name}: PVL PRODUCT_ID {label.get('PRODUCT_ID')!r} "
                f"does not match file name {product_id!r}"
            )
        image_time = label.get("IMAGE_TIME")
        if not isinstance(image_time, datetime):
            image_time = None  # e.g. "UNK" on dark-current calibration frames
        exposure = label.get("EXPOSURE_DURATION")
        exposure = float(exposure) if isinstance(exposure, int | float) else None

        def text(key: str) -> str | None:
            val = label.get(key)
            return None if val is None else str(val)

        conn.execute(
            """
            INSERT INTO image_metadata (
              product_id, image_id, target_name, instrument_name, filter_name,
              image_time, exposure_duration, scan_mode_id, gain_mode_id,
              edit_mode_id, pvl_json, source_archive
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(product_id) DO UPDATE SET
              image_id = excluded.image_id,
              target_name = excluded.target_name,
              instrument_name = excluded.instrument_name,
              filter_name = excluded.filter_name,
              image_time = excluded.image_time,
              exposure_duration = excluded.exposure_duration,
              scan_mode_id = excluded.scan_mode_id,
              gain_mode_id = excluded.gain_mode_id,
              edit_mode_id = excluded.edit_mode_id,
              pvl_json = excluded.pvl_json,
              source_archive = excluded.source_archive
            """,
            (
                product_id,
                text("IMAGE_ID"),
                text("TARGET_NAME"),
                text("INSTRUMENT_NAME"),
                text("FILTER_NAME"),
                image_time,
                exposure,
                text("SCAN_MODE_ID"),
                text("GAIN_MODE_ID"),
                text("EDIT_MODE_ID"),
                pvl.to_json(label),
                archive_name,
            ),
        )

    # -- pass 2: images ------------------------------------------------------

    def _pass2_images(self, conn: sqlite3.Connection, archive: Path, done: set[str]) -> int:
        known = {r["product_id"] for r in conn.execute("SELECT product_id FROM image_metadata")}
        count = 0
        with tarfile.open(archive, "r|gz") as tf:
            for member in tf:
                if not _is_data_member(member.name, ".IMG"):
                    continue
                product_id = _product_id_from_member(member.name, ".IMG")
                if product_id not in known or product_id in done:
                    continue
                image = vicar.decode_image(tf.extractfile(member).read())
                expected = (config.EXPORT_SOURCE_SIZE, config.EXPORT_SOURCE_SIZE)
                if image.shape != expected:
                    # A real dataset quirk: some GEOMED products are 800x800 (reduced
                    # readout, e.g. EDIT_MODE_ID "1:2") while their PDS label still
                    # claims 1000x1000 — only the VICAR header tells the truth. Such
                    # products never enter the DB, like non-ISS ones; drop the Pass 1
                    # metadata row so the archive can still complete.
                    print(
                        f"[ingest] WARNING: {member.name} is {image.shape}, not {expected}; "
                        "rejecting product"
                    )
                    conn.execute("DELETE FROM image_metadata WHERE product_id = ?", (product_id,))
                    conn.commit()
                    continue
                if image.dtype != np.float32:
                    raise IngestError(
                        f"{member.name}: decoded to dtype {image.dtype}, expected float32"
                    )
                target = pickle_path(self.images_dir, product_id)
                tmp = target.with_suffix(".pkl.tmp")
                with open(tmp, "wb") as f:
                    pickle.dump(image, f, protocol=PICKLE_PROTOCOL)
                tmp.rename(target)
                db.mark_done(conn, self.name, product_id)
                conn.commit()
                count += 1
        return count
