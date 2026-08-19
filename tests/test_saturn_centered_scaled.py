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
    """The frames the export actually renders: regime's camera only, time-ordered."""
    return conn.execute(
        """
        SELECT s.*, m.image_time, m.instrument_name
        FROM saturn_centered_scaled s JOIN image_metadata m USING (product_id)
        WHERE (s.regime IN ('A','D') AND m.instrument_name = ?)
           OR (s.regime IN ('B','C') AND m.instrument_name = ?)
        ORDER BY m.image_time
        """,
        (config.INSTRUMENT_NA, config.INSTRUMENT_WA),
    ).fetchall()


def test_every_used_image_has_a_row(conn):
    used = conn.execute("SELECT COUNT(*) FROM image_metadata WHERE is_used = 1").fetchone()[0]
    rows = conn.execute("SELECT COUNT(*) FROM saturn_centered_scaled").fetchone()[0]
    assert rows == used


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
    d = [r["displayed_diameter_px"] for r in selected]
    assert min(d) == pytest.approx(143, abs=20)
    assert max(d) > 10000  # Saturn overflows the canvas near closest approach
