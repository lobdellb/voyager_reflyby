"""Unit tests for `tone.py`: a grey dwell still's black/white points and curve (turn 46)."""

import itertools

import numpy as np
import pytest

from voyager_flyby import stretch, tone, triage

X = np.linspace(0.0, 1.0, 2001)


def frame(seed=0, size=200, lo=0, hi=1000):
    rng = np.random.default_rng(seed)
    return rng.integers(lo, hi, (size, size)).astype(np.float32)


def all_tones(black=0, white=1000):
    """Every curve at the ends and middle of each parameter's range."""
    for name, params in tone.CURVES.items():
        choices = [(p.lo, (p.lo + p.hi) / 2, p.hi) for p in params]
        for values in itertools.product(*choices):
            yield tone.Tone(
                name, black, white, {p.name: v for p, v in zip(params, values, strict=True)}
            )


def test_untuned_is_linear_between_the_films_own_points():
    img = frame()
    lo, hi = stretch.percentile_thresholds(img)
    want = np.rint(np.clip((img - lo) / (hi - lo), 0, 1) * 255).astype(np.uint8)
    assert np.array_equal(tone.render(img, tone.Tone()), want)


def test_a_degenerate_untuned_frame_renders_black():
    assert not tone.render(np.full((100, 100), 7.0, np.float32), tone.Tone()).any()


@pytest.mark.parametrize("curve", list(tone.CURVES))
def test_every_curve_is_linear_at_its_neutral_values(curve):
    img = frame()
    linear = tone.render(img, tone.Tone("linear", 100, 900))
    assert np.array_equal(tone.render(img, tone.neutral(curve, 100, 900)), linear)


def test_every_curve_rises_from_0_to_1_across_its_parameter_range():
    img = frame()
    cdf = tone._blend_cdf(tone.counted_values(img), 0.0, 1000.0)
    for t in all_tones():
        y = tone.curve(X, t, cdf)
        assert y[0] == pytest.approx(0.0, abs=1e-9) and y[-1] == pytest.approx(1.0), t
        assert np.all(np.diff(y) >= -1e-12), t


def test_power_and_s_curve_values():
    assert tone.curve(np.array([0.5]), tone.Tone("power", 0, 1, {"g": 2.0}))[0] == 0.25
    t = tone.Tone("s_curve", 0, 1, {"centre": 0.5, "strength": 8.0})
    y = tone.curve(X, t)
    assert y[1000] == pytest.approx(0.5)
    assert np.allclose(y + y[::-1], 1.0)  # symmetric about the centre


@pytest.mark.parametrize("centre", [0.25, 0.7])
def test_the_bump_puts_its_contrast_at_its_centre(centre):
    t = tone.Tone("bump", 0, 1, {"centre": centre, "width": 0.08, "amount": 4.0})
    slope = np.gradient(tone.curve(X, t), X)
    assert X[np.argmax(slope)] == pytest.approx(centre, abs=0.002)
    assert slope.min() > 0  # nothing is crushed flat


def test_hist_blend_at_one_equalises():
    rng = np.random.default_rng(3)
    img = rng.normal(400.0, 60.0, (600, 600)).astype(np.float32)  # continuous: no ties
    t = tone.Tone("hist_blend", 100, 700, {"amount": 1.0})
    out = tone.render(img, t)[tone.counted_mask(img)]
    bands = np.bincount(out // 16, minlength=16)
    assert bands.min() > 0.8 * bands.mean() and bands.max() < 1.2 * bands.mean()


def test_equal_dn_always_map_to_one_level_under_the_blend():
    img = frame(hi=30)  # integer data with many ties
    out = tone.render(img, tone.Tone("hist_blend", 0, 29, {"amount": 1.0}))
    for v in np.unique(img):
        assert np.unique(out[img == v]).size == 1


def test_missing_and_saturated_pixels_are_not_counted_and_clip():
    """Region R holds saturation in one frame and missing data in the other: the
    counted pixels are the same, so the blend and the histograms are too."""
    t = tone.Tone("hist_blend", 0, 1000, {"amount": 1.0})
    sat, gone = frame(), frame()
    sat[40:90, 40:90] = 32767.0
    gone[40:90, 40:90] = -300.0
    assert np.array_equal(tone.counted_values(sat), tone.counted_values(gone))
    hs, hg = tone.histograms(sat, t), tone.histograms(gone, t)
    assert hs["counts"] == hg["counts"] and hs["curve_y"] == hg["curve_y"]
    assert hs["after"] == hg["after"]
    assert (tone.render(sat, t)[40:90, 40:90] == 255).all()
    assert (tone.render(gone, t)[40:90, 40:90] == 0).all()


def test_the_histogram_axis_takes_in_both_points_and_integer_data_does_not_comb():
    img = frame(hi=28)  # every DN 0..27 present
    h = tone.histograms(img, tone.Tone("linear", -10, 60))
    edges = np.array(h["edges"])
    assert edges[0] < -10 and edges[-1] > 60
    assert np.allclose(np.diff(edges), 1.0) and (edges % 1 == 0.5).all()
    centres = (edges[:-1] + 0.5).astype(int)
    inside = (centres >= 0) & (centres <= 27)
    assert all(c > 0 for c in np.array(h["counts"])[inside])
    assert len(h["after"]) == 256 and sum(h["after"]) == tone.counted_mask(img).sum()


@pytest.mark.parametrize(
    "t, message",
    [
        (tone.Tone("sepia"), "unknown curve"),
        (tone.Tone("power"), "takes parameters"),
        (tone.Tone("power", params={"g": 1.0, "k": 2.0}), "takes parameters"),
        (tone.Tone("power", params={"g": 9.0}), "outside"),
        (tone.Tone("bump", params={"centre": 0.5, "width": 0.1, "amount": -1.0}), "outside"),
        (tone.Tone("linear", 5, None), "both black and white"),
        (tone.Tone("linear", 5.5, 9), "whole DN"),
        (tone.Tone("linear", 9, 9), "below white"),
    ],
)
def test_validate_refuses(t, message):
    with pytest.raises(ValueError, match=message):
        tone.validate(t)


@pytest.mark.parametrize(
    "d, message",
    [
        ({"curve": "linear", "black": 1.5, "white": 9}, "whole DN"),
        ({"black": 1, "white": 9}, "no curve"),
        ({"curve": "power", "params": {"g": "x"}}, "numbers"),
    ],
)
def test_from_json_refuses(d, message):
    with pytest.raises(ValueError, match=message):
        tone.from_json(d)


def test_json_round_trip_and_untuned_is_empty():
    t = tone.Tone("bump", -3, 400, {"centre": 0.2, "width": 0.1, "amount": 2.5})
    assert tone.from_json(tone.to_json(t)) == t
    assert tone.to_json(tone.Tone()) == {} and tone.from_json({}) == tone.Tone()


def test_slugs_are_stable_order_free_and_change_with_any_setting():
    a = tone.Tone("bump", 0, 10, {"centre": 0.5, "width": 0.1, "amount": 1.0})
    b = tone.Tone("bump", 0, 10, {"amount": 1.0, "width": 0.1, "centre": 0.5})
    assert tone.slug(tone.Tone()) == "default"
    assert tone.slug(a) == tone.slug(b) and tone.slug(a).startswith("bump-")
    others = [
        tone.Tone("bump", 1, 10, dict(a.params)),
        tone.Tone("bump", 0, 11, dict(a.params)),
        tone.Tone("bump", 0, 10, {**dict(a.params), "amount": 1.05}),
        tone.Tone("linear", 0, 10),
    ]
    assert len({tone.slug(t) for t in [a, *others]}) == 5


def test_tuning_file_round_trips_one_still_per_line(tmp_path):
    path = tmp_path / "tuning.json"
    t = tone.Tone("power", 0, 500, {"g": 0.8})
    tuning = tone.Tuning("desc", ["A", "B", "C"], {"B": t}, {"C": "a note"})
    tone.save_tuning(path, tuning)
    assert tone.load_tuning(path) == tuning
    assert sum('"product_id"' in line for line in path.read_text().splitlines()) == 3


@pytest.mark.parametrize(
    "stills, message",
    [
        ([{"product_id": "A"}, {"product_id": "A"}], "more than once"),
        ([{"product_id": "A", "stretch": "flat"}], "unknown keys"),
        ([{"product_id": "A", "curve": "power", "params": {"g": 99}}], "A: power g"),
        ([{"note": "no id"}], "no product_id"),
    ],
)
def test_load_tuning_refuses_a_bad_file(tmp_path, stills, message):
    import json

    path = tmp_path / "tuning.json"
    path.write_text(json.dumps({"stills": stills}))
    with pytest.raises(ValueError, match=message):
        tone.load_tuning(path)


def test_a_missing_tuning_file_is_an_empty_menu(tmp_path):
    t = tone.load_tuning(tmp_path / "nope.json")
    assert t.menu == [] and t.tones == {}


def test_checked_in_tuning_file_lists_38_dwell_candidates():
    t = tone.load_tuning()
    assert len(t.menu) == len(set(t.menu)) == 38
    assert set(t.menu) <= set(triage.dwell_ids())
