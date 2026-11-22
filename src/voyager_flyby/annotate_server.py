"""Flask app for the browser-based jump-correction annotation tool (turn 31).

The only module in this project that imports Flask. Everything it does is a
thin JSON+PNG wrapper around `annotate.py`/`export.py`, kept
deliberately thin so the actual logic stays importable and unit-testable
without a web layer (`annotate.py`'s own docstring).

`prior.png` is the predecessor, red channel only, rendered where the film
places it (its pin included, `frame_context(...)["prior_final"]`), per
`turns/31/brief.md` §E -- it does not change while the current frame's edit
state is being adjusted. The frontend still edits and saves deltas, converted
at `save_route` and `_edit_state` (see `annotate.py`). Since turn 40 the
working group is the ORB solve's pinning review (`annotate.review_group`).
`current.png` is the current frame, green channel only, rendered at its
*candidate* position: the same four `canvas_drow`/`canvas_dcol`/
`rotation_delta_deg`/`scale_factor` query params `/ellipse` takes, run
through the identical `annotate.effective_geometry` (a wrapper over
`placement.compose`, the formula the film itself uses) and the same
`canvas_u8` renderer everything else uses (`KI-33` -- one
rendering path, not a client-side approximation of it). The frontend
re-requests both on every settled edit so the green disk and the blue
predicted-limb ellipse move together, in lock step, as the human adjusts
position/rotation/scale -- that movement *is* the tool's primary feedback
for finding the right correction.

Each request still opens its own `sqlite3.Connection` (never held across
requests), but source images are cached in-process by product_id
(`_load_image_cached`) -- a single annotation session touches only a
handful of distinct frames, and re-reading + unpickling the same ~4MB
array off disk on every keystroke-settle would be the dominant cost.
"""

from __future__ import annotations

import functools
import io
import pickle
import sqlite3
import threading
from collections.abc import Callable
from pathlib import Path

import numpy as np
from flask import Flask, Response, jsonify, request, send_file, send_from_directory
from PIL import Image

from voyager_flyby import annotate, config, export, placement
from voyager_flyby.stages.ingest import pickle_path

STATIC_DIR = Path(__file__).parent / "annotate_static"


@functools.lru_cache(maxsize=64)
def _load_image_cached(images_dir: Path, product_id: str) -> np.ndarray:
    with open(pickle_path(images_dir, product_id), "rb") as f:
        return pickle.load(f)


def canvas_u8(image: np.ndarray, row) -> np.ndarray:
    """One frame, placed and rescaled exactly as `export` renders it.

    Public (not `_`-prefixed) so tests can check the composite's channels
    against this directly, without going through pickled files on disk.
    """
    p01, p99 = row["p01"], row["p99"]
    canvas = export.place_on_canvas(
        image,
        row["zoom"] or 1.0,
        row["rotation_deg"] or 0.0,
        row["center_row"],
        row["center_col"],
        canvas=config.EXPORT_CANVAS_SIZE,
        fill=p01,
    )
    return export.rescale(canvas, p01, p99)


def _candidate_from_args(args) -> dict:
    return {
        "canvas_drow": float(args.get("canvas_drow", 0.0)),
        "canvas_dcol": float(args.get("canvas_dcol", 0.0)),
        "rotation_delta_deg": float(args.get("rotation_delta_deg", 0.0)),
        "scale_factor": float(args.get("scale_factor", 1.0)),
    }


def _green_panel(effective_row: dict, images_dir: Path) -> np.ndarray:
    image = _load_image_cached(images_dir, effective_row["product_id"])
    g = canvas_u8(image, effective_row)
    return np.stack([np.zeros_like(g), g, np.zeros_like(g)], axis=-1)


def _red_panel(prior_row: sqlite3.Row, effective: dict, images_dir: Path) -> np.ndarray:
    image = _load_image_cached(images_dir, prior_row["product_id"])
    merged = {**dict(prior_row), **effective}
    r = canvas_u8(image, merged)
    return np.stack([r, np.zeros_like(r), np.zeros_like(r)], axis=-1)


def _png_response(rgb: np.ndarray) -> Response:
    buf = io.BytesIO()
    Image.fromarray(rgb, mode="RGB").save(buf, format="PNG")
    buf.seek(0)
    return send_file(buf, mimetype="image/png")


def _edit_state(override: sqlite3.Row | None, ctx: dict) -> dict:
    """The frontend's edit state (a delta) for a stored pin-form override.

    The tool still edits in deltas on top of `ctx["current"]` -- the frame
    composed `upto="position"` it is displaying -- so the stored pin is converted
    back against that same geometry (`placement.delta_from_pin` of
    `export.preview_transform`), the exact inverse of `annotate.save_from_delta`.
    If the ORB position has moved under a pinned frame since it was saved, the
    delta shown is whatever now places the frame at its pin: the pin, not the old
    delta, is what the human approved. A pin that sets a rotation is shown
    relative to the corrected rotation on screen; one that does not shows 0.
    """
    if override is None:
        return {
            "canvas_drow": 0.0,
            "canvas_dcol": 0.0,
            "rotation_delta_deg": 0.0,
            "scale_factor": 1.0,
        }
    pin = placement.pin_from_row(override)
    at = export.preview_transform(ctx["current"])
    canvas_drow, canvas_dcol = placement.delta_from_pin(at, pin)
    rotation = (
        pin.rotation_delta_deg - ctx["rotation_fix_deg"]
        if placement.pin_sets_rotation(pin)
        else 0.0
    )
    return {
        "canvas_drow": canvas_drow,
        "canvas_dcol": canvas_dcol,
        "rotation_delta_deg": rotation,
        "scale_factor": pin.scale_factor,
    }


def create_app(
    conn_factory: Callable[[], sqlite3.Connection],
    images_dir: Path | None = None,
    marked_bad_json: Path | None = None,
) -> Flask:
    """`conn_factory` is called fresh for every request, not held open across
    requests -- a multi-hour annotation session must never pin a connection
    that something else (a pipeline run) also wants."""
    images_dir = images_dir if images_dir is not None else config.IMAGES_DIR
    marked_bad_json = marked_bad_json if marked_bad_json is not None else config.MARKED_BAD_JSON
    marks_lock = threading.Lock()
    app = Flask(__name__, static_folder=str(STATIC_DIR), static_url_path="")

    @app.get("/")
    def index():
        return send_from_directory(STATIC_DIR, "index.html")

    @app.get("/api/group")
    def group():
        conn = conn_factory()
        try:
            try:
                frames = annotate.review_group(conn, request.args.get("kind", "all"))
            except ValueError as e:
                return jsonify({"error": str(e)}), 400
            marks = annotate.load_marked_bad(marked_bad_json)
            for f in frames:
                f["marked_bad"] = f["product_id"] in marks
            return jsonify({"frames": frames})
        finally:
            conn.close()

    @app.get("/api/frame/<product_id>")
    def frame(product_id):
        conn = conn_factory()
        try:
            ctx = annotate.frame_context(conn, product_id)
            if ctx is None:
                return jsonify({"error": f"{product_id}: not in the export frame list"}), 404
            rv = annotate.review_row(conn, product_id)
            override = annotate.get_override(conn, product_id)
            return jsonify(
                {
                    "product_id": product_id,
                    "prior_product_id": (
                        ctx["prior"]["product_id"] if ctx["prior"] is not None else None
                    ),
                    "frame_number": ctx["frame_number"],
                    "good_links": rv["good_links"] if rv else None,
                    "review_kind": rv["review_kind"] if rv else None,
                    "review_note": rv["review_note"] if rv else None,
                    "marked_bad": product_id in annotate.load_marked_bad(marked_bad_json),
                    "ellipse": annotate.ellipse_canvas_points(ctx["current"]),
                    "edit_state": _edit_state(override, ctx),
                    "canvas_size": config.EXPORT_CANVAS_SIZE,
                }
            )
        finally:
            conn.close()

    @app.get("/api/frame/<product_id>/ellipse")
    def ellipse_route(product_id):
        """The predicted limb ellipse at a *candidate* edit state (query
        params, defaulting to no correction) -- not necessarily the saved
        one. Pure math, no image I/O, so the frontend can call this on every
        arrow-key press for live feedback while dragging the ellipse, per
        the user's own preference that logic-heavy work stay server-side
        (`turns/31/brief.md` §J) -- latency is a non-issue on one machine.
        """
        conn = conn_factory()
        try:
            ctx = annotate.frame_context(conn, product_id)
            if ctx is None:
                return jsonify({"error": f"{product_id}: not in the export frame list"}), 404
            candidate = _candidate_from_args(request.args)
            eff = annotate.effective_geometry(ctx["current"], candidate)
            merged = {**dict(ctx["current"]), **eff}
            return jsonify({"points": annotate.ellipse_canvas_points(merged)})
        finally:
            conn.close()

    @app.get("/api/frame/<product_id>/current.png")
    def current_png(product_id):
        """The current frame, green channel only, at a *candidate* edit
        state (same query params as `/ellipse`, defaulting to no
        correction) -- re-rendered through `canvas_u8` on every
        settled edit so the frontend never has to approximate the effect
        of a correction on the image itself (`KI-33`)."""
        conn = conn_factory()
        try:
            ctx = annotate.frame_context(conn, product_id)
            if ctx is None:
                return jsonify({"error": f"{product_id}: not in the export frame list"}), 404
            candidate = _candidate_from_args(request.args)
            eff = annotate.effective_geometry(ctx["current"], candidate)
            merged = {**dict(ctx["current"]), **eff}
            return _png_response(_green_panel(merged, images_dir))
        finally:
            conn.close()

    @app.get("/api/frame/<product_id>/prior.png")
    def prior_png(product_id):
        conn = conn_factory()
        try:
            ctx = annotate.frame_context(conn, product_id)
            if ctx is None or ctx["prior"] is None:
                return jsonify({"error": f"{product_id}: no prior frame"}), 404
            final = ctx["prior_final"]
            eff = {k: final[k] for k in ("center_row", "center_col", "zoom", "rotation_deg")}
            return _png_response(_red_panel(ctx["prior"], eff, images_dir))
        finally:
            conn.close()

    @app.post("/api/frame/<product_id>/auto-register")
    def auto_register_route(product_id):
        conn = conn_factory()
        try:
            body = request.get_json(force=True)
            res = annotate.auto_register(
                conn,
                images_dir,
                product_id,
                manual_canvas_drow=float(body["canvas_drow"]),
                manual_canvas_dcol=float(body["canvas_dcol"]),
            )
            return jsonify(
                {
                    "canvas_drow": res.drow,
                    "canvas_dcol": res.dcol,
                    "agreement": res.agreement,
                    "ok": res.ok,
                }
            )
        except ValueError as e:
            return jsonify({"error": str(e)}), 400
        finally:
            conn.close()

    @app.post("/api/frame/<product_id>/bad")
    def bad_route(product_id):
        """Mark the frame bad (`{"bad": true}`) or clear the mark (`false`), in
        `marked_bad_json`. A frame can be both pinned and marked."""
        conn = conn_factory()
        try:
            ctx = annotate.frame_context(conn, product_id)
            if ctx is None:
                return jsonify({"error": f"{product_id}: not in the export frame list"}), 404
            rv = annotate.review_row(conn, product_id)
        finally:
            conn.close()
        bad = bool(request.get_json(force=True).get("bad", True))
        info = {
            "frame": ctx["frame_number"],
            "image_time": str(ctx["current"]["image_time"]),
            "instrument": ctx["current"]["instrument_name"],
            "filter": ctx["current"]["filter_name"],
            "review_kind": rv["review_kind"] if rv else None,
        }
        with marks_lock:
            annotate.set_marked_bad(marked_bad_json, product_id, bad, info)
        return jsonify({"product_id": product_id, "marked_bad": bad})

    @app.post("/api/frame/<product_id>/save")
    def save_route(product_id):
        """Receives the tool's delta, as it always has; `annotate.save_from_delta`
        stores it as a pin against `frame_context(...)["current"]`, with the
        authored-against stamps. Responds with the stored row plus the edit
        state it converts back to (the frontend does not read the body)."""
        conn = conn_factory()
        try:
            body = request.get_json(force=True)
            try:
                annotate.save_from_delta(
                    conn,
                    product_id,
                    canvas_drow=float(body["canvas_drow"]),
                    canvas_dcol=float(body["canvas_dcol"]),
                    rotation_delta_deg=float(body.get("rotation_delta_deg", 0.0)),
                    scale_factor=float(body.get("scale_factor", 1.0)),
                    auto_refined=bool(body.get("auto_refined", False)),
                    e_at_flag=None,  # register_jump's numbers; retired in turn 42
                    delta_e_at_flag=None,
                    attribution_at_flag=None,
                )
            except ValueError as e:
                return jsonify({"error": str(e)}), 404
            ctx = annotate.frame_context(conn, product_id)
            stored = annotate.get_override(conn, product_id)
            return jsonify({**dict(stored), "edit_state": _edit_state(stored, ctx)})
        finally:
            conn.close()

    return app
