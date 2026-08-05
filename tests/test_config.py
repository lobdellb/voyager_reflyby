from datetime import UTC
from pathlib import Path

import pytest

from voyager_flyby import config


def test_paths_share_repository_root_and_are_overridable(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    assert config.DB_PATH == config.PROJECT_ROOT / "data/cache/voyager_cache.sqlite"
    assert config.IMAGES_DIR == config.PROJECT_ROOT / "data/cache/images"
    assert config.EXTERNAL_DIR == config.PROJECT_ROOT / "data/external"
    assert config.SOURCE_FILES_DIR == config.PROJECT_ROOT / "source_files"
    assert config.SATURN_BAD_IMAGES_JSON == (
        config.PROJECT_ROOT / "data/inputs/saturn_bad_images.json"
    )
    assert all(
        isinstance(path, Path)
        for path in (
            config.DB_PATH,
            config.IMAGES_DIR,
            config.EXTERNAL_DIR,
            config.SOURCE_FILES_DIR,
            config.SATURN_BAD_IMAGES_JSON,
        )
    )

    replacement = tmp_path / "cache.sqlite"
    monkeypatch.setattr(config, "DB_PATH", replacement)
    assert config.DB_PATH == replacement


def test_specified_constants() -> None:
    assert config.INSTRUMENT_NA == "IMAGING SCIENCE SUBSYSTEM - NARROW ANGLE"
    assert config.INSTRUMENT_WA == "IMAGING SCIENCE SUBSYSTEM - WIDE ANGLE"
    assert config.PVL_UNKNOWN_SENTINELS == ("UNK", "UNKNOWN", "N/A", "NULL")
    assert config.PVL_REQUIRED_FIELDS == ("PRODUCT_ID", "INSTRUMENT_NAME")
    assert config.INGEST_EXPECTED_SHAPE == (1000, 1000)
    assert config.NORMALIZE_PERCENTILES == (1.0, 99.0)
    assert config.NORMALIZE_BORDER_MARGIN_PX == 20
    assert config.HORIZONS_CADENCE_MINUTES == 10
    assert config.HORIZONS_PAD_DAYS == 1
    assert config.HORIZONS_TARGET_ID == -31
    assert config.HORIZONS_CENTER_ID == 6
    assert config.CAMERA_SWITCH_START.tzinfo is UTC
    assert config.CAMERA_SWITCH_END.tzinfo is UTC
    assert config.EXPORT_SOURCE_SIZE == 1000
    assert config.EXPORT_CANVAS_SIZE == 2000
    assert config.EXPORT_FRAMERATE == 30
    assert config.EXPORT_FFMPEG_ARGS == [
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-crf",
        "18",
    ]
    assert config.ANNOTATE_COLOR == (100, 180, 255)
    assert config.ANNOTATE_POS_XY == (10, 10)
    assert config.ANNOTATE_FONT_NAME == "DejaVuSansMono.ttf"
    assert config.ANNOTATE_FONT_SIZE == 14


@pytest.mark.parametrize(
    ("name", "value", "message"),
    [
        ("INGEST_EXPECTED_SHAPE", (1000,), "two positive integers"),
        ("INGEST_EXPECTED_SHAPE", (1000, 0), "two positive integers"),
        ("EXPORT_SOURCE_SIZE", 800, "match both ingest dimensions"),
        ("NORMALIZE_PERCENTILES", (99.0, 1.0), "0 <= low < high <= 100"),
        ("NORMALIZE_PERCENTILES", (-1.0, 99.0), "0 <= low < high <= 100"),
        ("NORMALIZE_BORDER_MARGIN_PX", -1, "non-negative integer"),
        ("NORMALIZE_BORDER_MARGIN_PX", 500, "empty image ROI"),
    ],
)
def test_invalid_coupled_configuration_is_rejected(
    monkeypatch: pytest.MonkeyPatch, name: str, value: object, message: str
) -> None:
    monkeypatch.setattr(config, name, value)
    with pytest.raises(ValueError, match=message):
        config.validate_config()


def test_default_configuration_is_valid() -> None:
    config.validate_config()
