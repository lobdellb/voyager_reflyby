"""The colour film's rules (`colour`, `export_colour`), on synthetic data.

Whether the whole film reproduces the turn 41 prototype's frames is checked
against those frames when the film is rendered (turns/42/results.md), not here.
"""

from datetime import UTC, datetime, timedelta

import cv2
import numpy as np
import pandas as pd
import pytest

from voyager_flyby import colour, config
from voyager_flyby.export_colour import decimate_range, dwell_index

WA, NA = config.INSTRUMENT_WA, config.INSTRUMENT_NA
T0 = datetime(1980, 10, 1, tzinfo=UTC)


def _disc(size, centre, radius):
    m = np.zeros((size, size), np.float32)
    cv2.circle(m, centre, radius, 1.0, -1)
    return m


def _scene(size=200):
    rr, cc = np.mgrid[0:size, 0:size].astype(np.float32)
    return 100 + 0.5 * rr + 30 * np.sin(cc / 7) * np.cos(rr / 11)


# --------------------------------------------------------------------------
# refill
# --------------------------------------------------------------------------


def test_refill_rebuilds_a_patched_channel_from_a_clean_one():
    a = _scene()
    b = 2 * a + 5  # the other filter: the same scene, another brightness
    # the archive repaints a little less than the mask's disc covers (KI-18)
    painted = np.where(_disc(200, (100, 100), 4) > 0, 50.0, a)
    hole = _disc(200, (100, 100), 6)
    out = colour.refill({"A": painted, "B": b}, {"A": hole, "B": np.zeros_like(hole)}, radius=6)
    inside = hole > 0
    err = np.abs(out["A"][inside] - a[inside]).max()
    assert err < 5.0, "rebuilt from B (the scene spans ~200 DN; the repaint was ~75 off)"
    far = cv2.dilate(hole, np.ones((15, 15), np.uint8)) == 0
    assert np.array_equal(out["A"][far], painted[far]), "untouched away from the patch"
    assert out["B"] is b, "a channel with no patch is returned as it was"


def test_refill_keeps_the_archive_data_where_every_channel_is_patched():
    a = _scene()
    paint = _disc(200, (100, 100), 4) > 0
    painted_a = np.where(paint, 50.0, a)
    painted_b = np.where(paint, 2 * 50.0 + 5, 2 * a + 5)  # repainted the same way
    hole = _disc(200, (100, 100), 6)
    out = colour.refill({"A": painted_a, "B": painted_b}, {"A": hole, "B": hole}, radius=6)
    # no channel has the real scene there, so none is invented: the result
    # follows the archive's repaint, not the true values
    assert (np.abs(out["A"][paint] - 50.0) < np.abs(out["A"][paint] - a[paint])).all()


# --------------------------------------------------------------------------
# groups
# --------------------------------------------------------------------------


def _frames(*rows):
    return colour.frame_table(
        [
            dict(
                product_id=pid,
                filter_name=f,
                instrument_name=inst,
                image_time=T0 + timedelta(minutes=m),
            )
            for pid, f, inst, m in rows
        ]
    )


def test_green_anchors_and_takes_the_nearest_of_each_filter_from_its_camera():
    d = _frames(
        ("G1", "GREEN", NA, 0),
        ("O1", "ORANGE", NA, 3),
        ("B1", "BLUE", NA, 5),
        ("B2", "BLUE", NA, 2),  # nearer: chosen first
        ("BW", "BLUE", WA, 1),  # the other camera: never
        ("V1", "VIOLET", NA, 30),  # beyond COLOUR_MAX_DT_S
    )
    (g,) = colour.plan_groups(d)
    assert [r.product_id for r in g["GREEN"]] == ["G1"]
    assert [r.product_id for r in g["BLUE"]] == ["B2", "B1"]
    assert [r.product_id for r in g["ORANGE"]] == ["O1"]
    assert g["VIOLET"] == []
    assert colour.anchor_of(g).product_id == "G1"


def test_orange_anchors_only_where_there_is_no_green_nearby():
    d = _frames(
        ("O1", "ORANGE", WA, 0),  # a B-V-O cycle: no GREEN within reach
        ("V1", "VIOLET", WA, 4),
        ("G2", "GREEN", WA, 300),
        ("O2", "ORANGE", WA, 302),  # GREEN 2 min away: not an anchor
        ("B2", "BLUE", WA, 301),
        ("G3", "GREEN", WA, 600),  # no BLUE or VIOLET: no group
    )
    groups = colour.plan_groups(d)
    assert [colour.anchor_of(g).product_id for g in groups] == ["O1", "G2"]


# --------------------------------------------------------------------------
# CLEAR fill
# --------------------------------------------------------------------------


def _times(minutes):
    return [T0 + timedelta(minutes=m) for m in minutes]


def test_clear_fill_fills_only_real_gaps_at_the_colour_pace():
    # colour every 30 min, a 70 min step (not a gap: under 2.5 x 30), then a 6 h gap
    steps = [*range(0, 300, 30), 340, *range(370, 600, 30), *range(960, 1300, 30)]
    col = pd.DataFrame({"t": pd.to_datetime(_times(steps)), "anchor": [f"C{i}" for i in steps]})
    clear = pd.DataFrame(
        {
            "product_id": [f"K{m}" for m in range(0, 1300, 10)],
            "t": pd.to_datetime(_times(range(0, 1300, 10))),
        }
    )
    plan = colour.plan_clear_fill(col, clear)
    t0, t1 = T0 + timedelta(minutes=580), T0 + timedelta(minutes=960)  # the 6 h gap
    assert len(plan) > 0
    assert all(t0 + timedelta(minutes=15) < t < t1 - timedelta(minutes=15) for t in plan.t)
    gaps = np.diff(plan.t.values).astype("timedelta64[m]").astype(float)
    assert (gaps >= 0.95 * 30).all(), "thinned to the usual spacing"
    assert set(plan.before) == {col.index[col.t == pd.Timestamp(t0)][0]}


def test_clear_candidates_are_the_films_short_clear_frames():
    meta = pd.DataFrame(
        {
            "product_id": ["A", "B", "C", "D"],
            "filter_name": ["CLEAR", "CLEAR", "GREEN", "CLEAR"],
            "exposure_duration": [2.88, 15.36, 2.88, 2.88],
            "t": pd.to_datetime(_times([3, 2, 1, 0])),
        }
    )
    got = colour.clear_candidates(meta, film={"A", "B", "C"})
    assert list(got.product_id) == ["A"]  # B too long, C not CLEAR, D not in the film


def test_a_clipped_crescent_lands_at_top_and_the_dark_end_does_not_move():
    lin = np.linspace(0, 1000, 10_000, dtype=np.float32).reshape(100, 100)
    lin[:10] = 1000.0  # a 10% plateau at the clip level
    subj = np.ones_like(lin, bool)
    valid = np.ones_like(lin, bool)
    white = 10_000.0
    g, clipped, c = colour.clear_tone(lin, valid, subj, white)
    assert clipped and c == pytest.approx(1000.0)
    assert (g[:10] == int(config.CLEAR_FILL_TOP * 255)).all()
    plain = np.clip((lin - 0.01 * white) / (0.99 * white), 0, 1) ** config.COLOUR_GAMMA
    dark = lin < config.CLEAR_FILL_KNEE * c
    assert np.array_equal(g[dark], (plain[dark] * 255).astype(np.uint8))


def test_an_unclipped_frame_is_not_lifted():
    lin = (1000 * np.linspace(0, 1, 10_000) ** 2).astype(np.float32).reshape(100, 100)
    _, clipped, _ = colour.clear_tone(lin, np.ones_like(lin, bool), np.ones_like(lin, bool), 1000.0)
    assert not clipped


# --------------------------------------------------------------------------
# tone, padding, the dwell splice
# --------------------------------------------------------------------------


def test_saturation_leaves_grey_grey_and_one_is_the_identity():
    rng = np.random.default_rng(1)
    r, g, b = (rng.uniform(0, 1000, (50, 50)).astype(np.float32) for _ in range(3))
    valid = np.ones((50, 50), bool)
    sky = np.zeros_like(valid)
    grey = colour.to_rgb(r, r, r, valid, sky, 2.5)
    assert np.array_equal(grey[..., 0], grey[..., 1]) and np.array_equal(grey[..., 1], grey[..., 2])
    a = colour.to_rgb(r, g, b, valid, sky, 1.0)
    lin = np.stack([r, g, b], axis=-1)  # no sky: black is 0
    white = np.percentile(lin.max(axis=-1), config.COLOUR_WHITE_PERCENTILE)
    v = np.clip((lin - 0.01 * white) / (0.99 * white), 0, 1) ** config.COLOUR_GAMMA
    assert np.array_equal(a, (v * 255).astype(np.uint8)), "1.0: no saturation step at all"
    spread = lambda x: x.astype(int).max(-1) - x.astype(int).min(-1)  # noqa: E731
    assert spread(colour.to_rgb(r, g, b, valid, sky, 2.5)).mean() > spread(a).mean()


def test_edge_zeros_are_padding_but_dark_sky_is_not():
    img = np.ones((20, 20), np.float32)
    img[:, :3] = 0  # padding from the left edge
    img[8:12, 8:12] = 0  # a dark patch inside the frame
    z = colour.edge_zeros(img)
    assert z[:, :3].all()
    assert not z[8:12, 8:12].any()


def test_the_dwell_stills_go_where_the_film_skips_the_dwell_window():
    before = config.DWELL_WINDOW_START - timedelta(hours=1)
    after = config.DWELL_WINDOW_END + timedelta(hours=1)
    assert dwell_index([before, before, after, after]) == 2
    assert dwell_index([before, before]) is None, "a render that stops before the window"
    assert dwell_index([after]) is None


def test_pixel_sizes_follow_the_canvas(monkeypatch):
    monkeypatch.setattr(config, "COLOUR_CANVAS_PX", 2000)
    assert colour.px(7) == 14 and colour.scale() == 2.0


# --------------------------------------------------------------------------
# turn 43: caption telemetry, departure decimation
# --------------------------------------------------------------------------


def test_caption_text_fields_and_formats():
    t = datetime(1980, 9, 1, 0, 3, tzinfo=UTC)
    text = colour.caption_text(t, 96_578_400, 15.22523, "span  3 min")
    assert text == "09/01/1980 12:03 AM   span  3 min   15.225 km/s    96,578 thousand km"


def test_caption_text_is_the_same_length_whatever_the_values():
    early = colour.caption_text(datetime(1980, 9, 1, 0, 3, tzinfo=UTC), 184_030, 25.308)
    late = colour.caption_text(
        datetime(1980, 12, 15, 22, 24, tzinfo=UTC), 107_719_009, 15.166, "span 19 min"
    )
    dwell = colour.caption_text(T0, 1_000_000, 20.0, "dwell still")
    assert len(early) == len(late) == len(dwell)
    assert late.index("km/s") == early.index("km/s") and late.index("thou") == early.index("thou")


def test_caption_labels_do_not_move_when_the_numbers_change():
    """Rendered, not just counted: the pixels of the fixed labels are identical."""
    a, b = np.zeros((1000, 1000, 3), np.uint8), np.zeros((1000, 1000, 3), np.uint8)
    colour.caption(a, colour.caption_text(T0, 184_030, 25.308, "span  3 min"))
    colour.caption(
        b, colour.caption_text(T0 + timedelta(hours=13), 107_719_009, 15.111, "span 19 min")
    )
    text = colour.caption_text(T0, 184_030, 25.308, "span  3 min")
    x0, pitch = colour.px(10), colour.px(12)
    for label in ("km/s", "thousand km"):
        i = text.index(label)
        cols = slice(x0 + i * pitch, x0 + (i + len(label)) * pitch)
        assert np.array_equal(a[-40:, cols], b[-40:, cols]), label


def test_caption_comma_descends_below_the_baseline_unlike_a_period():
    """The thousands separator must not read as a decimal point."""
    comma, period = np.zeros((1000, 1000, 3), np.uint8), np.zeros((1000, 1000, 3), np.uint8)
    colour.caption(comma, "1,0")
    colour.caption(period, "1.0")
    baseline = 1000 - colour.px(14)
    cell = slice(colour.px(10) + colour.px(12), colour.px(10) + 2 * colour.px(12))
    below = slice(baseline + colour.px(2), baseline + colour.px(6))
    assert comma[below, cell].any(), "comma has a tail below the baseline"
    assert not period[below, cell].any(), "period sits on the baseline"


def _named(n, kind="colour"):
    return (f"{n:%Y%m%d_%H%M%S}_Cfake", kind, None)


def test_decimate_range_drops_every_other_frame_inside_the_window_only():
    start = datetime(1980, 11, 26, tzinfo=UTC)
    end = datetime(1980, 12, 15, tzinfo=UTC)
    before = [_named(start - timedelta(hours=i)) for i in (2, 1)]
    inside = [_named(start + timedelta(hours=i)) for i in range(6)]
    after = [_named(end + timedelta(hours=i)) for i in (1, 2)]
    items = before + inside + after
    kept = decimate_range(items, start, end)
    assert kept == before + inside[0::2] + after, "only the in-window frames are thinned"
    assert len(kept) == len(before) + 3 + len(after)


def test_decimate_range_window_is_half_open():
    start = datetime(1980, 11, 26, tzinfo=UTC)
    end = datetime(1980, 12, 15, tzinfo=UTC)
    items = [_named(start), _named(end)]
    assert decimate_range(items, start, end) == items, "end is excluded, so neither is dropped"
