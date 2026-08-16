from __future__ import annotations

import shutil
from datetime import UTC, datetime
from pathlib import Path

import pytest

from voyager_flyby import config
from voyager_flyby.db import connect
from voyager_flyby.export import run as run_export
from voyager_flyby.stages import cog, ingest, normalize, qc


def test_fixture_pipeline_through_mocked_export(
    isolated_paths: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    shutil.copyfile(
        Path(__file__).parent / "fixtures" / "mini_volume.tar.gz",
        Path(config.SOURCE_FILES_DIR) / "mini_volume.tar.gz",
    )
    monkeypatch.setattr(
        config,
        "CAMERA_SWITCH_START",
        datetime(1980, 12, 1, tzinfo=UTC),
    )
    monkeypatch.setattr(
        config,
        "CAMERA_SWITCH_END",
        datetime(1980, 12, 2, tzinfo=UTC),
    )
    monkeypatch.chdir(isolated_paths)

    assert ingest.run() == 3
    assert qc.run() == 3
    assert normalize.run() == 1
    assert cog.run() == 1

    commands = []
    connection = connect()
    output = run_export(
        now=datetime(2026, 1, 1, tzinfo=UTC),
        connection=connection,
        command_runner=lambda command, **_kwargs: commands.append(command),
    )
    assert (output / "images" / "image_00000.png").is_file()
    assert commands[0][0] == "ffmpeg"
    counts = {
        row["stage"]: row["count"]
        for row in connection.execute(
            """
            SELECT stage, COUNT(*) AS count
            FROM pipeline_state
            GROUP BY stage
            """
        )
    }
    assert counts == {"ingest": 3, "qc": 3, "normalize": 1, "cog": 1}
