"""Tests for `tune_dwell_server.py` via Flask's test client -- no real HTTP."""

import io
import json
import pickle
import sqlite3

import numpy as np
import pytest
from PIL import Image

from voyager_flyby import config, export, tone, tune_dwell
from voyager_flyby.stages.ingest import pickle_path
from voyager_flyby.tune_dwell_server import create_app

T = tone.Tone("bump", 20, 800, {"centre": 0.6, "width": 0.1, "amount": 3.0})


def _image(seed, size):
    rng = np.random.default_rng(seed)
    return rng.integers(-5, 1000, (size, size)).astype(np.float32)


@pytest.fixture
def tool(tmp_path):
    images = tmp_path / "images"
    images.mkdir()
    imgs = {"A_GEOMED": _image(1, 120), "B_GEOMED": _image(2, config.EXPORT_SOURCE_SIZE)}
    for pid, a in imgs.items():
        with open(pickle_path(images, pid), "wb") as f:
            pickle.dump(a, f)
    db = tmp_path / "meta.sqlite"
    c = sqlite3.connect(db)
    c.execute(
        "CREATE TABLE image_metadata (product_id TEXT, image_time TEXT, "
        "instrument_name TEXT, filter_name TEXT, exposure_duration REAL)"
    )
    c.executemany(
        "INSERT INTO image_metadata VALUES (?, ?, ?, 'GREEN', 0.48)",
        [
            ("A_GEOMED", "1980-11-12T10:00:00+00:00", config.INSTRUMENT_WA),
            ("B_GEOMED", "1980-11-12T11:00:00+00:00", config.INSTRUMENT_NA),
        ],
    )
    c.commit()
    c.close()
    tuning, seq = tmp_path / "tuning.json", tmp_path / "sequence.json"
    tone.save_tuning(tuning, tone.Tuning("menu", list(imgs), {}, {"A_GEOMED": "hi"}))
    tune_dwell.write_play_list(seq, {"description": "play list", "sequence": []})
    app = create_app(lambda: sqlite3.connect(db), images, tuning, seq, available=set(imgs))
    return app.test_client(), imgs, tuning, seq


def q(t: tone.Tone) -> str:
    d = tone.to_json(t)
    parts = [f"curve={d['curve']}", f"black={d['black']}", f"white={d['white']}"]
    parts += [f"p_{k}={v}" for k, v in d.get("params", {}).items()]
    return "?" + "&".join(parts)


def png(resp) -> np.ndarray:
    assert resp.status_code == 200, resp.get_json()
    return np.asarray(Image.open(io.BytesIO(resp.data)))


def test_curves_and_the_menu(tool):
    client, imgs, _, _ = tool
    assert [c["name"] for c in client.get("/api/curves").get_json()] == list(tone.CURVES)
    menu = client.get("/api/stills").get_json()
    assert [s["product_id"] for s in menu] == list(imgs)
    assert menu[0] | {"time": None} == {
        "product_id": "A_GEOMED",
        "time": None,
        "camera": "WA",
        "filter": "GREEN",
        "exposure": 0.48,
        "note": "hi",
        "tuned": False,
        "selected": False,
    }


def test_an_untuned_still_reports_no_tone_and_its_default_points(tool):
    client, imgs, _, _ = tool
    d = client.get("/api/still/A_GEOMED").get_json()
    p1, p99 = tone.points(imgs["A_GEOMED"], tone.Tone())
    assert d["tone"] is None
    assert d["default_points"] == {"black": round(p1), "white": round(p99)}
    assert d["shape"] == [120, 120]


def test_a_still_not_on_the_menu_is_404(tool):
    client, _, _, _ = tool
    for path in ("", "/render.png", "/stats", "/dn.bin"):
        assert client.get(f"/api/still/NOPE{path}").status_code == 404


def test_renders_and_stats_are_tone_pys(tool):
    client, imgs, _, _ = tool
    a = imgs["A_GEOMED"]
    assert np.array_equal(
        png(client.get("/api/still/A_GEOMED/render.png")), tone.render(a, tone.Tone())
    )
    assert np.array_equal(
        png(client.get(f"/api/still/A_GEOMED/render.png{q(T)}")), tone.render(a, T)
    )
    stats = client.get(f"/api/still/A_GEOMED/stats{q(T)}").get_json()
    assert stats == json.loads(json.dumps(tone.histograms(a, T)))


def test_dn_bin_is_the_raw_frame(tool):
    client, imgs, _, _ = tool
    raw = client.get("/api/still/A_GEOMED/dn.bin").data
    assert np.array_equal(np.frombuffer(raw, "<f4").reshape(120, 120), imgs["A_GEOMED"])


def test_a_bad_tone_is_a_400_with_its_reason(tool):
    client, _, _, _ = tool
    r = client.get("/api/still/A_GEOMED/render.png?curve=power&black=0&white=10&p_g=99")
    assert r.status_code == 400 and "outside" in r.get_json()["error"]


def test_save_writes_both_files_and_the_menu_shows_it(tool):
    client, _, tuning, seq = tool
    r = client.post("/api/still/B_GEOMED/save", json={"tone": tone.to_json(T), "selected": True})
    assert r.status_code == 200, r.get_json()
    assert r.get_json()["tuned"] and r.get_json()["selected"]
    assert tone.load_tuning(tuning).tones == {"B_GEOMED": T}
    assert json.loads(seq.read_text())["sequence"] == [{"product_id": "B_GEOMED"}]
    assert client.get("/api/still/B_GEOMED").get_json()["tone"] == tone.to_json(T)


def test_a_bad_save_changes_nothing(tool):
    client, _, tuning, seq = tool
    before = tuning.read_text(), seq.read_text()
    bad = {"curve": "linear", "black": 9, "white": 9}
    r = client.post("/api/still/B_GEOMED/save", json={"tone": bad, "selected": True})
    assert r.status_code == 400 and "below white" in r.get_json()["error"]
    assert (tuning.read_text(), seq.read_text()) == before


def test_the_tools_picture_is_what_enters_the_films_placement(tool):
    """The path, not just the data: the PNG the page shows, decoded and put through
    the film's own placement, is the film's grey dwell canvas."""
    client, imgs, _, _ = tool
    shown = png(client.get(f"/api/still/B_GEOMED/render.png{q(T)}"))
    for zoom in (1.0, 2.0):
        film = export.render_dwell_canvas(imgs["B_GEOMED"], T, zoom)
        assert np.array_equal(export.place_dwell(shown, zoom), film)
