"""Tests for `annotate_server.py` via Flask's test client -- no real HTTP."""

import datetime as dt
import pickle
import sqlite3

import numpy as np
import pytest
from PIL import Image

from voyager_flyby import annotate, config, db
from voyager_flyby.annotate_server import _edit_state, create_app
from voyager_flyby.stages.ingest import SCHEMA as METADATA_SCHEMA
from voyager_flyby.stages.ingest import pickle_path
from voyager_flyby.stages.normalize import SCHEMA as NORM_SCHEMA
from voyager_flyby.stages.orb_solve import SCHEMA as ORB_SOLVE_SCHEMA
from voyager_flyby.stages.register import SCHEMA as REGISTER_SCHEMA
from voyager_flyby.stages.register_jump import SCHEMA as REGISTER_JUMP_SCHEMA
from voyager_flyby.stages.rotation_fix import SCHEMA as ROTATION_FIX_SCHEMA
from voyager_flyby.stages.saturn_centered_scaled import SCHEMA as SCALED_SCHEMA
from voyager_flyby.stages.spice import SCHEMA_GEOMETRY

CAMERA = config.INSTRUMENT_WA  # 1980-11-12 falls in the WA camera window


def _frame(conn, images_dir, pid, hour, *, e=None, delta_e=None, bright_at=None, review=None):
    conn.execute(
        "INSERT INTO image_metadata (product_id, image_time, instrument_name, filter_name, "
        "is_used) VALUES (?, ?, ?, 'CLEAR', 1)",
        (pid, dt.datetime(1980, 11, 12, hour, tzinfo=dt.UTC), CAMERA),
    )
    conn.execute("INSERT INTO histogram_norm VALUES (?, 0.0, 255.0)", (pid,))
    conn.execute(
        "INSERT INTO saturn_centered_scaled (product_id, regime, centering, zoom, "
        "rotation_deg, center_row, center_col) VALUES (?, 'A', 'saturn', 1.0, 0.0, 500.0, 500.0)",
        (pid,),
    )
    conn.execute(
        "INSERT INTO spice_geometry (product_id, has_pointing, saturn_col, saturn_row, "
        "saturn_eq_radius_px, saturn_polar_radius_px, pole_pos_angle_deg) "
        "VALUES (?, 1, 500.0, 500.0, 50.0, 40.0, 0.0)",
        (pid,),
    )
    conn.execute(
        "INSERT INTO register (product_id, drow, dcol, canvas_drow, canvas_dcol, status, "
        "chain_id) VALUES (?, 0.0, 0.0, 0.0, 0.0, ?, 1)",
        (pid, "seeded" if delta_e is None else "chained"),
    )
    conn.execute(
        "INSERT INTO register_jump (product_id, e, delta_e, shift_px, dtarget_px, attribution) "
        "VALUES (?, ?, ?, 10.0, 10.0, 'both')",
        (pid, e, delta_e),
    )
    conn.execute(
        "INSERT INTO rotation_fix (product_id, frame_index, applied_delta_deg) VALUES (?, ?, 0.0)",
        (pid, hour),
    )
    conn.execute(
        "INSERT INTO orb_solve (product_id, frame_index, y_row, y_col, canvas_drow, canvas_dcol, "
        "drow, dcol, rotation_deg, pinned, n_links, good_links, component, component_size, "
        "component_pinned, review_kind, review_note) "
        "VALUES (?, ?, 0, 0, 0, 0, 0, 0, 0, 0, 1, 1, 0, 1, 0, ?, ?)",
        (pid, hour, review, None if review is None else "1 good link(s)"),
    )
    image = np.full((1000, 1000), 50.0, dtype=np.float32)
    if bright_at is not None:
        r, c = bright_at
        image[r - 15 : r + 15, c - 15 : c + 15] = 220.0
    with open(pickle_path(images_dir, pid), "wb") as f:
        pickle.dump(image, f, protocol=5)


@pytest.fixture
def app_and_db(tmp_path, images_dir):
    db_path = tmp_path / "test.sqlite"
    conn = db.connect(db_path)
    for schema in (
        METADATA_SCHEMA,
        NORM_SCHEMA,
        SCALED_SCHEMA,
        SCHEMA_GEOMETRY,
        REGISTER_SCHEMA,
        REGISTER_JUMP_SCHEMA,
        ORB_SOLVE_SCHEMA,
        ROTATION_FIX_SCHEMA,
    ):
        conn.executescript(schema)
    _frame(conn, images_dir, "F0", 0, bright_at=(500, 500))
    _frame(
        conn, images_dir, "F1", 1, e=400.0, delta_e=400.0, bright_at=(500, 500), review="few_links"
    )
    _frame(
        conn, images_dir, "F2", 2, e=100.0, delta_e=100.0, bright_at=(500, 500), review="few_links"
    )
    conn.commit()
    conn.close()

    def conn_factory() -> sqlite3.Connection:
        return db.connect(db_path)

    app = create_app(
        conn_factory, images_dir=images_dir, marked_bad_json=tmp_path / "marked_bad.json"
    )
    app.config["TESTING"] = True
    return app, db_path


@pytest.fixture
def client(app_and_db):
    app, _ = app_and_db
    return app.test_client()


def test_index_serves_the_page(client):
    resp = client.get("/")
    assert resp.status_code == 200
    assert b"<html" in resp.data.lower()


def test_group_returns_the_reviewed_frames(client):
    resp = client.get("/api/group?kind=all")
    assert resp.status_code == 200
    pids = [f["product_id"] for f in resp.get_json()["frames"]]
    assert pids == ["F1", "F2"]  # F0 has no review kind
    assert client.get("/api/group?kind=no_links").get_json()["frames"] == []


def test_group_defaults_to_all_and_refuses_an_unknown_kind(client):
    resp = client.get("/api/group")
    assert resp.status_code == 200  # does not error without query params
    assert len(resp.get_json()["frames"]) == 2
    assert client.get("/api/group?kind=nope").status_code == 400


def test_frame_metadata_includes_prior_and_ellipse(client):
    resp = client.get("/api/frame/F1")
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["prior_product_id"] == "F0"
    assert body["frame_number"] == 1
    assert body["good_links"] == 1
    assert body["review_kind"] == "few_links"
    assert body["review_note"] == "1 good link(s)"
    assert body["canvas_size"] == config.EXPORT_CANVAS_SIZE
    half = config.EXPORT_CANVAS_SIZE / 2.0
    xs = [p[0] for p in body["ellipse"]]
    ys = [p[1] for p in body["ellipse"]]
    assert np.mean(xs) == pytest.approx(half, abs=1.5)
    assert np.mean(ys) == pytest.approx(half, abs=1.5)


def test_frame_metadata_404_for_unknown_product(client):
    resp = client.get("/api/frame/NOPE")
    assert resp.status_code == 404


def test_frame_edit_state_defaults_then_reflects_a_saved_override(app_and_db, client):
    resp = client.get("/api/frame/F1")
    assert resp.get_json()["edit_state"] == {
        "canvas_drow": 0.0,
        "canvas_dcol": 0.0,
        "rotation_delta_deg": 0.0,
        "scale_factor": 1.0,
    }
    _, db_path = app_and_db
    conn = db.connect(db_path)
    _save_delta(conn, "F1", 7.0, 0.0)
    conn.close()
    resp = client.get("/api/frame/F1")
    assert resp.get_json()["edit_state"]["canvas_drow"] == pytest.approx(7.0, abs=1e-9)


def _save_delta(conn, pid, drow, dcol, *, rot=0.0, scale=1.0):
    return annotate.save_from_delta(
        conn,
        pid,
        canvas_drow=drow,
        canvas_dcol=dcol,
        rotation_delta_deg=rot,
        scale_factor=scale,
        auto_refined=False,
        e_at_flag=None,
        delta_e_at_flag=None,
        attribution_at_flag=None,
    )


def test_edit_state_inverts_the_save_conversion(app_and_db):
    """Delta -> pin (save) -> delta (edit state) is the identity to 1e-9, at a
    zoom that is not 1, with an ORB position under the frame and a rotation
    correction on it."""
    _, db_path = app_and_db
    conn = db.connect(db_path)
    conn.execute("UPDATE saturn_centered_scaled SET zoom = 2.75, rotation_deg = -7.0")
    conn.execute(
        "UPDATE orb_solve SET drow = 13.25, dcol = -41.5, canvas_drow = 36.4375, "
        "canvas_dcol = -114.125"
    )
    conn.execute("UPDATE rotation_fix SET applied_delta_deg = -1.8")
    conn.commit()
    rng = np.random.default_rng(31)
    for _ in range(25):
        delta = {
            "canvas_drow": float(rng.uniform(-900, 900)),
            "canvas_dcol": float(rng.uniform(-900, 900)),
            "rotation_delta_deg": float(rng.uniform(-5, 5)),
            "scale_factor": float(rng.uniform(0.8, 1.2)),
        }
        _save_delta(
            conn,
            "F1",
            delta["canvas_drow"],
            delta["canvas_dcol"],
            rot=delta["rotation_delta_deg"],
            scale=delta["scale_factor"],
        )
        ctx = annotate.frame_context(conn, "F1")
        state = _edit_state(annotate.get_override(conn, "F1"), ctx)
        for k, v in delta.items():
            assert state[k] == pytest.approx(v, abs=1e-9), k
    conn.close()


def test_edit_state_follows_the_pin_when_the_position_moves(app_and_db, client):
    """The pin is what was approved: after the ORB position moves under a pinned
    frame, the edit state is the delta that still lands on the pin."""
    _, db_path = app_and_db
    conn = db.connect(db_path)
    _save_delta(conn, "F1", 7.0, 0.0)
    # zoom 1, so drow and canvas_drow are equal
    conn.execute("UPDATE orb_solve SET drow = 5.0, canvas_drow = 5.0 WHERE product_id = 'F1'")
    conn.commit()
    conn.close()
    state = client.get("/api/frame/F1").get_json()["edit_state"]
    assert state["canvas_drow"] == pytest.approx(2.0, abs=1e-9)


def test_ellipse_endpoint_moves_with_candidate_translation(client):
    base = client.get("/api/frame/F1/ellipse").get_json()["points"]
    moved = client.get("/api/frame/F1/ellipse?canvas_drow=20&canvas_dcol=0").get_json()["points"]
    base_y = np.mean([p[1] for p in base])
    moved_y = np.mean([p[1] for p in moved])
    assert abs(moved_y - base_y) > 5  # a real, visible shift


def test_current_and_prior_png_are_valid_images_of_canvas_size(client):
    resp = client.get("/api/frame/F1/current.png")
    assert resp.status_code == 200
    img = Image.open(__import__("io").BytesIO(resp.data))
    assert img.size == (config.EXPORT_CANVAS_SIZE, config.EXPORT_CANVAS_SIZE)

    resp = client.get("/api/frame/F1/prior.png")
    assert resp.status_code == 200
    img = Image.open(__import__("io").BytesIO(resp.data))
    assert img.size == (config.EXPORT_CANVAS_SIZE, config.EXPORT_CANVAS_SIZE)


def test_current_png_moves_with_candidate_translation(client):
    """The green (current-frame) image itself -- not just the predicted-limb
    ellipse -- must visibly shift for a candidate edit state, matching
    `annotate_server`'s own docstring: the frontend re-renders the real
    image rather than approximating the correction client-side."""

    def centroid(resp):
        arr = np.array(Image.open(__import__("io").BytesIO(resp.data)))
        green = arr[:, :, 1].astype(np.float64)
        ys, xs = np.nonzero(green > green.max() / 2)
        return ys.mean(), xs.mean()

    base_row, base_col = centroid(client.get("/api/frame/F1/current.png"))
    moved_row, moved_col = centroid(
        client.get("/api/frame/F1/current.png?canvas_drow=40&canvas_dcol=0")
    )
    assert abs(moved_row - base_row) > 20
    assert abs(moved_col - base_col) < 5


def _red_centroid(resp):
    arr = np.array(Image.open(__import__("io").BytesIO(resp.data)))
    red = arr[:, :, 0].astype(np.float64)
    ys, xs = np.nonzero(red > red.max() / 2)
    return ys.mean(), xs.mean()


def test_prior_png_renders_the_prior_frames_stored_pin(app_and_db, client):
    """`prior.png` shows the predecessor at its effective placement: a pin on
    F0 (F1's prior) must move the red pixels, by exactly the pinned shift
    (zoom 1: the pin 40 source px down puts the content 40 canvas px up)."""
    base_row, base_col = _red_centroid(client.get("/api/frame/F1/prior.png"))
    _, db_path = app_and_db
    conn = db.connect(db_path)
    _save_delta(conn, "F0", 40.0, 0.0)
    conn.close()
    row, col = _red_centroid(client.get("/api/frame/F1/prior.png"))
    assert row == pytest.approx(base_row - 40.0, abs=1.5)
    assert col == pytest.approx(base_col, abs=1.5)


def test_prior_png_404_for_the_first_frame(client):
    resp = client.get("/api/frame/F0/prior.png")
    assert resp.status_code == 404


def test_auto_register_endpoint_recovers_a_shift(app_and_db, client, images_dir):
    """F1's pickle is overwritten with its bright patch shifted +6/-4 canvas px
    from F0's (zoom=1, so canvas px == source px) -- a manual placement close
    to that true shift, refined server-side, should land on it."""
    image = np.full((1000, 1000), 50.0, dtype=np.float32)
    image[491:521, 481:511] = 220.0  # centre (506, 496): +6 row, -4 col from F0's (500, 500)
    with open(pickle_path(images_dir, "F1"), "wb") as f:
        pickle.dump(image, f, protocol=5)

    resp = client.post(
        "/api/frame/F1/auto-register", json={"canvas_drow": 5.0, "canvas_dcol": -3.0}
    )
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["canvas_drow"] == pytest.approx(6.0, abs=1.0)
    assert body["canvas_dcol"] == pytest.approx(-4.0, abs=1.0)


def test_auto_register_404_without_a_prior_frame(client):
    resp = client.post("/api/frame/F0/auto-register", json={"canvas_drow": 0.0, "canvas_dcol": 0.0})
    assert resp.status_code == 400


def test_save_endpoint_persists_and_stamps_jump_metrics(client):
    resp = client.post(
        "/api/frame/F1/save",
        json={
            "canvas_drow": 3.0,
            "canvas_dcol": -2.0,
            "rotation_delta_deg": 1.0,
            "scale_factor": 1.01,
        },
    )
    assert resp.status_code == 200
    body = resp.get_json()
    # stored as a pin (zoom 1, base centre 500, no register offset) ...
    assert body["pin_center_row"] == 503.0
    assert body["pin_center_col"] == 498.0
    assert body["rotation_delta_deg"] == 1.0
    assert body["scale_factor"] == 1.01
    assert body["authored_base_zoom"] == 1.0
    assert body["authored_base_center_row"] == 500.0
    assert body["authored_register_drow"] == 0.0
    assert body["authored_position_drow"] == 0.0
    assert body["authored_rotation_fix_deg"] == 0.0
    # ... which converts back to the delta that was sent
    assert body["edit_state"]["canvas_drow"] == pytest.approx(3.0, abs=1e-9)
    assert body["edit_state"]["canvas_dcol"] == pytest.approx(-2.0, abs=1e-9)
    assert body["e_at_flag"] == 400.0
    assert body["delta_e_at_flag"] == 400.0
    assert body["attribution_at_flag"] == "both"

    # reflected back by the group listing and the frame endpoint
    group = client.get("/api/group").get_json()["frames"]
    assert next(f for f in group if f["product_id"] == "F1")["has_override"] is True
    state = client.get("/api/frame/F1").get_json()["edit_state"]
    assert state["canvas_drow"] == pytest.approx(3.0, abs=1e-9)
    assert state["scale_factor"] == 1.01


def test_save_endpoint_404_for_a_frame_outside_the_film(client):
    resp = client.post("/api/frame/NOPE/save", json={"canvas_drow": 1.0, "canvas_dcol": 1.0})
    assert resp.status_code == 404


def test_mark_bad_toggles_a_mark_in_the_file_and_shows_in_group_and_frame(app_and_db, client):
    app, db_path = app_and_db
    marks_path = db_path.parent / "marked_bad.json"
    assert not client.get("/api/frame/F2").get_json()["marked_bad"]

    resp = client.post("/api/frame/F2/bad", json={"bad": True})
    assert resp.status_code == 200 and resp.get_json()["marked_bad"] is True
    marks = annotate.load_marked_bad(marks_path)
    assert list(marks) == ["F2"]
    assert marks["F2"]["frame"] == 2 and marks["F2"]["review_kind"] == "few_links"
    assert "marked_at" in marks["F2"]
    assert client.get("/api/frame/F2").get_json()["marked_bad"] is True
    flags = {
        f["product_id"]: f["marked_bad"] for f in client.get("/api/group").get_json()["frames"]
    }
    assert flags == {"F1": False, "F2": True}

    client.post("/api/frame/F2/bad", json={"bad": False})
    assert annotate.load_marked_bad(marks_path) == {}
    assert not client.get("/api/frame/F2").get_json()["marked_bad"]


def test_mark_bad_404_for_a_frame_outside_the_film(app_and_db, client):
    _, db_path = app_and_db
    assert client.post("/api/frame/NOPE/bad", json={"bad": True}).status_code == 404
    assert not (db_path.parent / "marked_bad.json").exists()
