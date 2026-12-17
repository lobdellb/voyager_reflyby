"""Flask app for the grey dwell still tuning tool (`inv tune-dwell`, turn 46).

A thin JSON+PNG wrapper: every pixel and every histogram count comes from
`tone.py`, the module both films render grey stills with, so the page draws
numbers and pictures it is sent and does no tone maths of its own. The one
exception is the hover readout, which looks up raw DN in `dn.bin`.

The two input files are re-read on every request (they are small), so a hand
edit while the tool is open is seen on the next request. Pickles and each still's
sorted counted pixels are cached in-process: the slider sends a request on every
settled change, and re-sorting a million pixels each time would dominate.
"""

from __future__ import annotations

import functools
import io
import pickle
import sqlite3
from collections.abc import Callable
from pathlib import Path

import numpy as np
from flask import Flask, Response, jsonify, request, send_file, send_from_directory
from PIL import Image

from voyager_flyby import config, tone, tune_dwell
from voyager_flyby.stages.ingest import pickle_path

STATIC_DIR = Path(__file__).parent / "tune_dwell_static"


def tone_from_args(args) -> tone.Tone:
    """The tone a request names: `curve`, `black`, `white`, `p_<name>` per
    parameter. No `curve` means `Tone()`, the untuned still."""
    if "curve" not in args:
        return tone.Tone()
    d: dict = {"curve": args["curve"]}
    for k in ("black", "white"):
        if k in args:
            try:
                d[k] = float(args[k])
            except ValueError:
                raise ValueError(f"{k} must be a number") from None
    params = {k[2:]: v for k, v in args.items() if k.startswith("p_")}
    if params:
        d["params"] = params
    return tone.from_json(d)


def _png(gray: np.ndarray) -> Response:
    buf = io.BytesIO()
    Image.fromarray(gray, mode="L").save(buf, format="PNG", compress_level=1)
    buf.seek(0)
    return send_file(buf, mimetype="image/png")


def create_app(
    conn_factory: Callable[[], sqlite3.Connection],
    images_dir: Path | None = None,
    tuning_path: Path | None = None,
    sequence_path: Path | None = None,
    available: set[str] | None = None,
) -> Flask:
    """`conn_factory` is called per request and the connection closed after it.
    `available` (the dwell candidates) defaults to the labels file's."""
    images_dir = Path(images_dir or config.IMAGES_DIR)
    tuning_path = Path(tuning_path or config.DWELL_GREY_TUNING_JSON)
    sequence_path = Path(sequence_path or config.DWELL_SEQUENCE_JSON)
    app = Flask(__name__, static_folder=str(STATIC_DIR), static_url_path="")

    @functools.lru_cache(maxsize=48)
    def image(pid: str) -> np.ndarray:
        with open(pickle_path(images_dir, pid), "rb") as f:
            return np.asarray(pickle.load(f), dtype=np.float32)

    @functools.lru_cache(maxsize=48)
    def counted(pid: str) -> np.ndarray:
        return tone.counted_values(image(pid))

    def menu() -> tone.Tuning:
        return tone.load_tuning(tuning_path)

    def on_menu(pid: str) -> tone.Tuning | None:
        tuning = menu()
        return tuning if pid in tuning.menu else None

    def state(conn, tuning: tone.Tuning, pids: list[str]) -> list[dict]:
        info = tune_dwell.still_info(conn, pids)
        chosen = tune_dwell.selected(tune_dwell.read_play_list(sequence_path))
        return [
            {
                "product_id": pid,
                **info.get(pid, {"time": "", "camera": "", "filter": "", "exposure": None}),
                "note": tuning.notes.get(pid, ""),
                "tuned": pid in tuning.tones,
                "selected": pid in chosen,
            }
            for pid in pids
        ]

    def with_conn(fn):
        conn = conn_factory()
        try:
            return fn(conn)
        finally:
            conn.close()

    @app.errorhandler(ValueError)
    def bad_request(e):
        return jsonify({"error": str(e)}), 400

    @app.get("/")
    def index():
        return send_from_directory(STATIC_DIR, "index.html")

    @app.get("/api/curves")
    def curves():
        return jsonify(tone.curves_spec())

    @app.get("/api/stills")
    def stills():
        tuning = menu()
        return jsonify(with_conn(lambda conn: state(conn, tuning, tuning.menu)))

    @app.get("/api/still/<pid>")
    def still(pid):
        tuning = on_menu(pid)
        if tuning is None:
            return jsonify({"error": f"{pid} is not on the tuning menu"}), 404
        row = with_conn(lambda conn: state(conn, tuning, [pid]))[0]
        saved = tuning.tones.get(pid)
        # An untuned still is reported as null: the page then asks for renders with
        # no tone at all, so its right image is the left one until something changes
        # (the 1%/99% points need not be whole DN, and a tuned tone's must be).
        p1, p99 = tone.points(image(pid), tone.Tone())
        h, w = image(pid).shape
        return jsonify(
            {
                **row,
                "tone": tone.to_json(saved) if saved else None,
                "default_points": {"black": round(p1), "white": round(p99)},
                "shape": [h, w],
            }
        )

    @app.get("/api/still/<pid>/render.png")
    def render_png(pid):
        if on_menu(pid) is None:
            return jsonify({"error": f"{pid} is not on the tuning menu"}), 404
        return _png(tone.render(image(pid), tone_from_args(request.args), counted(pid)))

    @app.get("/api/still/<pid>/stats")
    def stats(pid):
        if on_menu(pid) is None:
            return jsonify({"error": f"{pid} is not on the tuning menu"}), 404
        return jsonify(tone.histograms(image(pid), tone_from_args(request.args), counted(pid)))

    @app.get("/api/still/<pid>/dn.bin")
    def dn_bin(pid):
        if on_menu(pid) is None:
            return jsonify({"error": f"{pid} is not on the tuning menu"}), 404
        data = np.ascontiguousarray(image(pid), dtype="<f4").tobytes()
        return Response(data, mimetype="application/octet-stream")

    @app.post("/api/still/<pid>/save")
    def save(pid):
        body = request.get_json(force=True)
        t = tone.from_json(body["tone"]) if body.get("tone") else tone.Tone()

        def do(conn):
            tune_dwell.save(
                conn, pid, t, bool(body.get("selected")), tuning_path, sequence_path, available
            )
            return state(conn, menu(), [pid])[0]

        return jsonify(with_conn(do))

    return app
