from __future__ import annotations

import pickle
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
import pytest

from tests.conftest import insert_metadata
from voyager_flyby import config
from voyager_flyby.db import connect
from voyager_flyby.export import (
    _timestamp_text,
    basic_rows,
    ffmpeg_command,
    render_frame,
    run,
)
from voyager_flyby.stages.normalize import setup as setup_normalize


def _export_row(
    connection,
    product: str,
    timestamp: datetime,
    instrument: str,
) -> None:
    insert_metadata(
        connection,
        product,
        image_time=timestamp,
        instrument=instrument,
        used=1,
    )
    setup_normalize(connection)
    connection.execute(
        "INSERT INTO histogram_norm VALUES (?, 0, 100)",
        (product,),
    )
    connection.commit()


def test_camera_boundaries_and_order(isolated_paths: Path) -> None:
    connection = connect()
    _export_row(
        connection,
        "BEFORE_NA",
        config.CAMERA_SWITCH_START - timedelta(seconds=1),
        config.INSTRUMENT_NA,
    )
    _export_row(
        connection,
        "START_WA",
        config.CAMERA_SWITCH_START,
        config.INSTRUMENT_WA,
    )
    _export_row(
        connection,
        "MIDDLE_NA_DROPPED",
        config.CAMERA_SWITCH_START.replace(day=2),
        config.INSTRUMENT_NA,
    )
    _export_row(
        connection,
        "END_NA",
        config.CAMERA_SWITCH_END,
        config.INSTRUMENT_NA,
    )
    assert [row["product_id"] for row in basic_rows(connection)] == [
        "BEFORE_NA",
        "START_WA",
        "END_NA",
    ]


def test_render_center_and_timestamp(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config, "EXPORT_SOURCE_SIZE", 2)
    monkeypatch.setattr(config, "EXPORT_CANVAS_SIZE", 4)
    image = np.array([[0, 100], [50, 100]], dtype=np.float32)
    rendered = np.asarray(
        render_frame(
            image,
            0,
            100,
            frame_number=0,
            image_time=datetime(1980, 1, 1, tzinfo=UTC),
            product_id="PID",
            annotate=False,
        )
    )
    assert rendered.shape == (4, 4, 3)
    assert not rendered[0].any()
    assert rendered[1, 2, 0] == 255
    assert _timestamp_text(datetime(1980, 1, 1, tzinfo=UTC)).endswith("Z")
    assert "+00:00Z" not in _timestamp_text(datetime(1980, 1, 1, tzinfo=UTC))


def test_run_writes_frames_and_calls_ffmpeg(
    isolated_paths: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(isolated_paths)
    monkeypatch.setattr(config, "EXPORT_SOURCE_SIZE", 2)
    monkeypatch.setattr(config, "EXPORT_CANVAS_SIZE", 4)
    connection = connect()
    _export_row(
        connection,
        "FRAME",
        datetime(1980, 10, 1, tzinfo=UTC),
        config.INSTRUMENT_NA,
    )
    image_path = Path(config.IMAGES_DIR) / "FRAME.pkl"
    image_path.parent.mkdir(parents=True)
    with image_path.open("wb") as stream:
        pickle.dump(np.ones((2, 2), dtype=np.float32), stream)
    calls = []

    def runner(command, *, check):
        calls.append((command, check))

    output = run(
        now=datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC),
        connection=connection,
        command_runner=runner,
    )
    assert output.name == "export_basic_20260102_030405"
    assert (output / "images" / "image_00000.png").is_file()
    assert calls[0][0][-1].endswith("video.mp4")
    assert calls[0][1] is True
    assert (
        connection.execute(
            "SELECT COUNT(*) AS count FROM pipeline_state WHERE stage = 'export'"
        ).fetchone()["count"]
        == 0
    )


def test_ffmpeg_command() -> None:
    command = ffmpeg_command(Path("/frames"), Path("/video.mp4"))
    assert command[:4] == ["ffmpeg", "-y", "-framerate", "30"]
    assert "/frames/image_%05d.png" in command


def test_unknown_recipe_rejected() -> None:
    with pytest.raises(ValueError, match="basic"):
        run(name="custom")
