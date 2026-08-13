import pickle
from datetime import UTC, datetime

import numpy as np
import pytest
from PIL import Image

from voyager_flyby import config
from voyager_flyby.export import (
    _offset_basic,
    _offset_saturn_centered,
    is_clipped,
    paste_on_canvas,
    render_frame,
    rescale,
    run_export,
    select_camera,
)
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


# --------------------------------------------------------------------------
# placement: paste_on_canvas / recipe offsets
# --------------------------------------------------------------------------


def _src(value=255):
    return np.full((1000, 1000), value, dtype=np.uint8)


def test_paste_at_origin_lands_top_left():
    canvas = paste_on_canvas(_src(), (0, 0))
    assert canvas[0, 0] == 255
    assert canvas[999, 999] == 255
    assert canvas[1000, 1000] == 0


def test_basic_offset_matches_the_legacy_render_frame():
    """`basic` must be byte-identical to what the export produced before recipes."""
    image = np.full((1000, 1000), 50.0, dtype=np.float32)
    image[0, 0] = 100.0
    legacy = render_frame(image, p01=0.0, p99=100.0)
    viaparts = paste_on_canvas(rescale(image, 0.0, 100.0), _offset_basic(None))
    assert np.array_equal(legacy, viaparts)


@pytest.mark.parametrize(
    ("offset", "probe", "expected"),
    [
        ((-500, 0), (0, 0), 255),  # clipped off the top: source row 500 at canvas row 0
        ((0, -500), (0, 0), 255),  # clipped off the left
        ((1500, 0), (1999, 0), 255),  # clipped off the bottom
        ((0, 1500), (0, 1999), 255),  # clipped off the right
    ],
)
def test_partial_clipping_on_each_edge(offset, probe, expected):
    canvas = paste_on_canvas(_src(), offset)
    assert canvas[probe] == expected
    assert canvas.max() == 255  # something landed


def test_partial_clip_leaves_the_rest_black():
    canvas = paste_on_canvas(_src(), (-500, 0))
    assert canvas[499, 0] == 255  # last pasted row
    assert canvas[500, 0] == 0  # beyond the pasted region
    assert canvas[0, 1000] == 0  # beyond the pasted columns


def test_fully_offcanvas_gives_a_black_frame_not_an_error():
    """Frame numbering must stay gapless for ffmpeg, so nothing is ever dropped."""
    for offset in [(-1000, 0), (2000, 0), (0, -1000), (0, 2000), (-9000, -9000)]:
        canvas = paste_on_canvas(_src(), offset)
        assert canvas.shape == (2000, 2000)
        assert canvas.max() == 0


def test_is_clipped():
    assert not is_clipped((500, 500))
    assert is_clipped((-1, 500))
    assert is_clipped((500, -1))
    assert is_clipped((1001, 500))
    assert is_clipped((500, 1001))


class _Row(dict):
    """Stands in for a sqlite3.Row (which supports .keys() and ['x'])."""

    def keys(self):
        return list(super().keys())


def test_saturn_centered_agrees_with_basic_when_saturn_is_already_centred():
    """The invariant that says the recipes differ only by a correction."""
    row = _Row(saturn_col=499.5, saturn_row=499.5, has_pointing=1)
    assert _offset_saturn_centered(row) == _offset_basic(row)


def test_saturn_left_of_centre_shifts_the_paste_right():
    """Sign check. Getting this backwards would double the motion instead of
    removing it, and would look entirely plausible until watched."""
    row = _Row(saturn_col=299.5, saturn_row=499.5, has_pointing=1)
    r, c = _offset_saturn_centered(row)
    assert c > _offset_basic(row)[1]
    assert r == _offset_basic(row)[0]


def test_saturn_above_centre_shifts_the_paste_down():
    row = _Row(saturn_col=499.5, saturn_row=299.5, has_pointing=1)
    r, c = _offset_saturn_centered(row)
    assert r > _offset_basic(row)[0]
    assert c == _offset_basic(row)[1]


def test_saturn_centred_actually_lands_at_the_canvas_centre():
    """End to end: the predicted centre must fall on the canvas centre pixel."""
    col, row_ = 320.0, 700.0
    offset = _offset_saturn_centered(_Row(saturn_col=col, saturn_row=row_, has_pointing=1))
    v = np.zeros((1000, 1000), dtype=np.uint8)
    v[int(row_), int(col)] = 255  # mark Saturn's centre in the source
    canvas = paste_on_canvas(v, offset)
    half = config.EXPORT_CANVAS_SIZE // 2
    assert canvas[half, half] == 255


def test_saturn_centered_falls_back_when_geometry_is_missing():
    assert _offset_saturn_centered(_Row(saturn_col=None, saturn_row=None)) is None
    assert _offset_saturn_centered(_Row(saturn_col=1.0, saturn_row=1.0, has_pointing=0)) is None
    assert _offset_saturn_centered(_Row(p01=0.0)) is None  # no geometry columns at all


def test_unknown_recipe_lists_both_names(exportable):
    with pytest.raises(ValueError, match="saturn_centered"):
        run_export("fancy", conn=exportable)


def test_compare_renders_both_recipes_over_an_identical_frame_list(
    exportable, images_dir, tmp_path
):
    out_dir = run_export(
        compare=True,
        conn=exportable,
        images_dir=images_dir,
        output_root=tmp_path / "output",
        run_ffmpeg=False,
    )
    basic = sorted(p.name for p in (out_dir / "images_basic").iterdir())
    centred = sorted(p.name for p in (out_dir / "images_saturn_centered").iterdir())
    assert basic == centred  # same count AND same frame numbering
    assert len(basic) == 3
    assert out_dir.name.startswith("export_compare_")


def test_limit_truncates_the_frame_list(exportable, images_dir, tmp_path):
    out_dir = run_export(
        "basic",
        limit=2,
        conn=exportable,
        images_dir=images_dir,
        output_root=tmp_path / "output",
        run_ffmpeg=False,
    )
    assert len(list((out_dir / "images").iterdir())) == 2


def test_frames_are_grayscale_unless_annotating(exportable, images_dir, tmp_path):
    """Grayscale halves runtime and disk; the source data is grayscale anyway."""
    plain = run_export(
        "basic",
        conn=exportable,
        images_dir=images_dir,
        output_root=tmp_path / "plain",
        run_ffmpeg=False,
    )
    assert Image.open(plain / "images" / "image_00000.png").mode == "L"
    annotated = run_export(
        "basic",
        annotate=True,
        conn=exportable,
        images_dir=images_dir,
        output_root=tmp_path / "annotated",
        run_ffmpeg=False,
    )
    assert Image.open(annotated / "images" / "image_00000.png").mode == "RGB"
