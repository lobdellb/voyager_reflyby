"""Dropout-band detection.

The cases that matter are the two the detector has to tell apart: a run of
lines sitting on a negative pedestal (a dropout) and Saturn's limb (not one).
Both put a large step in the row profile; only the first moves every column.
"""

from __future__ import annotations

import numpy as np
import pytest

from voyager_flyby import bands

RNG = np.random.default_rng(7)


def frame(size: int = 1000, sky: float = 5.0, noise: float = 9.0, pad: int = 48) -> np.ndarray:
    """A GEOMED-shaped frame: sky plus noise, with GEOMA's exact-zero padding."""
    a = RNG.normal(sky, noise, (size, size)).astype(np.float32)
    a[:pad] = 0.0
    a[-pad:] = 0.0
    return a


def add_band(a: np.ndarray, start: int, height: int, depth: float = -100.0) -> np.ndarray:
    a = a.copy()
    a[start : start + height] += depth
    return a


def add_disc(a: np.ndarray, row: int, col: int, radius: int, level: float = 800.0) -> np.ndarray:
    a = a.copy()
    rr, cc = np.ogrid[: a.shape[0], : a.shape[1]]
    a[(rr - row) ** 2 + (cc - col) ** 2 <= radius**2] = level
    return a


def test_finds_a_dropout_band():
    found = bands.find_dropout_bands(add_band(frame(sky=5.0), 400, 100, depth=-100.0))
    assert len(found) == 1
    assert found[0].start == 400
    assert found[0].height == 100
    assert found[0].level == pytest.approx(-95, abs=5)


def test_clean_frame_has_no_band():
    assert bands.find_dropout_bands(frame()) == []


def test_a_planet_filling_most_of_the_frame_does_not_make_the_sky_a_band():
    """The regression that put 2,100 false positives into the first review render.

    With the threshold taken relative to the frame's own median, a subject
    covering more than half the width makes *the planet* the baseline, and the
    empty sky beside it is flagged as a several-hundred-DN band. The sky is the
    one part of such a frame that is definitely healthy.
    """
    a = frame(sky=5.0)
    a[48:620] = RNG.normal(800.0, 9.0, (572, a.shape[1])).astype(np.float32)
    assert float(np.median(bands.row_levels(a)[48:952])) > 400  # baseline is the planet
    assert bands.find_dropout_bands(a) == []


def test_a_dropout_is_still_found_beside_a_frame_filling_planet():
    """The other half of the same case: the absolute test must not go blind."""
    a = frame(sky=5.0)
    a[48:620] = RNG.normal(800.0, 9.0, (572, a.shape[1])).astype(np.float32)
    found = bands.find_dropout_bands(add_band(a, 700, 100, depth=-120.0))
    assert [(b.start, b.height) for b in found] == [(700, 100)]


def test_frame_wide_negative_pedestal_is_not_reported_as_a_band():
    """A whole-frame DC fault is triage's dc_offset class, not a dropout."""
    a = frame(sky=-150.0)
    assert bands.find_dropout_bands(a) == []


def test_geoma_padding_is_not_a_band():
    """The exact-zero border is 48 rows of "dark" at the top of every frame.

    It fired the first version of this detector on 674 healthy frames, which is
    why the footprint is measured before anything else.
    """
    a = frame(sky=40.0)  # sky well above the zero padding, so the padding looks dark
    assert bands.find_dropout_bands(a) == []


def test_saturn_limb_is_not_a_band():
    """A bright disc is a big step in the row profile but moves only its own columns."""
    a = add_disc(frame(), row=500, col=500, radius=120)
    assert bands.find_dropout_bands(a) == []


def test_band_at_the_top_of_the_footprint_is_still_found():
    """A dropout abutting the padding must not be dismissed as a frame edge."""
    a = add_band(frame(pad=48), 48, 60)
    found = bands.find_dropout_bands(a)
    assert len(found) == 1
    assert found[0].start == 48


def test_two_bands_are_reported_separately():
    a = add_band(add_band(frame(), 200, 40), 600, 80)
    found = bands.find_dropout_bands(a)
    assert [(b.start, b.height) for b in found] == [(200, 40), (600, 80)]


def test_shallow_or_short_bands_are_rejected_at_default_thresholds():
    assert bands.find_dropout_bands(add_band(frame(), 400, 100, depth=-15.0)) == []
    assert bands.find_dropout_bands(add_band(frame(), 400, 8, depth=-100.0)) == []


def test_loose_thresholds_catch_the_near_misses():
    a = add_band(frame(), 400, 8, depth=-30.0)
    assert bands.find_dropout_bands(a) == []
    loose = bands.find_dropout_bands(a, min_height=bands.LOOSE_HEIGHT, min_depth=bands.LOOSE_DEPTH)
    assert len(loose) == 1
    assert loose[0].height == 8


def test_empty_frame_yields_nothing():
    assert bands.footprint_rows(np.zeros((1000, 1000), np.float32)) is None
    assert bands.find_dropout_bands(np.zeros((1000, 1000), np.float32)) == []


def test_raw_lines_converts_to_the_16_line_telemetry_block():
    """96 raw lines is six blocks; GEOMA's 1.25x resample makes that 120 rows."""
    assert bands.Band(0, 119, -100.0).raw_lines == pytest.approx(96.0)
    assert bands.Band(0, 119, -100.0).raw_lines % bands.MIN_BLOCK_LINES == pytest.approx(0.0)


def test_depth_is_measured_against_a_calibrated_sky_not_the_frame():
    assert bands.Band(0, 99, -120.0).depth == pytest.approx(-120.0 - bands.SKY_DN)


def test_review_writes_both_classes(tmp_path):
    images = tmp_path / "images"
    images.mkdir()
    import pickle

    pickle.dump(add_band(frame(), 400, 100), (images / "BANDED.pkl").open("wb"))
    pickle.dump(frame(), (images / "CLEAN.pkl").open("wb"))

    counts = bands.review(["BANDED", "CLEAN"], tmp_path / "out", images_dir=images)
    assert counts["has_band"] == 1
    assert counts["no_band"] == 1
    assert [p.name for p in (tmp_path / "out" / "has_band").iterdir()] == ["h0100_d0095_BANDED.png"]
    assert [p.name for p in (tmp_path / "out" / "no_band").iterdir()] == ["clean_CLEAN.png"]
