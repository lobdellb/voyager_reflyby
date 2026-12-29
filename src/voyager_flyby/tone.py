"""How a grey dwell still looks: a black point, a white point and one global curve (turn 46).

Every pixel goes through the same curve, so what was brighter in the frame stays
brighter on screen everywhere. There are no local edits and no reseau refill: the
archive's own reseau repair is kept as it is (turns/46/brief.md item 3).

    x = clip((DN - black) / (white - black), 0, 1)      y = curve(x)      out = rint(255 y)

A curve's slope is where its contrast goes: every curve rises from 0 to 1, so its
slope averages 1, and spending contrast on one part of the range takes it from the
rest (`turns/46/curve_shapes.png`). The five curves are `CURVES`; each is linear at
its neutral parameters.

This module is the only place the curves exist. `inv tune-dwell` renders through it
and so do both films (`export.render_dwell_canvas`), so what was tuned is what plays.
It also owns the tuning file, `data/inputs/dwell_grey_tuning.json`: the menu of
hand-picked grey stills, and each one's settings.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from scipy.special import erf

from voyager_flyby import config, stretch


@dataclass(frozen=True)
class Param:
    name: str
    label: str
    neutral: float
    lo: float
    hi: float
    step: float


# Per curve: its parameters, each with the value that makes the curve linear.
CURVES: dict[str, tuple[Param, ...]] = {
    "linear": (),
    "power": (Param("g", "exponent g", 1.0, 0.2, 5.0, 0.01),),
    "s_curve": (
        Param("centre", "centre", 0.5, 0.0, 1.0, 0.01),
        Param("strength", "strength", 0.0, 0.0, 20.0, 0.1),
    ),
    "bump": (
        Param("centre", "centre", 0.5, 0.0, 1.0, 0.01),
        Param("width", "width", 0.12, 0.02, 0.5, 0.01),
        Param("amount", "amount", 0.0, -0.9, 10.0, 0.05),
    ),
    "hist_blend": (Param("amount", "amount", 0.0, 0.0, 1.0, 0.01),),
}
CURVE_LABELS = {
    "linear": "linear",
    "power": "power",
    "s_curve": "S-curve",
    "bump": "contrast bump",
    "hist_blend": "histogram blend",
}
TONE_KEYS = ("curve", "black", "white", "params")


@dataclass(frozen=True)
class Tone:
    """One still's settings. `Tone()` is an untuned still: linear between the
    film's own 1%/99% points (`stretch.percentile_thresholds`), which is what a
    black and white of `None` mean. Points are whole DN, like the data."""

    curve: str = "linear"
    black: int | None = None
    white: int | None = None
    params: tuple[tuple[str, float], ...] = ()

    def __post_init__(self):
        p = self.params.items() if isinstance(self.params, dict) else self.params
        object.__setattr__(self, "params", tuple(sorted((str(k), float(v)) for k, v in p)))

    def param(self, name: str) -> float:
        return dict(self.params)[name]


def neutral(curve: str, black: int | None = None, white: int | None = None) -> Tone:
    """`curve` at the parameters that make it linear."""
    return Tone(curve, black, white, {p.name: p.neutral for p in CURVES[curve]})


def validate(t: Tone) -> None:
    """Raise `ValueError` naming the first thing wrong with `t`."""
    if t.curve not in CURVES:
        raise ValueError(f"unknown curve {t.curve!r}; choices are: {', '.join(CURVES)}")
    spec = {p.name: p for p in CURVES[t.curve]}
    given = dict(t.params)
    if set(given) != set(spec):
        want = ", ".join(spec) or "none"
        raise ValueError(f"{t.curve} takes parameters: {want} (got {', '.join(given) or 'none'})")
    for name, v in given.items():
        p = spec[name]
        if not (math.isfinite(v) and p.lo <= v <= p.hi):
            raise ValueError(f"{t.curve} {name} = {v:g} is outside {p.lo:g}..{p.hi:g}")
    if (t.black is None) != (t.white is None):
        raise ValueError("give both black and white, or neither")
    if t.black is not None:
        for name, v in (("black", t.black), ("white", t.white)):
            if not (isinstance(v, int) and not isinstance(v, bool)):
                raise ValueError(f"{name} must be a whole DN (got {v!r})")
        if not t.black < t.white:
            raise ValueError(f"black ({t.black}) must be below white ({t.white})")


def _whole(name: str, v) -> int | None:
    if v is None:
        return None
    if isinstance(v, bool) or not isinstance(v, int | float) or not float(v).is_integer():
        raise ValueError(f"{name} must be a whole DN (got {v!r})")
    return int(v)


def from_json(d: dict) -> Tone:
    """A tone from a tuning-file entry (or a request); `Tone()` if it sets nothing."""
    if not any(k in d for k in TONE_KEYS):
        return Tone()
    if "curve" not in d:
        raise ValueError("settings name no curve")
    params = d.get("params") or {}
    if not isinstance(params, dict):
        raise ValueError("params must be an object of name: value")
    try:
        params = {k: float(v) for k, v in params.items()}
    except (TypeError, ValueError) as e:
        raise ValueError(f"params must be numbers ({e})") from None
    t = Tone(d["curve"], _whole("black", d.get("black")), _whole("white", d.get("white")), params)
    validate(t)
    return t


def to_json(t: Tone) -> dict:
    """The tuning-file keys for `t`; empty for an untuned still."""
    if t == Tone():
        return {}
    d: dict = {"curve": t.curve}
    if t.black is not None:
        d["black"], d["white"] = t.black, t.white
    if t.params:
        d["params"] = dict(t.params)
    return d


def slug(t: Tone) -> str:
    """Short, stable name for `t`'s settings: "default" when untuned. File names of
    rendered stills carry it, so a resumed render never reuses an outdated still."""
    if t == Tone():
        return "default"
    digest = hashlib.sha1(json.dumps(to_json(t), sort_keys=True).encode()).hexdigest()
    return f"{t.curve}-{digest[:8]}"


# --------------------------------------------------------------------------
# pixels
# --------------------------------------------------------------------------


def counted_mask(image: np.ndarray) -> np.ndarray:
    """The pixels the histograms and the blend count: the frame minus the border the
    1%/99% points also ignore, without missing data (at or below the pedestal
    floor) or saturation, neither of which is scene brightness."""
    m = config.NORMALIZE_BORDER_MARGIN_PX
    mask = np.zeros(image.shape, bool)
    mask[m:-m, m:-m] = True
    return mask & (image > config.NORMALIZE_PEDESTAL_FLOOR_DN) & (image < config.TONE_SATURATED_DN)


def counted_values(image: np.ndarray) -> np.ndarray:
    """The counted pixels' DN, sorted (float64). Worth caching per still."""
    return np.sort(image[counted_mask(image)].astype(np.float64))


def points(image: np.ndarray, t: Tone) -> tuple[float, float]:
    """(black, white) in DN: `t`'s own, or the film's 1%/99% when untuned."""
    if t.black is None:
        return stretch.percentile_thresholds(image)
    return float(t.black), float(t.white)


def _blend_cdf(counted: np.ndarray, black: float, white: float) -> tuple[np.ndarray, np.ndarray]:
    """(x, F) knots of the counted pixels' cumulative fraction strictly between the
    points, at mid-rank, anchored at (0, 0) and (1, 1) so the points stay black and
    white. Equal DN share one knot, so they always map to one output level."""
    lo = np.searchsorted(counted, black, "right")
    hi = np.searchsorted(counted, white, "left")
    inside = counted[lo:hi]
    if inside.size == 0:
        return np.array([0.0, 1.0]), np.array([0.0, 1.0])
    u, n = np.unique(inside, return_counts=True)
    cum = np.cumsum(n)
    mid = (cum - n / 2.0) / cum[-1]
    x = (u - black) / (white - black)
    return np.concatenate([[0.0], x, [1.0]]), np.concatenate([[0.0], mid, [1.0]])


def _logistic(z):
    return 0.5 * (1.0 + np.tanh(z / 2.0))


def curve(x: np.ndarray, t: Tone, cdf: tuple[np.ndarray, np.ndarray] | None = None) -> np.ndarray:
    """y = curve(x) for x in [0, 1]. `cdf` is `_blend_cdf`'s knots (hist_blend only)."""
    p = dict(t.params)
    if t.curve == "linear":
        return x
    if t.curve == "power":
        return x ** p["g"]
    if t.curve == "s_curve":
        k, c = p["strength"], p["centre"]
        if k < 1e-3:  # the limit as the strength goes to 0
            return x
        a, b = _logistic(-k * c), _logistic(k * (1.0 - c))
        return (_logistic(k * (x - c)) - a) / (b - a)
    if t.curve == "bump":
        # slope = 1 + amount * gaussian(centre, width), integrated in closed form and
        # rescaled to end at 1. amount > -1 keeps every slope positive.
        c, w, amt = p["centre"], p["width"], p["amount"]
        r = w * math.sqrt(2.0)

        def g(z):
            return w * math.sqrt(math.pi / 2.0) * (erf((z - c) / r) + erf(c / r))

        return (x + amt * g(x)) / (1.0 + amt * g(1.0))
    if t.curve == "hist_blend":
        a = p["amount"]
        if cdf is None:
            raise ValueError("hist_blend needs the counted pixels")
        return (1.0 - a) * x + a * np.interp(x, *cdf)
    raise ValueError(f"unknown curve {t.curve!r}")


def _cdf_for(image, t, counted, black, white):
    if t.curve != "hist_blend":
        return None
    v = counted if counted is not None else counted_values(image)
    return _blend_cdf(v, black, white)


def render(image: np.ndarray, t: Tone, counted: np.ndarray | None = None) -> np.ndarray:
    """The still as uint8, the source's size. Missing data clips to black and
    saturation to white. `counted` is `counted_values(image)` if the caller has it."""
    black, white = points(image, t)
    if not white > black:  # a degenerate untuned frame renders black, as `triage` does
        return np.zeros(image.shape, np.uint8)
    x = np.clip((image.astype(np.float64) - black) / (white - black), 0.0, 1.0)
    x = np.nan_to_num(x, nan=0.0)
    y = curve(x, t, _cdf_for(image, t, counted, black, white))
    return np.rint(np.clip(y, 0.0, 1.0) * 255.0).astype(np.uint8)


def histograms(image: np.ndarray, t: Tone, counted: np.ndarray | None = None) -> dict:
    """What the tool draws, all from the counted pixels:

    - `edges`/`counts`: the source histogram in DN. The axis spans p0.1..p99.9,
      widened to take in both points, plus 5% each side; bins are whole DN wide
      and aligned on whole DN, so integer data does not comb;
    - `curve_dn`/`curve_y`: the curve between the points, for the overlay;
    - `after`: the 256 output levels' counts.
    """
    v = counted if counted is not None else counted_values(image)
    black, white = points(image, t)
    if v.size:
        lo, hi = (float(q) for q in np.percentile(v, [0.1, 99.9]))
    else:
        lo, hi = black, white
    lo, hi = min(lo, black), max(hi, white)
    pad = 0.05 * (hi - lo) if hi > lo else 1.0
    lo, hi = lo - pad, hi + pad
    width = max(1, math.ceil((hi - lo) / 256))
    start = math.floor(lo) - 0.5
    n = max(1, math.ceil((hi - start) / width))
    edges = start + width * np.arange(n + 1)
    counts, _ = np.histogram(v, edges)
    out = {
        "black": black,
        "white": white,
        "edges": edges.tolist(),
        "counts": counts.tolist(),
        "curve_dn": [],
        "curve_y": [],
    }
    rendered = render(image, t, v)
    out["after"] = np.bincount(rendered[counted_mask(image)], minlength=256).tolist()
    if white > black:
        xs = np.linspace(0.0, 1.0, 257)
        ys = curve(xs, t, _cdf_for(image, t, v, black, white))
        out["curve_dn"] = (black + xs * (white - black)).tolist()
        out["curve_y"] = np.clip(ys, 0.0, 1.0).tolist()
    return out


# --------------------------------------------------------------------------
# the tuning file
# --------------------------------------------------------------------------

ENTRY_KEYS = {"product_id", "note", *TONE_KEYS}


@dataclass
class Tuning:
    """`data/inputs/dwell_grey_tuning.json`: the menu in file order, each still's
    tone (untuned stills are absent from `tones`) and notes."""

    description: str
    menu: list[str]
    tones: dict[str, Tone]
    notes: dict[str, str]


def load_tuning(path: Path | None = None) -> Tuning:
    """The tuning file, every entry validated. A missing file is an empty menu."""
    path = Path(path or config.DWELL_GREY_TUNING_JSON)
    if not path.exists():
        return Tuning("", [], {}, {})
    doc = json.loads(path.read_text())
    menu, tones, notes = [], {}, {}
    for i, e in enumerate(doc.get("stills", []), 1):
        pid = e.get("product_id")
        if not pid:
            raise ValueError(f"{path.name} entry {i}: no product_id")
        if pid in tones or pid in menu:
            raise ValueError(f"{path.name}: {pid} is listed more than once")
        unknown = set(e) - ENTRY_KEYS
        if unknown:
            raise ValueError(f"{path.name}: {pid} has unknown keys {sorted(unknown)}")
        try:
            t = from_json(e)
        except ValueError as err:
            raise ValueError(f"{path.name}: {pid}: {err}") from None
        menu.append(pid)
        if t != Tone():
            tones[pid] = t
        if e.get("note"):
            notes[pid] = e["note"]
    return Tuning(doc.get("description", ""), menu, tones, notes)


def save_tuning(path: Path, tuning: Tuning) -> None:
    """One still per line, in menu order; swapped in by rename, so a crash leaves
    the old file or the new one."""
    path = Path(path)
    lines = []
    for pid in tuning.menu:
        e = {"product_id": pid, **to_json(tuning.tones.get(pid, Tone()))}
        if tuning.notes.get(pid):
            e["note"] = tuning.notes[pid]
        lines.append("    " + json.dumps(e))
    text = (
        '{\n  "description": '
        + json.dumps(tuning.description)
        + ',\n  "stills": [\n'
        + ",\n".join(lines)
        + "\n  ]\n}\n"
    )
    tmp = path.with_suffix(".tmp")
    tmp.write_text(text)
    os.replace(tmp, path)


def curves_spec() -> list[dict]:
    """`CURVES` for the tool's page, which builds its controls from it."""
    return [
        {
            "name": name,
            "label": CURVE_LABELS[name],
            "params": [
                {
                    "name": p.name,
                    "label": p.label,
                    "neutral": p.neutral,
                    "min": p.lo,
                    "max": p.hi,
                    "step": p.step,
                }
                for p in params
            ],
        }
        for name, params in CURVES.items()
    ]
