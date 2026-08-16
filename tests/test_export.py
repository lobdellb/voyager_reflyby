from __future__ import annotations

import pickle
from datetime import UTC, datetime

import numpy as np
import pytest
from PIL import Image

from voyager_flyby import config, db
from voyager_flyby import export as exporter
from voyager_flyby.stages import ingest, normalize


def _add_frame(connection, product_id, timestamp, instrument, p01=0, p99=100):
    connection.execute(
        """
        INSERT INTO image_metadata(
            product_id, instrument_name, image_time, pvl_json, is_used
        ) VALUES (?, ?, ?, '{}', 1)
        """,
        (product_id, instrument, timestamp),
    )
    connection.execute(
        "INSERT INTO histogram_norm VALUES (?, ?, ?)",
        (product_id, p01, p99),
    )
    connection.commit()


@pytest.fixture
def export_config(monkeypatch):
    monkeypatch.setattr(config, "EXPORT_SOURCE_SIZE", 10)
    monkeypatch.setattr(config, "EXPORT_CANVAS_SIZE", 20)
    monkeypatch.setattr(
        config, "CAMERA_SWITCH_START", datetime(1980, 11, 1, tzinfo=UTC)
    )
    monkeypatch.setattr(config, "CAMERA_SWITCH_END", datetime(1980, 11, 25, tzinfo=UTC))


def test_select_frames_camera_window_and_total_order(tmp_path, caplog):
    connection = db.connect(tmp_path / "cache.sqlite")
    ingest.setup(connection)
    normalize.setup(connection)
    before = datetime(1980, 10, 31, tzinfo=UTC)
    inside = datetime(1980, 11, 2, tzinfo=UTC)
    _add_frame(connection, "B", before, config.INSTRUMENT_NA)
    _add_frame(connection, "A", before, config.INSTRUMENT_NA)
    _add_frame(connection, "WA", inside, config.INSTRUMENT_WA)
    _add_frame(connection, "WRONG", inside, config.INSTRUMENT_NA)
    _add_frame(connection, "ODD", inside, "ODD CAMERA")
    frames = exporter.select_frames(connection)
    assert [frame.product_id for frame in frames] == ["A", "B", "WA"]
    assert "unknown instrument" in caplog.text


def test_render_and_compile_basic_export(tmp_path, export_config):
    database = tmp_path / "cache.sqlite"
    images = tmp_path / "images"
    images.mkdir()
    connection = db.connect(database)
    ingest.setup(connection)
    normalize.setup(connection)
    _add_frame(
        connection,
        "P1",
        datetime(1980, 10, 31, tzinfo=UTC),
        config.INSTRUMENT_NA,
    )
    source = np.arange(100, dtype=np.float32).reshape(10, 10)
    with (images / "P1.pkl").open("wb") as stream:
        pickle.dump(source, stream)
    calls = []

    def fake_ffmpeg(command, *, check):
        calls.append((command, check))

    invoked_at = datetime(2026, 7, 28, 1, 2, 3, tzinfo=UTC)
    destination = exporter.export_basic(
        db_path=database,
        images_dir=images,
        output_dir=tmp_path / "output",
        invoked_at=invoked_at,
        ffmpeg_runner=fake_ffmpeg,
    )
    assert destination.name == "export_basic_20260728_010203"
    frame_path = destination / "images" / "image_00000.png"
    assert frame_path.is_file()
    with Image.open(frame_path) as rendered:
        assert rendered.mode == "RGB"
        assert rendered.size == (20, 20)
        assert rendered.getpixel((0, 0)) == (0, 0, 0)
        assert rendered.getpixel((5, 5)) == (0, 0, 0)
        assert rendered.getpixel((14, 14))[0] > 0
    command, checked = calls[0]
    assert checked is True
    assert command[:6] == [
        "ffmpeg",
        "-y",
        "-framerate",
        "30",
        "-i",
        str(destination / "images" / "image_%05d.png"),
    ]
    assert command[-1] == str(destination / "video.mp4")


def test_annotation_text_is_stable():
    frame = exporter.ExportFrame(
        "P1",
        datetime(1980, 11, 1, tzinfo=UTC),
        config.INSTRUMENT_WA,
        0,
        1,
    )
    assert exporter._annotation(12, frame) == (
        "frame 00012\ntime  1980-11-01T00:00:00Z\npid   P1"
    )


def test_export_rejects_unknown_recipe():
    with pytest.raises(ValueError, match="only 'basic'"):
        exporter.run(name="fancy")


def test_export_empty_selection_is_error(tmp_path):
    connection = db.connect(tmp_path / "cache.sqlite")
    ingest.setup(connection)
    normalize.setup(connection)
    with pytest.raises(ValueError, match="selected no frames"):
        exporter.export_basic(
            db_path=tmp_path / "cache.sqlite",
            output_dir=tmp_path / "output",
            invoked_at=datetime(2026, 1, 1, tzinfo=UTC),
        )
