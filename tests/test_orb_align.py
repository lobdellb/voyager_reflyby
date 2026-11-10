"""The pipeline's ORB alignment (turn 40): `orb`, `align` and the six stages, on inputs
whose answers are known."""

import datetime as dt
import pickle

import numpy as np
import pytest
from orb_fresh import run_alignment

from voyager_flyby import align, config, db, export, orb, placement
from voyager_flyby.placement import Pin, Transform
from voyager_flyby.stages.cog import SCHEMA as COG_SCHEMA
from voyager_flyby.stages.ingest import SCHEMA as METADATA_SCHEMA
from voyager_flyby.stages.ingest import pickle_path
from voyager_flyby.stages.normalize import SCHEMA as NORM_SCHEMA
from voyager_flyby.stages.orb_matches import OrbMatchesStage
from voyager_flyby.stages.saturn_centered_scaled import SCHEMA as SCALED_SCHEMA
from voyager_flyby.stages.spice import SCHEMA_GEOMETRY as SPICE_SCHEMA

BASE = Transform(1.0, 0.0, 500.0, 500.0)


def textured_scene(size=1000, seed=0):
    """Blobs on noise: corners for ORB, no repeating pattern."""
    rng = np.random.default_rng(seed)
    image = rng.normal(100, 2, (size, size)).astype(np.float32)
    for _ in range(500):
        r, c = rng.integers(20, size - 20, 2)
        h, w = rng.integers(4, 16, 2)
        image[r : r + h, c : c + w] += float(rng.uniform(150, 900))
    return image


def blob_location(canvas):
    weight = np.clip(canvas - canvas.max() / 2.0, 0, None)
    rows, cols = np.indices(canvas.shape)
    return np.array([(rows * weight).sum(), (cols * weight).sum()]) / weight.sum()


# --------------------------------------------------------------------------
# orb: blobs, the view, keypoints, the two measurements of a pair
# --------------------------------------------------------------------------


@pytest.mark.parametrize("dtype,width", [(np.float32, 2), (np.uint16, 1), (np.uint8, 32)])
def test_blobs_round_trip_in_their_fixed_type(dtype, width):
    a = (np.arange(64 * width) % 200).astype(dtype).reshape(-1, width).squeeze()
    back = orb.from_blob(orb.to_blob(a, dtype), dtype, width)
    assert back.dtype == np.dtype(dtype)
    assert np.array_equal(back.reshape(a.shape), a)
    assert orb.from_blob(None, np.float32, 2).shape == (0, 2)


def test_border_padding_is_only_zeros_joined_to_the_border():
    image = np.full((20, 20), 7.0, dtype=np.float32)
    image[:, :3] = 0.0
    image[10, 10] = 0.0  # a sky pixel that happens to be exactly 0
    pad = orb.border_padding(image)
    assert pad[:, :3].all() and not pad[10, 10] and pad.sum() == 60


def test_dropouts_are_runs_not_lone_noise_pixels():
    image = np.full((5, 40), 3.0, dtype=np.float32)
    floor = config.NORMALIZE_PEDESTAL_FLOOR_DN
    image[1, 5 : 5 + config.ORB_DROPOUT_MIN_RUN_PX] = -32767.0
    image[3, 20] = floor - 5  # one noisy pixel under the floor
    d = orb.dropouts(image)
    assert d[1].sum() == config.ORB_DROPOUT_MIN_RUN_PX and not d[3].any()


def test_blur_does_not_spread_a_dropout_value():
    ramp = np.tile(np.linspace(0, 400, 200, dtype=np.float32), (200, 1)) + 50.0
    holed = ramp.copy()
    holed[100, 100] = -32767.0
    a, b = (
        orb.build_view(ramp, Transform(1.0, 0.0, 100.0, 100.0)),
        orb.build_view(holed, Transform(1.0, 0.0, 100.0, 100.0)),
    )
    diff = np.abs(a.image.astype(int) - b.image.astype(int))
    assert diff.max() <= 40  # clamped to the floor before the blur, not a dark crater


def test_view_pixels_map_back_to_source_pixels():
    image = np.full((1000, 1000), 50.0, dtype=np.float32)
    image[300:310, 700:710] = 1000.0
    base = Transform(2.0, 0.0, 400.0, 600.0)
    view = orb.build_view(image, base)
    row, col = blob_location(view.image.astype(np.float32))
    source = np.array([row + view.origin_row, col + view.origin_col]) / 2.0 + [400.0, 600.0]
    assert np.linalg.norm(source - [304.5, 704.5]) < 1.5


@pytest.mark.parametrize("rotation,zoom", [(0.0, 1.0), (30.0, 1.0), (-115.0, 0.66), (20.0, 3.0)])
def test_rotated_coordinates_match_the_real_renderer(rotation, zoom):
    image = np.zeros((1000, 1000), dtype=np.float32)
    image[428:433, 608:613] = 1000.0
    canvas = export.place_on_canvas(image, zoom, rotation, 470.0, 520.0, canvas=2000)
    v = orb.view_positions(np.array([[430.0, 610.0]]), Transform(zoom, rotation, 470.0, 520.0))
    predicted = orb.to_rotated(v[0], rotation) + 1000.0
    assert np.linalg.norm(blob_location(canvas) - predicted) < 2.0
    assert np.allclose(orb.from_rotated(orb.to_rotated(v, rotation), rotation), v)


def _kp(image, base=BASE):
    return orb.detect(orb.build_view(image, base), base)


def test_shift_recovers_a_known_shift_with_the_sign_placement_needs():
    """Real ORB on a shifted scene, under rotation and zoom: applying the measured
    shift must line both frames up in the real renderer."""
    scene = textured_scene()
    moved = np.roll(scene, (24, -18), axis=(0, 1))
    zoom, rotation = 1.3, 25.0
    base = Transform(zoom, rotation, 500.0, 500.0)
    a, b = _kp(scene, base), _kp(moved, base)
    ia, ib, _ = orb.match_descriptors(a.descriptors, b.descriptors)
    va, vb = orb.view_positions(a.source_rc[ia], base), orb.view_positions(b.source_rc[ib], base)
    shift = orb.measure_shift(va, vb, rotation, rotation, orb.vote_tolerance(zoom, zoom))
    assert shift.n_inliers > 50 and align.link_is_usable(shift.n_inliers, shift.n_runner_up)
    x = orb.from_rotated(shift.d, rotation)
    center = (500.0 + x[0] / zoom, 500.0 + x[1] / zoom)
    assert center == pytest.approx((524.0, 482.0), abs=1.0)
    p = export.place_on_canvas(scene, zoom, rotation, 500.0, 500.0, canvas=800)
    q = export.place_on_canvas(moved, zoom, rotation, center[0], center[1], canvas=800)
    assert np.corrcoef(p.ravel(), q.ravel())[0, 1] > 0.95


def test_similarity_fit_recovers_a_rotation_the_schedule_missed():
    """Frame b is the scene rotated by 3 degrees the schedule does not know about:
    the fit sees it, and `rotation_error` reports it as delta_a - delta_b."""
    import cv2

    scene = textured_scene()
    m = cv2.getRotationMatrix2D((500.0, 500.0), 3.0, 1.0)
    turned = cv2.warpAffine(scene, m, (1000, 1000), flags=cv2.INTER_LINEAR)
    a, b = _kp(scene), _kp(turned)
    ia, ib, _ = orb.match_descriptors(a.descriptors, b.descriptors)
    fit = orb.fit_similarity(
        orb.view_positions(a.source_rc[ia], BASE), orb.view_positions(b.source_rc[ib], BASE)
    )
    assert fit.inliers > 50 and abs(fit.scale - 1.0) < 0.01
    assert abs(fit.rot_deg) == pytest.approx(3.0, abs=0.1)
    assert orb.rotation_error(fit.rot_deg, 0.0, 0.0) == pytest.approx(fit.rot_deg)


def test_unrelated_images_do_not_make_a_usable_link():
    a, b = _kp(textured_scene(seed=1)), _kp(textured_scene(seed=2))
    ia, ib, _ = orb.match_descriptors(a.descriptors, b.descriptors)
    s = orb.measure_shift(
        orb.view_positions(a.source_rc[ia], BASE),
        orb.view_positions(b.source_rc[ib], BASE),
        0.0,
        0.0,
        orb.vote_tolerance(1.0, 1.0),
    )
    assert not align.link_is_usable(s.n_inliers, s.n_runner_up)


def test_blemish_map_flags_a_recurring_spot_not_a_broad_hump():
    rng = np.random.default_rng(4)
    frames = []
    for _ in range(300):
        hump = rng.normal(500, 60, (200, 2))  # Saturn: broad, everywhere near the middle
        spot = np.array([[123.0, 877.0]])  # a blemish: the same pixel every frame
        frames.append(np.vstack([hump, spot]).astype(np.float32))
    counts = orb.count_map(frames)
    flagged = orb.flag_bins(counts, len(frames))
    assert orb.is_blemished(np.array([[123.0, 877.0]]), flagged).all()
    assert orb.is_blemished(np.array([[500.0, 500.0]]), flagged).sum() == 0


# --------------------------------------------------------------------------
# align: the solver, the review, the rotation solve, the ring-axis gate
# --------------------------------------------------------------------------


def _links(triples):
    return align.Links(
        i=np.array([t[0] for t in triples]),
        j=np.array([t[1] for t in triples]),
        d=np.array([[t[2], 0.0] for t in triples], dtype=float),
        weight=np.ones(len(triples)),
    )


def test_robust_solve_recovers_truth_and_isolates_a_bad_link():
    links = _links(
        [(0, 1, 10), (1, 2, 5), (2, 3, -3), (3, 4, 8), (0, 2, 15), (1, 3, 60), (2, 4, 5)]
    )
    result = align.solve(5, links, {0: np.zeros(2)}, {})
    assert result.y[:, 0] == pytest.approx([0.0, 10.0, 15.0, 12.0, 20.0], abs=1.0)
    assert result.robust_weight[5] < 0.05


def test_a_pin_holds_and_carries_along_the_links():
    links = _links([(0, 1, 5), (1, 2, 5), (2, 3, 5)])
    result = align.solve(4, links, {2: np.array([100.0, -50.0])}, {}, robust_schedule=())
    assert result.y[2] == pytest.approx([100.0, -50.0], abs=1e-2)
    assert result.y[0, 0] == pytest.approx(90.0, abs=1e-2)


def test_review_kinds():
    """Two linked groups: 0-3 and 9 (pinned at 0 and 9) and 5-8 (no pin); frame 4
    unlinked; pins 0 and 9 disagree with each other through their links by 60 px."""
    links = _links(
        [
            (0, 1, 5),
            (1, 2, 5),
            (2, 3, 5),
            (0, 2, 10),
            (5, 6, 3),
            (6, 7, 3),
            (5, 7, 6),
            (7, 8, 2),
            (3, 9, 1),
            (2, 9, 6),
            (1, 9, 11),
        ]
    )
    anchors = {0: np.zeros(2), 9: np.array([76.0, 0.0])}
    result = align.solve(10, links, anchors, {})
    rev = align.review(10, links, result, anchors, {})
    assert rev.kind[4] == "no_links"
    # two pins that disagree by 60 px through their links: 1-3 follow pin 9 (three links
    # to it, two to pin 0), so the film breaks at 0, whose two links are both off
    assert rev.kind[0] == "pin_conflict" and rev.pin_link_px[0] > 25
    assert "2 of 2 links" in rev.note[0]
    assert rev.kind[9] is None and rev.pin_link_px[9] < 1
    # the middle frame of the group 5-8 is the one suggested for a pin
    assert rev.kind[7] == "loose_group" and "group of 4 frames (5-8)" in rev.note[7]
    assert rev.kind[6] == "few_links"
    assert rev.good_links[4] == 0 and rev.component_size[4] == 1
    assert not rev.component_pinned[6] and rev.component_pinned[1]


def test_rotation_solve_finds_a_planted_episode_and_smoothing_keeps_the_filter_pattern():
    rng = np.random.default_rng(9)
    n = 200
    truth = np.zeros(n)
    truth[80:130] = np.where(np.arange(50) % 2 == 0, -2.5, 0.5)  # two filters disagree
    ii, jj = [], []
    for i in range(n):
        for off in (1, 2, 3, 5):
            if i + off < n:
                ii.append(i)
                jj.append(i + off)
    ii, jj = np.array(ii), np.array(jj)
    err = truth[ii] - truth[jj] + rng.normal(0, 0.05, len(ii))
    inl = np.full(len(ii), 60.0)
    weak = align.solve_rotation(n, ii, jj, err, inl, config.ROTFIX_PRIOR_WEIGHT)
    filters = np.array(["VIOLET" if k % 2 == 0 else "ORANGE" for k in range(n)])
    smoothed = align.smooth_by_filter(weak.raw, weak.supported, filters)
    strong = align.solve_rotation(n, ii, jj, err, inl, config.ROTFIX_DETECT_PRIOR_WEIGHT)
    episodes = align.find_episodes(
        align.smooth_by_filter(strong.raw, strong.supported, filters), strong.supported
    )
    assert episodes and episodes[0][0] <= 82 and episodes[0][1] >= 126
    inside = slice(84, 124)  # starts on an even (VIOLET, -2.5) frame
    assert np.median(smoothed[inside][::2] - smoothed[inside][1::2]) == pytest.approx(-3.0, abs=0.3)


def test_the_ring_axis_gate_accepts_a_steadying_correction_only():
    def m(before, after):
        return align.AxisMeasure(before, after, True)

    steadier = [m(10 + (k % 2) * 3, 10.0) for k in range(20)]
    worse = [m(10.0, 10 + (k % 2) * 3) for k in range(20)]
    context = [m(10.0, 10.0)] * 10
    assert align.episode_accepted(align.axis_scatter(steadier, context))
    assert not align.episode_accepted(align.axis_scatter(worse, context))
    assert align.axis_scatter(steadier[:3], context) is None  # too few frames to judge
    assert not align.episode_accepted(None)


def test_long_axis_turns_with_the_render_rotation():
    """Saturn and its rings as a bright ellipse: the measured axis follows the
    rotation the frame is placed at, which is what the gate relies on."""
    image = np.zeros((1000, 1000), dtype=np.float32)
    rr, cc = np.indices(image.shape)
    image[((rr - 500) / 40.0) ** 2 + ((cc - 500) / 160.0) ** 2 <= 1] = 1.0
    at = Transform(1.0, 0.0, 500.0, 500.0)
    m = align.measure_axis(image, at, 10.0)
    assert m.usable
    assert abs(align.wrap_axis(m.after - m.before)) == pytest.approx(10.0, abs=0.5)


@pytest.mark.parametrize("rotation,zoom", [(0.0, 1.0), (40.0, 1.0), (-100.0, 0.66), (20.0, 3.0)])
def test_pane_render_matches_the_real_renderer(rotation, zoom):
    image = np.zeros((1000, 1000), dtype=np.float32)
    image[420:441, 600:621] = 1000.0
    real = export.place_on_canvas(image, zoom, rotation, 470.0, 520.0, canvas=2000)
    pane = align.place(image, Transform(zoom, rotation, 470.0, 520.0), 640, fill=0.0)
    in_canvas = blob_location(pane) * config.EXPORT_CANVAS_SIZE / 640.0
    assert np.linalg.norm(in_canvas - blob_location(real)) < 3.0


# --------------------------------------------------------------------------
# the six stages, end to end on a synthetic film
# --------------------------------------------------------------------------

NA = config.INSTRUMENT_NA
SHIFTS = [(0, 0), (12, -7), (20, -15), (31, -20), (35, -32), (44, -40)]  # source px, true


@pytest.fixture
def scene_film(tmp_path):
    """Six September narrow-angle frames: one textured scene, each frame shifted by a
    known amount, all with the same base (so the base is wrong by the shift)."""
    conn = db.connect(tmp_path / "film.sqlite")
    for schema in (METADATA_SCHEMA, SPICE_SCHEMA, SCALED_SCHEMA, NORM_SCHEMA, COG_SCHEMA):
        conn.executescript(schema)
    images = tmp_path / "images"
    images.mkdir()
    scene = textured_scene(1200)
    pids = [f"SCENE{i}_GEOMED" for i in range(len(SHIFTS))]
    for i, (pid, (dr, dc)) in enumerate(zip(pids, SHIFTS, strict=True)):
        # the scene content moves by (dr, dc), so the frame's true centre is base + shift
        img = scene[100 - dr : 1100 - dr, 100 - dc : 1100 - dc].copy()
        with open(pickle_path(images, pid), "wb") as f:
            pickle.dump(img, f, protocol=5)
        conn.execute(
            "INSERT INTO image_metadata (product_id, image_time, instrument_name, filter_name, "
            "is_used) VALUES (?, ?, ?, 'CLEAR', 1)",
            (pid, dt.datetime(1980, 9, 1, i, tzinfo=dt.UTC), NA),
        )
        conn.execute(
            "INSERT INTO saturn_centered_scaled (product_id, regime, centering, zoom, "
            "rotation_deg, center_row, center_col) VALUES (?, 'A', 'saturn', 1.0, 0.0, 500, 500)",
            (pid,),
        )
        conn.execute("INSERT INTO histogram_norm VALUES (?, 0.0, 1000.0)", (pid,))
    conn.commit()
    yield conn, images, pids
    conn.close()


def test_the_stages_recover_known_shifts_with_one_pin(scene_film):
    """Pin the first frame where it truly is; every other frame must land where its
    content truly is, through features, blemishes, matches, rotation fix, links
    and the solve -- the path the film is rendered from."""
    conn, images, pids = scene_film
    run_alignment(conn, images)
    seq = placement.FrameSequence.load(conn)
    for pid, (dr, dc) in zip(pids, SHIFTS, strict=True):
        t = seq.transform(pid)
        # no pins yet: the shifts are known only relative to each other
        t0 = seq.transform(pids[0])
        assert (t.center_row - t0.center_row, t.center_col - t0.center_col) == pytest.approx(
            (dr, dc), abs=1.0
        ), pid
    rows = {r["product_id"]: r for r in conn.execute("SELECT * FROM orb_solve")}
    assert all(r["good_links"] >= 3 for r in rows.values())
    assert conn.execute("SELECT SUM(ABS(applied_delta_deg)) FROM rotation_fix").fetchone()[0] == 0

    # a pin on frame 0, at its true centre, moves every linked frame with it
    from voyager_flyby import annotate

    annotate.ensure_schema(conn)
    conn.execute(
        "INSERT INTO register_override (product_id, pin_center_row, pin_center_col, "
        "rotation_delta_deg, scale_factor, updated_at) VALUES (?, 500, 500, 0, 1, '')",
        (pids[0],),
    )
    conn.commit()
    assert OrbMatchesStage().pending(conn) == set()  # a pin re-matches nothing
    run_alignment(conn, images)
    seq = placement.FrameSequence.load(conn)
    for pid, (dr, dc) in zip(pids, SHIFTS, strict=True):
        t = seq.transform(pid)
        assert (t.center_row, t.center_col) == pytest.approx((500 + dr, 500 + dc), abs=1.0), pid


def test_matches_are_redone_only_for_frames_whose_keypoints_changed(scene_film):
    conn, images, pids = scene_film
    run_alignment(conn, images)
    stage = OrbMatchesStage()
    assert stage.pending(conn) == set()
    # frame 3's surviving keypoints change: it and every frame whose pairs reach it
    conn.execute(
        "UPDATE orb_blemishes SET kept_digest = 'changed' WHERE product_id = ?", (pids[3],)
    )
    assert stage.pending(conn) == set(pids[:4])


def test_links_are_carried_over_unless_something_they_used_changed(scene_film, capsys):
    conn, images, pids = scene_film
    run_alignment(conn, images)
    before = {
        (r["product_id"], r["product_id_b"]): (r["d_row"], r["d_col"])
        for r in conn.execute("SELECT * FROM orb_links")
    }
    # a pin that sets a rotation on frame 2 changes the rotation its pairs vote under
    from voyager_flyby import annotate

    annotate.ensure_schema(conn)
    conn.execute(
        "INSERT INTO register_override (product_id, pin_center_row, pin_center_col, "
        "rotation_delta_deg, scale_factor, updated_at) VALUES (?, 520, 485, 1.5, 1, '')",
        (pids[2],),
    )
    conn.commit()
    capsys.readouterr()
    run_alignment(conn, images)
    out = capsys.readouterr().out
    touching = sum(1 for a, b in before if pids[2] in (a, b))
    assert f"{touching} voted, {len(before) - touching} carried over" in out
    rot = conn.execute(
        "SELECT rot_a_deg FROM orb_links WHERE product_id = ?", (pids[2],)
    ).fetchone()[0]
    assert rot == pytest.approx(1.5)


def test_pin_rotation_rule_is_shared_by_the_solve_and_the_film():
    pin = Pin(1.0, 2.0, -2.5, 1.0)
    assert placement.effective_rotation(19.8, -2.9, pin) == pytest.approx(17.3)
    assert placement.effective_rotation(19.8, -2.9, None) == pytest.approx(16.9)


def test_a_second_run_with_nothing_changed_recomputes_nothing(scene_film, capsys):
    conn, images, _ = scene_film
    run_alignment(conn, images)
    capsys.readouterr()
    run_alignment(conn, images)
    out = capsys.readouterr().out
    assert "[orb_features] 6 film frames, 0 to do" in out
    assert "[orb_matches] 6 film frames, 0 to match" in out
    for name in ("orb_blemishes", "rotation_fix", "orb_links", "orb_solve"):
        assert f"[{name}] up to date" in out, name


def test_turn_40_leaves_register_s_fingerprint_alone():
    """`placement` reads PIN_ROTATION_TOL_DEG since turn 40; `register` and
    `register_jump` reach placement but never apply a pin, so a change there must not
    dirty them (a 46-minute re-run)."""
    from voyager_flyby import pipeline

    stages = pipeline.registry()
    for name in ("register", "register_jump"):
        assert "PIN_ROTATION_TOL_DEG" not in stages[name].config_keys(), name
