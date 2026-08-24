"""Unit tests for the bad-image triage renderer.

The stretches are pure numpy, so they test against synthetic frames with known
answers -- no fixtures, no cache, no DB.
"""

import numpy as np
import pytest

from voyager_flyby import triage


def _frame(fill=0.0):
    return np.full((1000, 1000), fill, dtype=np.float32)


# --------------------------------------------------------------------------
# stretches
# --------------------------------------------------------------------------


def test_pipeline_stretch_maps_percentiles_to_full_range():
    a = _frame()
    a[:] = np.linspace(0, 1000, 1000, dtype=np.float32)[None, :]
    v = triage.stretch_pipeline(a)
    assert v.dtype == np.uint8
    assert v.min() == 0 and v.max() == 255


def test_a_constant_frame_stretches_to_black_not_nan():
    """Degenerate thresholds must not divide by zero -- the export hits this too."""
    for fn in (
        triage.stretch_pipeline,
        triage.stretch_wide,
        triage.stretch_asinh,
        triage.stretch_flat,
        triage.stretch_equalize,
    ):
        v = fn(_frame(7.0))
        assert v.dtype == np.uint8
        assert np.isfinite(v).all()
        assert v.max() == 0, fn.__name__


def test_wide_stretch_rescues_a_subject_smaller_than_one_percent_of_the_frame():
    """The KI-12 failure: p99 lands on empty sky, so the background is stretched
    to full range and the subject clips. p99.9 lands on the subject instead."""
    rng = np.random.default_rng(7)
    a = rng.normal(10, 1, (1000, 1000)).astype(np.float32)
    a[480:540, 480:540] = 60.0  # 0.36% of the ROI -- below p99, above p99.9
    sky = (400, 300)
    pipeline_sky = int(triage.stretch_pipeline(a)[sky])
    wide_sky = int(triage.stretch_wide(a)[sky])
    assert pipeline_sky > 50  # empty sky lifted well off black
    assert wide_sky < pipeline_sky / 3  # and pushed back down where it belongs
    assert triage.stretch_wide(a)[500, 500] == 255  # subject still bright


def test_flat_field_stretch_removes_a_gradient():
    grad = np.linspace(0, 4000, 1000, dtype=np.float32)
    a = grad[:, None] + np.zeros((1, 1000), np.float32)
    a[480:520, 480:520] += 300.0
    v = triage.stretch_flat(a)
    # the injected square must stand out from its immediate surroundings
    assert int(v[500, 500]) > int(v[500, 300]) + 40


def test_equalize_spreads_a_compressed_histogram():
    rng = np.random.default_rng(0)
    a = (rng.normal(100, 0.5, (1000, 1000))).astype(np.float32)
    v = triage.stretch_equalize(a)
    assert v.max() - v.min() > 200


# --------------------------------------------------------------------------
# statistics
# --------------------------------------------------------------------------


def test_boxblur_of_a_constant_is_that_constant():
    out = triage._boxblur(_frame(5.0), 51)
    assert np.allclose(out, 5.0, atol=1e-4)


def test_boxblur_preserves_shape_and_smooths_an_impulse():
    a = _frame()
    a[500, 500] = 1000.0
    out = triage._boxblur(a, 11)
    assert out.shape == a.shape
    assert out[500, 500] == pytest.approx(1000.0 / 121, rel=1e-3)


def test_noise_and_snr_separate_a_flat_frame_from_a_structured_one():
    rng = np.random.default_rng(1)
    noise_only = rng.normal(0, 5, (1000, 1000)).astype(np.float32)
    structured = noise_only + 400.0 * np.sin(np.linspace(0, 6, 1000, dtype=np.float32)[:, None])
    assert triage.frame_stats(noise_only).snr < triage.frame_stats(structured).snr


def test_rowstep_detects_a_hard_horizontal_band():
    rng = np.random.default_rng(2)
    a = rng.normal(100, 3, (1000, 1000)).astype(np.float32)
    clean = triage.frame_stats(a).rowstep
    a[:300, :] += 900.0
    assert triage.frame_stats(a).rowstep > clean


def test_rowstep_grows_with_the_size_of_the_band():
    """Guards the normalization: an earlier version divided by the profile's
    standard deviation, which the band inflates too, so a worse defect scored
    lower."""
    rng = np.random.default_rng(8)
    base = rng.normal(100, 3, (1000, 1000)).astype(np.float32)
    scores = []
    for jump in (50.0, 300.0, 900.0):
        a = base.copy()
        a[:300, :] += jump
        scores.append(triage.frame_stats(a).rowstep)
    assert scores == sorted(scores), scores


def test_band_metric_fires_on_a_full_width_step_but_not_on_a_limb():
    """The distinction the mean-profile step could not make: a dropped scan line
    moves every column at once, Saturn's limb moves only the ones it crosses."""
    rng = np.random.default_rng(9)
    base = rng.normal(100, 3, (1000, 1000)).astype(np.float32)

    banded = base.copy()
    banded[500:, :] += 200.0  # every column jumps at row 500

    limb = base.copy()
    rr, cc = np.mgrid[0:1000, 0:1000]
    limb[(rr - 500) ** 2 + (cc - 500) ** 2 < 200**2] += 200.0  # a disc, not a band

    assert triage.frame_stats(banded).band > 10
    assert triage.frame_stats(limb).band < 10


def test_band_metric_ignores_the_frames_own_border():
    """Measured on the interior: GEOMED's curved black border also crosses every
    column, and including it fired the metric on healthy frames."""
    rng = np.random.default_rng(10)
    a = rng.normal(100, 3, (1000, 1000)).astype(np.float32)
    a[:60, :] = -300.0  # a border-like dark band outside the interior window
    a[:, :60] = -300.0
    assert triage.frame_stats(a).band < 10


# --------------------------------------------------------------------------
# classification
# --------------------------------------------------------------------------


def test_known_bad_pointing_wins_over_every_measurement():
    pid = next(iter(triage.KNOWN_BAD_POINTING))
    rng = np.random.default_rng(3)
    healthy = rng.normal(500, 100, (1000, 1000)).astype(np.float32)
    assert triage.classify(pid, triage.frame_stats(healthy)) == "pointing"


def test_a_featureless_frame_classifies_as_blank():
    rng = np.random.default_rng(4)
    a = rng.normal(0, 2, (1000, 1000)).astype(np.float32)
    assert triage.classify("X_GEOMED", triage.frame_stats(a)) == "blank"


def test_every_class_has_a_note():
    """The sheet renderer indexes CLASS_NOTES directly, so a missing key is a crash."""
    rng = np.random.default_rng(5)
    a = rng.normal(500, 120, (1000, 1000)).astype(np.float32)
    for pid in ("X_GEOMED", next(iter(triage.KNOWN_BAD_POINTING))):
        assert triage.classify(pid, triage.frame_stats(a)) in triage.CLASS_NOTES


def test_render_sheet_produces_an_image_for_any_class():
    rng = np.random.default_rng(6)
    a = rng.normal(500, 120, (1000, 1000)).astype(np.float32)
    s = triage.frame_stats(a)
    for cls in triage.CLASS_NOTES:
        img = triage.render_sheet("C0000000_GEOMED", a, s, {}, cls)
        assert img.size[0] == 3 * triage.PANEL_PX
