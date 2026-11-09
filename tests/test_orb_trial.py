"""The trial's geometry, measurement and fit, on inputs whose answers are known."""

import os
import sqlite3
import subprocess
import sys

import cv2
import numpy as np
import pandas as pd
import pytest

from orb_trial import compare_detectors as compare
from orb_trial import config, step2_blemishes, step3_links, step4_solve, step5_evaluate
from orb_trial import frames as fr
from orb_trial import step1_features as features
from orb_trial import step6_render as render
from voyager_flyby import export, placement


def textured_scene(size=1000, seed=0):
    """Blobs on noise: corners for ORB, no repeating pattern."""
    rng = np.random.default_rng(seed)
    image = rng.normal(100, 2, (size, size)).astype(np.float32)
    for _ in range(500):
        r, c = rng.integers(20, size - 20, 2)
        h, w = rng.integers(4, 16, 2)
        image[r : r + h, c : c + w] += float(rng.uniform(150, 900))
    return image


def make_frame(index=0, zoom=1.0, rotation=0.0, center=(500.0, 500.0), camera="NAC"):
    return fr.Frame(
        index=index,
        product_id=f"P{index}",
        image_time="1980-11-01",
        camera=camera,
        filter_name="CLEAR",
        base=placement.Transform(zoom, rotation, center[0], center[1]),
        register_delta=None,
        pin=None,
        cog=None,
    )


def blob_location(canvas):
    """The (row, col) brightness-weighted centre of a single bright blob."""
    weight = np.clip(canvas - canvas.max() / 2.0, 0, None)
    rows, cols = np.indices(canvas.shape)
    return np.array([(rows * weight).sum(), (cols * weight).sum()]) / weight.sum()


@pytest.mark.parametrize(
    "rotation,zoom,center",
    [
        (0.0, 1.0, (500.0, 500.0)),
        (30.0, 1.0, (450.0, 530.0)),
        (-115.0, 0.66, (520.0, 480.0)),
        (65.0, 2.0, (480.0, 505.0)),
    ],
)
def test_rotated_coordinates_match_the_real_renderer(rotation, zoom, center):
    """`to_rotated` must predict where `export.place_on_canvas` really puts a pixel."""
    image = np.zeros((1000, 1000), dtype=np.float32)
    p = np.array([430.0, 610.0])
    image[428:433, 608:613] = 1000.0
    canvas = export.place_on_canvas(image, zoom, rotation, center[0], center[1], canvas=2000)
    v = (p - np.array(center)) * zoom
    predicted = fr.to_rotated(v, rotation) + 1000.0
    assert np.linalg.norm(blob_location(canvas) - predicted) < 2.0


def test_from_rotated_inverts_to_rotated():
    v = np.array([[12.0, -40.0], [3.0, 8.0]])
    assert np.allclose(fr.from_rotated(fr.to_rotated(v, 37.0), 37.0), v)


def test_center_conversion_matches_placement_compose():
    base = placement.Transform(2.5, 10.0, 400.0, 600.0)
    x = np.array([25.0, -50.0])
    composed = placement.compose(base, tuple(x), None)
    assert fr.center_from_x(x, base) == pytest.approx((composed.center_row, composed.center_col))
    assert fr.x_from_center((composed.center_row, composed.center_col), base) == pytest.approx(x)


@pytest.mark.parametrize(
    "rotation,zoom", [(0.0, 1.0), (40.0, 1.0), (-100.0, 0.66), (20.0, 3.0), (0.0, 0.66)]
)
def test_fast_render_matches_the_real_renderer(rotation, zoom):
    image = np.zeros((1000, 1000), dtype=np.float32)
    image[420:441, 600:621] = 1000.0
    t = placement.Transform(zoom, rotation, 470.0, 520.0)
    real = export.place_on_canvas(image, zoom, rotation, 470.0, 520.0, canvas=2000)
    fast = render.place(image, t, 640, fill=0.0)
    in_canvas = blob_location(fast) * config.CANVAS / 640.0
    assert np.linalg.norm(in_canvas - blob_location(real)) < 3.0


def test_view_pixels_map_back_to_source_pixels():
    image = np.full((1000, 1000), 50.0, dtype=np.float32)
    image[300:310, 700:710] = 1000.0
    base = placement.Transform(2.0, 0.0, 400.0, 600.0)
    view = fr.build_view(image, base)
    row, col = blob_location(view.image.astype(np.float32))
    source = np.array([row + view.origin_row, col + view.origin_col]) / 2.0 + np.array(
        [400.0, 600.0]
    )
    assert np.linalg.norm(source - np.array([304.5, 704.5])) < 1.5


def test_padding_and_dropouts_are_not_valid():
    image = np.array([[0.0, 5.0, config.PEDESTAL_FLOOR_DN - 1, -32767.0]], dtype=np.float32)
    assert fr.valid_mask(image).tolist() == [[False, True, False, False]]


def test_border_padding_is_only_zeros_joined_to_the_border():
    image = np.full((20, 20), 7.0, dtype=np.float32)
    image[:, :3] = 0.0  # padding down the left side
    image[10, 10] = 0.0  # a sky pixel that happens to read exactly 0
    padding = fr.border_padding(image)
    assert padding[:, :3].all()
    assert not padding[10, 10]
    assert padding.sum() == 60


def test_dropouts_are_runs_not_lone_noise_pixels():
    image = np.full((10, 30), -20.0, dtype=np.float32)
    image[2, 5] = config.PEDESTAL_FLOOR_DN - 5  # noise dipping below the floor
    image[6, 4:20] = -32767.0  # a dropped line segment
    found = fr.dropouts(image)
    assert not found[2, 5]
    assert found[6, 4:20].all()
    assert found.sum() == 16


def test_denoise_view_keeps_sky_near_scattered_zeros(monkeypatch):
    """Plain: each exact-zero sky pixel shuts out its surroundings. Denoise: only the border."""
    rng = np.random.default_rng(4)
    image = np.round(rng.normal(0.0, 2.0, (300, 300))).astype(np.float32)  # sky, many exact 0s
    image[:, :20] = 0.0
    base = placement.Transform(1.0, 0.0, 150.0, 150.0)
    monkeypatch.setattr(config, "PREP", "plain")
    plain = fr.build_view(image, base)
    monkeypatch.setattr(config, "PREP", "denoise")
    denoise = fr.build_view(image, base)
    assert (plain.mask > 0).mean() < 0.01
    assert (denoise.mask > 0).mean() > 0.6
    assert (denoise.mask[:, :20] == 0).all()  # still nothing on or near the padding


def test_denoise_blur_does_not_spread_a_dropout_value(monkeypatch):
    clean = np.tile(np.linspace(0.0, 1000.0, 100, dtype=np.float32), (100, 1))
    hit = clean.copy()
    hit[50, 50] = -32767.0
    monkeypatch.setattr(config, "PREP", "denoise")
    base = placement.Transform(1.0, 0.0, 50.0, 50.0)
    a = fr.build_view(clean, base).image.astype(int)
    b = fr.build_view(hit, base).image.astype(int)
    diff = np.abs(a - b)
    diff[45:56, 45:56] = 0
    assert diff.max() <= 1  # nothing beyond the blur's reach changes
    # clamped to the floor before blurring: the neighbours dip a little, not to black
    assert b[49, 49] > 0.5 * a[49, 49]


def test_plain_fingerprint_is_unchanged_by_the_prep_switch(monkeypatch):
    monkeypatch.setattr(config, "PREP", "plain")
    assert "prep" not in config.fingerprint()
    monkeypatch.setattr(config, "PREP", "denoise")
    assert config.fingerprint()["prep"][0] == "denoise"


def test_vote_finds_the_largest_agreeing_group():
    rng = np.random.default_rng(1)
    true = rng.normal([20.0, -7.0], 0.5, (40, 2))
    junk = rng.uniform(-400, 400, (25, 2))
    mask = step3_links.vote(np.vstack([true, junk]), 3.0)
    assert mask[:40].all()
    assert mask[40:].sum() <= 1


def test_vote_with_nothing_is_empty():
    assert len(step3_links.vote(np.zeros((0, 2)), 3.0)) == 0


def test_fit_rotation_scale_recovers_known_transform():
    a = np.random.default_rng(2).uniform(-200, 200, (50, 2))
    th = np.radians(4.0)
    # rotate in (col + i row), the plane fit_rotation_scale works in
    z = (a[:, 1] + 1j * a[:, 0]) * 1.02 * np.exp(1j * th) + (5 + 9j)
    b = np.stack([z.imag, z.real], axis=1)
    rot, scale = step3_links.fit_rotation_scale(a, b)
    assert rot == pytest.approx(4.0, abs=1e-6)
    assert scale == pytest.approx(1.02, abs=1e-6)


def _keypoints(image, base):
    return features.detect(fr.build_view(image, base), base)


def test_link_recovers_a_known_shift_end_to_end():
    """Real ORB on a shifted scene: d must equal the correction the frames need."""
    image_i = textured_scene()
    image_j = np.roll(image_i, (17, -31), axis=(0, 1))
    fi, fj = make_frame(0), make_frame(1)
    row, _ = step3_links.measure_link(
        fi, fj, _keypoints(image_i, fi.base), _keypoints(image_j, fj.base)
    )
    assert row["n_inliers"] > 50
    assert row["d_row"] == pytest.approx(17.0, abs=1.0)
    assert row["d_col"] == pytest.approx(-31.0, abs=1.0)


def test_link_d_has_the_sign_placement_needs_under_rotation_and_zoom():
    """Applying the solved correction must line both frames up in the real renderer."""
    scene = textured_scene()
    image_i = scene
    image_j = np.roll(scene, (24, -18), axis=(0, 1))
    zoom, rotation = 1.3, 25.0
    fi = make_frame(0, zoom=zoom, rotation=rotation)
    fj = make_frame(1, zoom=zoom, rotation=rotation)
    row, _ = step3_links.measure_link(
        fi, fj, _keypoints(image_i, fi.base), _keypoints(image_j, fj.base)
    )
    # y_i = 0, so y_j = d; convert to the centre the renderer takes
    x = fr.from_rotated(np.array([row["d_row"], row["d_col"]]), rotation)
    center_j = fr.center_from_x(x, fj.base)
    assert center_j == pytest.approx((500.0 + 24.0, 500.0 - 18.0), abs=1.0)
    a = export.place_on_canvas(image_i, zoom, rotation, 500.0, 500.0, canvas=800)
    b = export.place_on_canvas(image_j, zoom, rotation, center_j[0], center_j[1], canvas=800)
    assert np.corrcoef(a.ravel(), b.ravel())[0, 1] > 0.95


def test_unrelated_images_do_not_produce_a_confident_link():
    fi, fj = make_frame(0), make_frame(1)
    row, _ = step3_links.measure_link(
        fi,
        fj,
        _keypoints(textured_scene(seed=1), fi.base),
        _keypoints(textured_scene(seed=2), fj.base),
    )
    assert step4_solve.why_unused(row) is not None


def _links(triples):
    return step4_solve.Links(
        i=np.array([t[0] for t in triples]),
        j=np.array([t[1] for t in triples]),
        d=np.array([[t[2], 0.0] for t in triples], dtype=float),
        weight=np.ones(len(triples)),
    )


FIVE_FRAMES = [(0, 1, 10), (1, 2, 5), (2, 3, -3), (3, 4, 8), (0, 2, 15), (1, 3, 60), (2, 4, 5)]
ANCHOR = {0: np.array([0.0, 0.0])}


def test_solve_plain_least_squares_is_pulled_by_a_bad_link():
    """The worked example in the turn's discussion."""
    result = step4_solve.solve(5, _links(FIVE_FRAMES), ANCHOR, {}, robust_schedule=())
    assert result.y[:, 0] == pytest.approx([0.0, 1.7, 23.3, 36.9, 36.6], abs=0.5)


def test_solve_robust_recovers_truth_and_isolates_the_bad_link():
    result = step4_solve.solve(5, _links(FIVE_FRAMES), ANCHOR, {})
    assert result.y[:, 0] == pytest.approx([0.0, 10.0, 15.0, 12.0, 20.0], abs=1.0)
    assert result.robust_weight[5] < 0.05
    assert result.residual_px[5] > 40.0
    assert np.delete(result.residual_px, 5).max() < 1.0


def test_pin_holds_and_propagates_along_links():
    anchors = {2: np.array([100.0, -50.0])}
    links = _links([(0, 1, 5), (1, 2, 5), (2, 3, 5)])
    result = step4_solve.solve(4, links, anchors, {}, robust_schedule=())
    assert result.y[2] == pytest.approx([100.0, -50.0], abs=1e-2)
    assert result.y[3, 0] == pytest.approx(105.0, abs=1e-2)
    assert result.y[0, 0] == pytest.approx(90.0, abs=1e-2)


def test_frame_without_links_or_prior_stays_at_base_and_others_still_solve():
    result = step4_solve.solve(3, _links([(0, 1, 5)]), ANCHOR, {}, robust_schedule=())
    assert result.y[2] == pytest.approx([0.0, 0.0], abs=1e-6)
    assert result.y[1, 0] == pytest.approx(5.0, abs=1e-3)


def test_prior_only_decides_what_links_leave_undecided():
    prior = {0: np.array([40.0, 0.0]), 1: np.array([40.0, 0.0])}
    result = step4_solve.solve(2, _links([(0, 1, 6)]), {}, prior, robust_schedule=())
    assert result.y[1, 0] - result.y[0, 0] == pytest.approx(6.0, abs=0.1)
    assert result.y[:, 0].mean() == pytest.approx(40.0, abs=0.1)


@pytest.mark.parametrize(
    "n,runner,reason",
    [
        (3, 0, "too_few_inliers"),
        (20, 15, "ambiguous"),
        (20, 2, None),
    ],
)
def test_why_unused(n, runner, reason):
    assert step4_solve.why_unused({"n_inliers": n, "n_runner_up": runner}) == reason


def test_folds_are_reproducible_and_cover_every_pin():
    a = step4_solve.fold_of(list(range(0, 100, 7)))
    assert a == step4_solve.fold_of(list(range(0, 100, 7)))
    assert set(a.values()) == set(range(config.N_FOLDS))


def test_fold_variant_never_anchors_its_held_out_pins():
    pins = {i: np.zeros(2) for i in range(20)}
    specs = step4_solve.variants(pins)
    for k in range(config.N_FOLDS):
        spec = specs[f"fold_{k}"]
        assert spec["held_out"]
        assert not set(spec["held_out"]) & set(spec["anchors"])


def test_blemish_map_flags_recurring_spots_only():
    fixed = np.array([[100.0, 200.0]])
    frames = [np.vstack([fixed, [[float(i * 5 + 300), float(i * 7 + 20)]]]) for i in range(50)]
    flagged = step2_blemishes.flag_bins(step2_blemishes.count_map(frames), 50)
    assert step2_blemishes.is_blemished(fixed, flagged).all()
    assert not step2_blemishes.is_blemished(np.array([[300.0, 20.0]]), flagged).any()


def test_blemish_map_does_not_flag_a_broad_hump_of_keypoints():
    """Saturn: a large region with many keypoints in every frame is scene, not a blemish.
    An absolute threshold flagged exactly this on real data and deleted the planet's keypoints."""
    n = step2_blemishes.n_bins()
    rows, cols = np.ogrid[:n, :n]
    hump = 400.0 * np.exp(-((rows - 100.0) ** 2 + (cols - 120.0) ** 2) / (2.0 * 35.0**2))
    counts = (5 + hump).astype(np.int32)
    spike = (20, 30)
    counts[spike] = 400
    flagged = step2_blemishes.flag_bins(counts, 1000)
    assert flagged[spike]
    assert flagged.sum() == 1


def test_review_score_puts_disagreement_ahead_of_support():
    good = np.array([10, 2, 0, 10])
    rejected = np.array([0, 3, 0, 5])
    scores = step5_evaluate.review_score(good, rejected, np.zeros(4))
    assert scores[0] == min(scores)
    assert step5_evaluate.ranks_descending(scores)[1] == 0


def test_pipeline_connection_cannot_write(monkeypatch, tmp_path):
    path = tmp_path / "pipeline.sqlite"
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE t (x)")
    conn.commit()
    conn.close()
    monkeypatch.setattr(config, "PIPELINE_DB", path)
    ro = fr.connect_pipeline_readonly()
    with pytest.raises(sqlite3.OperationalError):
        ro.execute("INSERT INTO t VALUES (1)")


def test_score_pair_prefers_aligned_frames():
    scene = cv2.GaussianBlur(textured_scene(size=300), (0, 0), 2)
    scene = (scene - scene.min()) / (scene.max() - scene.min())
    aligned = render.score_pair(scene, scene)
    shifted = render.score_pair(scene, np.roll(scene, 9, axis=0))
    assert aligned[1] > shifted[1]
    assert aligned[0] == pytest.approx(1.0)


def test_real_sift_recovers_a_known_shift(monkeypatch):
    """SIFT's float descriptors must go through the same link code as ORB's binary ones."""
    monkeypatch.setattr(config, "DETECTOR", "SIFT")
    monkeypatch.setattr(config, "RATIO", 0.8)
    image_i = textured_scene()
    image_j = np.roll(image_i, (17, -31), axis=(0, 1))
    fi, fj = make_frame(0), make_frame(1)
    ki, kj = _keypoints(image_i, fi.base), _keypoints(image_j, fj.base)
    assert ki["descriptors"].dtype == np.float32
    assert ki["descriptors"].shape[1] == 128
    row, _ = step3_links.measure_link(fi, fj, ki, kj)
    assert step4_solve.why_unused(row) is None
    z = fi.base.zoom
    assert np.hypot(row["d_row"] - 17 * z, row["d_col"] + 31 * z) < 2.0


def test_each_detector_keeps_its_own_results():
    code = (
        "from orb_trial import config;"
        "print(config.ROOT.name, config.PLACEMENT_ALL_PINS, config.fingerprint()['detector'][0])"
    )
    env = {k: v for k, v in os.environ.items() if not k.startswith("ORB_TRIAL_")}

    def run(**extra):
        done = subprocess.run(
            [sys.executable, "-c", code],
            env={**env, **extra},
            capture_output=True,
            text=True,
            check=True,
        )
        return done.stdout.split()

    assert run() == ["orb_trial", "orb_all_pins", "ORB"]
    assert run(ORB_TRIAL_DETECTOR="SIFT") == ["sift_trial", "sift_all_pins", "SIFT"]


def test_orb_fingerprint_still_matches_the_finished_run():
    """Changing it would make the stored ORB results refuse to resume."""
    if config.DETECTOR == "ORB":
        assert config.fingerprint()["detector"] == ["ORB", 4000, 3]


def test_pins_needed_counts_groups_with_no_pin():
    # frames 10-15: {10, 11} linked and pinned, {12, 13} linked and unpinned, 14 and 15 alone
    links = pd.DataFrame({"i": [10, 12], "j": [11, 13]})
    pinned = np.zeros(20, dtype=bool)
    pinned[10] = True
    pinned[15] = True
    assert compare.pins_needed(links, pinned, 10, 16) == {
        "unpinned frames": 4,
        "groups": 4,
        "single frames": 2,
        "new pins needed, at least": 2,
    }


def test_pins_needed_ignores_links_leaving_the_stretch():
    links = pd.DataFrame({"i": [9, 11], "j": [10, 12]})
    assert compare.pins_needed(links, np.zeros(20, dtype=bool), 10, 12)["groups"] == 2


def test_region_of_splits_at_the_hard_stretch():
    got = compare.region_of(pd.Series([0, 4709, 4710, 5059, 5060, 8807])).astype(str).tolist()
    assert got == ["0-4710", "0-4710", "4710-5060", "4710-5060", "5060-5500", "6000+"]


def test_sift_cap_does_not_starve_the_masked_area(monkeypatch):
    """OpenCV caps SIFT's keypoints before masking, so a strong region outside the mask could
    use up the whole cap. The cap must apply to what is inside the mask."""
    monkeypatch.setattr(config, "DETECTOR", "SIFT")
    monkeypatch.setattr(config, "MAX_FEATURES", 100)
    monkeypatch.setattr(config, "SIFT_CONTRAST_THRESHOLD", 0.00125)
    image = cv2.GaussianBlur(
        np.random.default_rng(5).random((800, 800), dtype=np.float32), (0, 0), 2
    )
    image = (255 * (image - image.min()) / np.ptp(image) * 0.3).astype(np.uint8)
    # outside the mask: strong, high-contrast spots that would out-rank everything inside
    rng = np.random.default_rng(6)
    for r, c in rng.integers(10, 390, (2000, 2)):
        image[r, c + 400] = 255
    mask = np.zeros_like(image)
    mask[:, :400] = 255
    view = fr.View(image=image, mask=mask, origin_row=0, origin_col=0)
    found = features.detect(view, make_frame(0).base)
    assert len(found["v_rc"]) == 100
    assert found["v_rc"][:, 1].max() < 400
