"""Unit tests for the filter-comparison diagnostic (turn 24).

Per CLAUDE.md's "test the path, not just the data": render_pane and
compose_grid are checked against real pixels, not only against return shapes.
"""

from datetime import UTC, datetime

import numpy as np
from PIL import Image

from voyager_flyby import export
from voyager_flyby import filter_compare as fc


class _Row(dict):
    """Stands in for a sqlite3.Row (which supports .keys() and ['x'])."""

    def keys(self):
        return dict.keys(self)


def _t(hour, minute=0):
    return datetime(1980, 11, 1, hour, minute, tzinfo=UTC)


# --------------------------------------------------------------------------
# nearest()
# --------------------------------------------------------------------------


def _rows_at(*hours):
    rows = [_Row(image_time=_t(h), label=h) for h in hours]
    return rows, [r["image_time"] for r in rows]


def test_nearest_picks_the_closer_of_two_bracketing_times():
    rows, times = _rows_at(0, 10)
    assert fc.nearest(rows, times, _t(3))["label"] == 0
    assert fc.nearest(rows, times, _t(8))["label"] == 10


def test_nearest_ties_break_toward_the_earlier_row():
    rows, times = _rows_at(0, 10)
    assert fc.nearest(rows, times, _t(5))["label"] == 0


def test_nearest_clamps_before_and_after_the_range():
    rows, times = _rows_at(5, 10, 15)
    assert fc.nearest(rows, times, _t(0))["label"] == 5
    assert fc.nearest(rows, times, _t(23))["label"] == 15


def test_nearest_returns_none_for_an_empty_filter():
    assert fc.nearest([], [], _t(0)) is None


def test_nearest_has_no_staleness_cutoff():
    """brief.md Q3: a row a full year away is still preferred over nothing."""
    rows, times = _rows_at(0)
    far = datetime(1981, 11, 1, tzinfo=UTC)
    assert fc.nearest(rows, times, far)["label"] == 0


# --------------------------------------------------------------------------
# placement fallback
# --------------------------------------------------------------------------


def test_placement_uses_saturn_centered_scaled_when_present():
    row = _Row(zoom=2.0, rotation_deg=15.0, center_row=123.0, center_col=456.0)
    p = fc._placement(row)
    assert p == (2.0, 15.0, 123.0, 456.0)


def test_placement_falls_back_to_source_centered():
    row = _Row(zoom=None, center_row=None)
    assert fc._placement(row) == export.place_basic(row)


def test_placement_falls_back_when_columns_are_entirely_absent():
    row = _Row(p01=0.0)  # a candidate_frames row always has p01; no geometry
    assert fc._placement(row) == export.place_basic(row)


# --------------------------------------------------------------------------
# render_pane -- must be the same pixels export itself would produce
# --------------------------------------------------------------------------


def test_render_pane_matches_saturn_stabilized_pixel_for_pixel():
    image = np.full((1000, 1000), 10.0, dtype=np.float32)
    image[400, 400] = 500.0
    row = _Row(
        zoom=1.5,
        rotation_deg=20.0,
        center_row=400.0,
        center_col=400.0,
        p01=10.0,
        p99=500.0,
    )
    got = np.asarray(fc.render_pane(image, row, pane_px=64))
    expected_v = export.place_on_canvas(image, 1.5, 20.0, 400.0, 400.0, canvas=64, fill=10.0)
    expected = np.asarray(
        Image.fromarray(export.rescale(expected_v, 10.0, 500.0), "L").convert("RGB")
    )
    assert np.array_equal(got, expected)


def test_render_pane_falls_back_to_source_centered_without_geometry():
    image = np.full((1000, 1000), 10.0, dtype=np.float32)
    row = _Row(zoom=None, center_row=None, p01=10.0, p99=110.0)
    got = np.asarray(fc.render_pane(image, row, pane_px=32))
    assert got.shape == (32, 32, 3)
    # source-centered at zoom 1 on a constant frame -> uniform mid-value pane
    assert got.min() == got.max()


# --------------------------------------------------------------------------
# compose_grid
# --------------------------------------------------------------------------


def _solid_pane(value, pane_px=20):
    return Image.new("RGB", (pane_px, pane_px), value)


def test_compose_grid_places_each_filter_in_its_fixed_slot():
    pane_px = 20
    colors = {
        "VIOLET": (255, 0, 0),
        "BLUE": (0, 255, 0),
        "GREEN": (0, 0, 255),
        "CLEAR": (255, 255, 0),
        "ORANGE": (255, 0, 255),
        "UV": (0, 255, 255),
    }
    panes = {
        name: (_solid_pane(color, pane_px), _Row(image_time=_t(0), centering="saturn"))
        for name, color in colors.items()
    }
    sheet = fc.compose_grid(panes, pane_px, _t(0))
    arr = np.asarray(sheet)
    for name, gr, gc in fc.GRID:
        x = gc * pane_px + pane_px // 2
        y = fc.HEADER_PX + gr * (pane_px + fc.CAPTION_PX) + pane_px // 2
        assert tuple(arr[y, x]) == colors[name], f"{name} not at its expected slot"


def test_compose_grid_labels_a_missing_frame_instead_of_hiding_it():
    pane_px = 20
    panes = {
        name: (_solid_pane((10, 10, 10), pane_px), _Row(image_time=_t(0), centering="saturn"))
        for name, _gr, _gc in fc.GRID
    }
    panes["UV"] = (Image.new("RGB", (pane_px, pane_px), "#000"), None)
    sheet = fc.compose_grid(panes, pane_px, _t(0))
    # No crash, and the pane for the missing filter renders as configured
    # (black) rather than raising or being skipped.
    arr = np.asarray(sheet)
    x = 2 * pane_px + pane_px // 2  # UV's column (grid col 2)
    y = fc.HEADER_PX + (pane_px + fc.CAPTION_PX) + pane_px // 2  # UV's row (grid row 1)
    assert tuple(arr[y, x]) == (0, 0, 0)


# --------------------------------------------------------------------------
# mission_instants
# --------------------------------------------------------------------------


def test_mission_instants_spans_min_to_max_at_the_given_step(conn):
    conn.execute(
        "CREATE TABLE image_metadata (product_id TEXT, image_time TIMESTAMP, "
        "filter_name TEXT, is_used INTEGER)"
    )
    conn.execute("INSERT INTO image_metadata VALUES ('A', ?, 'BLUE', 1)", (_t(0),))
    conn.execute("INSERT INTO image_metadata VALUES ('B', ?, 'BLUE', 1)", (_t(20),))
    conn.commit()
    instants = fc.mission_instants(conn, ["BLUE"], step_hours=8.0)
    assert instants[0] == _t(0)
    assert all(
        (instants[i + 1] - instants[i]).total_seconds() == 8 * 3600
        for i in range(len(instants) - 1)
    )
    assert instants[-1] <= _t(20)


def test_mission_instants_empty_when_no_candidate_rows(conn):
    conn.execute(
        "CREATE TABLE image_metadata (product_id TEXT, image_time TIMESTAMP, "
        "filter_name TEXT, is_used INTEGER)"
    )
    conn.commit()
    assert fc.mission_instants(conn, ["BLUE"], step_hours=8.0) == []
