from datetime import UTC, datetime
from pathlib import Path

import analysis
import voyager_flyby
from voyager_flyby import config


def test_packages_import() -> None:
    assert voyager_flyby.__version__ == "0.1.0"
    assert analysis.__doc__


def test_path_configuration_uses_path_objects() -> None:
    assert config.DB_PATH == Path("data/cache/voyager_cache.sqlite")
    assert config.IMAGES_DIR == Path("data/cache/images")
    assert config.EXTERNAL_DIR == Path("data/external")
    assert config.SOURCE_FILES_DIR == Path("source_files")
    assert config.SATURN_BAD_IMAGES_JSON == Path("data/inputs/saturn_bad_images.json")
    assert config.OUTPUT_DIR == Path("output")
    assert all(
        isinstance(value, Path)
        for value in (
            config.DB_PATH,
            config.IMAGES_DIR,
            config.EXTERNAL_DIR,
            config.SOURCE_FILES_DIR,
            config.SATURN_BAD_IMAGES_JSON,
            config.OUTPUT_DIR,
        )
    )


def test_ingest_and_image_configuration() -> None:
    assert config.INSTRUMENT_NA == ("IMAGING SCIENCE SUBSYSTEM - NARROW ANGLE")
    assert config.INSTRUMENT_WA == "IMAGING SCIENCE SUBSYSTEM - WIDE ANGLE"
    assert config.PVL_UNKNOWN_SENTINELS == ("UNK", "UNKNOWN", "N/A", "NULL")
    assert config.PVL_REQUIRED_FIELDS == ("PRODUCT_ID", "INSTRUMENT_NAME")
    assert config.INGEST_EXPECTED_SHAPE == (1000, 1000)


def test_processing_configuration() -> None:
    assert config.NORMALIZE_PERCENTILES == (1.0, 99.0)
    assert config.NORMALIZE_BORDER_MARGIN_PX == 20
    assert config.HORIZONS_CADENCE_MINUTES == 10
    assert config.HORIZONS_PAD_DAYS == 1
    assert config.HORIZONS_TARGET_ID == -31
    assert config.HORIZONS_CENTER_ID == 6


def test_export_configuration() -> None:
    assert config.CAMERA_SWITCH_START == datetime(1980, 11, 1, tzinfo=UTC)
    assert config.CAMERA_SWITCH_END == datetime(1980, 11, 25, tzinfo=UTC)
    assert config.CAMERA_SWITCH_START.tzinfo is UTC
    assert config.CAMERA_SWITCH_END.tzinfo is UTC
    assert config.EXPORT_SOURCE_SIZE == config.INGEST_EXPECTED_SHAPE[0]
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
