"""Tests for the untracked basic export recipe."""

from __future__ import annotations

import logging
import pickle
import sqlite3
import subprocess
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from PIL import Image

from voyager_flyby import config
from voyager_flyby import export as export_module
from voyager_flyby.export import (
    ExportError,
    ExportFrame,
    export_recipe,
    select_basic_frames,
)


def setup_export_tables(connection: sqlite3.Connection) -> None:
    connection.executescript(
        """
        CREATE TABLE image_metadata (
          product_id TEXT PRIMARY KEY,
          instrument_name TEXT,
          image_time TIMESTAMP,
          filter_name TEXT,
          is_used INTEGER
        );
        CREATE TABLE histogram_norm (
          product_id TEXT PRIMARY KEY,
          p01 REAL,
          p99 REAL
        );
        """
    )


def insert_frame(
    connection: sqlite3.Connection,
    product_id: str,
    image_time: datetime,
    *,
    instrument_name: str,
    is_used: int = 1,
    normalized: bool = True,
    p01: float = 0.0,
    p99: float = 10.0,
) -> None:
    connection.execute(
        "INSERT INTO image_metadata VALUES (?, ?, ?, 'CLEAR', ?)",
        (product_id, instrument_name, image_time, is_used),
    )
    if normalized:
        connection.execute(
            "INSERT INTO histogram_norm VALUES (?, ?, ?)",
            (product_id, p01, p99),
        )


def write_image(images_dir: Path, product_id: str, image: np.ndarray) -> None:
    images_dir.mkdir(parents=True, exist_ok=True)
    with (images_dir / f"{product_id}.pkl").open("wb") as stream:
        pickle.dump(image.astype(np.float32), stream, protocol=5)


def no_ffmpeg(*args: Any, **kwargs: Any) -> subprocess.CompletedProcess[str]:
    del args, kwargs
    return subprocess.CompletedProcess([], 0)


def small_canvas(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config, "EXPORT_SOURCE_SIZE", 2)
    monkeypatch.setattr(config, "EXPORT_CANVAS_SIZE", 4)


def test_basic_selection_camera_boundaries_ties_and_unexpected_instrument(
    db_connection: sqlite3.Connection,
    caplog: pytest.LogCaptureFixture,
) -> None:
    setup_export_tables(db_connection)
    start = config.CAMERA_SWITCH_START
    end = config.CAMERA_SWITCH_END
    insert_frame(
        db_connection,
        "BEFORE",
        start - timedelta(seconds=1),
        instrument_name=config.INSTRUMENT_NA,
    )
    insert_frame(db_connection, "START", start, instrument_name=config.INSTRUMENT_WA)
    insert_frame(
        db_connection,
        "END_MINUS",
        end - timedelta(seconds=1),
        instrument_name=config.INSTRUMENT_WA,
    )
    insert_frame(db_connection, "END", end, instrument_name=config.INSTRUMENT_NA)
    tie_time = end + timedelta(days=1)
    insert_frame(db_connection, "TIE_Z", tie_time, instrument_name=config.INSTRUMENT_NA)
    insert_frame(db_connection, "TIE_A", tie_time, instrument_name=config.INSTRUMENT_NA)
    insert_frame(
        db_connection,
        "WRONG_CAMERA",
        start,
        instrument_name=config.INSTRUMENT_NA,
    )
    insert_frame(db_connection, "UNEXPECTED", tie_time, instrument_name="OTHER")
    insert_frame(
        db_connection,
        "UNUSED",
        tie_time,
        instrument_name=config.INSTRUMENT_NA,
        is_used=0,
    )
    insert_frame(
        db_connection,
        "UNNORMALIZED",
        tie_time,
        instrument_name=config.INSTRUMENT_NA,
        normalized=False,
    )
    db_connection.commit()

    with caplog.at_level(logging.WARNING, logger=export_module.__name__):
        frames = select_basic_frames(db_connection)

    assert [frame.product_id for frame in frames] == [
        "BEFORE",
        "START",
        "END_MINUS",
        "END",
        "TIE_A",
        "TIE_Z",
    ]
    assert (
        "skipping product UNEXPECTED with unexpected instrument 'OTHER'" in caplog.text
    )
    assert "WRONG_CAMERA" not in caplog.text


def test_basic_export_pixels_placement_flat_rescale_names_and_ffmpeg_arguments(
    db_connection: sqlite3.Connection,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    setup_export_tables(db_connection)
    at = datetime(1980, 10, 1, tzinfo=UTC)
    insert_frame(
        db_connection,
        "PIXELS",
        at,
        instrument_name=config.INSTRUMENT_NA,
        p01=0.0,
        p99=10.0,
    )
    insert_frame(
        db_connection,
        "FLAT",
        at + timedelta(seconds=1),
        instrument_name=config.INSTRUMENT_NA,
        p01=5.0,
        p99=5.0,
    )
    db_connection.commit()
    images_dir = tmp_path / "pickles"
    write_image(images_dir, "PIXELS", np.array([[-1.0, 0.0], [5.0, 11.0]]))
    write_image(images_dir, "FLAT", np.full((2, 2), 5.0))
    small_canvas(monkeypatch)
    calls: list[tuple[list[str], Path, bool]] = []

    def fake_run(
        arguments: list[str], *, cwd: Path, check: bool
    ) -> subprocess.CompletedProcess[str]:
        calls.append((arguments, cwd, check))
        return subprocess.CompletedProcess(arguments, 0)

    monkeypatch.setattr(export_module.subprocess, "run", fake_run)
    invoked_at = datetime(2026, 8, 4, 12, 34, 56, tzinfo=UTC)

    result = export_recipe(
        db_connection,
        images_dir=images_dir,
        output_dir=tmp_path / "output",
        invoked_at=invoked_at,
        ffmpeg_executable="test-ffmpeg",
    )

    assert result.run_dir.name == "export_basic_20260804_123456"
    assert result.frame_count == 2
    assert sorted(path.name for path in result.images_dir.iterdir()) == [
        "image_00000.png",
        "image_00001.png",
    ]
    with Image.open(result.images_dir / "image_00000.png") as exported:
        pixels = np.asarray(exported)
        assert exported.mode == "RGB"
    expected = np.zeros((4, 4, 3), dtype=np.uint8)
    expected[1:3, 1:3] = np.array([[0, 0], [127, 255]], dtype=np.uint8)[
        :, :, np.newaxis
    ]
    np.testing.assert_array_equal(pixels, expected)
    with Image.open(result.images_dir / "image_00001.png") as exported:
        np.testing.assert_array_equal(np.asarray(exported), np.zeros((4, 4, 3)))
    assert calls == [
        (
            [
                "test-ffmpeg",
                "-y",
                "-framerate",
                str(config.EXPORT_FRAMERATE),
                "-i",
                "images/image_%05d.png",
                *config.EXPORT_FFMPEG_ARGS,
                "video.mp4",
            ],
            result.run_dir,
            True,
        )
    ]


def test_annotation_uses_exact_lines_font_policy_and_one_utc_designator(
    db_connection: sqlite3.Connection,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    setup_export_tables(db_connection)
    image_time = datetime(1980, 10, 1, 2, 3, 4, tzinfo=UTC)
    insert_frame(
        db_connection,
        "ANNOTATED",
        image_time,
        instrument_name=config.INSTRUMENT_NA,
    )
    db_connection.commit()
    images_dir = tmp_path / "pickles"
    write_image(images_dir, "ANNOTATED", np.zeros((2, 2)))
    small_canvas(monkeypatch)
    font = object()
    font_calls: list[tuple[str, int]] = []
    draw_calls: list[tuple[tuple[int, int], str, tuple[int, int, int], object]] = []

    def fake_truetype(name: str, size: int) -> object:
        font_calls.append((name, size))
        return font

    class FakeDraw:
        def multiline_text(
            self,
            position: tuple[int, int],
            text: str,
            *,
            fill: tuple[int, int, int],
            font: object,
        ) -> None:
            draw_calls.append((position, text, fill, font))

    monkeypatch.setattr(export_module.ImageFont, "truetype", fake_truetype)
    monkeypatch.setattr(export_module.ImageDraw, "Draw", lambda image: FakeDraw())
    monkeypatch.setattr(export_module.subprocess, "run", no_ffmpeg)

    export_recipe(
        db_connection,
        annotate=True,
        images_dir=images_dir,
        output_dir=tmp_path / "output",
        invoked_at=datetime(2026, 8, 4, tzinfo=UTC),
    )

    assert font_calls == [(config.ANNOTATE_FONT_NAME, config.ANNOTATE_FONT_SIZE)]
    assert draw_calls == [
        (
            config.ANNOTATE_POS_XY,
            "frame 00000\ntime  1980-10-01T02:03:04Z\npid   ANNOTATED",
            config.ANNOTATE_COLOR,
            font,
        )
    ]
    assert "+00:00Z" not in draw_calls[0][1]


def test_annotation_font_failure_is_clear(
    db_connection: sqlite3.Connection,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    setup_export_tables(db_connection)
    insert_frame(
        db_connection,
        "A",
        datetime(1980, 10, 1, tzinfo=UTC),
        instrument_name=config.INSTRUMENT_NA,
    )
    db_connection.commit()
    monkeypatch.setattr(
        export_module.ImageFont,
        "truetype",
        lambda *args, **kwargs: (_ for _ in ()).throw(OSError("missing")),
    )

    with pytest.raises(ExportError, match="cannot load annotation font"):
        export_recipe(
            db_connection,
            annotate=True,
            images_dir=tmp_path / "pickles",
            output_dir=tmp_path / "output",
            invoked_at=datetime(2026, 8, 4, tzinfo=UTC),
        )


def test_output_collision_and_unknown_recipe_fail_without_overwrite(
    db_connection: sqlite3.Connection,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    setup_export_tables(db_connection)
    monkeypatch.setattr(export_module.subprocess, "run", no_ffmpeg)
    invoked_at = datetime(2026, 8, 4, tzinfo=UTC)
    output_dir = tmp_path / "output"
    first = export_recipe(db_connection, output_dir=output_dir, invoked_at=invoked_at)

    with pytest.raises(FileExistsError):
        export_recipe(db_connection, output_dir=output_dir, invoked_at=invoked_at)
    with pytest.raises(ExportError, match="unknown export recipe"):
        export_recipe(db_connection, "advanced", output_dir=output_dir)

    assert first.run_dir.is_dir()
    assert sorted(path.name for path in output_dir.iterdir()) == [first.run_dir.name]


@pytest.mark.parametrize(
    ("failure", "message"),
    [
        (FileNotFoundError("missing"), "ffmpeg executable not found"),
        (
            subprocess.CalledProcessError(7, ["ffmpeg"]),
            "ffmpeg failed with exit code 7",
        ),
    ],
)
def test_missing_or_failing_ffmpeg_is_reported(
    db_connection: sqlite3.Connection,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    failure: BaseException,
    message: str,
) -> None:
    setup_export_tables(db_connection)

    def fail_run(*args: Any, **kwargs: Any) -> None:
        del args, kwargs
        raise failure

    monkeypatch.setattr(export_module.subprocess, "run", fail_run)

    with pytest.raises(ExportError, match=message):
        export_recipe(
            db_connection,
            output_dir=tmp_path / "output",
            invoked_at=datetime(2026, 8, 4, tzinfo=UTC),
        )


def test_recipe_registry_contains_only_basic() -> None:
    assert set(export_module.RECIPES) == {"basic"}


def test_annotation_text_accepts_non_utc_aware_time() -> None:
    frame = ExportFrame(
        "A",
        config.INSTRUMENT_NA,
        datetime(1980, 10, 1, 3, tzinfo=timezone(timedelta(hours=-5))),
        0.0,
        1.0,
    )

    assert export_module._annotation_text(12, frame) == (
        "frame 00012\ntime  1980-10-01T08:00:00Z\npid   A"
    )
