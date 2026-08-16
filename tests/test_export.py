from __future__ import annotations

import pickle
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from voyager_flyby import config
from voyager_flyby.db import connect
from voyager_flyby.export import (
    annotation_text,
    export_basic,
    rescale_to_uint8,
    run,
    select_basic_rows,
)
from voyager_flyby.stages.ingest import ensure_schema


def _export_schema(connection) -> None:
    ensure_schema(connection)
    connection.execute(
        """
        CREATE TABLE histogram_norm (
            product_id TEXT PRIMARY KEY,
            p01 REAL NOT NULL,
            p99 REAL NOT NULL
        )
        """
    )


def _insert_export_row(
    connection,
    product_id: str,
    image_time: datetime,
    instrument: str,
    *,
    p01: float = 0,
    p99: float = 10,
) -> None:
    connection.execute(
        """
        INSERT INTO image_metadata (
            product_id, instrument_name, image_time, pvl_json,
            image_lines, image_line_samples, is_used
        )
        VALUES (?, ?, ?, '{}', 1000, 1000, 1)
        """,
        (product_id, instrument, image_time),
    )
    connection.execute(
        "INSERT INTO histogram_norm VALUES (?, ?, ?)",
        (product_id, p01, p99),
    )


def test_basic_camera_window_is_half_open_and_order_is_total() -> None:
    connection = connect(":memory:")
    _export_schema(connection)
    before = config.CAMERA_SWITCH_START - timedelta(seconds=1)
    at_start = config.CAMERA_SWITCH_START
    at_end = config.CAMERA_SWITCH_END
    _insert_export_row(connection, "NA_BEFORE", before, config.INSTRUMENT_NA)
    _insert_export_row(connection, "WA_START_B", at_start, config.INSTRUMENT_WA)
    _insert_export_row(connection, "WA_START_A", at_start, config.INSTRUMENT_WA)
    _insert_export_row(connection, "NA_START", at_start, config.INSTRUMENT_NA)
    _insert_export_row(connection, "NA_END", at_end, config.INSTRUMENT_NA)
    _insert_export_row(connection, "WA_END", at_end, config.INSTRUMENT_WA)
    connection.commit()

    rows = select_basic_rows(connection)

    assert [row["product_id"] for row in rows] == [
        "NA_BEFORE",
        "WA_START_A",
        "WA_START_B",
        "NA_END",
    ]


def test_export_renders_centered_rgb_frame_and_invokes_ffmpeg(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db_path = tmp_path / "cache.sqlite"
    images_dir = tmp_path / "images"
    images_dir.mkdir()
    connection = connect(db_path)
    _export_schema(connection)
    image_time = datetime(1980, 10, 31, 12, tzinfo=UTC)
    _insert_export_row(
        connection,
        "FRAME.IMG",
        image_time,
        config.INSTRUMENT_NA,
        p01=0,
        p99=15,
    )
    connection.commit()
    connection.close()
    image = np.arange(16, dtype=np.float32).reshape(4, 4)
    with (images_dir / "FRAME.IMG.pkl").open("wb") as handle:
        pickle.dump(image, handle, protocol=5)

    monkeypatch.setattr(config, "EXPORT_SOURCE_SIZE", 4)
    monkeypatch.setattr(config, "EXPORT_CANVAS_SIZE", 8)
    calls = []

    def runner(command, *, check):
        calls.append((tuple(command), check))

    export_dir = export_basic(
        db_path=db_path,
        images_dir=images_dir,
        output_root=tmp_path / "output",
        invoked_at=datetime(2026, 7, 27, 1, 2, 3, tzinfo=UTC),
        runner=runner,
    )

    assert export_dir.name == "export_basic_20260727_010203"
    rendered = Image.open(export_dir / "images/image_00000.png")
    array = np.asarray(rendered)
    assert rendered.mode == "RGB"
    assert tuple(array[0, 0]) == (0, 0, 0)
    np.testing.assert_array_equal(
        array[2:6, 2:6, 0],
        rescale_to_uint8(image, 0, 15),
    )
    assert calls[0][1] is True
    assert calls[0][0][:5] == ("ffmpeg", "-y", "-framerate", "30", "-i")
    assert calls[0][0][-1].endswith("video.mp4")


def test_flat_scaling_is_black() -> None:
    image = np.full((2, 2), 7, dtype=np.float32)

    assert not rescale_to_uint8(image, 7, 7).any()


def test_annotation_uses_valid_utc_z_suffix() -> None:
    text = annotation_text(
        12,
        datetime(1980, 11, 12, 1, 2, 3, tzinfo=UTC),
        "P.IMG",
    )

    assert text == ("frame 00012\ntime  1980-11-12T01:02:03Z\npid   P.IMG")


def test_unknown_export_recipe_fails() -> None:
    with pytest.raises(ValueError, match="only 'basic'"):
        run(name="other")
