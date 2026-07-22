from __future__ import annotations

import shutil
from datetime import UTC, datetime
from pathlib import Path

from invoke import Collection
from PIL import Image

import tasks
from voyager_flyby import config
from voyager_flyby import export as exporter
from voyager_flyby.stages import ingest, normalize, qc


def _ready_pipeline(connection):
    source = Path(__file__).parent / "fixtures" / "mini_volume.tar.gz"
    shutil.copy(source, config.SOURCE_FILES_DIR / source.name)
    ingest.run(connection)
    qc.run(connection)
    normalize.run(connection)


def test_basic_export_selects_cameras_and_centers_frames(connection):
    _ready_pipeline(connection)
    invoked = datetime(2026, 7, 11, 12, 30, 45, tzinfo=UTC)
    output = exporter.export_basic(
        connection=connection, invoked_at=invoked, run_ffmpeg=False
    )
    assert output.name == "export_basic_20260711_123045"
    frames = sorted((output / "images").glob("*.png"))
    assert [path.name for path in frames] == ["image_00000.png", "image_00001.png"]
    with Image.open(frames[0]) as frame:
        assert frame.mode == "RGB"
        assert frame.size == (2000, 2000)
        assert frame.getpixel((0, 0)) == (0, 0, 0)
        assert frame.getpixel((1000, 1000)) != (0, 0, 0)


def test_export_invokes_exact_ffmpeg_command(connection, monkeypatch):
    _ready_pipeline(connection)
    calls = []

    def run(command, check):
        calls.append((command, check))

    monkeypatch.setattr(exporter.subprocess, "run", run)
    output = exporter.export_basic(
        connection=connection,
        invoked_at=datetime(2026, 7, 11, 12, 30, 46, tzinfo=UTC),
    )
    assert calls == [
        (
            [
                "ffmpeg",
                "-y",
                "-framerate",
                "30",
                "-i",
                str(output / "images" / "image_%05d.png"),
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-crf",
                "18",
                str(output / "video.mp4"),
            ],
            True,
        )
    ]


def test_invoke_collection_and_dependencies():
    collection = Collection.from_module(tasks)
    expected = {
        "ingest",
        "qc",
        "opus",
        "horizons",
        "normalize",
        "cog",
        "run-all",
        "mark-dirty",
        "status",
        "export",
        "notebook-ingest",
        "notebook-qc",
        "notebook-opus",
        "notebook-horizons",
        "notebook-normalize",
        "notebook-cog",
    }
    assert set(collection.task_names) == expected
    assert [task.name for task in collection["normalize"].pre] == ["ingest", "qc"]
    assert [task.name for task in collection["export"].pre] == ["normalize"]
    assert [task.name for task in collection["notebook-cog"].pre] == ["cog"]


def test_notebooks_compile():
    analysis = Path("src/analysis")
    for stage in ("ingest", "qc", "opus", "horizons", "normalize", "cog"):
        path = analysis / f"notebook_{stage}.py"
        compile(path.read_text(encoding="utf-8"), str(path), "exec")
