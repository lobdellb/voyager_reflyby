import pickle
from datetime import UTC, datetime

import numpy as np
import pytest

from voyager_flyby import config
from voyager_flyby.export import render_frame, run_export, select_camera
from voyager_flyby.stages.ingest import SCHEMA as METADATA_SCHEMA
from voyager_flyby.stages.ingest import pickle_path
from voyager_flyby.stages.normalize import SCHEMA as NORM_SCHEMA


def test_render_frame_placement_and_scaling():
    image = np.full((1000, 1000), 10.0, dtype=np.float32)
    image[0, 0] = 110.0
    canvas = render_frame(image, p01=10.0, p99=110.0)
    assert canvas.shape == (2000, 2000)
    assert canvas.dtype == np.uint8
    assert canvas[499, 499] == 0  # off the pasted region
    assert canvas[500, 500] == 255  # image[0, 0] at p99 -> 255
    assert canvas[501, 501] == 0  # image value == p01 -> 0
    assert canvas[1500, 1500] == 0  # off the pasted region (bottom-right)
    assert canvas[1499, 1499] == 0  # last pasted pixel


def test_render_frame_clips_out_of_range():
    image = np.full((1000, 1000), -1e6, dtype=np.float32)
    image[500, 500] = 1e6
    canvas = render_frame(image, p01=0.0, p99=100.0)
    assert canvas[1000, 1000] == 255  # clipped high
    assert canvas[500, 500] == 0  # clipped low, top-left of paste


def test_render_frame_degenerate_thresholds():
    image = np.full((1000, 1000), 5.0, dtype=np.float32)
    canvas = render_frame(image, p01=5.0, p99=5.0)
    assert canvas.max() == 0


def test_select_camera_windows():
    na, wa = config.INSTRUMENT_NA, config.INSTRUMENT_WA
    before = datetime(1980, 10, 15, tzinfo=UTC)
    inside = datetime(1980, 11, 12, tzinfo=UTC)
    after = datetime(1980, 12, 1, tzinfo=UTC)
    assert select_camera(before, na) and not select_camera(before, wa)
    assert select_camera(inside, wa) and not select_camera(inside, na)
    assert select_camera(after, na) and not select_camera(after, wa)
    # boundary semantics: start inclusive, end exclusive
    assert select_camera(config.CAMERA_SWITCH_START, wa)
    assert select_camera(config.CAMERA_SWITCH_END, na)


def _add(conn, images_dir, pid, time, instrument, value=50.0):
    conn.execute(
        "INSERT INTO image_metadata (product_id, image_time, instrument_name, is_used)"
        " VALUES (?, ?, ?, 1)",
        (pid, time, instrument),
    )
    conn.execute("INSERT INTO histogram_norm VALUES (?, 0.0, 100.0)", (pid,))
    with open(pickle_path(images_dir, pid), "wb") as f:
        pickle.dump(np.full((1000, 1000), value, dtype=np.float32), f, protocol=5)


@pytest.fixture
def exportable(conn, images_dir):
    conn.execute(METADATA_SCHEMA)
    conn.execute(NORM_SCHEMA)
    na, wa = config.INSTRUMENT_NA, config.INSTRUMENT_WA
    _add(conn, images_dir, "APPROACH_GEOMED", datetime(1980, 10, 1, tzinfo=UTC), na)
    _add(conn, images_dir, "APPWIDE0_GEOMED", datetime(1980, 10, 1, 1, tzinfo=UTC), wa)  # dropped
    _add(conn, images_dir, "CLOSEIN0_GEOMED", datetime(1980, 11, 12, tzinfo=UTC), wa)
    _add(conn, images_dir, "CLOSENA0_GEOMED", datetime(1980, 11, 12, 1, tzinfo=UTC), na)  # dropped
    _add(conn, images_dir, "DEPART00_GEOMED", datetime(1980, 12, 5, tzinfo=UTC), na)
    conn.commit()
    return conn


def test_run_export_basic(exportable, images_dir, tmp_path):
    out_dir = run_export(
        "basic",
        annotate=True,
        conn=exportable,
        images_dir=images_dir,
        output_root=tmp_path / "output",
        run_ffmpeg=False,
    )
    frames = sorted((out_dir / "images").iterdir())
    assert [f.name for f in frames] == ["image_00000.png", "image_00001.png", "image_00002.png"]
    assert out_dir.name.startswith("export_basic_")


def test_run_export_unknown_recipe(exportable):
    with pytest.raises(ValueError, match="unknown export recipe"):
        run_export("fancy", conn=exportable)


def test_run_export_nothing_to_do(conn, images_dir, tmp_path):
    conn.execute(METADATA_SCHEMA)
    conn.execute(NORM_SCHEMA)
    with pytest.raises(RuntimeError, match="nothing to export"):
        run_export(
            "basic",
            conn=conn,
            images_dir=images_dir,
            output_root=tmp_path / "output",
            run_ffmpeg=False,
        )
