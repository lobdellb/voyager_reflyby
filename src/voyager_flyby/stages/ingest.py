"""Ingest stage: stream PDS tar.gz volumes into image_metadata + pickles."""

from __future__ import annotations

import json
import logging
import sqlite3
import tarfile
from datetime import UTC, datetime
from pathlib import Path

import numpy as np

from voyager_flyby import config, db
from voyager_flyby.io import pvl as pvl_mod
from voyager_flyby.io import vicar as vicar_mod
from voyager_flyby.pipeline import register_stage

logger = logging.getLogger(__name__)

STAGE = "ingest"


def _parse_image_time(value: object) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=UTC)
    text = str(value).strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1]
    try:
        dt = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ValueError(f"invalid IMAGE_TIME: {value!r}") from exc
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def _exposure_seconds(value: object) -> float | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return float(str(value).strip())
    except ValueError as exc:
        raise ValueError(f"invalid EXPOSURE_DURATION: {value!r}") from exc


def _is_data_geomed_label(member_name: str) -> bool:
    norm = member_name.replace("\\", "/")
    if "/BROWSE/" in norm or "/DATA/" not in norm:
        return False
    return Path(norm).name.endswith("_GEOMED.LBL")


def _img_member_for_label(label_name: str) -> str:
    if label_name.upper().endswith(".LBL"):
        return label_name[:-4] + ".IMG"
    raise ValueError(f"not a label path: {label_name}")


def _upsert_metadata(conn: sqlite3.Connection, row: dict) -> None:
    conn.execute(
        """
        INSERT INTO image_metadata (
            product_id, image_id, target_name, instrument_name, filter_name,
            image_time, exposure_duration, scan_mode_id, gain_mode_id,
            edit_mode_id, pvl_json, image_lines, image_line_samples
        ) VALUES (
            :product_id, :image_id, :target_name, :instrument_name, :filter_name,
            :image_time, :exposure_duration, :scan_mode_id, :gain_mode_id,
            :edit_mode_id, :pvl_json, :image_lines, :image_line_samples
        )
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
            image_lines = COALESCE(excluded.image_lines, image_metadata.image_lines),
            image_line_samples = COALESCE(
                excluded.image_line_samples, image_metadata.image_line_samples
            )
        """,
        row,
    )


def _label_to_row(parsed: dict) -> dict:
    product_id = parsed.get("PRODUCT_ID")
    instrument = parsed.get("INSTRUMENT_NAME")
    if product_id is None:
        raise ValueError("missing required field PRODUCT_ID")
    if instrument is None:
        raise ValueError("missing required field INSTRUMENT_NAME")

    return {
        "product_id": str(product_id),
        "image_id": parsed.get("IMAGE_ID"),
        "target_name": parsed.get("TARGET_NAME"),
        "instrument_name": str(instrument),
        "filter_name": parsed.get("FILTER_NAME"),
        "image_time": _parse_image_time(parsed.get("IMAGE_TIME")),
        "exposure_duration": _exposure_seconds(parsed.get("EXPOSURE_DURATION")),
        "scan_mode_id": parsed.get("SCAN_MODE_ID"),
        "gain_mode_id": parsed.get("GAIN_MODE_ID"),
        "edit_mode_id": parsed.get("EDIT_MODE_ID"),
        "pvl_json": json.dumps(parsed, default=str),
        "image_lines": None,
        "image_line_samples": None,
    }


def _find_img_member(tf: tarfile.TarFile, label_name: str) -> tarfile.TarInfo:
    img_name = _img_member_for_label(label_name)
    try:
        return tf.getmember(img_name)
    except KeyError:
        base = Path(img_name).name
        for m in tf.getmembers():
            if m.isfile() and Path(m.name).name == base and "/DATA/" in m.name.replace("\\", "/"):
                return m
    raise RuntimeError(f"missing IMG for label {label_name}")


def _process_archive(
    conn: sqlite3.Connection,
    archive_path: Path,
    images_dir: Path,
    already_done: set[str],
) -> int:
    completed = 0
    with tarfile.open(archive_path, "r:gz") as tf:
        label_members = [
            m.name for m in tf.getmembers() if m.isfile() and _is_data_geomed_label(m.name)
        ]

        accepted: dict[str, dict] = {}
        for name in label_members:
            f = tf.extractfile(name)
            if f is None:
                raise RuntimeError(f"cannot extract {name} from {archive_path}")
            text = f.read().decode("latin-1", errors="replace")
            parsed = pvl_mod.parse_pvl(text)
            instrument = parsed.get("INSTRUMENT_NAME")
            if instrument is None or instrument not in config.ISS_INSTRUMENTS:
                logger.debug("skip non-ISS: %s", name)
                continue
            try:
                row = _label_to_row(parsed)
            except ValueError as exc:
                raise RuntimeError(f"ingest failed on {archive_path.name}/{name}: {exc}") from exc
            accepted[row["product_id"]] = {"row": row, "label_name": name}

        for product_id, info in accepted.items():
            row = info["row"]
            pkl_path = images_dir / f"{product_id}.pkl"
            if product_id in already_done and pkl_path.is_file():
                continue

            member = _find_img_member(tf, info["label_name"])
            f = tf.extractfile(member)
            if f is None:
                raise RuntimeError(f"cannot extract {member.name}")
            try:
                array = vicar_mod.decode_vicar(f.read())
            except Exception as exc:
                raise RuntimeError(
                    f"ingest failed decoding {member.name} in {archive_path}: {exc}"
                ) from exc

            if array.dtype != np.float32:
                raise RuntimeError(
                    f"expected float32 after cast, got {array.dtype} for {product_id}"
                )

            row["image_lines"] = int(array.shape[0])
            row["image_line_samples"] = int(array.shape[1])

            db.save_image_pickle(product_id, array, images_dir=images_dir)
            _upsert_metadata(conn, row)
            db.mark_completed(conn, STAGE, product_id)
            conn.commit()
            already_done.add(product_id)
            completed += 1
            logger.info(
                "ingested %s shape=%s from %s",
                product_id,
                array.shape,
                archive_path.name,
            )

    return completed


@register_stage(STAGE, depends_on=())
def run(
    conn: sqlite3.Connection,
    *,
    source_dir: Path | None = None,
    images_dir: Path | None = None,
    archives: list[Path] | None = None,
) -> dict:
    """Run ingest over all .tar.gz under source_dir (or explicit archives)."""
    db.ensure_schema(conn)
    source = Path(source_dir) if source_dir else config.SOURCE_FILES_DIR
    img_dir = Path(images_dir) if images_dir else config.IMAGES_DIR
    img_dir.mkdir(parents=True, exist_ok=True)

    if archives is None:
        archives = sorted(source.glob("*.tar.gz"))
    if not archives:
        logger.warning("no archives found under %s", source)

    already_done = db.completed_product_ids(conn, STAGE)
    for pid in list(already_done):
        if not (img_dir / f"{pid}.pkl").is_file():
            already_done.discard(pid)

    total_new = 0
    for archive in archives:
        logger.info("ingest archive %s", archive)
        total_new += _process_archive(conn, archive, img_dir, already_done)

    return {"new": total_new, "done": len(db.completed_product_ids(conn, STAGE))}
