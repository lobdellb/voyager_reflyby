import csv
import pickle
from datetime import UTC, datetime, timedelta

import numpy as np
import pytest
from orb_fresh import run_alignment
from PIL import Image

from voyager_flyby import config, db
from voyager_flyby.export import (
    _place_saturn_centered,
    _place_saturn_centered_scaled,
    _place_saturn_stabilized,
    crop_resize,
    dwell_insertion_point,
    is_clipped,
    paste_on_canvas,
    place_basic,
    place_on_canvas,
    rescale,
    rotate_relative,
    run_export,
    select_camera,
)
from voyager_flyby.placement import FrameSequence
from voyager_flyby.stages.ingest import SCHEMA as METADATA_SCHEMA
from voyager_flyby.stages.ingest import pickle_path
from voyager_flyby.stages.normalize import SCHEMA as NORM_SCHEMA
from voyager_flyby.stages.saturn_centered_scaled import SCHEMA as SCALED_SCHEMA

# The `basic` recipe's paste offset, spelled out rather than imported: the
# helper that used to compute it was dead production code (CR-5) and its tests
# were the only thing keeping it alive.
BASIC_OFFSET = ((config.EXPORT_CANVAS_SIZE - config.EXPORT_SOURCE_SIZE) // 2,) * 2


@pytest.fixture(autouse=True)
def _no_dwell_section(monkeypatch):
    """These tests exercise the video path over synthetic frames.

    The checked-in dwell sequence names real products whose pickles are not in
    the temp images dir, and run_export now (deliberately) refuses to start when
    a named still is missing. Dwell rendering has its own tests.
    """
    monkeypatch.setattr("voyager_flyby.dwell.load_sequence", lambda *a, **k: [])


def _render_basic(image, p01, p99):
    """The unzoomed render path, exactly as run_export composes it."""
    return paste_on_canvas(rescale(image, p01, p99), BASIC_OFFSET)


def test_basic_placement_and_scaling():
    image = np.full((1000, 1000), 10.0, dtype=np.float32)
    image[0, 0] = 110.0
    canvas = _render_basic(image, p01=10.0, p99=110.0)
    assert canvas.shape == (2000, 2000)
    assert canvas.dtype == np.uint8
    assert canvas[499, 499] == 0  # off the pasted region
    assert canvas[500, 500] == 255  # image[0, 0] at p99 -> 255
    assert canvas[501, 501] == 0  # image value == p01 -> 0
    assert canvas[1500, 1500] == 0  # off the pasted region (bottom-right)
    assert canvas[1499, 1499] == 0  # last pasted pixel


def test_basic_clips_out_of_range():
    image = np.full((1000, 1000), -1e6, dtype=np.float32)
    image[500, 500] = 1e6
    canvas = _render_basic(image, p01=0.0, p99=100.0)
    assert canvas[1000, 1000] == 255  # clipped high
    assert canvas[500, 500] == 0  # clipped low, top-left of paste


def test_basic_degenerate_thresholds():
    image = np.full((1000, 1000), 5.0, dtype=np.float32)
    canvas = _render_basic(image, p01=5.0, p99=5.0)
    assert canvas.max() == 0


def test_select_camera_windows():
    na, wa = config.INSTRUMENT_NA, config.INSTRUMENT_WA
    before = datetime(1980, 10, 15, tzinfo=UTC)
    inside = datetime(1980, 11, 12, tzinfo=UTC)
    after = datetime(1980, 12, 10, tzinfo=UTC)  # after CAMERA_SWITCH_END
    assert select_camera(before, na) and not select_camera(before, wa)
    assert select_camera(inside, wa) and not select_camera(inside, na)
    assert select_camera(after, na) and not select_camera(after, wa)
    # boundary semantics: start inclusive, end exclusive
    assert select_camera(config.CAMERA_SWITCH_START, wa)
    assert select_camera(config.CAMERA_SWITCH_END, na)


def _add(conn, images_dir, pid, time, instrument, value=50.0, filter_name="CLEAR"):
    conn.execute(
        "INSERT INTO image_metadata"
        " (product_id, image_time, instrument_name, filter_name, is_used)"
        " VALUES (?, ?, ?, ?, 1)",
        (pid, time, instrument, filter_name),
    )
    conn.execute("INSERT INTO histogram_norm VALUES (?, 0.0, 100.0)", (pid,))
    # recorded done, as the real stages would: the export refuses pending inputs
    # (turn 35). No spice_geometry row: saturn_centered falls back to
    # source-centred, which is what the --compare tests exercise.
    db.mark_done(conn, "normalize", pid)
    db.mark_done(conn, "spice", pid)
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
    # right camera, right date, excluded filter -- dropped by the filter rule
    _add(
        conn,
        images_dir,
        "CLOSECH4_GEOMED",
        datetime(1980, 11, 12, 2, tzinfo=UTC),
        wa,
        filter_name="CH4_JS",
    )
    conn.commit()
    return conn


def test_select_frames_drops_excluded_filters(conn, images_dir):
    conn.execute(METADATA_SCHEMA)
    conn.execute(NORM_SCHEMA)
    wa = config.INSTRUMENT_WA
    hour = 0
    for filt in ("CLEAR", "BLUE", "SODIUM", "CH4_U", "CH4_JS", "VIOLET"):
        _add(
            conn,
            images_dir,
            f"{filt}_GEOMED",
            datetime(1980, 11, 12, hour, tzinfo=UTC),
            wa,
            filter_name=filt,
        )
        hour += 1
    conn.commit()
    kept = set(FrameSequence.load(conn))
    assert kept == {"CLEAR_GEOMED", "BLUE_GEOMED", "VIOLET_GEOMED"}


def test_select_frames_keeps_unknown_filter(conn, images_dir):
    """NULL filter must not be read as 'exclude me'."""
    conn.execute(METADATA_SCHEMA)
    conn.execute(NORM_SCHEMA)
    _add(
        conn,
        images_dir,
        "NOFILTER_GEOMED",
        datetime(1980, 11, 12, tzinfo=UTC),
        config.INSTRUMENT_WA,
        filter_name=None,
    )
    conn.commit()
    assert list(FrameSequence.load(conn)) == ["NOFILTER_GEOMED"]


def test_excluded_filters_do_not_reach_the_rendered_frames(
    exportable, images_dir, tmp_path, monkeypatch
):
    """The rule must reach the PNGs, not just the query (KI-10's lesson).

    `exportable` holds one CH4_JS frame that passes the camera-by-date rule, so
    turning the exclusion off must produce exactly one more rendered frame.
    """

    def render(root):
        out = run_export(
            "basic",
            conn=exportable,
            images_dir=images_dir,
            output_root=root,
            run_ffmpeg=False,
        )
        return len(list((out / "images").iterdir()))

    assert render(tmp_path / "excluded") == 3
    monkeypatch.setattr(config, "EXPORT_EXCLUDED_FILTERS", ())
    assert render(tmp_path / "included") == 4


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


def test_every_recipe_declares_the_stages_it_consumes():
    """The stale-input check (turn 35) is keyed by recipe: a recipe added
    without an entry would be checked against nothing."""
    from voyager_flyby.export import RECIPE_STAGES, RECIPES

    # `colour` is rendered by export_colour, not placed by a RECIPES function
    assert set(RECIPE_STAGES) == set(RECIPES) | {"colour"}


def test_run_export_unknown_recipe(exportable):
    with pytest.raises(ValueError, match="unknown export recipe"):
        run_export("fancy", conn=exportable)


def _bright_centroid(path):
    arr = np.array(Image.open(path))
    ys, xs = np.nonzero(arr > arr.max() / 2)
    return ys.mean(), xs.mean()


def test_run_export_applies_register_override(conn, images_dir, tmp_path):
    """A saved hand-correction must actually move the rendered pixels, not
    just exist in the database (the `KI-10` lesson: test the artifact the
    film actually shows, not the row that is supposed to produce it)."""
    from voyager_flyby.annotate import SCHEMA as OVERRIDE_SCHEMA
    from voyager_flyby.export import effective_geometry

    conn.execute(METADATA_SCHEMA)
    conn.execute(NORM_SCHEMA)
    conn.execute(SCALED_SCHEMA)
    conn.execute(OVERRIDE_SCHEMA)
    pid = "OVERRIDE0_GEOMED"
    center = 500.0
    _add(conn, images_dir, pid, datetime(1980, 11, 12, tzinfo=UTC), config.INSTRUMENT_WA)
    image = np.full((1000, 1000), 10.0, dtype=np.float32)
    image[485:515, 485:515] = 200.0  # a bright patch exactly under `center`
    with open(pickle_path(images_dir, pid), "wb") as f:
        pickle.dump(image, f, protocol=5)
    conn.execute(
        "INSERT INTO saturn_centered_scaled (product_id, regime, centering, zoom, "
        "rotation_deg, center_row, center_col) VALUES (?, 'A', 'saturn', 1.0, 0.0, ?, ?)",
        (pid, center, center),
    )
    _fresh_base(conn, pid)
    conn.commit()
    run_alignment(conn, images_dir)

    baseline_dir = run_export(
        "saturn_centered_scaled",
        conn=conn,
        images_dir=images_dir,
        output_root=tmp_path / "baseline",
        run_ffmpeg=False,
        annotate=False,
    )
    baseline_row, baseline_col = _bright_centroid(baseline_dir / "images" / "image_00000.png")

    # a pin 60 source px below the base centre (zoom 1)
    conn.execute(
        "INSERT INTO register_override (product_id, pin_center_row, pin_center_col, "
        "rotation_delta_deg, scale_factor, updated_at) VALUES (?, ?, ?, 0.0, 1.0, '')",
        (pid, center + 60.0, center),
    )
    conn.commit()
    run_alignment(conn, images_dir)  # a saved pin: re-solve, as `inv orb-solve` does

    overridden_dir = run_export(
        "saturn_centered_scaled",
        conn=conn,
        images_dir=images_dir,
        output_root=tmp_path / "overridden",
        run_ffmpeg=False,
        annotate=False,
    )
    ov_row, ov_col = _bright_centroid(overridden_dir / "images" / "image_00000.png")

    assert abs(ov_row - baseline_row) > 20  # actually moved, not a no-op

    # And moved exactly where `effective_geometry` (a wrapper over the same
    # `placement.compose` `run_export` renders through) says it should -- not
    # merely "somewhere different".
    base = conn.execute(
        "SELECT * FROM saturn_centered_scaled WHERE product_id = ?", (pid,)
    ).fetchone()
    override = conn.execute(
        "SELECT * FROM register_override WHERE product_id = ?", (pid,)
    ).fetchone()
    eff = effective_geometry(base, override)
    half = config.EXPORT_CANVAS_SIZE / 2.0
    expected_dx, expected_dy = rotate_relative(
        (center - eff["center_col"]) * eff["zoom"],
        (center - eff["center_row"]) * eff["zoom"],
        eff["rotation_deg"],
    )
    assert ov_col == pytest.approx(half + expected_dx, abs=1.5)
    assert ov_row == pytest.approx(half + expected_dy, abs=1.5)


def test_resume_skips_frames_that_are_already_rendered(exportable, images_dir, tmp_path):
    """A resumed run must not re-render what is on disk.

    Deleting the pickles between the two runs is what makes this a real test: if
    the second run re-rendered anything it would fail to open them.
    """
    out_dir = run_export(
        "basic",
        conn=exportable,
        images_dir=images_dir,
        output_root=tmp_path / "output",
        run_ffmpeg=False,
    )
    before = {p.name: p.read_bytes() for p in (out_dir / "images").iterdir()}
    assert len(before) == 3

    for f in images_dir.iterdir():
        f.unlink()

    again = run_export(
        "basic",
        conn=exportable,
        images_dir=images_dir,
        output_root=tmp_path / "output",
        run_ffmpeg=False,
        resume=out_dir,
    )
    assert again == out_dir, "resume must re-enter the directory, not mint a new one"
    after = {p.name: p.read_bytes() for p in (again / "images").iterdir()}
    assert after == before
    # the manifest is rewritten in full, so a resumed run is indistinguishable
    assert len(list(csv.DictReader(open(again / "frames.csv")))) == 3


def test_resume_into_a_missing_directory_fails(exportable, images_dir, tmp_path):
    with pytest.raises(RuntimeError, match="cannot resume"):
        run_export(
            "basic",
            conn=exportable,
            images_dir=images_dir,
            output_root=tmp_path / "output",
            run_ffmpeg=False,
            resume=tmp_path / "nope",
        )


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
    assert _place_saturn_centered(row) == place_basic(row)


@pytest.mark.parametrize(
    ("saturn_row", "saturn_col"),
    [(499.5, 299.5), (299.5, 499.5), (700.0, 320.0)],
)
def test_saturn_centred_actually_lands_at_the_canvas_centre(saturn_row, saturn_col):
    """End to end, through the live placement path.

    Sign check as much as a placement check: getting it backwards would double
    the motion instead of removing it, and would look entirely plausible until
    watched. Previously asserted against `_offset_saturn_centered`, which the
    export stopped calling in turn 5 (CR-5).
    """
    placement = _place_saturn_centered(
        _Row(saturn_col=saturn_col, saturn_row=saturn_row, has_pointing=1)
    )
    src = np.zeros((1000, 1000), dtype=np.float32)
    src[int(saturn_row) - 5 : int(saturn_row) + 6, int(saturn_col) - 5 : int(saturn_col) + 6] = 1000
    canvas = place_on_canvas(
        src, placement.zoom, placement.rotation_deg, placement.center_row, placement.center_col
    )
    half = config.EXPORT_CANVAS_SIZE // 2
    assert canvas[half, half] > 900


def test_saturn_centered_falls_back_when_geometry_is_missing():
    assert _place_saturn_centered(_Row(saturn_col=None, saturn_row=None)) is None
    assert _place_saturn_centered(_Row(saturn_col=1.0, saturn_row=1.0, has_pointing=0)) is None
    assert _place_saturn_centered(_Row(p01=0.0)) is None  # no geometry columns at all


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
    """Grayscale halves runtime and disk; the source data is grayscale anyway.

    Annotation is on by default (as of turn 21, `--no-annotate` for a
    clean render), so the plain/grayscale case here is the opt-out.
    """
    plain = run_export(
        "basic",
        annotate=False,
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


# --------------------------------------------------------------------------
# scale continuity: crop_resize
# --------------------------------------------------------------------------


def _ramp(n=1000):
    """A source with structure everywhere, so resampling differences show up."""
    y, x = np.mgrid[0:n, 0:n]
    return ((x * 7 + y * 3) % 251).astype(np.float32)


def test_crop_resize_interior_matches_a_full_frame_resize():
    """The margin test. Without a filter margin the crop edges were wrong by ~900
    counts on a 0-3000 range; the interior must match a naive full resize exactly."""
    src = _ramp()
    zoom = 2.0
    full = np.asarray(
        Image.fromarray(src, mode="F").resize((2000, 2000), Image.Resampling.LANCZOS),
        dtype=np.float32,
    )
    out, (r0, c0) = crop_resize(src, zoom, 500.0, 500.0, canvas=2000)
    # map a well-interior patch of `out` back to full-frame coordinates
    for dr in (300, 600, 900):
        for dc in (300, 600, 900):
            fr, fc = r0 + dr, c0 + dc  # canvas coords
            # canvas coord -> full-resize coord: full is the whole source at zoom
            assert out[dr, dc] == pytest.approx(full[int(fr), int(fc)], abs=1e-3)


def test_crop_resize_places_saturn_at_the_canvas_centre():
    src = _ramp()
    for zoom in (0.66, 1.5, 4.947):
        sr, sc = 380.0, 610.0
        out, (r0, c0) = crop_resize(src, zoom, sr, sc, canvas=2000)
        # Saturn's source position, mapped through the crop+resize, must land mid-canvas
        assert r0 + zoom * (sr - _crop_origin(src, zoom, sr, sc)[0]) == pytest.approx(1000, abs=1)
        assert c0 + zoom * (sc - _crop_origin(src, zoom, sr, sc)[1]) == pytest.approx(1000, abs=1)


def _crop_origin(src, zoom, sr, sc):
    from voyager_flyby import scale_schedule

    r_lo, _, c_lo, _ = scale_schedule.crop_window(zoom, sr, sc, 2000, src.shape[0])
    return r_lo, c_lo


def test_crop_resize_high_zoom_touches_few_source_pixels():
    src = _ramp()
    out, _ = crop_resize(src, 4.947, 500.0, 500.0, canvas=2000)
    # visible window is canvas/zoom ~ 404 px plus margin, scaled back up
    assert out.shape[0] < 2400
    assert out.shape[0] > 2000  # covers the canvas, plus the off-canvas margin


def test_crop_resize_far_offframe_returns_empty():
    src = _ramp()
    out, _ = crop_resize(src, 4.947, 5730.0, 5730.0, canvas=2000)
    assert out.size == 0


def test_placement_contract_returns_zoom_rotation_and_centre():
    c = (config.EXPORT_SOURCE_SIZE - 1) / 2.0
    assert place_basic(_Row()) == (1.0, 0.0, c, c)
    row = _Row(saturn_col=499.5, saturn_row=499.5, has_pointing=1)
    assert _place_saturn_centered(row) == (1.0, 0.0, 499.5, 499.5)
    scaled = _Row(zoom=2.0, center_row=123.0, center_col=456.0)
    assert _place_saturn_centered_scaled(scaled) == (2.0, 0.0, 123.0, 456.0)


def test_scaled_placement_falls_back_without_a_row():
    assert _place_saturn_centered_scaled(_Row(p01=0.0)) is None
    assert _place_saturn_centered_scaled(_Row(zoom=None, center_row=None, center_col=None)) is None
    assert _place_saturn_stabilized(_Row(p01=0.0)) is None


def test_unknown_recipe_lists_all_three(exportable):
    with pytest.raises(ValueError, match="saturn_centered_scaled"):
        run_export("fancy", conn=exportable)


def test_since_until_narrow_the_frame_list(exportable, images_dir, tmp_path):
    out_dir = run_export(
        "basic",
        since="1980-11-01",
        until="1980-12-01",
        conn=exportable,
        images_dir=images_dir,
        output_root=tmp_path / "output",
        run_ffmpeg=False,
    )
    assert len(list((out_dir / "images").iterdir())) == 1  # only CLOSEIN0 survives


# --------------------------------------------------------------------------
# de-rotation: place_on_canvas
# --------------------------------------------------------------------------


@pytest.mark.parametrize("rotation", [0.0, 30.0, 90.0, 180.0, 270.0])
@pytest.mark.parametrize("zoom", [0.66, 1.0, 5.0])
def test_center_point_lands_on_the_canvas_centre_at_any_zoom_and_rotation(zoom, rotation):
    """Rotation must not break centring -- the bug class that bit in turn 6."""
    src = np.zeros((1000, 1000), dtype=np.float32)
    src[415:426, 605:616] = 1000.0  # a blob, not a delta: Lanczos rings on a delta
    out = place_on_canvas(src, zoom, rotation, 420.0, 610.0, canvas=400)
    rr, cc = np.nonzero(out > out.max() * 0.5)
    assert abs(rr.mean() - 200) <= 3
    assert abs(cc.mean() - 200) <= 3


@pytest.mark.parametrize(
    ("rotation", "expect"),
    [(0.0, (-100, 0)), (90.0, (0, -100)), (180.0, (100, 0)), (270.0, (0, 100))],
)
def test_rotation_sense_is_counter_clockwise_with_the_row_flip(rotation, expect):
    """A mark due north of the centre must swing to west / south / east.

    Catches sign and row-flip errors, which reading the algebra will not.
    """
    src = np.zeros((1000, 1000), dtype=np.float32)
    src[395:406, 495:506] = 1000.0  # a blob 100 px north of (500, 500)
    out = place_on_canvas(src, 1.0, rotation, 500.0, 500.0, canvas=400)
    rr, cc = np.nonzero(out > out.max() * 0.5)
    yy, xx = rr.mean(), cc.mean()
    assert abs((yy - 200) - expect[0]) <= 3
    assert abs((xx - 200) - expect[1]) <= 3


@pytest.mark.parametrize(
    ("rotation", "expect"),
    [(0.0, (-100, 0)), (90.0, (0, -100)), (180.0, (100, 0)), (270.0, (0, 100))],
)
def test_rotate_relative_agrees_with_a_real_placement(rotation, expect):
    """`rotate_relative` must agree with `place_on_canvas` itself, not just
    with its own algebra -- same scenario as
    `test_rotation_sense_is_counter_clockwise_with_the_row_flip`, checked
    against the standalone formula instead of a real image."""
    dx, dy = rotate_relative(0.0, -100.0, rotation)
    assert dy == pytest.approx(expect[0], abs=1e-9)
    assert dx == pytest.approx(expect[1], abs=1e-9)


def test_rotate_relative_is_identity_at_zero_rotation():
    assert rotate_relative(12.0, -34.0, 0.0) == (12.0, -34.0)


def test_unrotated_path_reproduces_crop_resize():
    """rotation=0 must match the previous two-step exactly, so the unrotated
    recipes are provably unchanged."""
    src = _ramp()
    for zoom in (0.66, 2.0):
        placed = place_on_canvas(src, zoom, 0.0, 500.0, 500.0, canvas=2000)
        old, off = crop_resize(src, zoom, 500.0, 500.0, canvas=2000)
        expected = paste_on_canvas(old, off)
        assert np.array_equal(placed, expected)


def test_offframe_center_gives_a_black_canvas_not_an_exception():
    out = place_on_canvas(_ramp(), 4.9, 45.0, 5730.0, 5730.0, canvas=2000)
    assert out.shape == (2000, 2000)
    assert out.max() == 0


def test_placement_contract_carries_rotation():
    assert place_basic(_Row()).rotation_deg == 0.0
    scaled = _Row(zoom=2.0, center_row=10.0, center_col=20.0, paste_row=0, paste_col=0)
    assert _place_saturn_centered_scaled(scaled).rotation_deg == 0.0
    stab = _Row(zoom=2.0, center_row=10.0, center_col=20.0, rotation_deg=37.0)
    p = _place_saturn_stabilized(stab)
    assert p.rotation_deg == 37.0 and p.zoom == 2.0


def test_place_on_canvas_does_not_quantise_before_the_rescale():
    """Regression: paste_on_canvas allocated a uint8 canvas, so the unrotated
    path truncated raw DN values (which reach thousands) to 255 before the
    percentile rescale ever ran."""
    src = np.full((1000, 1000), 3000.0, dtype=np.float32)
    for zoom, rot in [(0.66, 0.0), (2.0, 0.0), (2.0, 45.0)]:
        out = place_on_canvas(src, zoom, rot, 500.0, 500.0, canvas=400)
        assert out.dtype == np.float32
        assert out.max() > 2900, (zoom, rot, out.max())


# --------------------------------------------------------------------------
# frames.csv -- the per-run manifest
# --------------------------------------------------------------------------


def _manifest(out_dir):
    import csv

    with (out_dir / "frames.csv").open(newline="") as f:
        return list(csv.DictReader(f))


def test_frames_csv_maps_every_output_frame_to_its_product(exportable, images_dir, tmp_path):
    out_dir = run_export(
        "basic",
        conn=exportable,
        images_dir=images_dir,
        output_root=tmp_path / "output",
        run_ffmpeg=False,
    )
    rows = _manifest(out_dir)
    pngs = sorted(p.name for p in (out_dir / "images").iterdir())
    assert len(rows) == len(pngs)
    assert [f"image_{r['frame']}.png" for r in rows] == pngs
    assert [r["product_id"] for r in rows] == [
        "APPROACH_GEOMED",
        "CLOSEIN0_GEOMED",
        "DEPART00_GEOMED",
    ]
    assert {r["kind"] for r in rows} == {"video"}
    assert all(r["hold_index"] == "0" for r in rows)
    assert rows[0]["image_time"].startswith("1980-10-01")
    assert rows[0]["instrument"] == "NARROW ANGLE"


def test_frames_csv_is_shared_by_both_recipes_in_a_compare_run(exportable, images_dir, tmp_path):
    out_dir = run_export(
        "basic",
        compare=True,
        conn=exportable,
        images_dir=images_dir,
        output_root=tmp_path / "output",
        run_ffmpeg=False,
    )
    rows = _manifest(out_dir)
    for recipe in ("basic", "saturn_centered"):
        pngs = sorted(p.name for p in (out_dir / f"images_{recipe}").iterdir())
        assert [f"image_{r['frame']}.png" for r in rows] == pngs


def test_frames_csv_resolves_frames_inside_a_dwell_hold(
    exportable, images_dir, tmp_path, monkeypatch
):
    """A held still occupies many output frames; every one has to resolve.

    Without a per-output-frame row, a frame number inside a hold could only be
    resolved by re-deriving the hold arithmetic -- which is exactly the kind of
    thing that goes stale.
    """
    from voyager_flyby import dwell

    _add(
        exportable,
        images_dir,
        "DWELL001_GEOMED",
        datetime(1980, 11, 13, tzinfo=UTC),
        config.INSTRUMENT_WA,
    )
    exportable.commit()
    entry = dwell.DwellEntry("DWELL001_GEOMED", hold_seconds=0.3, zoom=1.0, note="")
    monkeypatch.setattr("voyager_flyby.triage.dwell_ids", lambda: ["DWELL001_GEOMED"])
    out_dir = run_export(
        "basic",
        conn=exportable,
        images_dir=images_dir,
        output_root=tmp_path / "output",
        run_ffmpeg=False,
        dwell_sequence=[entry],
    )
    rows = _manifest(out_dir)
    held = [r for r in rows if r["kind"] == "dwell"]
    assert len(held) == entry.frame_count(config.EXPORT_FRAMERATE) > 1
    assert {r["product_id"] for r in held} == {"DWELL001_GEOMED"}
    assert [int(r["hold_index"]) for r in held] == list(range(len(held)))
    assert {r["stretch"] for r in held} == {"default"}  # untuned: linear 1%/99%
    assert len(rows) == len(list((out_dir / "images").iterdir()))


# --------------------------------------------------------------------------
# the uncovered canvas must be black on every path (KI-22)
# --------------------------------------------------------------------------


def _fresh_base(conn, pid):
    """Record `pid`'s base as done -- what a real run leaves, so the export's
    stale-input check (turn 35) passes for the geometry recipes."""
    db.mark_done(conn, "saturn_centered_scaled", pid)


def _scaled_rows(conn, images_dir, zoom, rotation_deg):
    """Give every frame a saturn_centered_scaled row with this zoom and rotation
    (recorded done)."""
    conn.execute(SCALED_SCHEMA)
    conn.execute("DELETE FROM saturn_centered_scaled")
    for r in conn.execute("SELECT product_id FROM image_metadata").fetchall():
        conn.execute(
            "INSERT INTO saturn_centered_scaled"
            " (product_id, regime, zoom, centering, rotation_deg, center_row, center_col)"
            " VALUES (?, 'A', ?, 'saturn', ?, 499.5, 499.5)",
            (r["product_id"], zoom, rotation_deg),
        )
        _fresh_base(conn, r["product_id"])
    conn.commit()
    run_alignment(conn, images_dir)


@pytest.mark.parametrize(
    ("recipe", "zoom", "rotation"),
    [
        ("basic", 1.0, 0.0),  # control: this path was always correct
        ("saturn_centered_scaled", 0.7, 0.0),
        ("saturn_stabilized", 0.7, 15.0),
        ("saturn_stabilized", 1.0, 15.0),
    ],
)
def test_uncovered_canvas_is_black_on_every_render_path(
    exportable, images_dir, tmp_path, recipe, zoom, rotation
):
    """The canvas the source does not cover must quantise to 0, whatever the path.

    Regression for KI-22, which shipped a whole render. The zoomed/rotated path
    pasted un-rescaled float32 into a canvas of zeros and rescaled afterwards,
    so the uncovered area came out at `(0 - p01) / (p99 - p01)`. p01 is negative
    on 89% of this dataset, so the margins were grey -- and, because p01 varies
    per frame, they flickered across ~85% of every approach and departure frame.

    p01 is deliberately negative here. Asserted on the PNG rather than on an
    array because the previous tests all checked placement functions, and that
    is exactly the gap the bug came through (KI-10's lesson, again).
    """
    exportable.execute("UPDATE histogram_norm SET p01 = -50.0, p99 = 200.0")
    _scaled_rows(exportable, images_dir, zoom, rotation)
    out_dir = run_export(
        recipe,
        annotate=False,  # grayscale pixel comparison below; annotation is orthogonal
        conn=exportable,
        images_dir=images_dir,
        output_root=tmp_path / "out",
        run_ffmpeg=False,
    )
    pngs = sorted((out_dir / "images").iterdir())
    assert pngs
    for png in pngs:
        a = np.asarray(Image.open(png))
        corners = [a[0, 0], a[0, -1], a[-1, 0], a[-1, -1]]
        assert corners == [0, 0, 0, 0], f"{png.name}: uncovered canvas is {corners}, not black"
        assert a.max() > 0, f"{png.name}: nothing was pasted, so the test proves nothing"


def test_paste_on_canvas_fill_defaults_to_black_for_uint8():
    """The unzoomed path passes no fill because its input is already rescaled."""
    v = np.full((10, 10), 200, dtype=np.uint8)
    assert paste_on_canvas(v, (0, 0))[500, 500] == 0


# --------------------------------------------------------------------------
# the dwell splice under --limit / --since / --until (CR-2)
# --------------------------------------------------------------------------


def test_dwell_insertion_point_requires_the_list_to_straddle_the_window():
    before = _Row(image_time=config.DWELL_WINDOW_START - timedelta(days=1))
    after = _Row(image_time=config.DWELL_WINDOW_END + timedelta(days=1))
    assert dwell_insertion_point([before, after]) == 1
    assert dwell_insertion_point([before, before, after]) == 2
    assert dwell_insertion_point([before]) is None  # --limit cut off the tail
    assert dwell_insertion_point([after]) is None  # --since cut off the head
    assert dwell_insertion_point([]) is None


@pytest.fixture
def with_dwell(exportable, images_dir, monkeypatch):
    """A one-still dwell sequence whose product exists inside the window."""
    from voyager_flyby import dwell

    _add(
        exportable,
        images_dir,
        "DWELL001_GEOMED",
        datetime(1980, 11, 13, tzinfo=UTC),
        config.INSTRUMENT_WA,
    )
    exportable.commit()
    monkeypatch.setattr("voyager_flyby.triage.dwell_ids", lambda: ["DWELL001_GEOMED"])
    return dwell.DwellEntry("DWELL001_GEOMED", hold_seconds=0.3, zoom=1.0, note="")


def test_full_run_still_splices_the_dwell_section_in_the_middle(
    exportable, images_dir, tmp_path, with_dwell
):
    out_dir = run_export(
        "basic",
        conn=exportable,
        images_dir=images_dir,
        output_root=tmp_path / "full",
        run_ffmpeg=False,
        dwell_sequence=[with_dwell],
    )
    kinds = [r["kind"] for r in _manifest(out_dir)]
    assert "dwell" in kinds
    assert kinds[0] == "video" and kinds[-1] == "video"  # spliced, not prepended


def test_limit_does_not_silently_drop_the_dwell_section(
    exportable, images_dir, tmp_path, with_dwell, capsys
):
    """--limit 1 leaves only approach frames, so the list no longer straddles.

    The old code computed an index the loop never reached and said nothing.
    """
    capsys.readouterr()
    out_dir = run_export(
        "basic",
        limit=1,
        conn=exportable,
        images_dir=images_dir,
        output_root=tmp_path / "limited",
        run_ffmpeg=False,
        dwell_sequence=[with_dwell],
    )
    assert not any(r["kind"] == "dwell" for r in _manifest(out_dir))
    assert "does not straddle the dwell window" in capsys.readouterr().out


def test_since_does_not_splice_the_dwell_section_onto_the_front(
    exportable, images_dir, tmp_path, with_dwell, capsys
):
    """--since past the window used to prepend the closest-approach stills."""
    capsys.readouterr()
    out_dir = run_export(
        "basic",
        since="1980-12-01",
        conn=exportable,
        images_dir=images_dir,
        output_root=tmp_path / "departure",
        run_ffmpeg=False,
        dwell_sequence=[with_dwell],
    )
    rows = _manifest(out_dir)
    assert [r["kind"] for r in rows] == ["video"]
    assert "does not straddle the dwell window" in capsys.readouterr().out


def test_the_grey_film_plays_stills_in_file_order_with_a_colour_stand_in(
    exportable, images_dir, tmp_path, monkeypatch
):
    """Turn 45: the file's order, not capture order, and a colour still shown
    as its reference channel (GREEN, else ORANGE). Turn 46: each drawn with its
    frame's tuning from the tuning file."""
    from voyager_flyby import dwell, tone

    wa = config.INSTRUMENT_WA
    late = ("LATEGREY_GEOMED", datetime(1980, 11, 14, tzinfo=UTC), "CLEAR")
    violet = ("EARLYVIO_GEOMED", datetime(1980, 11, 13, tzinfo=UTC), "VIOLET")
    green = ("EARLYGRN_GEOMED", datetime(1980, 11, 13, 0, 4, tzinfo=UTC), "GREEN")
    for pid, t, f in (late, violet, green):
        _add(exportable, images_dir, pid, t, wa, filter_name=f)
    exportable.commit()
    monkeypatch.setattr(
        "voyager_flyby.triage.dwell_ids",
        lambda: ["LATEGREY_GEOMED", "EARLYVIO_GEOMED", "EARLYGRN_GEOMED"],
    )
    t_grey = tone.Tone("power", 0, 900, {"g": 0.6})
    t_ref = tone.Tone("linear", 0, 700)
    tuning = tmp_path / "tuning.json"
    menu = ["LATEGREY_GEOMED", "EARLYGRN_GEOMED"]
    tone.save_tuning(
        tuning, tone.Tuning("", menu, dict(zip(menu, (t_grey, t_ref), strict=True)), {})
    )
    monkeypatch.setattr(config, "DWELL_GREY_TUNING_JSON", tuning)
    entries = [
        dwell.DwellEntry("LATEGREY_GEOMED", 0.2, 1.0, ""),
        dwell.DwellEntry("", 0.2, 1.0, "", ("EARLYVIO_GEOMED", "EARLYGRN_GEOMED")),
    ]
    out_dir = run_export(
        "basic",
        conn=exportable,
        images_dir=images_dir,
        output_root=tmp_path / "output",
        run_ffmpeg=False,
        dwell_sequence=entries,
    )
    held = [(r["product_id"], r["stretch"]) for r in _manifest(out_dir) if r["kind"] == "dwell"]
    n = entries[0].frame_count(config.EXPORT_FRAMERATE)
    assert (
        held
        == [("LATEGREY_GEOMED", tone.slug(t_grey))] * n
        + [("EARLYGRN_GEOMED", tone.slug(t_ref))] * n
    )


# --------------------------------------------------------------------------
# an unnormalized frame must not vanish from the film (CR-3)
# --------------------------------------------------------------------------


def test_unnormalized_frame_in_the_film_fails_loudly(exportable):
    """histogram_norm was an INNER join, so an interrupted `inv normalize`
    quietly shortened the video instead of stopping it."""
    exportable.execute("DELETE FROM histogram_norm WHERE product_id = 'CLOSEIN0_GEOMED'")
    exportable.commit()
    with pytest.raises(RuntimeError, match="no histogram_norm row"):
        FrameSequence.load(exportable)


def test_unnormalized_frame_outside_the_film_is_ignored(exportable):
    """A frame the camera rule drops anyway must not block the export."""
    exportable.execute("DELETE FROM histogram_norm WHERE product_id = 'APPWIDE0_GEOMED'")
    exportable.commit()
    assert set(FrameSequence.load(exportable)) == {
        "APPROACH_GEOMED",
        "CLOSEIN0_GEOMED",
        "DEPART00_GEOMED",
    }


# --------------------------------------------------------------------------
# the missing-data pedestal must not set the brightness (KI-25, KI-27)
# --------------------------------------------------------------------------


def _frame_with_pedestal(where) -> np.ndarray:
    """Sky, a bright disc, and a region built from data that never arrived."""
    a = np.full((1000, 1000), 2.0, dtype=np.float32)
    rr, cc = np.mgrid[0:1000, 0:1000]
    a[((rr - 500) ** 2 + (cc - 500) ** 2) < 120**2] = 900.0
    a[where] = -180.0
    return a


@pytest.mark.parametrize(
    ("name", "where", "sky_at"),
    [
        # KI-25: a full-width dropout band, and sky sampled well clear of it
        ("dropout band", (slice(700, 800), slice(None)), (100, 500)),
        # KI-27: the measured 3:5 read window, sky sampled inside it
        ("read-out editing", (slice(None), slice(781, None)), (150, 400)),
    ],
    ids=["dropout-band", "read-out-editing"],
)
def test_a_pedestal_region_does_not_relevel_the_rendered_frame(
    exportable, images_dir, tmp_path, name, where, sky_at
):
    """The sky must render near black, and the pedestal region exactly black.

    This is the claim the change is judged on, so it is asserted on the PNG
    rather than on the stored thresholds -- KI-10 and KI-22 both shipped because
    the intermediate data was verified and the rendered artifact was not.

    Before the pedestal floor, `p01` landed inside the absent region and the sky
    rendered at 40-243/255 across the whole frame. Measured on real frames in
    turns/12/artifact_catalog.md §5.
    """
    from voyager_flyby import stretch

    pid = "APPROACH_GEOMED"
    image = _frame_with_pedestal(where)
    with open(pickle_path(images_dir, pid), "wb") as f:
        pickle.dump(image, f, protocol=5)
    p01, p99 = stretch.percentile_thresholds(image)  # exactly what `normalize` stores
    exportable.execute(
        "UPDATE histogram_norm SET p01 = ?, p99 = ? WHERE product_id = ?", (p01, p99, pid)
    )
    exportable.commit()

    out_dir = run_export(
        "basic",
        annotate=False,  # grayscale pixel comparison below; annotation is orthogonal
        conn=exportable,
        images_dir=images_dir,
        output_root=tmp_path / "out",
        run_ffmpeg=False,
        limit=1,
    )
    a = np.asarray(Image.open(sorted((out_dir / "images").iterdir())[0]))

    off = (config.EXPORT_CANVAS_SIZE - config.EXPORT_SOURCE_SIZE) // 2  # source-centred paste
    sky = a[sky_at[0] + off, sky_at[1] + off]
    disc = a[500 + off, 500 + off]
    pedestal_rows, pedestal_cols = where
    region = a[off:-off, off:-off][pedestal_rows, pedestal_cols]

    assert sky <= 10, f"{name}: sky renders at {sky}/255, so the pedestal still set p01"
    assert region.max() == 0, f"{name}: the absent region renders up to {region.max()}, not black"
    assert disc == 255, f"{name}: the disc renders at {disc}, so the frame is not a black square"


# --------------------------------------------------------------------------
# red/green overlays: the frame before in red, this frame in green


def _patched(images_dir, pid, row, col):
    image = np.full((1000, 1000), 10.0, dtype=np.float32)
    image[row : row + 100, col : col + 100] = 90.0
    with open(pickle_path(images_dir, pid), "wb") as f:
        pickle.dump(image, f, protocol=5)


@pytest.fixture
def distinct_frames(exportable, images_dir):
    """The three film frames of `exportable`, each with a bright patch in its own place."""
    _patched(images_dir, "APPROACH_GEOMED", 300, 300)
    _patched(images_dir, "CLOSEIN0_GEOMED", 500, 500)
    _patched(images_dir, "DEPART00_GEOMED", 700, 700)
    return exportable


def _channels_match_the_frames(out_dir, index):
    """Below the caption, red is frame index-1's PNG and green is frame index's."""
    over = np.asarray(Image.open(out_dir / "overlay" / f"overlay_{index:05d}.jpg")).astype(int)
    before = np.asarray(Image.open(out_dir / "images" / f"image_{index - 1:05d}.png")).astype(int)
    this = np.asarray(Image.open(out_dir / "images" / f"image_{index:05d}.png")).astype(int)
    below = slice(400, None)
    assert np.abs(over[below, :, 0] - before[below]).mean() < 2.0
    assert np.abs(over[below, :, 1] - this[below]).mean() < 2.0
    assert over[below, :, 2].mean() < 1.0  # no blue, bar JPEG ringing at edges
    assert not np.array_equal(before[below], this[below])  # the test can tell them apart


def test_run_export_writes_a_red_green_overlay_for_each_frame_after_the_first(
    distinct_frames, images_dir, tmp_path
):
    out_dir = run_export(
        "basic",
        annotate=False,
        conn=distinct_frames,
        images_dir=images_dir,
        output_root=tmp_path / "output",
        run_ffmpeg=False,
    )
    names = sorted(p.name for p in (out_dir / "overlay").iterdir())
    assert names == ["overlay_00001.jpg", "overlay_00002.jpg"]
    _channels_match_the_frames(out_dir, 1)
    _channels_match_the_frames(out_dir, 2)


def test_run_export_without_overlay_writes_none(distinct_frames, images_dir, tmp_path):
    out_dir = run_export(
        "basic",
        conn=distinct_frames,
        images_dir=images_dir,
        output_root=tmp_path / "output",
        run_ffmpeg=False,
        overlay=False,
    )
    assert not (out_dir / "overlay").exists()


def test_a_resumed_export_rebuilds_a_missing_overlay_from_the_frame_before(
    distinct_frames, images_dir, tmp_path
):
    """The frame before was not rendered on resume, so it has to be placed again."""
    out_dir = run_export(
        "basic",
        annotate=False,
        conn=distinct_frames,
        images_dir=images_dir,
        output_root=tmp_path / "output",
        run_ffmpeg=False,
    )
    (out_dir / "overlay" / "overlay_00002.jpg").unlink()
    run_export(
        "basic",
        annotate=False,
        conn=distinct_frames,
        images_dir=images_dir,
        run_ffmpeg=False,
        resume=out_dir,
    )
    _channels_match_the_frames(out_dir, 2)
