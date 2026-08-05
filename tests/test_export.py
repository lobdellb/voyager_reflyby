from __future__ import annotations

import pickle
import subprocess
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from voyager_flyby import config, db
from voyager_flyby import export as exporter
from voyager_flyby.stages import ingest, normalize


def _connection(tmp_path: Path):
    connection = db.connect(tmp_path / "cache.sqlite")
    ingest.setup_schema(connection)
    normalize.setup_schema(connection)
    return connection


def _insert_frame(
    connection,
    product_id: str,
    image_time: datetime,
    instrument_name: str,
    *,
    is_used: int = 1,
    p01: float = 0.0,
    p99: float = 255.0,
) -> None:
    connection.execute(
        """
        INSERT INTO image_metadata (
            product_id, instrument_name, image_time, pvl_json,
            image_lines, image_line_samples, is_used
        ) VALUES (?, ?, ?, '{}', 1000, 1000, ?)
        """,
        (product_id, instrument_name, image_time, is_used),
    )
    connection.execute(
        "INSERT INTO histogram_norm (product_id, p01, p99) VALUES (?, ?, ?)",
        (product_id, p01, p99),
    )
    connection.commit()


def _write_image(images_dir: Path, product_id: str, image: np.ndarray) -> Path:
    path = ingest.image_path(product_id, images_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("wb") as stream:
        pickle.dump(image, stream, protocol=5)
    return path


def _frame(
    product_id: str = "P1",
    *,
    image_time: datetime | None = None,
    p01: float = 0.0,
    p99: float = 255.0,
) -> exporter.ExportFrame:
    return exporter.ExportFrame(
        product_id=product_id,
        image_time=image_time or datetime(1980, 10, 1, tzinfo=UTC),
        instrument_name=config.INSTRUMENT_NA,
        p01=p01,
        p99=p99,
    )


def test_basic_selection_camera_boundaries_ties_and_strict_filtering(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    connection = _connection(tmp_path)
    before = config.CAMERA_SWITCH_START - timedelta(microseconds=1)
    start = config.CAMERA_SWITCH_START
    inside = start + timedelta(days=1)
    end = config.CAMERA_SWITCH_END
    _insert_frame(connection, "BEFORE_NA", before, config.INSTRUMENT_NA)
    _insert_frame(connection, "BEFORE_WRONG", before, config.INSTRUMENT_WA)
    _insert_frame(connection, "START_WA", start, config.INSTRUMENT_WA)
    _insert_frame(connection, "START_WRONG", start, config.INSTRUMENT_NA)
    _insert_frame(connection, "TIE_B", inside, config.INSTRUMENT_WA)
    _insert_frame(connection, "TIE_A", inside, config.INSTRUMENT_WA)
    _insert_frame(connection, "END_NA", end, config.INSTRUMENT_NA)
    _insert_frame(connection, "END_WRONG", end, config.INSTRUMENT_WA)
    _insert_frame(connection, "UNUSED", before, config.INSTRUMENT_NA, is_used=0)
    _insert_frame(connection, "OTHER", before, "ISS")

    frames = exporter.select_basic_frames(connection)

    assert tuple(frame.product_id for frame in frames) == (
        "BEFORE_NA",
        "START_WA",
        "TIE_A",
        "TIE_B",
        "END_NA",
    )
    assert "OTHER" in caplog.text
    assert "unsupported instrument" in caplog.text


def test_selection_requires_normalized_tables(tmp_path: Path) -> None:
    connection = db.connect(tmp_path / "empty.sqlite")

    with pytest.raises(exporter.ExportError, match="ingest, QC, and normalize"):
        exporter.select_basic_frames(connection)


def test_rescale_clips_and_converts_to_uint8() -> None:
    image = np.array([[-1.0, 0.0, 0.5, 1.0, 2.0]], dtype=np.float32)

    actual = exporter.rescale_image(image, 0.0, 1.0)

    assert actual.dtype == np.uint8
    np.testing.assert_array_equal(actual, [[0, 0, 127, 255, 255]])


def test_render_centers_grayscale_source_on_black_rgb_canvas(tmp_path: Path) -> None:
    images_dir = tmp_path / "images"
    source = np.zeros((1000, 1000), dtype=np.float32)
    source[0, 0] = 255.0
    source[-1, -1] = 128.0
    _write_image(images_dir, "P1", source)

    rendered = exporter.render_frame(_frame(), 0, images_dir=images_dir)
    pixels = np.asarray(rendered)

    assert rendered.mode == "RGB"
    assert rendered.size == (2000, 2000)
    np.testing.assert_array_equal(pixels[0, 0], [0, 0, 0])
    np.testing.assert_array_equal(pixels[500, 500], [255, 255, 255])
    np.testing.assert_array_equal(pixels[1499, 1499], [128, 128, 128])
    np.testing.assert_array_equal(pixels[1500, 1500], [0, 0, 0])


def test_flat_frame_is_black_and_warns(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    images_dir = tmp_path / "images"
    _write_image(images_dir, "FLAT", np.full((1000, 1000), 17.0, dtype=np.float32))

    rendered = exporter.render_frame(
        _frame("FLAT", p01=17.0, p99=17.0), 4, images_dir=images_dir
    )

    assert not np.asarray(rendered).any()
    assert "FLAT" in caplog.text
    assert "flat" in caplog.text


def test_annotation_has_exact_three_lines_and_single_utc_suffix(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    images_dir = tmp_path / "images"
    _write_image(images_dir, "P1", np.zeros((2, 2), dtype=np.float32))
    monkeypatch.setattr(config, "EXPORT_SOURCE_SIZE", 2)
    monkeypatch.setattr(config, "EXPORT_CANVAS_SIZE", 4)
    recorded: dict[str, object] = {}

    class FakeDraw:
        def text(self, position, text, *, fill, font):
            recorded.update(position=position, text=text, fill=fill, font=font)

    fake_font = object()
    monkeypatch.setattr(exporter.ImageDraw, "Draw", lambda _image: FakeDraw())
    monkeypatch.setattr(exporter.ImageFont, "truetype", lambda *_args: fake_font)
    plus_two = timezone(timedelta(hours=2))

    exporter.render_frame(
        _frame(image_time=datetime(1980, 11, 2, 3, 4, 5, tzinfo=plus_two)),
        12,
        images_dir=images_dir,
        annotate=True,
    )

    assert recorded == {
        "position": config.ANNOTATE_POS_XY,
        "text": "frame 00012\ntime  1980-11-02T01:04:05Z\npid   P1",
        "fill": config.ANNOTATE_COLOR,
        "font": fake_font,
    }
    assert "+00:00Z" not in str(recorded["text"])


def test_missing_pickle_and_font_errors_include_context(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with pytest.raises(exporter.ExportError, match=r"P1.*P1\.pkl"):
        exporter.render_frame(_frame(), 0, images_dir=tmp_path / "images")

    images_dir = tmp_path / "images"
    _write_image(images_dir, "P1", np.zeros((2, 2), dtype=np.float32))
    monkeypatch.setattr(config, "EXPORT_SOURCE_SIZE", 2)
    monkeypatch.setattr(config, "EXPORT_CANVAS_SIZE", 4)
    monkeypatch.setattr(config, "ANNOTATE_FONT_NAME", "missing-font.ttf")
    monkeypatch.setattr(
        exporter.ImageFont,
        "truetype",
        lambda *_args: (_ for _ in ()).throw(OSError("not found")),
    )

    with pytest.raises(exporter.ExportError, match="missing-font.ttf.*P1"):
        exporter.render_frame(_frame(), 0, images_dir=images_dir, annotate=True)


def test_run_writes_timestamped_numbered_pngs_and_calls_compiler(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    connection = _connection(tmp_path)
    images_dir = tmp_path / "source-images"
    output_dir = tmp_path / "output"
    image_time = datetime(1980, 10, 1, tzinfo=UTC)
    _insert_frame(connection, "B", image_time, config.INSTRUMENT_NA)
    _insert_frame(connection, "A", image_time, config.INSTRUMENT_NA)
    _write_image(images_dir, "A", np.zeros((2, 2), dtype=np.float32))
    _write_image(images_dir, "B", np.ones((2, 2), dtype=np.float32) * 255)
    monkeypatch.setattr(config, "EXPORT_SOURCE_SIZE", 2)
    monkeypatch.setattr(config, "EXPORT_CANVAS_SIZE", 4)
    monkeypatch.setattr(
        exporter,
        "_now_utc",
        lambda: datetime(2026, 8, 4, 12, 34, 56, 999999, tzinfo=UTC),
    )
    compiled: list[tuple[Path, Path]] = []
    monkeypatch.setattr(
        exporter,
        "_compile_video",
        lambda images, video: compiled.append((images, video)),
    )

    actual = exporter.run(
        connection=connection, images_dir=images_dir, output_dir=output_dir
    )

    expected = output_dir / "export_basic_20260804_123456"
    assert actual == expected
    assert [path.name for path in (expected / "images").iterdir()] == [
        "image_00000.png",
        "image_00001.png",
    ]
    with Image.open(expected / "images/image_00000.png") as first:
        assert first.mode == "RGB"
        assert first.size == (4, 4)
        assert not np.asarray(first).any()
    assert compiled == [(expected / "images", expected / "video.mp4")]


def test_same_second_refuses_to_overwrite_an_existing_export(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    connection = _connection(tmp_path)
    images_dir = tmp_path / "images"
    _insert_frame(
        connection,
        "P1",
        datetime(1980, 10, 1, tzinfo=UTC),
        config.INSTRUMENT_NA,
    )
    _write_image(images_dir, "P1", np.zeros((2, 2), dtype=np.float32))
    monkeypatch.setattr(config, "EXPORT_SOURCE_SIZE", 2)
    monkeypatch.setattr(config, "EXPORT_CANVAS_SIZE", 4)
    monkeypatch.setattr(
        exporter,
        "_now_utc",
        lambda: datetime(2026, 8, 4, 1, 2, 3, tzinfo=UTC),
    )
    monkeypatch.setattr(exporter, "_compile_video", lambda *_args: None)
    exporter.run(
        connection=connection, images_dir=images_dir, output_dir=tmp_path / "out"
    )

    with pytest.raises(exporter.ExportError, match="already exists.*UTC second"):
        exporter.run(
            connection=connection,
            images_dir=images_dir,
            output_dir=tmp_path / "out",
        )


def test_empty_selection_and_unknown_recipe_do_not_invoke_ffmpeg(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    connection = _connection(tmp_path)
    called = False

    def compile_unexpected(*_args):
        nonlocal called
        called = True

    monkeypatch.setattr(exporter, "_compile_video", compile_unexpected)

    with pytest.raises(exporter.ExportError, match="selected no frames"):
        exporter.run(connection=connection, output_dir=tmp_path / "out")
    with pytest.raises(exporter.ExportError, match="unknown export recipe 'other'"):
        exporter.run(name="other", connection=connection)
    assert not called
    assert not (tmp_path / "out").exists()


def test_compile_video_constructs_fixed_ffmpeg_argument_list(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[tuple[list[str], dict[str, object]]] = []

    def fake_run(command, **kwargs):
        calls.append((command, kwargs))

    monkeypatch.setattr(exporter.subprocess, "run", fake_run)
    images_dir = tmp_path / "images"
    video = tmp_path / "video.mp4"

    exporter._compile_video(images_dir, video)

    assert calls == [
        (
            [
                "ffmpeg",
                "-y",
                "-framerate",
                str(config.EXPORT_FRAMERATE),
                "-i",
                str(images_dir / "image_%05d.png"),
                *config.EXPORT_FFMPEG_ARGS,
                str(video),
            ],
            {"check": True, "capture_output": True, "text": True},
        )
    ]


@pytest.mark.parametrize(
    ("exception", "message"),
    [
        (FileNotFoundError(), "ffmpeg executable was not found"),
        (
            subprocess.CalledProcessError(7, ["ffmpeg"], stderr="bad codec"),
            "exit code 7.*bad codec",
        ),
    ],
)
def test_compile_video_surfaces_subprocess_errors(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    exception: Exception,
    message: str,
) -> None:
    monkeypatch.setattr(
        exporter.subprocess,
        "run",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(exception),
    )

    with pytest.raises(exporter.ExportError, match=message):
        exporter._compile_video(tmp_path / "images", tmp_path / "video.mp4")
