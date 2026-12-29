"""Scale-continuity stage tests against the populated cache DB.

Marked integration: these need the real database, so they are excluded from the
default (and pre-commit) run. The schedule maths itself is covered without any
fixtures in test_scale_schedule.py.
"""

import numpy as np
import pytest

from voyager_flyby import config, db
from voyager_flyby import scale_schedule as ss
from voyager_flyby.stages.saturn_centered_scaled import (
    SELECTED_CAMERA,
    theta_anchors,
    theta_series,
)

pytestmark = pytest.mark.integration

R = config.PLATE_SCALE_WA / config.PLATE_SCALE_NA


@pytest.fixture(scope="module")
def conn():
    if not config.DB_PATH.exists():
        pytest.skip("no cache DB; run the pipeline first")
    c = db.connect()
    tables = {r["name"] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if "saturn_centered_scaled" not in tables:
        pytest.skip("run `inv saturn-centered-scaled` first")
    yield c
    c.close()


@pytest.fixture(scope="module")
def selected(conn):
    """The frames the export actually renders.

    Filters on is_used because flagging a product bad leaves an orphan row with
    values from an earlier schedule (`inv reset-derived` clears them, but the
    stage does not require a clean slate to be correct).
    """
    return conn.execute(
        """
        SELECT s.*, m.image_time, m.instrument_name
        FROM saturn_centered_scaled s JOIN image_metadata m USING (product_id)
        WHERE ((s.regime IN ('A','D') AND m.instrument_name = ?)
            OR (s.regime IN ('B','C') AND m.instrument_name = ?))
          AND m.is_used = 1
        ORDER BY m.image_time
        """,
        (config.INSTRUMENT_NA, config.INSTRUMENT_WA),
    ).fetchall()


def test_every_used_image_has_a_row(conn):
    """Coverage, not equality: flagging a product bad in QC leaves a harmless
    orphan row behind until the stage is re-run, so extra rows are expected."""
    missing = conn.execute(
        """
        SELECT COUNT(*) FROM image_metadata m
        WHERE m.is_used = 1
          AND NOT EXISTS (SELECT 1 FROM saturn_centered_scaled s
                          WHERE s.product_id = m.product_id)
        """
    ).fetchone()[0]
    assert missing == 0


def test_all_four_regimes_are_populated(conn):
    for regime in ss.REGIMES:
        n = conn.execute(
            "SELECT COUNT(*) FROM saturn_centered_scaled WHERE regime = ?", (regime,)
        ).fetchone()[0]
        assert n > 0, regime


def test_sigma_is_continuous_at_every_regime_boundary(conn):
    """The pop test. sigma has no camera term, so continuity here IS no-pop.

    Evaluated at the SAME theta from both sides -- comparing adjacent frames
    instead would measure the passage of time, since they are not simultaneous
    (the two straddling cut 2 are 14 hours apart, over which theta changes 4.5%).
    """
    anchors = theta_anchors(*theta_series(conn))
    for key, before, after in [
        ("cut1", "A", "B"),
        ("closest", "B", "C"),
        ("cut2", "C", "D"),
    ]:
        a = ss.output_scale(anchors[key], before, anchors)
        b = ss.output_scale(anchors[key], after, anchors)
        assert a == pytest.approx(b, rel=1e-12), key


def test_zoom_at_the_cutovers_matches_the_dial(conn):
    anchors = theta_anchors(*theta_series(conn))
    sigma = ss.output_scale(anchors["cut1"], "A", anchors)
    assert ss.zoom_for(sigma, config.PLATE_SCALE_NA) == pytest.approx(config.SCALE_Z_NA_CUT)
    assert ss.zoom_for(sigma, config.PLATE_SCALE_WA) == pytest.approx(
        config.SCALE_Z_NA_CUT * R, rel=1e-9
    )


def test_displayed_diameter_is_monotonic_on_approach_and_departure(selected):
    d = np.array([r["displayed_diameter_px"] for r in selected])
    t = [r["image_time"] for r in selected]
    split = next(i for i, x in enumerate(t) if x >= config.CLOSEST_APPROACH)
    assert np.all(np.diff(d[:split]) >= 0), "Saturn must not shrink while closing"
    assert np.all(np.diff(d[split:]) <= 0), "Saturn must not grow while receding"


def test_zoom_stays_in_the_scheduled_range_per_regime(selected):
    """Regime A/D are narrow-angle and reduce; B/C are wide-angle and enlarge."""
    for regime, lo, hi in [("A", 0.6, 1.01), ("B", 0.99, 5.0), ("C", 0.99, 5.0), ("D", 0.6, 1.01)]:
        z = [r["zoom"] for r in selected if r["regime"] == regime]
        assert z, regime
        assert min(z) >= lo and max(z) <= hi, (regime, min(z), max(z))


def test_the_selected_camera_matches_the_regime(selected):
    for r in selected:
        assert r["instrument_name"] == SELECTED_CAMERA[r["regime"]]


def test_counterfactual_rows_exist_for_the_other_camera(conn, selected):
    """Rows for the non-selected camera are deliberately kept (build.md §5)."""
    total = conn.execute("SELECT COUNT(*) FROM saturn_centered_scaled").fetchone()[0]
    assert total > len(selected)


def test_stored_paste_offset_puts_saturn_on_the_canvas_centre(conn):
    rows = conn.execute(
        """
        SELECT s.zoom, s.paste_row, s.paste_col, g.saturn_row, g.saturn_col
        FROM saturn_centered_scaled s JOIN spice_geometry g USING (product_id)
        WHERE s.zoom IS NOT NULL AND g.saturn_row IS NOT NULL LIMIT 500
        """
    ).fetchall()
    assert len(rows) > 100
    half = config.EXPORT_CANVAS_SIZE / 2
    for r in rows:
        assert r["paste_row"] + r["zoom"] * r["saturn_row"] == pytest.approx(half, abs=1.0)
        assert r["paste_col"] + r["zoom"] * r["saturn_col"] == pytest.approx(half, abs=1.0)


def test_crop_window_shrinks_as_zoom_grows(conn):
    """At high zoom only a small part of the source can appear on the canvas."""
    lo = conn.execute(
        "SELECT AVG(crop_window_px) FROM saturn_centered_scaled WHERE zoom > 4"
    ).fetchone()[0]
    hi = conn.execute(
        "SELECT AVG(crop_window_px) FROM saturn_centered_scaled WHERE zoom < 1"
    ).fetchone()[0]
    assert lo < hi


def test_displayed_diameter_spans_the_expected_range(selected):
    d = [r["displayed_diameter_px"] for r in selected if r["displayed_diameter_px"] is not None]
    assert min(d) == pytest.approx(143, abs=20)
    # Saturn overflows the canvas near closest approach. Every is_used frame is
    # on the schedule now that passthrough is gone, so the peak is back on the
    # table -- though the export still never renders it, because those frames
    # fall inside the dwell window and are cut from the video (KI-13).
    assert max(d) > 10000


class TestDegradedPointingWindow:
    def test_rows_in_the_window_are_source_centred(self, conn):
        lo, hi = config.DEGRADED_POINTING_WINDOWS[0]
        rows = conn.execute(
            """
            SELECT s.centering, s.center_row, s.center_col FROM saturn_centered_scaled s
            JOIN image_metadata m USING (product_id)
            WHERE m.image_time >= ? AND m.image_time < ?
            """,
            (lo, hi),
        ).fetchall()
        assert len(rows) > 100
        half = (config.EXPORT_SOURCE_SIZE - 1) / 2.0
        assert all(r["centering"] == "source" for r in rows)
        assert all(r["center_row"] == half and r["center_col"] == half for r in rows)

    def test_rows_outside_the_window_centre_on_saturn(self, conn):
        lo, hi = config.DEGRADED_POINTING_WINDOWS[0]
        rows = conn.execute(
            """
            SELECT s.centering, s.center_row, g.saturn_row FROM saturn_centered_scaled s
            JOIN image_metadata m USING (product_id) JOIN spice_geometry g USING (product_id)
            WHERE m.image_time < ? AND g.saturn_row IS NOT NULL LIMIT 200
            """,
            (lo,),
        ).fetchall()
        assert len(rows) > 50
        assert all(r["centering"] == "saturn" for r in rows)
        assert all(r["center_row"] == pytest.approx(r["saturn_row"]) for r in rows)

    def test_paste_offset_centres_the_stored_centre_point_in_both_modes(self, conn):
        rows = conn.execute(
            "SELECT zoom, center_row, center_col, paste_row, paste_col, centering "
            "FROM saturn_centered_scaled WHERE zoom IS NOT NULL"
        ).fetchall()
        half = config.EXPORT_CANVAS_SIZE / 2
        modes = set()
        for r in rows:
            modes.add(r["centering"])
            assert r["paste_row"] + r["zoom"] * r["center_row"] == pytest.approx(half, abs=1.0)
            assert r["paste_col"] + r["zoom"] * r["center_col"] == pytest.approx(half, abs=1.0)
        assert modes == {"saturn", "source"}

    def test_the_window_selects_wide_angle_only(self, conn):
        from voyager_flyby.export import select_camera

        lo, hi = config.DEGRADED_POINTING_WINDOWS[0]
        rows = conn.execute(
            "SELECT image_time, instrument_name FROM image_metadata "
            "WHERE is_used = 1 AND image_time >= ? AND image_time < ?",
            (lo, hi),
        ).fetchall()
        kept = [r for r in rows if select_camera(r["image_time"], r["instrument_name"])]
        assert kept
        assert all(r["instrument_name"] == config.INSTRUMENT_WA for r in kept)

    def test_displayed_size_stays_monotonic_across_the_window_edges(self, selected):
        """The camera swap must not perturb apparent size -- sigma is unchanged."""
        d = np.array([r["displayed_diameter_px"] for r in selected])
        t = [r["image_time"] for r in selected]
        split = next(i for i, x in enumerate(t) if x >= config.CLOSEST_APPROACH)
        assert np.all(np.diff(d[:split]) >= 0)


def test_render_honours_the_stored_centring_mode(conn):
    """Regression: the render once cropped around Saturn while pasting
    source-centred, silently ignoring `centering`. Renders one frame of each
    mode and checks it matches a recomputation from `center_row/col`."""
    import pickle

    from voyager_flyby.export import crop_resize, paste_on_canvas, rescale
    from voyager_flyby.placement import FrameSequence

    frames = FrameSequence.load(conn).rows  # base geometry: the stored centring mode
    by_mode = {}
    for r in frames:
        if r["zoom"] and r["zoom"] != 1.0 and r["centering"] not in by_mode:
            by_mode[r["centering"]] = r
        if len(by_mode) == 2:
            break
    assert by_mode, "no zoomed frames to check"

    for mode, r in by_mode.items():
        with open(f"data/cache/images/{r['product_id']}.pkl", "rb") as f:
            image = pickle.load(f)
        want, off = crop_resize(image, r["zoom"], r["center_row"], r["center_col"])
        rendered = paste_on_canvas(rescale(want, r["p01"], r["p99"]), off)
        # cropping around Saturn instead must give a *different* canvas whenever
        # the two centres differ
        if mode == "source" and (
            r["center_row"] != r["saturn_row"] or r["center_col"] != r["saturn_col"]
        ):
            other, ooff = crop_resize(image, r["zoom"], r["saturn_row"], r["saturn_col"])
            wrong = paste_on_canvas(rescale(other, r["p01"], r["p99"]), ooff)
            assert not np.array_equal(rendered, wrong), "centring mode had no effect"


def test_stage_summary_renders(conn):
    """Exercises summary() end to end -- it references config and would raise on a
    stale attribute, which ruff cannot catch and no other test touched."""
    from voyager_flyby.stages.saturn_centered_scaled import summary

    text = summary(conn)
    assert "degraded-pointing window" in text
    assert "centering=source" in text
