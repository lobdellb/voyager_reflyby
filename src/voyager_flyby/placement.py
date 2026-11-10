"""Where every film frame is placed: one composable geometry model (turn 35).

A frame's placement is a `Transform` -- `(zoom, rotation_deg, center_row,
center_col)` -- and the source pixel at `center_*` lands at the canvas centre.
Before this module it was assembled in three places (the
`saturn_centered_scaled` stage, a SQL fold of `register` inside
`export.select_frames`, and a Python merge of `register_override` inside
`run_export`); `compose` is now the one formula, and `LAYER_ORDER` is the one
place the order of its layers is written down.

The four kinds of layer, applied in that fixed order (turn 40):

* **base** (absolute) -- `saturn_centered_scaled`: the SPICE prediction plus the
  scale schedule. Gives `zoom0`, `rot0` and `center0`. Scaling is part of the
  base, immediately following SPICE.
* **rotation** (rotation delta) -- `rotation_fix`'s correction to the scheduled
  rotation, in degrees: `rot = rot0 + delta`. Zero outside the episodes it found
  and accepted.
* **position** (translation delta) -- a delta in **canvas px at base zoom**,
  converted once, here, by `center += delta / zoom0`. Row positive = down,
  col positive = right, unrotated, so the rotation pivot is the corrected Saturn
  centre, not a fixed canvas point. For the film it comes from `orb_solve`;
  `FrameSequence.load(source="register")` reads the older `register` stage
  instead, for the diagnostics built on it and the side-by-side comparison.
* **override** (a `Pin`) -- what a human approves in the annotation tool is "this
  source pixel sits at the canvas centre". Translation is therefore an
  **absolute** pin in source px: where a pin exists it *is* the centre, whatever
  the layers beneath it say. Rotation and scale stay **deltas on the base**
  (`zoom = zoom0 * scale_factor`), applied once, last, about the centre: an
  absolute zoom would freeze the frame's size, and a later schedule change would
  make it pop against its neighbours. A pin whose rotation delta is set (at least
  `PIN_ROTATION_TOL_DEG` from 0) **replaces** the rotation correction
  (`rot = rot0 + rotation_delta_deg`); a pin without one keeps it. Seven pins set
  a rotation by hand inside the episode the correction now measures, and adding
  the two would count it twice.

`compose(..., upto=<layer>)` returns any intermediate layer's geometry, which is
what lets `register` ask for the base alone and the annotation tool ask for the
geometry it overlays its candidate edit on.

The DB-facing half is `FrameSequence`: the film's frame list (selection moved
here from `export.select_frames`, unchanged in behaviour) plus the layers, each
loaded once. **This module must not import `export`**: `export` imports it,
and the `register` stage reads its frame list from here, which is what breaks
the old `register` -> `export` dependency (and with it a config-key scan that
would otherwise let an annotation font size dirty `register`).

`snapshot` and `diff` are the turn-step check (brief §5.5): the per-frame,
per-layer geometry of a database, and a per-field comparison of two snapshots.
"""

from __future__ import annotations

import math
import sqlite3
from collections.abc import Iterator
from datetime import datetime
from typing import NamedTuple

from voyager_flyby import config, scale_schedule

LAYER_ORDER = ("base", "rotation", "position", "override")  # the one place the order is defined

# Where the position layer comes from: the film, or the older `register` stage.
SOURCES = ("film", "register")

# Guard on the divisor when a canvas delta is converted to source px -- the same
# `max(zoom, 1e-6)` export.effective_geometry and the register stage use.
_MIN_ZOOM = 1e-6


class Transform(NamedTuple):
    """What a renderer consumes: the source pixel placed at the canvas centre,
    the magnification, and the rotation about that centre."""

    zoom: float
    rotation_deg: float
    center_row: float
    center_col: float


class Pin(NamedTuple):
    """The hand override (brief §2.3): an absolute centre in source px, plus
    rotation and scale as deltas on the base."""

    center_row: float
    center_col: float
    rotation_delta_deg: float
    scale_factor: float


def _level(upto: str) -> int:
    try:
        return LAYER_ORDER.index(upto)
    except ValueError:
        raise ValueError(f"unknown layer {upto!r}; layers are: {', '.join(LAYER_ORDER)}") from None


def pin_sets_rotation(pin: Pin | None) -> bool:
    """Whether a pin's rotation was set by hand, so that it replaces the correction."""
    return pin is not None and abs(pin.rotation_delta_deg) >= config.PIN_ROTATION_TOL_DEG


def compose(
    base: Transform,
    position_delta: tuple[float, float] | None,
    pin: Pin | None,
    upto: str = "override",
    rotation_delta: float | None = None,
) -> Transform:
    """The single formula. Pure; no DB.

    1. Start from `base`.
    2. If `upto` reaches `"rotation"` and there is a correction:
       `rotation_deg = base.rotation_deg + rotation_delta`.
    3. If `upto` reaches `"position"` and there is a delta (canvas px at base
       zoom): `center += delta / base.zoom`.
    4. If `upto` reaches `"override"` and there is a pin: the centre becomes the
       pin's and `zoom *= pin.scale_factor`. A pin that sets a rotation
       (`pin_sets_rotation`) makes it `base.rotation_deg + pin.rotation_delta_deg`,
       replacing step 2; one that does not keeps step 2's rotation.

    A NULL stored rotation passes through untouched unless a rotation applies, in
    which case it counts as 0 -- exactly what the old SQL fold and
    `effective_geometry` did.
    """
    level = _level(upto)
    zoom, rotation_deg, center_row, center_col = base
    if level >= 1 and rotation_delta is not None:
        rotation_deg = (rotation_deg or 0.0) + rotation_delta
    if level >= 2 and position_delta is not None:
        z = max(zoom, _MIN_ZOOM)
        center_row = center_row + position_delta[0] / z
        center_col = center_col + position_delta[1] / z
    if level >= 3 and pin is not None:
        center_row, center_col = pin.center_row, pin.center_col
        if pin_sets_rotation(pin):
            rotation_deg = (base.rotation_deg or 0.0) + pin.rotation_delta_deg
        else:
            rotation_deg = rotation_deg or 0.0
        zoom = zoom * pin.scale_factor
    return Transform(zoom, rotation_deg, center_row, center_col)


def effective_rotation(
    base_rotation_deg: float | None, rotation_delta: float | None, pin: Pin | None
) -> float:
    """The rotation a frame is rendered at: `compose`'s rotation rule on its own."""
    if pin_sets_rotation(pin):
        return (base_rotation_deg or 0.0) + pin.rotation_delta_deg
    return (base_rotation_deg or 0.0) + (rotation_delta or 0.0)


def pin_from_delta(
    at: Transform,
    canvas_drow: float | None,
    canvas_dcol: float | None,
    rotation_delta_deg: float | None = None,
    scale_factor: float | None = None,
) -> Pin:
    """A delta-form override (today's `register_override` row, or the annotation
    tool's candidate edit) as a `Pin`.

    `at` is the geometry the delta was authored against -- the frame composed
    `upto="position"` -- and the canvas delta is in px at that zoom. NULLs read
    as "no change", as `effective_geometry` reads them. The rotation delta is
    returned as given, relative to `at`; a caller whose `at` carries a rotation
    correction adds it (`annotate.save_from_delta`).
    """
    z = max(at.zoom, _MIN_ZOOM)
    return Pin(
        at.center_row + (canvas_drow or 0.0) / z,
        at.center_col + (canvas_dcol or 0.0) / z,
        rotation_delta_deg or 0.0,
        scale_factor if scale_factor is not None else 1.0,
    )


def delta_from_pin(at: Transform, pin: Pin) -> tuple[float, float]:
    """The inverse of `pin_from_delta`'s translation: the canvas delta (px at
    `at.zoom`) that places `pin`'s centre on top of `at`'s.

    The annotation tool still edits in deltas (brief §2.3), so a stored pin is
    turned back into one against the geometry the tool is displaying.
    """
    z = max(at.zoom, _MIN_ZOOM)
    return ((pin.center_row - at.center_row) * z, (pin.center_col - at.center_col) * z)


def pin_from_row(row) -> Pin:
    """A pin-form `register_override` row (`sqlite3.Row` or dict) as a `Pin`.

    The one place the pin columns are read. NULL rotation/scale read as "no
    change"; the schema forbids them, but an imported file could carry them.
    """
    scale = row["scale_factor"]
    return Pin(
        row["pin_center_row"],
        row["pin_center_col"],
        row["rotation_delta_deg"] or 0.0,
        scale if scale is not None else 1.0,
    )


# --------------------------------------------------------------------------
# layer adapters: each loads its table once into {product_id: value}
# --------------------------------------------------------------------------


def _tables(conn: sqlite3.Connection) -> set[str]:
    return {r["name"] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def load_base(conn: sqlite3.Connection) -> dict[str, Transform]:
    """`saturn_centered_scaled` -> `Transform`.

    A row with a NULL zoom or centre gives no base at all, and
    `FrameSequence.transform` returns None for it (the renderer falls back to
    source-centred, as it always has). The stage writes all three on every row,
    including its no-geometry fallback, so this does not happen in practice.
    """
    if "saturn_centered_scaled" not in _tables(conn):
        return {}
    out = {}
    for r in conn.execute(
        "SELECT product_id, zoom, rotation_deg, center_row, center_col FROM saturn_centered_scaled"
    ):
        if r["zoom"] is None or r["center_row"] is None or r["center_col"] is None:
            continue
        out[r["product_id"]] = Transform(
            r["zoom"], r["rotation_deg"], r["center_row"], r["center_col"]
        )
    return out


def load_register(
    conn: sqlite3.Connection, base: dict[str, Transform]
) -> dict[str, tuple[float, float]]:
    """`register` -> a delta in canvas px at base zoom: `canvas_drow/dcol`.

    That is the unit the stage measures in, and `compose` converts it once. The
    stage stamps the zoom it used (`zoom_used`), and a row whose stamp differs
    from the current base zoom is stale, so `inv export` refuses it: an
    `--allow-stale` render is the only way to see `canvas_*` at a zoom other
    than the one it was measured at (`KI-45`).

    NULL values read as 0. A row for a frame with no base is skipped: there is
    no transform for it to modify.
    """
    if "register" not in _tables(conn):
        return {}
    out = {}
    for r in conn.execute("SELECT product_id, canvas_drow, canvas_dcol FROM register"):
        if r["product_id"] in base:
            out[r["product_id"]] = (r["canvas_drow"] or 0.0, r["canvas_dcol"] or 0.0)
    return out


def load_rotation_fix(conn: sqlite3.Connection, base: dict[str, Transform]) -> dict[str, float]:
    """`rotation_fix` -> the correction added to the scheduled rotation, degrees.

    Every film frame has a row; it is 0 outside accepted episodes. A frame with no
    row gets no correction.
    """
    if "rotation_fix" not in _tables(conn):
        return {}
    return {
        r["product_id"]: r["applied_delta_deg"] or 0.0
        for r in conn.execute("SELECT product_id, applied_delta_deg FROM rotation_fix")
        if r["product_id"] in base
    }


def load_orb_solve(
    conn: sqlite3.Connection, base: dict[str, Transform]
) -> dict[str, tuple[float, float]]:
    """`orb_solve` -> the position delta in canvas px at base zoom, unrotated."""
    if "orb_solve" not in _tables(conn):
        return {}
    return {
        r["product_id"]: (r["canvas_drow"], r["canvas_dcol"])
        for r in conn.execute("SELECT product_id, canvas_drow, canvas_dcol FROM orb_solve")
        if r["product_id"] in base and r["canvas_drow"] is not None
    }


def load_legacy_register(
    conn: sqlite3.Connection, base: dict[str, Transform]
) -> dict[str, tuple[float, float]]:
    """`register` as the pre-turn-35 film read it: `drow/dcol * base.zoom`, for
    `annotate.migrate_overrides_to_pins` only.

    A database still in the delta form may also still hold `KI-45` rows, whose
    `canvas_*` were scaled at a zoom that is no longer the base zoom. The film
    those overrides were authored against was built from the source-px columns,
    so that is what their pins must reproduce; `load_register` would pin them
    somewhere else, and the migration's own checks would not notice.
    """
    if "register" not in _tables(conn):
        return {}
    out = {}
    for r in conn.execute("SELECT product_id, drow, dcol FROM register"):
        b = base.get(r["product_id"])
        if b is not None:
            out[r["product_id"]] = ((r["drow"] or 0.0) * b.zoom, (r["dcol"] or 0.0) * b.zoom)
    return out


def override_shape(conn: sqlite3.Connection, table: str = "register_override") -> str | None:
    """`"pin"`, `"legacy"` (the pre-turn-35 delta form), or None if absent.

    Decided by the defining column, not by a full schema match: the exact-shape
    check is `annotate.ensure_schema`'s job; this only tells the two stored
    forms apart so neither is ever read as the other.
    """
    if table not in _tables(conn):
        return None
    cols = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
    if "pin_center_row" in cols:
        return "pin"
    if "canvas_drow" in cols:
        return "legacy"
    raise RuntimeError(f"{table} has an unrecognised shape: {sorted(cols)}")


class LegacyOverrideTable(RuntimeError):
    """`register_override` is still in the pre-turn-35 delta form."""


LEGACY_MESSAGE = (
    "register_override is still in the pre-turn-35 delta form (canvas_drow/dcol "
    "on top of base + register). Run `inv migrate-overrides` to convert it to pins "
    "before anything reads it; it is never read in the old form, because reading "
    "a delta as a pin (or a pin as a delta) would silently misplace every "
    "hand-corrected frame."
)


def load_override_rows(
    conn: sqlite3.Connection, table: str = "register_override"
) -> dict[str, dict]:
    """The raw pin-form override rows, `{product_id: row dict}`.

    A missing table means no overrides. A table still in the legacy delta form
    raises `LegacyOverrideTable` naming `inv migrate-overrides` -- it is never
    mis-read as pins.
    """
    shape = override_shape(conn, table)
    if shape is None:
        return {}
    if shape == "legacy":
        raise LegacyOverrideTable(LEGACY_MESSAGE)
    return {r["product_id"]: dict(r) for r in conn.execute(f"SELECT * FROM {table}")}


def pins_from_rows(rows: dict[str, dict], base: dict[str, Transform]) -> dict[str, Pin]:
    """Pin-form rows -> `Pin`s. An override on a frame with no base is left
    out, as `run_export` always ignored it (`FrameSequence.override_review`
    lists it, so it is not silently lost)."""
    return {pid: pin_from_row(r) for pid, r in rows.items() if pid in base}


def load_pins(conn: sqlite3.Connection, base: dict[str, Transform]) -> dict[str, Pin]:
    """`register_override` -> `Pin`: a direct read of the pin columns (brief
    §2.3). The pin is absolute, so -- unlike the delta form it replaced -- it
    needs neither the base centre nor `register` to interpret; `base` only
    decides which frames can be placed at all."""
    return pins_from_rows(load_override_rows(conn), base)


def load_legacy_delta_pins(
    conn: sqlite3.Connection,
    base: dict[str, Transform],
    register: dict[str, tuple[float, float]],
) -> dict[str, Pin]:
    """The pre-turn-35 delta-form `register_override` -> `Pin` (turn 35
    phase 1's adapter, kept for `annotate.migrate_overrides_to_pins` only).

    That table stored deltas -- `canvas_drow/dcol` in px at base zoom on top
    of the base + `register` centre, plus rotation and scale deltas -- so each
    row is converted with that frame's own base and `register` values:
    `pin = base.center + register + canvas_d / base.zoom`. Exactly what the
    film rendered before the migration.

    Raises unless the table is in the legacy form. An override on a frame
    with no base is left out (the migration refuses such a row rather than
    drop it).
    """
    if override_shape(conn) != "legacy":
        raise RuntimeError("register_override is not in the legacy delta form")
    out = {}
    for r in conn.execute(
        "SELECT product_id, canvas_drow, canvas_dcol, rotation_delta_deg, scale_factor "
        "FROM register_override"
    ):
        pid = r["product_id"]
        b = base.get(pid)
        if b is None:
            continue
        at = compose(b, register.get(pid), None, upto="position")
        out[pid] = pin_from_delta(
            at, r["canvas_drow"], r["canvas_dcol"], r["rotation_delta_deg"], r["scale_factor"]
        )
    return out


# --------------------------------------------------------------------------
# frame selection
# --------------------------------------------------------------------------


def select_camera(image_time: datetime, instrument_name: str) -> bool:
    """Which camera a frame must come from.

    Degraded-pointing windows win over the date rule: there the C-kernel record
    is unrelated to where the camera actually looked, and the wide-angle field
    covers 253% of the canvas against narrow angle's 34%, so Saturn stays whole
    rather than being truncated while it drifts (turn 6).

    Lives here with the rest of frame selection; `export` re-exports it.
    """
    if scale_schedule.in_degraded_window(image_time):
        return instrument_name == config.DEGRADED_POINTING_CAMERA
    in_window = config.CAMERA_SWITCH_START <= image_time < config.CAMERA_SWITCH_END
    wanted = config.INSTRUMENT_WA if in_window else config.INSTRUMENT_NA
    return instrument_name == wanted


# The geometry fields `FrameSequence.row` overwrites with composed values.
GEOMETRY_FIELDS = Transform._fields


def select_rows(
    conn: sqlite3.Connection,
    limit: int | None = None,
    since: str | None = None,
    until: str | None = None,
) -> list[dict]:
    """The film's frame list with **base** geometry: used images, camera- and
    filter-filtered, time-ordered.

    Built once and shared by every recipe in a run -- a comparison is only
    honest if both videos cover exactly the same frames. Every join is a LEFT
    join (and the optional ones are skipped entirely when the table does not
    exist) so a missing row never silently drops a frame. histogram_norm is a
    LEFT join too: a frame that survives every selection rule but has no
    brightness thresholds is a *loud* failure, because an inner join there meant
    an interrupted `inv normalize` would quietly shorten the film instead.

    Frames whose filter is in config.EXPORT_EXCLUDED_FILTERS are dropped here
    rather than upstream: they stay is_used and keep their stage rows.

    Unlike the old `export.select_frames` query this does not fold `register`
    into `center_*`: the layers are composed by `compose`, not by SQL.
    """
    tables = _tables(conn)
    joins, columns = (
        "",
        ["product_id", "image_time", "instrument_name", "filter_name", "p01", "p99"],
    )
    if "spice_geometry" in tables:
        joins += " LEFT JOIN spice_geometry USING (product_id)"
        columns += [
            "saturn_col",
            "saturn_row",
            "has_pointing",
            "saturn_eq_radius_px",
            "saturn_polar_radius_px",
            "pole_pos_angle_deg",
        ]
    if "saturn_centered_scaled" in tables:
        joins += " LEFT JOIN saturn_centered_scaled USING (product_id)"
        columns += [
            "zoom",
            "paste_row",
            "paste_col",
            "center_row",
            "center_col",
            "centering",
            "rotation_deg",
        ]
    rows = conn.execute(
        f"""
        SELECT {", ".join(columns)}
        FROM image_metadata LEFT JOIN histogram_norm USING (product_id){joins}
        WHERE is_used = 1
        ORDER BY image_time ASC, product_id ASC
        """
    ).fetchall()
    if not rows:
        raise RuntimeError("nothing to export: no is_used images")

    selected, unnormalized = [], []
    for row in rows:
        if row["image_time"] is None:
            raise RuntimeError(f"{row['product_id']}: is_used image has no image_time")
        if row["instrument_name"] not in (config.INSTRUMENT_NA, config.INSTRUMENT_WA):
            print(
                f"[export] WARNING: {row['product_id']} has unexpected instrument "
                f"{row['instrument_name']!r}; skipping"
            )
            continue
        # An unknown (NULL) filter is kept: "unknown" must not mean "drop".
        if row["filter_name"] in config.EXPORT_EXCLUDED_FILTERS:
            continue
        if since and row["image_time"].strftime("%Y-%m-%d") < since:
            continue
        if until and row["image_time"].strftime("%Y-%m-%d") >= until:
            continue
        # The dwell section replaces the timelapse strictly between its two
        # endpoints; the endpoints themselves stay as video frames.
        if config.DWELL_WINDOW_START < row["image_time"] < config.DWELL_WINDOW_END:
            continue
        if select_camera(row["image_time"], row["instrument_name"]):
            # Checked here, after every selection rule, so an unnormalized frame
            # that was never going to be in the film cannot block the export.
            if row["p01"] is None or row["p99"] is None:
                unnormalized.append(row["product_id"])
            selected.append(dict(row))
    if unnormalized:
        raise RuntimeError(
            f"{len(unnormalized)} frame(s) in the film have no histogram_norm row, "
            f"e.g. {unnormalized[:5]}. Run `inv normalize` (these would previously "
            "have been dropped from the video without a word)."
        )
    return selected[:limit] if limit else selected


class FrameSequence:
    """The film's frames, in order, with every layer loaded once.

    `rows` carries per-frame metadata and **base** geometry; `row(pid, upto)`
    returns the same dict with `zoom/rotation_deg/center_*` replaced by the
    geometry composed up to `upto`. `window` is the one standard way to get the
    neighbouring frames for cross-frame work. Iterating yields product ids.

    Lookups (`transform`, `row`, `window`) raise `KeyError` for a product that is
    not in the sequence; `index` returns None for one.
    """

    def __init__(
        self,
        rows: list[dict],
        base: dict[str, Transform],
        position: dict[str, tuple[float, float]],
        pins: dict[str, Pin],
        override_rows: dict[str, dict] | None = None,
        rotation: dict[str, float] | None = None,
        source: str = "film",
    ):
        self.rows = rows
        self.source = source
        self._base = base
        self._position = position
        self._rotation = rotation or {}
        self._pins = pins
        # the stored override rows, authored-against stamps included, for
        # override_review; empty when built from bare pins (the migration's
        # pre-migration sequence, tests)
        self._override_rows = override_rows or {}
        self._index = {r["product_id"]: i for i, r in enumerate(rows)}

    @classmethod
    def load(
        cls,
        conn: sqlite3.Connection,
        *,
        limit: int | None = None,
        since: str | None = None,
        until: str | None = None,
        source: str = "film",
    ) -> FrameSequence:
        """`source="film"`: the rotation fix and `orb_solve`'s positions, as the film is
        rendered. `source="register"`: no rotation fix and `register`'s positions, the
        placement the film had before turn 40."""
        if source not in SOURCES:
            raise ValueError(f"unknown source {source!r}; sources are: {', '.join(SOURCES)}")
        rows = select_rows(conn, limit=limit, since=since, until=until)
        base = load_base(conn)
        if source == "film":
            position, rotation = load_orb_solve(conn, base), load_rotation_fix(conn, base)
        else:
            position, rotation = load_register(conn, base), {}
        override_rows = load_override_rows(conn)
        pins = pins_from_rows(override_rows, base)
        return cls(rows, base, position, pins, override_rows, rotation, source)

    def __len__(self) -> int:
        return len(self.rows)

    def __iter__(self) -> Iterator[str]:
        return (r["product_id"] for r in self.rows)

    def __contains__(self, pid: object) -> bool:
        return pid in self._index

    def index(self, pid: str) -> int | None:
        return self._index.get(pid)

    def _require(self, pid: str) -> int:
        i = self._index.get(pid)
        if i is None:
            raise KeyError(f"{pid} is not in this frame sequence")
        return i

    def pin(self, pid: str) -> Pin | None:
        """The frame's hand override as a pin, if it has one."""
        self._require(pid)
        return self._pins.get(pid)

    def position_delta(self, pid: str) -> tuple[float, float] | None:
        """The frame's position layer, in canvas px at base zoom."""
        self._require(pid)
        return self._position.get(pid)

    def rotation_delta(self, pid: str) -> float | None:
        """The frame's rotation correction, degrees (None: no row)."""
        self._require(pid)
        return self._rotation.get(pid)

    def transform(self, pid: str, upto: str = "override") -> Transform | None:
        """The frame's geometry composed up to `upto`; None when it has no base."""
        _level(upto)
        self._require(pid)
        base = self._base.get(pid)
        if base is None:
            return None
        return compose(
            base,
            self._position.get(pid),
            self._pins.get(pid),
            upto=upto,
            rotation_delta=self._rotation.get(pid),
        )

    def row(self, pid: str, upto: str = "override") -> dict:
        """The frame's metadata, with the geometry fields composed up to `upto`.

        A frame with no base keeps whatever its row holds (normally NULLs), so
        recipes fall back exactly as they did on `select_frames`' rows.
        """
        out = dict(self.rows[self._require(pid)])
        t = self.transform(pid, upto)
        if t is not None:
            out.update(t._asdict())
        return out

    def window(
        self, pid: str, before: int = 0, after: int = 0, upto: str = "override"
    ) -> list[dict]:
        """Rows for the `before` frames preceding `pid`, `pid` itself, and the
        `after` frames following it, clipped at the ends of the sequence."""
        i = self._require(pid)
        lo, hi = max(0, i - before), min(len(self.rows), i + after + 1)
        return [self.row(r["product_id"], upto) for r in self.rows[lo:hi]]

    def override_review(self) -> list[tuple[str, str]]:
        """`[(product_id, reason)]`, in film order, for hand overrides whose
        rotation or scale delta now sits on a different base than the one it
        was authored against (brief §2.3, §5.3).

        A pin's translation is absolute, so a pure translation pin never needs
        review. A rotation delta is checked against `authored_base_rotation_deg`
        and a scale factor against `authored_base_zoom`, to `REVIEW_TOL`; a
        NULL stamp against a recorded base counts as changed (the authoring
        geometry is unknown). The pin still applies either way -- this is a
        list for a human, not a refusal.

        Also listed: an override on a film frame with no base at all, which the
        composer cannot apply (the frame falls back to source-centred), so the
        hand work would otherwise vanish without a word.
        """
        out = []
        for pid in self:
            r = self._override_rows.get(pid)
            if r is None:
                continue
            base = self._base.get(pid)
            if base is None:
                out.append((pid, "no base geometry: the override cannot be applied"))
                continue
            pin = pin_from_row(r)
            reasons = []
            if (
                pin.rotation_delta_deg != 0
                and _abs_change(r.get("authored_base_rotation_deg"), base.rotation_deg) > REVIEW_TOL
            ):
                reasons.append(
                    f"rotation delta {pin.rotation_delta_deg:+g} deg authored against base "
                    f"rotation {_fmt(r.get('authored_base_rotation_deg'))}, now "
                    f"{_fmt(base.rotation_deg)}"
                )
            if (
                pin.scale_factor != 1
                and _abs_change(r.get("authored_base_zoom"), base.zoom) > REVIEW_TOL
            ):
                reasons.append(
                    f"scale factor x{pin.scale_factor:g} authored against base zoom "
                    f"{_fmt(r.get('authored_base_zoom'))}, now {_fmt(base.zoom)}"
                )
            if reasons:
                out.append((pid, "; ".join(reasons)))
        return out


# How far an authored-against stamp may drift from the current base before an
# override with a rotation or scale delta is listed for review (brief §5.3).
REVIEW_TOL = 1e-9


def _fmt(v) -> str:
    return "unrecorded" if v is None else f"{v:.6f}"


# --------------------------------------------------------------------------
# snapshot and diff (brief §5.5)
# --------------------------------------------------------------------------

SNAPSHOT_LAYERS = ("base", "after_position", "final")
REGISTER_SNAPSHOT_FIELDS = ("drow", "dcol", "canvas_drow", "canvas_dcol", "status", "chain_id")


def _geometry(d: dict) -> dict:
    return {k: d.get(k) for k in GEOMETRY_FIELDS}


def snapshot(conn: sqlite3.Connection) -> list[dict]:
    """Every film frame's geometry after each layer.

    Record shape matches `scratch/geometry_snapshot.py` (which wrote the golden
    file this is diffed against): `frame, product_id, image_time, centering,
    base, register, after_position, override, final`, the film's layers.
    `register` is the raw `register` row's offsets and chain fields (or null);
    `override` is the frame's `Pin` (or null) -- the golden file holds the
    delta-form row there, and `diff` does not compare that field. Snapshots from
    before turn 40 call `after_position` `after_register` (base + `register`).
    """
    seq = FrameSequence.load(conn)
    reg = {}
    if "register" in _tables(conn):
        reg = {
            r["product_id"]: {k: r[k] for k in REGISTER_SNAPSHOT_FIELDS}
            for r in conn.execute(
                f"SELECT product_id, {', '.join(REGISTER_SNAPSHOT_FIELDS)} FROM register"
            )
        }
    out = []
    for i, pid in enumerate(seq):
        base = seq.transform(pid, upto="base")
        pin = seq.pin(pid)
        meta = seq.rows[i]
        out.append(
            {
                "frame": i,
                "product_id": pid,
                "image_time": str(meta["image_time"]),
                "centering": meta.get("centering"),
                "base": base._asdict() if base is not None else None,
                "register": reg.get(pid),
                "after_position": _geometry(seq.row(pid, upto="position")),
                "override": pin._asdict() if pin is not None else None,
                "final": _geometry(seq.row(pid, upto="override")),
            }
        )
    return out


def _abs_change(a, b) -> float:
    """|a - b|, with NULL == NULL and NULL against a number an infinite change."""
    if a is None and b is None:
        return 0.0
    if a is None or b is None:
        return math.inf
    return abs(a - b)


def diff(a: list[dict], b: list[dict], tol: float = 1e-6, top: int = 10) -> dict:
    """Compare two snapshots frame by frame, matched by `product_id`.

    Reports frames only in `a` / only in `b`, how many common frames appear in
    a different relative order, and for each of `base`, `after_position`,
    `final` x {`zoom`, `rotation_deg`, `center_row`, `center_col`} the count of
    frames whose value moved by more than `tol`, with the `top` largest changes.
    A missing layer (null) compares as all-NULL fields.
    """
    by_a = {r["product_id"]: r for r in a}
    by_b = {r["product_id"]: r for r in b}
    only_a = [r["product_id"] for r in a if r["product_id"] not in by_b]
    only_b = [r["product_id"] for r in b if r["product_id"] not in by_a]
    common_a = [r["product_id"] for r in a if r["product_id"] in by_b]
    common_b = [r["product_id"] for r in b if r["product_id"] in by_a]
    reordered = sum(1 for x, y in zip(common_a, common_b, strict=True) if x != y)

    fields = {}
    for layer in SNAPSHOT_LAYERS:
        for field in GEOMETRY_FIELDS:
            changes = []
            for pid in common_a:
                va = (by_a[pid].get(layer) or {}).get(field)
                vb = (by_b[pid].get(layer) or {}).get(field)
                d = _abs_change(va, vb)
                if d > tol:
                    changes.append({"product_id": pid, "a": va, "b": vb, "abs_change": d})
            changes.sort(key=lambda c: -c["abs_change"])
            fields[f"{layer}.{field}"] = {"count": len(changes), "largest": changes[:top]}
    return {
        "tol": tol,
        "n_a": len(a),
        "n_b": len(b),
        "common": len(common_a),
        "only_in_a": only_a,
        "only_in_b": only_b,
        "reordered": reordered,
        "fields": fields,
    }


def has_differences(report: dict) -> bool:
    return bool(
        report["only_in_a"]
        or report["only_in_b"]
        or report["reordered"]
        or any(f["count"] for f in report["fields"].values())
    )


def format_diff(report: dict, a_name: str = "A", b_name: str = "B") -> str:
    """The report as text, one line per layer.field plus the largest changes."""
    lines = [
        f"geometry diff {a_name} -> {b_name} (tol {report['tol']:g}): "
        f"{report['n_a']} vs {report['n_b']} frames, {report['common']} in common",
        f"  only in {a_name}: {len(report['only_in_a'])}"
        + (f"  e.g. {report['only_in_a'][:5]}" if report["only_in_a"] else ""),
        f"  only in {b_name}: {len(report['only_in_b'])}"
        + (f"  e.g. {report['only_in_b'][:5]}" if report["only_in_b"] else ""),
        f"  reordered: {report['reordered']}",
    ]
    for key, f in report["fields"].items():
        lines.append(f"  {key:<28} {f['count']:>6} frame(s) beyond tol")
        for c in f["largest"]:
            lines.append(
                f"      {c['product_id']:<18} {c['a']!r} -> {c['b']!r}  (|d| {c['abs_change']:.3g})"
            )
    lines.append(
        "  RESULT: " + ("differences found" if has_differences(report) else "no differences")
    )
    return "\n".join(lines)
