"""Read-only data helpers for the ingest and QC diagnostic notebooks."""

from __future__ import annotations

import json
import pickle
import random
import sqlite3
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from voyager_flyby import config

SAMPLE_SEED = 19801112
SAMPLE_SIZE = 16
SATURN_CLOSEST_APPROACH = datetime(1980, 11, 12, 23, 46, tzinfo=UTC)

QC_REASON_COLUMNS = (
    ("Hand flagged bad", "is_hand_flagged_bad", 1),
    ("Off target", "is_saturn_target", 0),
    ("Missing image time", "has_image_time", 0),
    ("Unexpected image shape", "is_expected_shape", 0),
)


@dataclass(frozen=True)
class ImageSample:
    """One image selected for a diagnostic thumbnail grid."""

    product_id: str
    image_time: datetime | None
    reasons: tuple[str, ...] = ()


@dataclass(frozen=True)
class IngestDiagnostics:
    """All data needed to render the ingest diagnostic notebook."""

    available: bool
    message: str
    total_images: int
    target_counts: tuple[dict[str, Any], ...]
    filter_counts: tuple[dict[str, Any], ...]
    instrument_counts: tuple[dict[str, Any], ...]
    null_counts: tuple[dict[str, Any], ...]
    dimension_counts: tuple[dict[str, Any], ...]
    unexpected_shapes: tuple[dict[str, Any], ...]
    daily_counts: tuple[dict[str, Any], ...]
    random_samples: tuple[ImageSample, ...]
    closest_approach_samples: tuple[ImageSample, ...]


@dataclass(frozen=True)
class QCDiagnostics:
    """All data needed to render the QC diagnostic notebook."""

    available: bool
    message: str
    total_images: int
    qc_pending: int
    exclusion_counts: tuple[dict[str, Any], ...]
    overlap_counts: tuple[dict[str, Any], ...]
    daily_counts: tuple[dict[str, Any], ...]
    excluded_samples: tuple[ImageSample, ...]


def open_readonly_database(
    db_path: str | Path | None = None,
) -> tuple[sqlite3.Connection | None, str]:
    """Open an existing SQLite database without creating or mutating it."""

    path = Path(config.DB_PATH if db_path is None else db_path)
    if not path.is_file():
        return None, f"Database not found at {path}. Run the pipeline stage first."

    try:
        connection = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA query_only = ON")
    except sqlite3.Error as exc:
        return None, f"Could not open {path} read-only: {exc}"
    return connection, ""


def load_ingest_diagnostics(
    connection: sqlite3.Connection,
    *,
    expected_shape: tuple[int, int] | None = None,
    sample_size: int = SAMPLE_SIZE,
    seed: int = SAMPLE_SEED,
    closest_approach: datetime = SATURN_CLOSEST_APPROACH,
) -> IngestDiagnostics:
    """Query every specified ingest diagnostic from ``image_metadata``."""

    if not _table_exists(connection, "image_metadata"):
        return _empty_ingest(
            "The image_metadata table is missing. Run ingest before opening this view."
        )

    total_images = int(
        connection.execute("SELECT COUNT(*) FROM image_metadata").fetchone()[0]
    )
    if total_images == 0:
        return _empty_ingest(
            "image_metadata exists but contains no images yet.", available=True
        )

    actual_expected_shape = tuple(expected_shape or config.INGEST_EXPECTED_SHAPE)
    samples = _image_samples(connection)
    return IngestDiagnostics(
        available=True,
        message=f"Loaded {total_images:,} ingested images.",
        total_images=total_images,
        target_counts=_category_counts(connection, "target_name", "target_name"),
        filter_counts=_category_counts(connection, "filter_name", "filter_name"),
        instrument_counts=_category_counts(
            connection, "instrument_name", "instrument_name"
        ),
        null_counts=_null_counts(connection),
        dimension_counts=_dimension_counts(connection),
        unexpected_shapes=_unexpected_shape_details(connection, actual_expected_shape),
        daily_counts=_daily_counts(connection),
        random_samples=_deterministic_sample(samples, sample_size, seed),
        closest_approach_samples=_closest_samples(
            samples, closest_approach, sample_size
        ),
    )


def load_qc_diagnostics(
    connection: sqlite3.Connection,
    *,
    sample_size: int = SAMPLE_SIZE,
    seed: int = SAMPLE_SEED,
) -> QCDiagnostics:
    """Query every specified QC diagnostic from ``image_metadata``."""

    if not _table_exists(connection, "image_metadata"):
        return _empty_qc(
            "The image_metadata table is missing. Run ingest and QC before this view."
        )

    rows = _select_dicts(
        connection,
        """
        SELECT product_id, image_time, is_hand_flagged_bad, is_saturn_target,
               has_image_time, is_expected_shape, is_used
        FROM image_metadata
        ORDER BY product_id
        """,
    )
    if not rows:
        return _empty_qc(
            "image_metadata exists but contains no images yet.", available=True
        )

    reason_counts = {label: 0 for label, _, _ in QC_REASON_COLUMNS}
    overlap: dict[tuple[str, ...], int] = {}
    excluded: list[ImageSample] = []
    qc_pending = 0
    for row in rows:
        if row["is_used"] is None:
            qc_pending += 1
        reasons = exclusion_reasons(row)
        for reason in reasons:
            reason_counts[reason] += 1
        if reasons:
            overlap[reasons] = overlap.get(reasons, 0) + 1
        if row["is_used"] == 0:
            excluded.append(
                ImageSample(
                    product_id=str(row["product_id"]),
                    image_time=_coerce_datetime(row["image_time"]),
                    reasons=reasons or ("No recorded exclusion reason",),
                )
            )

    multiple_count = sum(
        count for reasons, count in overlap.items() if len(reasons) > 1
    )
    exclusion_counts = tuple(
        {"reason": label, "count": reason_counts[label]}
        for label, _, _ in QC_REASON_COLUMNS
    ) + ({"reason": "More than one reason", "count": multiple_count},)
    overlap_counts = tuple(
        {
            "reason_combination": " + ".join(reasons),
            "reason_count": len(reasons),
            "image_count": count,
        }
        for reasons, count in sorted(
            overlap.items(), key=lambda item: (len(item[0]), item[0])
        )
    )

    message = (
        f"Loaded QC results for {len(rows) - qc_pending:,} of {len(rows):,} images."
    )
    if qc_pending:
        message += f" {qc_pending:,} image(s) still await QC."
    return QCDiagnostics(
        available=True,
        message=message,
        total_images=len(rows),
        qc_pending=qc_pending,
        exclusion_counts=exclusion_counts,
        overlap_counts=overlap_counts,
        daily_counts=_qc_daily_counts(connection),
        excluded_samples=_deterministic_sample(excluded, sample_size, seed),
    )


def exclusion_reasons(row: Mapping[str, Any]) -> tuple[str, ...]:
    """Return every explicit QC exclusion reason for a metadata row."""

    return tuple(
        label
        for label, column, failure_value in QC_REASON_COLUMNS
        if row.get(column) == failure_value
    )


def load_thumbnail(
    product_id: str,
    *,
    images_dir: str | Path | None = None,
    max_size: tuple[int, int] = (240, 240),
) -> tuple[Image.Image | None, str | None]:
    """Read and contrast-stretch one cached array for notebook display."""

    root = Path(config.IMAGES_DIR if images_dir is None else images_dir)
    path = root / f"{product_id}.pkl"
    if not path.is_file():
        return None, f"Missing cached image: {path}"
    try:
        with path.open("rb") as stream:
            array = np.asarray(pickle.load(stream))
    except (OSError, pickle.PickleError, EOFError, ValueError, TypeError) as exc:
        return None, f"Could not read {path}: {exc}"
    if array.ndim != 2 or array.size == 0:
        return None, f"Expected a non-empty 2-D image in {path}; got {array.shape}"

    finite = array[np.isfinite(array)]
    if finite.size == 0:
        stretched = np.zeros(array.shape, dtype=np.uint8)
    else:
        low, high = np.percentile(finite, (1.0, 99.0))
        if not np.isfinite(low) or not np.isfinite(high) or high <= low:
            stretched = np.zeros(array.shape, dtype=np.uint8)
        else:
            scaled = np.clip((array.astype(np.float64) - low) / (high - low), 0, 1)
            stretched = np.nan_to_num(scaled * 255.0).astype(np.uint8)

    image = Image.fromarray(stretched, mode="L")
    image.thumbnail(max_size)
    return image, None


def _empty_ingest(message: str, *, available: bool = False) -> IngestDiagnostics:
    return IngestDiagnostics(
        available=available,
        message=message,
        total_images=0,
        target_counts=(),
        filter_counts=(),
        instrument_counts=(),
        null_counts=(),
        dimension_counts=(),
        unexpected_shapes=(),
        daily_counts=(),
        random_samples=(),
        closest_approach_samples=(),
    )


def _empty_qc(message: str, *, available: bool = False) -> QCDiagnostics:
    return QCDiagnostics(
        available=available,
        message=message,
        total_images=0,
        qc_pending=0,
        exclusion_counts=(),
        overlap_counts=(),
        daily_counts=(),
        excluded_samples=(),
    )


def _table_exists(connection: sqlite3.Connection, table_name: str) -> bool:
    row = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (table_name,),
    ).fetchone()
    return row is not None


def _select_dicts(
    connection: sqlite3.Connection, query: str, parameters: Sequence[Any] = ()
) -> list[dict[str, Any]]:
    cursor = connection.execute(query, tuple(parameters))
    columns = tuple(description[0] for description in cursor.description or ())
    return [dict(zip(columns, row, strict=True)) for row in cursor.fetchall()]


def _category_counts(
    connection: sqlite3.Connection, column: str, output_name: str
) -> tuple[dict[str, Any], ...]:
    allowed = {"target_name", "filter_name", "instrument_name"}
    if column not in allowed:
        raise ValueError(f"unsupported category column: {column}")
    rows = _select_dicts(
        connection,
        f"""
        SELECT COALESCE({column}, '(NULL)') AS {output_name}, COUNT(*) AS image_count
        FROM image_metadata
        GROUP BY {column}
        ORDER BY image_count DESC, {output_name}
        """,  # noqa: S608 - column is checked against a fixed allowlist
    )
    return tuple(rows)


def _null_counts(connection: sqlite3.Connection) -> tuple[dict[str, Any], ...]:
    columns = [
        str(row[1]) for row in connection.execute("PRAGMA table_info(image_metadata)")
    ]
    total = int(connection.execute("SELECT COUNT(*) FROM image_metadata").fetchone()[0])
    counts = []
    for column in columns:
        quoted = '"' + column.replace('"', '""') + '"'
        count = int(
            connection.execute(
                f"SELECT COUNT(*) FROM image_metadata WHERE {quoted} IS NULL"
            ).fetchone()[0]
        )
        counts.append(
            {
                "column": column,
                "null_count": count,
                "null_percent": round(100.0 * count / total, 2) if total else 0.0,
            }
        )
    return tuple(counts)


def _dimension_counts(connection: sqlite3.Connection) -> tuple[dict[str, Any], ...]:
    return tuple(
        _select_dicts(
            connection,
            """
            SELECT image_lines, image_line_samples, COUNT(*) AS image_count
            FROM image_metadata
            GROUP BY image_lines, image_line_samples
            ORDER BY image_count DESC, image_lines, image_line_samples
            """,
        )
    )


def _unexpected_shape_details(
    connection: sqlite3.Connection, expected_shape: tuple[int, int]
) -> tuple[dict[str, Any], ...]:
    rows = _select_dicts(
        connection,
        """
        SELECT product_id, image_lines, image_line_samples, pvl_json
        FROM image_metadata
        WHERE image_lines IS NOT ? OR image_line_samples IS NOT ?
        ORDER BY product_id
        """,
        expected_shape,
    )
    details = []
    for row in rows:
        label_lines, label_samples = _label_dimensions(row["pvl_json"])
        details.append(
            {
                "product_id": row["product_id"],
                "vicar_lines": row["image_lines"],
                "vicar_line_samples": row["image_line_samples"],
                "pds_label_lines": label_lines,
                "pds_label_line_samples": label_samples,
                "label_matches_vicar": (
                    label_lines == row["image_lines"]
                    and label_samples == row["image_line_samples"]
                ),
            }
        )
    return tuple(details)


def _label_dimensions(raw_json: Any) -> tuple[int | None, int | None]:
    try:
        parsed = json.loads(raw_json)
    except (json.JSONDecodeError, TypeError):
        return None, None
    if not isinstance(parsed, Mapping):
        return None, None

    candidates = [parsed]
    image = parsed.get("IMAGE")
    if isinstance(image, Mapping):
        candidates.insert(0, image)
    for candidate in candidates:
        if "LINES" in candidate or "LINE_SAMPLES" in candidate:
            return _optional_int(candidate.get("LINES")), _optional_int(
                candidate.get("LINE_SAMPLES")
            )
    return None, None


def _optional_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return int(value)
    if isinstance(value, str):
        try:
            return int(value)
        except ValueError:
            return None
    return None


def _daily_counts(connection: sqlite3.Connection) -> tuple[dict[str, Any], ...]:
    return tuple(
        _select_dicts(
            connection,
            """
            SELECT date(image_time) AS image_day, COUNT(*) AS image_count
            FROM image_metadata
            WHERE image_time IS NOT NULL
            GROUP BY date(image_time)
            ORDER BY image_day
            """,
        )
    )


def _qc_daily_counts(connection: sqlite3.Connection) -> tuple[dict[str, Any], ...]:
    rows = _select_dicts(
        connection,
        """
        SELECT date(image_time) AS image_day,
               CASE is_used WHEN 1 THEN 'Used' WHEN 0 THEN 'Excluded'
                            ELSE 'QC pending' END AS status,
               COUNT(*) AS image_count
        FROM image_metadata
        WHERE image_time IS NOT NULL
        GROUP BY date(image_time), status
        ORDER BY image_day, status
        """,
    )
    return tuple(rows)


def _image_samples(connection: sqlite3.Connection) -> list[ImageSample]:
    rows = _select_dicts(
        connection,
        "SELECT product_id, image_time FROM image_metadata ORDER BY product_id",
    )
    return [
        ImageSample(str(row["product_id"]), _coerce_datetime(row["image_time"]))
        for row in rows
    ]


def _deterministic_sample(
    candidates: Sequence[ImageSample], sample_size: int, seed: int
) -> tuple[ImageSample, ...]:
    if sample_size < 0:
        raise ValueError("sample_size must be non-negative")
    ordered = sorted(candidates, key=lambda item: item.product_id)
    if len(ordered) <= sample_size:
        return tuple(ordered)
    return tuple(random.Random(seed).sample(ordered, sample_size))


def _closest_samples(
    candidates: Sequence[ImageSample],
    closest_approach: datetime,
    sample_size: int,
) -> tuple[ImageSample, ...]:
    if sample_size < 0:
        raise ValueError("sample_size must be non-negative")
    reference = _as_utc(closest_approach)
    timed = (candidate for candidate in candidates if candidate.image_time is not None)
    return tuple(
        sorted(
            timed,
            key=lambda item: (
                abs((_as_utc(item.image_time) - reference).total_seconds()),
                _as_utc(item.image_time),
                item.product_id,
            ),
        )[:sample_size]
    )


def _coerce_datetime(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return _as_utc(value)
    if isinstance(value, str):
        text = value.strip().replace("Z", "+00:00")
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError:
            return None
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=UTC)
        return parsed.astimezone(UTC)
    return None


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


__all__ = [
    "ImageSample",
    "IngestDiagnostics",
    "QCDiagnostics",
    "SAMPLE_SEED",
    "SAMPLE_SIZE",
    "SATURN_CLOSEST_APPROACH",
    "exclusion_reasons",
    "load_ingest_diagnostics",
    "load_qc_diagnostics",
    "load_thumbnail",
    "open_readonly_database",
]
