"""The dwell sequence: hand-picked stills held for a few seconds each.

Near closest approach the cadence collapses and the scan platform swings, so the
frames there do not read as motion. The answer is to stop pretending they are
video: cut out of the timelapse, hold a few chosen frames long enough to look at,
and cut back in.

This module owns only the *list* -- which frames, in what order, held how long,
and rendered with which stretch. Turning that into output frames belongs to the
export; keeping it separate means the sequence can be edited and inspected
(`inv dwell-options`) without touching the renderer.

The list is a checked-in input, `data/inputs/dwell_sequence.json`, and it is a
selection *from* the frames the hand review flagged `dwell_candidate` in
`image_quality_labels.json`. Flagging a frame makes it available; listing it here
puts it in the film.
"""

from __future__ import annotations

import json
from dataclasses import dataclass

from voyager_flyby import config

# Fallback when an entry does not name one. The close-in stills are invisible
# under the pipeline's p1/p99 stretch -- that is why they were flagged bad in
# the first place -- so the default here is deliberately not the pipeline's.
DEFAULT_STRETCH = "equalized"
# The per-still hold lives in config, like every other tunable. The dwell section
# has no fixed duration -- it is this many seconds times however many stills are
# enabled, so adding one lengthens the film rather than shortening the others.
DEFAULT_HOLD_SECONDS = config.DWELL_HOLD_SECONDS
# A source frame is 1000 px and the canvas is 2000 px, so a held still is scaled
# x2 to fill the screen exactly. Flatly, not to match anything: the scale
# schedule's zoom on either side of the cut is deliberately ignored, because a
# held still is a picture being looked at rather than a moment in a flyby. The
# per-entry override exists for a frame whose subject runs off the edge.
DEFAULT_ZOOM = config.EXPORT_CANVAS_SIZE / config.EXPORT_SOURCE_SIZE


@dataclass(frozen=True)
class DwellEntry:
    """One held still."""

    product_id: str
    hold_seconds: float
    stretch: str
    zoom: float
    note: str

    def frame_count(self, framerate: int) -> int:
        """How many output frames this still occupies. At least one."""
        return max(1, round(self.hold_seconds * framerate))


def load_sequence(path=None) -> list[DwellEntry]:
    """The ordered dwell sequence, or an empty list if the file is absent.

    An empty list means "no dwell section", which is a valid configuration and
    what every recipe did before this existed.
    """
    path = path or config.DWELL_SEQUENCE_JSON
    if not path.exists():
        return []
    doc = json.loads(path.read_text())
    return [
        DwellEntry(
            product_id=e["product_id"],
            hold_seconds=float(e.get("hold_seconds", DEFAULT_HOLD_SECONDS)),
            stretch=e.get("stretch", DEFAULT_STRETCH),
            zoom=float(e.get("zoom", DEFAULT_ZOOM)),
            note=e.get("note", ""),
        )
        for e in doc["sequence"]
        if e.get("enabled", True)
    ]


def sort_chronologically(entries: list[DwellEntry], times: dict[str, object]) -> list[DwellEntry]:
    """The sequence in capture order, whatever order the file lists them in.

    The dwell section plays chronologically by rule, not by convention: the file
    is hand-edited and reordering it by accident should not silently reorder the
    film. Entries with no known time sort last, in file order, rather than
    raising -- a still whose metadata is missing is still a still.
    """
    known = [e for e in entries if times.get(e.product_id) is not None]
    unknown = [e for e in entries if times.get(e.product_id) is None]
    return sorted(known, key=lambda e: times[e.product_id]) + unknown


def total_seconds(entries: list[DwellEntry]) -> float:
    return sum(e.hold_seconds for e in entries)


def validate(entries: list[DwellEntry], available: set[str]) -> list[str]:
    """Problems with the sequence, as human-readable strings.

    Checks membership against the dwell-flagged set rather than silently
    rendering whatever is named: a typo in a hand-edited JSON file should not
    quietly produce a different film.
    """
    problems = []
    seen = set()
    for e in entries:
        if e.product_id in seen:
            problems.append(f"{e.product_id}: listed more than once")
        seen.add(e.product_id)
        if available and e.product_id not in available:
            problems.append(f"{e.product_id}: not flagged dwell_candidate in the labels")
        if e.hold_seconds <= 0:
            problems.append(f"{e.product_id}: hold_seconds must be positive")
        if e.zoom <= 0:
            problems.append(f"{e.product_id}: zoom must be positive")
    return problems
