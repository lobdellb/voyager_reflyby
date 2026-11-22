"""Unit tests for the synthetic translation-recovery validation (turn 29).

The sign-convention test is the one that actually matters before trusting
the full 5,184-configuration run -- everything else is secondary.
"""

import numpy as np
import pytest
from PIL import Image

from voyager_flyby import register
from voyager_flyby.experiments import synth_render, synth_sweep
from voyager_flyby.experiments import synth_translation_detect as detect


def _well_framed_row(pane_px: int = 640) -> dict:
    """A large, centred, low-truncation configuration -- plenty of real
    content for the correlator to lock onto, so this test isolates the sign
    question rather than getting tangled with a marginal case."""
    return synth_sweep.synthetic_row(
        distance_frac=1.0,
        inclination_deg=40.0,
        azimuth_deg=102.9,
        roll_deg=0.0,
        offset_row_frac=0.0,
        offset_col_frac=0.0,
        sun_elevation_deg=60.0,
        pane_px=pane_px,
    )


def test_translated_row_and_detect_recover_a_known_shift_with_the_right_sign():
    pane_px = 640
    row = _well_framed_row(pane_px)
    dr, dc = 30.0, -20.0
    rng = np.random.default_rng(0)

    predicted = detect.add_noise_floor(
        detect.to_gray(synth_render.render_synthetic_pane(row, pane_px)), rng
    )
    true = detect.add_noise_floor(
        detect.to_gray(
            synth_render.render_synthetic_pane(detect.translated_row(row, dr, dc), pane_px)
        ),
        rng,
    )
    shift = detect.detect_translation(predicted, true)

    assert shift.ok, f"expected a confident match, got reason={shift.reason!r}"
    assert shift.drow == pytest.approx(dr, abs=2.0)
    assert shift.dcol == pytest.approx(dc, abs=2.0)


def test_zero_translation_recovers_near_zero():
    pane_px = 640
    row = _well_framed_row(pane_px)
    rng = np.random.default_rng(0)
    predicted = detect.add_noise_floor(
        detect.to_gray(synth_render.render_synthetic_pane(row, pane_px)), rng
    )
    true = detect.add_noise_floor(
        detect.to_gray(
            synth_render.render_synthetic_pane(detect.translated_row(row, 0.0, 0.0), pane_px)
        ),
        rng,
    )
    shift = detect.detect_translation(predicted, true)
    assert shift.ok
    assert abs(shift.drow) < 2.0
    assert abs(shift.dcol) < 2.0
    assert shift.agreement > 0.5


def test_detect_translation_reports_failure_not_a_wrong_answer_when_empty():
    predicted = np.zeros((200, 200), dtype=np.float32)
    predicted[80:120, 80:120] = 100.0  # some real content
    true = np.zeros((200, 200), dtype=np.float32)  # nothing at all -- moved fully off-canvas
    shift = detect.detect_translation(predicted, true)
    assert not shift.ok


def test_noise_floor_fixes_the_flat_background_degeneracy():
    """Regression test for the bug found while building this turn: a
    well-framed render with >50% exactly-flat black background makes
    register.prepare_working's MAD scale exactly 0 (reporting "no usable
    pixels" regardless of real content), because real Voyager frames always
    carry sensor noise in "empty" sky and a synthetic render's background
    doesn't -- add_noise_floor is the fix, confirmed here to actually flip
    the outcome rather than just plausibly should."""
    row = synth_sweep.synthetic_row(
        distance_frac=1.367,
        inclination_deg=-20.0,
        azimuth_deg=51.4,
        roll_deg=0.0,
        offset_row_frac=0.0,
        offset_col_frac=0.0,
        sun_elevation_deg=60.0,
        pane_px=640,
    )
    gray = detect.to_gray(synth_render.render_synthetic_pane(row, 640))
    assert (gray == 0).mean() > 0.5, "test fixture must actually exercise the >50%-background case"

    valid = np.ones_like(gray)
    without_noise = register.prepare_working(gray, valid)
    assert not without_noise.any()  # the bug, reproduced

    with_noise = register.prepare_working(
        detect.add_noise_floor(gray, np.random.default_rng(0)), valid
    )
    assert with_noise.any()  # the fix


def test_run_one_produces_the_expected_fields():
    params = synth_sweep.grid()[0]
    rng = np.random.default_rng(0)
    result = detect.run_one(params, rng, pane_px=200)
    for key in ("true_dr", "true_dc", "detected_dr", "detected_dc", "error_px", "agreement", "ok"):
        assert key in result
    assert isinstance(result["predicted_img"], Image.Image)
    assert isinstance(result["true_img"], Image.Image)


def test_annotate_includes_the_error_line_not_clipped():
    params = synth_sweep.grid()[0]
    rng = np.random.default_rng(0)
    result = detect.run_one(params, rng, pane_px=100)
    sheet = detect.annotate(result, pane_px=100)
    arr = np.asarray(sheet)
    assert sheet.height == 100 + 24 + detect.ERROR_LINE_PX
    # the error line's row must actually contain the red fill somewhere,
    # not just be inside the canvas bounds
    error_row = arr[100 + 24 + 2 : 100 + 24 + detect.ERROR_LINE_PX, :, :]
    red_pixel = (error_row[..., 0] > 200) & (error_row[..., 1] < 150) & (error_row[..., 2] < 150)
    assert red_pixel.any()


def test_corrected_row_with_perfect_detection_matches_the_original_framing():
    row = _well_framed_row(pane_px=200)
    true_dr, true_dc = 40.0, -25.0
    c_row = detect.corrected_row(row, true_dr, true_dc, detected_dr=true_dr, detected_dc=true_dc)
    assert c_row["saturn_row"] == pytest.approx(row["saturn_row"])
    assert c_row["saturn_col"] == pytest.approx(row["saturn_col"])


def test_corrected_row_with_wrong_detection_leaves_the_residual_offset():
    row = _well_framed_row(pane_px=200)
    c_row = detect.corrected_row(
        row, true_dr=40.0, true_dc=-25.0, detected_dr=30.0, detected_dc=-25.0
    )
    assert c_row["saturn_row"] == pytest.approx(row["saturn_row"] + 10.0)
    assert c_row["saturn_col"] == pytest.approx(row["saturn_col"])


def test_reroll_corrected_reads_an_existing_run_and_writes_new_images(tmp_path):
    pane_px = 120
    params = synth_sweep.grid()[0]
    rng = np.random.default_rng(0)
    result = detect.run_one(params, rng, pane_px=pane_px)
    row = {k: v for k, v in result.items() if k not in ("predicted_img", "true_img")}
    row["filename"] = "case0.png"

    detect._write_csv(tmp_path / "results.csv", [row])
    images_dir = detect.reroll_corrected(tmp_path, pane_px=pane_px)

    assert images_dir == tmp_path / "images_corrected"
    out_files = list(images_dir.iterdir())
    assert [f.name for f in out_files] == ["case0.png"]
    sheet = Image.open(out_files[0])
    assert sheet.height == pane_px + 24 + detect.ERROR_LINE_PX
