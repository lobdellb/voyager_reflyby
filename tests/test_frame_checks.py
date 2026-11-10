"""The geometry and arithmetic behind `src/frame_checks/`, on small made-up inputs."""

import numpy as np
import scipy.sparse as sp

from frame_checks import dense_matches, indicators, inlier_video, rendering, rotation
from orb_trial import frames as fr
from orb_trial import step4_solve as ts


def _cloud(n=200, seed=1):
    return np.random.default_rng(seed).uniform(-500, 500, size=(n, 2)).astype(np.float32)


def test_similarity_fit_recovers_rotation_in_the_trial_convention():
    a = _cloud()
    b = a @ fr.rotation_matrix(7.0).T + np.array([20.0, -35.0])
    inliers, theta, scale, _ = dense_matches.fit_similarity(a, b)
    assert inliers == len(a)
    assert abs(theta - 7.0) < 1e-3
    assert abs(scale - 1.0) < 1e-4


def test_rotation_error_reports_how_wrong_the_schedule_is():
    """Two frames whose true rotations differ from the schedule by delta_i and delta_j."""
    rot_i, rot_j, delta_i, delta_j = 19.8, 19.8, -3.0, -1.0
    scene = _cloud()
    # a frame with true rotation T sees a scene point at v = R(-T) w
    v_i = scene @ fr.rotation_matrix(-(rot_i + delta_i)).T
    v_j = scene @ fr.rotation_matrix(-(rot_j + delta_j)).T
    _, theta, _, _ = dense_matches.fit_similarity(v_i, v_j)
    assert abs(dense_matches.rotation_error(theta, rot_i, rot_j) - (delta_i - delta_j)) < 1e-3


def test_wrap_deg():
    assert dense_matches.wrap_deg(190.0) == -170.0
    assert dense_matches.wrap_deg(-190.0) == 170.0


def test_stretches_bridges_short_gaps_only():
    moved = np.zeros(100)
    moved[[3, 5, 40]] = 30.0
    assert inlier_video.stretches(moved, 25.0, gap=5) == [(3, 5), (40, 40)]


def test_video_seconds_adds_the_dwell_section_after_its_frame():
    assert inlier_video.video_seconds(30, 100, 450) == 1.0
    assert inlier_video.video_seconds(100, 100, 450) == 550 / 30


def test_overlay_colours_add_and_ignore_non_scene_pixels():
    prev = np.array([[1.0, -1.0]], dtype=np.float32)
    cur = np.array([[0.0, 0.0]], dtype=np.float32)
    nxt = np.array([[1.0, 0.0]], dtype=np.float32)
    out = rendering.overlay(prev, cur, nxt)
    assert out[0, 0].tolist() == [0, 255, 255]  # BGR: red + green
    assert out[0, 1].tolist() == [0, 0, 0]


def test_smoothing_keeps_a_per_filter_rotation_pattern_and_fills_gaps():
    filters = np.array(["BLUE", "VIOLET", "ORANGE"] * 10)
    level = {"BLUE": 0.6, "VIOLET": -2.2, "ORANGE": -0.4}
    delta = np.array([level[f] for f in filters])
    supported = np.ones(30, dtype=bool)
    supported[[4, 13]] = False  # two VIOLET frames with no measurement
    delta[[4, 13]] = 0.0
    out = rotation.smooth_by_filter(delta, supported, filters)
    assert np.allclose(out[filters == "VIOLET"], -2.2)
    assert np.allclose(out[filters == "BLUE"], 0.6)
    assert np.allclose(out[filters == "ORANGE"], -0.4)


def test_episodes_need_enough_flagged_frames_and_merge_short_gaps():
    delta = np.zeros(100)
    delta[[10, 13, 16, 19, 22]] = -2.0
    delta[[60]] = 3.0
    supported = np.ones(100, dtype=bool)
    assert rotation.find_episodes(delta, supported) == [(10, 22)]


def test_corrected_frames_keep_a_hand_rotation_and_do_not_add_it_twice():
    from voyager_flyby import placement

    base = placement.Transform(2.0, 10.0, 500.0, 500.0)
    hand = placement.Pin(400.0, 400.0, -3.0, 1.0)
    plain = fr.Frame(0, "a", "t", "WAC", "VIOLET", base, None, None, None)
    pinned = fr.Frame(1, "b", "t", "WAC", "VIOLET", base, None, hand, None)
    a, b = rotation.corrected_frames([plain, pinned], np.array([1.5, -2.2]))
    assert a.base.rotation_deg == 11.5
    assert b.base.rotation_deg == 7.0
    assert placement.compose(b.base, None, b.pin).rotation_deg == 7.0


def test_support_finds_the_solved_position_when_matches_agree_with_it():
    rng = np.random.default_rng(0)
    good = rng.normal([10.0, -20.0], 1.0, size=(30, 2))
    noise = rng.uniform(-800, 800, size=(100, 2))
    candidates = np.vstack([good, noise])
    who = np.concatenate([rng.integers(0, 5, 30), rng.integers(0, 5, 100)])
    s = indicators.support_metrics(candidates, who, np.array([10.0, -20.0]), 4.0)
    assert s.n_at >= 25
    assert not s.contradicted
    assert s.peak_offset_px < 2.0


def test_support_flags_a_position_the_matches_disagree_with():
    rng = np.random.default_rng(0)
    candidates = rng.normal([100.0, 100.0], 1.0, size=(30, 2))
    who = rng.integers(0, 5, 30)
    s = indicators.support_metrics(candidates, who, np.array([0.0, 0.0]), 4.0)
    assert s.contradicted
    assert s.n_at == 0
    assert abs(s.peak_offset_px - np.hypot(100, 100)) < 2.0


def test_support_needs_more_than_one_neighbour_to_contradict():
    rng = np.random.default_rng(0)
    candidates = rng.normal([100.0, 100.0], 1.0, size=(30, 2))
    s = indicators.support_metrics(candidates, np.zeros(30, dtype=int), np.zeros(2), 4.0)
    assert not s.contradicted


def test_support_with_no_matches():
    s = indicators.support_metrics(np.zeros((0, 2)), np.zeros(0, dtype=int), np.zeros(2), 4.0)
    assert s.n_at == 0 and not s.contradicted


def test_loop_error_is_the_disagreement_around_a_triangle():
    i = np.array([0, 1, 0])
    j = np.array([1, 2, 2])
    d = np.array([[10.0, 0.0], [5.0, 0.0], [18.0, 0.0]])
    loops, errors = indicators.loop_errors(i, j, d)
    assert loops.tolist() == [[0, 1, 2]]
    assert abs(errors[0] - 3.0) < 1e-9


def test_consistency_counts_bad_links_against_the_solve():
    i, j = np.array([0, 1, 0]), np.array([1, 2, 2])
    d = np.array([[10.0, 0.0], [5.0, 0.0], [100.0, 0.0]])
    y = np.array([[0.0, 0.0], [10.0, 0.0], [15.0, 0.0]])
    t = indicators.consistency(3, i, j, d, y)
    assert t.bad_link_fraction[1] == 0.0
    assert t.bad_link_fraction[0] == 0.5
    assert t.bad_loop_fraction[1] == 1.0


def test_inverse_diagonal_matches_a_dense_inverse():
    m = np.array([[3.0, -1.0, 0.0], [-1.0, 3.0, -1.0], [0.0, -1.0, 3.0]])
    got = indicators.inverse_diagonal(sp.csc_matrix(m), batch=2)
    assert np.allclose(got, np.diag(np.linalg.inv(m)))


def test_position_sd_is_small_when_pinned_and_large_when_alone():
    links = ts.Links(
        i=np.array([0, 1]),
        j=np.array([1, 2]),
        d=np.array([[10.0, 0.0], [5.0, 0.0]]),
        weight=np.array([1.0, 1.0]),
    )
    prior = {k: np.zeros(2) for k in range(4)}
    pins = {0: np.zeros(2)}
    result = ts.solve(4, links, pins, prior)
    # noise needs something to measure, so give the residuals a known size
    result.residual_px[:] = 1.0
    sd, _ = indicators.position_sd(4, links, result, pins, prior)
    assert sd[0] < sd[1] < sd[2] < sd[3]


def test_local_apart_ignores_a_steady_offset_and_finds_a_one_frame_jump():
    from types import SimpleNamespace

    from frame_checks.register_vs_orb_video import local_apart

    def at(row, col, zoom=2.0):
        return SimpleNamespace(center_row=row, center_col=col, zoom=zoom)

    left = [at(100.0 + k, 200.0) for k in range(40)]
    right = [at(130.0 + k, 190.0) for k in range(40)]  # 60/20 canvas px off everywhere
    right[20] = at(130.0 + 20 + 50, 190.0)  # one frame jumps 100 canvas px more
    local = local_apart(left, right, window=11)
    assert local[20] == np.float64(100.0)
    assert np.delete(local, 20).max() < 1e-9
