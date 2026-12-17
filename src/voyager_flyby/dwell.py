"""The dwell sequence: hand-picked stills held for a few seconds each.

Near closest approach the cadence collapses and the scan platform swings, so the
frames there do not read as motion. The answer is to stop pretending they are
video: cut out of the timelapse, hold a few chosen frames long enough to look at,
and cut back in.

This module owns only the *list* -- which stills, in what order, held how long,
and drawn how. Turning that into output frames belongs to the exports; keeping it
separate means the sequence can be edited and inspected (`inv dwell-options`)
without touching the renderers.

The list is a checked-in input, `data/inputs/dwell_sequence.json`, and it is a
selection *from* the frames the hand review flagged `dwell_candidate` in
`image_quality_labels.json`. Flagging a frame makes it available; listing it here
puts it in the film. The stills play in the order the file lists them (turn 45).

An entry is one of two kinds (turn 45):

- a **grey still**, `"product_id"`: one frame. How it looks is not the play list's
  business: its black point, white point and curve come from
  `data/inputs/dwell_grey_tuning.json` (`tone.py`, `inv tune-dwell`, turn 46),
  and an untuned still is linear between the film's 1%/99% points;
- a **colour still**, `"colour": [product ids]`: a colour set, composed by the
  colour film as `inv dwell-runs` composes it (`dwell_runs.compose_still`). The
  grey film shows its reference channel instead, drawn as that frame would be
  drawn as a grey still.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, replace

from voyager_flyby import config, tone

COLOUR_FILTERS = ("ORANGE", "GREEN", "BLUE", "VIOLET")
# A colour still is placed on, and dated by, its first-available reference channel;
# `dwell_runs.compose_still` and both exports use this one rule.
REFERENCE_FILTERS = ("GREEN", "ORANGE")

# The default per-still hold lives in config, like every other tunable; an entry's
# own `hold_seconds` overrides it. The dwell section has no fixed duration -- it is
# the sum of its stills' holds, so adding one lengthens the film rather than
# shortening the others.
DEFAULT_HOLD_SECONDS = config.DWELL_HOLD_SECONDS
# A source frame is 1000 px and the canvas is 2000 px, so a held still is scaled
# x2 to fill the screen exactly. Flatly, not to match anything: the scale
# schedule's zoom on either side of the cut is deliberately ignored, because a
# held still is a picture being looked at rather than a moment in a flyby. The
# per-entry override exists for a frame whose subject runs off the edge.
DEFAULT_ZOOM = config.EXPORT_CANVAS_SIZE / config.EXPORT_SOURCE_SIZE


@dataclass(frozen=True)
class DwellEntry:
    """One held still.

    For a colour still, `colour` lists its frames and `product_id` is its
    reference channel -- empty as loaded, filled in by `check`, which every
    export calls before using an entry.
    """

    product_id: str
    hold_seconds: float
    zoom: float
    note: str
    colour: tuple[str, ...] = ()
    # How the still is drawn in grey (for a colour still, the grey film's stand-in).
    # Set by `check` from the tuning file; `Tone()` until then.
    tone: tone.Tone = tone.Tone()

    @property
    def frames(self) -> tuple[str, ...]:
        """Every frame this still is made from."""
        return self.colour or (self.product_id,)

    @property
    def label(self) -> str:
        """How problems name this entry."""
        return "colour " + "+".join(self.colour) if self.colour else self.product_id

    def frame_count(self, framerate: int) -> int:
        """How many output frames this still occupies. At least one."""
        return max(1, round(self.hold_seconds * framerate))


def load_sequence(path=None) -> list[DwellEntry]:
    """The dwell sequence in file order, or an empty list if the file is absent.

    An empty list means "no dwell section", which is a valid configuration and
    what every recipe did before this existed. A malformed entry raises here,
    naming its position, rather than being skipped.
    """
    path = path or config.DWELL_SEQUENCE_JSON
    if not path.exists():
        return []
    return parse_sequence(json.loads(path.read_text()))


def parse_sequence(doc: dict) -> list[DwellEntry]:
    """The enabled entries of a sequence document, in order; raises on a malformed
    one. `inv tune-dwell` parses a play list it is about to write with this."""
    return [_entry(i, e) for i, e in enumerate(doc["sequence"], 1) if e.get("enabled", True)]


def _entry(i: int, e: dict) -> DwellEntry:
    if ("product_id" in e) == ("colour" in e):
        raise ValueError(f"dwell entry {i}: give exactly one of product_id or colour")
    if "colour" in e and not e["colour"]:
        raise ValueError(f"dwell entry {i}: colour lists no frames")
    if "colour" in e and ({"stretch", "zoom"} & e.keys()):
        # The colour film composes these itself; a stretch or zoom here would be ignored.
        raise ValueError(f"dwell entry {i}: a colour still takes no stretch or zoom")
    if "stretch" in e:
        # Turn 46: a grey still's look lives in the tuning file, not the play list.
        raise ValueError(
            f"dwell entry {i}: a grey still takes no stretch; its look comes from "
            "data/inputs/dwell_grey_tuning.json (inv tune-dwell)"
        )
    return DwellEntry(
        product_id=e.get("product_id", ""),
        hold_seconds=float(e.get("hold_seconds", DEFAULT_HOLD_SECONDS)),
        zoom=float(e.get("zoom", DEFAULT_ZOOM)),
        note=e.get("note", ""),
        colour=tuple(e.get("colour", ())),
    )


def total_seconds(entries: list[DwellEntry]) -> float:
    return sum(e.hold_seconds for e in entries)


def reference_filter(names) -> str | None:
    """The filter a colour still is placed on: GREEN, else ORANGE, else None."""
    return next((f for f in REFERENCE_FILTERS if f in names), None)


def validate(
    entries: list[DwellEntry], available: set[str], filters: dict[str, str] | None = None
) -> list[str]:
    """Problems with the sequence, as human-readable strings.

    Checks membership against the dwell-flagged set rather than silently
    rendering whatever is named: a typo in a hand-edited JSON file should not
    quietly produce a different film. `filters` (product id -> filter name) is
    needed for the colour rules, which a colour set must meet to make a still:
    colour filters only, none repeated, GREEN or ORANGE and BLUE or VIOLET.
    """
    problems = []
    seen = set()
    for e in entries:
        key = frozenset(e.colour) or e.product_id
        if key in seen:
            problems.append(f"{e.label}: listed more than once")
        seen.add(key)
        for pid in e.frames:
            if available and pid not in available:
                problems.append(f"{e.label}: {pid} is not flagged dwell_candidate in the labels")
        if e.hold_seconds <= 0:
            problems.append(f"{e.label}: hold_seconds must be positive")
        if e.zoom <= 0:
            problems.append(f"{e.label}: zoom must be positive")
        if e.colour and filters is not None:
            problems += _colour_problems(e, filters)
    return problems


def _colour_problems(e: DwellEntry, filters: dict[str, str]) -> list[str]:
    names = [filters.get(pid) for pid in e.colour]
    odd = [
        f"{pid} ({n})" for pid, n in zip(e.colour, names, strict=True) if n not in COLOUR_FILTERS
    ]
    if odd:
        return [f"{e.label}: not a colour filter: {', '.join(odd)}"]
    problems = []
    if len(set(names)) < len(names):
        problems.append(f"{e.label}: a filter repeats ({' '.join(names)})")
    if reference_filter(names) is None or not {"BLUE", "VIOLET"} & set(names):
        problems.append(f"{e.label}: needs GREEN or ORANGE, and BLUE or VIOLET")
    return problems


def check(
    entries: list[DwellEntry],
    available: set[str],
    filters: dict[str, str],
    tones: dict[str, tone.Tone] | None = None,
) -> tuple[list[DwellEntry], list[str]]:
    """(entries ready to render, problems). Validates, then sets each colour
    entry's `product_id` to its reference channel -- the frame that dates and
    captions it, and that the grey film shows in its place -- and gives every
    entry its frame's tone from the tuning file (`Tone()` if untuned).

    `tones=None` loads the tuning file here, so no export can forget it; a bad
    tuning file raises before anything is rendered. When there are problems the
    entries come back unchanged and must not be rendered."""
    problems = validate(entries, available, filters)
    if problems:
        return entries, problems
    if tones is None:
        tones = tone.load_tuning().tones
    ready = []
    for e in entries:
        if e.colour:
            ref = reference_filter([filters[pid] for pid in e.colour])
            e = replace(e, product_id=next(p for p in e.colour if filters[p] == ref))
        ready.append(replace(e, tone=tones.get(e.product_id, tone.Tone())))
    return ready, []
