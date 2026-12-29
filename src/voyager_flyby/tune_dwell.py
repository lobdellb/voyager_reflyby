"""The grey dwell still tuning tool's logic (`inv tune-dwell`, turn 46), with no web layer.

Two checked-in files, one fact each:

- `data/inputs/dwell_grey_tuning.json` (`tone.load_tuning`) says how each still on
  the menu looks;
- `data/inputs/dwell_sequence.json` alone says whether a still plays. A still is
  "selected" exactly when the play list has an enabled grey entry for it, so the
  two files cannot disagree.

Saving re-reads both files from disk first, so a hand edit made while the tool was
open survives, and refuses to write a play list that would not load or check.
`tune_dwell_server.py` is a thin Flask wrapper over this module.
"""

from __future__ import annotations

import copy
import json
import os
import sqlite3
from datetime import datetime
from pathlib import Path

from voyager_flyby import dwell, tone, triage


def still_info(conn: sqlite3.Connection, pids: list[str]) -> dict[str, dict]:
    """Time, camera, filter and exposure for each product that has metadata."""
    if not pids:
        return {}
    marks = ", ".join("?" * len(pids))
    rows = conn.execute(
        "SELECT product_id, image_time, instrument_name, filter_name, exposure_duration "
        f"FROM image_metadata WHERE product_id IN ({marks})",
        pids,
    ).fetchall()
    return {
        r[0]: {
            "time": str(r[1]),
            "camera": "WA" if "WIDE" in (r[2] or "") else "NA",
            "filter": r[3],
            "exposure": r[4],
        }
        for r in rows
    }


def read_play_list(path: Path) -> dict:
    path = Path(path)
    if not path.exists():
        return {"description": "", "sequence": []}
    return json.loads(path.read_text())


def selected(doc: dict) -> set[str]:
    """Products with an enabled grey entry. A colour still never makes one of its
    channels "selected": a frame may be both."""
    return {
        e["product_id"]
        for e in doc.get("sequence", [])
        if "product_id" in e and e.get("enabled", True)
    }


def _frames(doc: dict) -> set[str]:
    return {p for e in doc.get("sequence", []) for p in e.get("colour", [e.get("product_id")])}


def _entry_date(e: dict, dates: dict[str, datetime], filters: dict[str, str]):
    """A grey entry's frame time; a colour entry's reference channel's time."""
    if "product_id" in e:
        return dates.get(e["product_id"])
    ref = dwell.reference_filter([filters.get(p) for p in e["colour"]])
    return next((dates.get(p) for p in e["colour"] if filters.get(p) == ref), None)


def set_selected(
    doc: dict, pid: str, on: bool, dates: dict[str, datetime], filters: dict[str, str]
) -> dict:
    """A copy of `doc` with `pid` selected or not. Selecting re-enables a benched
    grey entry if there is one; otherwise it inserts `{"product_id": pid}` before
    the first entry dated later than the still, or appends it. Deselecting removes
    its grey entries. Nothing else changes: colour stills, other grey stills,
    holds, notes, order."""
    doc = copy.deepcopy(doc)
    seq = doc.setdefault("sequence", [])
    mine = [e for e in seq if e.get("product_id") == pid]
    if not on:
        doc["sequence"] = [e for e in seq if e.get("product_id") != pid]
        return doc
    if any(e.get("enabled", True) for e in mine):
        return doc
    if mine:
        mine[0].pop("enabled", None)
        return doc
    when = dates.get(pid)
    at = len(seq)
    if when is not None:
        for i, e in enumerate(seq):
            t = _entry_date(e, dates, filters)
            if t is not None and t > when:
                at = i
                break
    seq.insert(at, {"product_id": pid})
    return doc


def play_list_text(doc: dict) -> str:
    """The play list's own layout: the description, then one entry per line, so
    reordering the section by hand means moving lines."""
    lines = ",\n".join("    " + json.dumps(e) for e in doc.get("sequence", []))
    return (
        '{\n  "description": '
        + json.dumps(doc.get("description", ""))
        + ',\n  "sequence": [\n'
        + lines
        + ("\n" if lines else "")
        + "  ]\n}\n"
    )


def problems(doc: dict, available: set[str], filters: dict[str, str]) -> list[str]:
    """Why `doc` would not load or check, as the exports would say it, or could
    not be written back whole."""
    extra = sorted(set(doc) - {"description", "sequence"})
    if extra:
        return [f"the play list has top-level keys the tool cannot keep: {extra}"]
    try:
        entries = dwell.parse_sequence(doc)
    except ValueError as e:
        return [str(e)]
    return dwell.validate(entries, available, filters)


def _dates_filters(conn: sqlite3.Connection, pids) -> tuple[dict, dict]:
    pids = sorted(p for p in pids if p)
    if not pids:
        return {}, {}
    marks = ", ".join("?" * len(pids))
    rows = conn.execute(
        f"SELECT product_id, image_time, filter_name FROM image_metadata "
        f"WHERE product_id IN ({marks})",
        pids,
    ).fetchall()
    dates = {r[0]: datetime.fromisoformat(str(r[1])) for r in rows}
    return dates, {r[0]: r[2] for r in rows}


def save(
    conn: sqlite3.Connection,
    pid: str,
    t: tone.Tone | None,
    on: bool,
    tuning_path: Path,
    sequence_path: Path,
    available: set[str] | None = None,
) -> None:
    """Store `pid`'s tone (None or `Tone()` = untuned) and its selection.

    Both files are re-read first. The new play list is checked as the exports
    would check it before either file is written; a problem raises `ValueError`
    and nothing changes on disk."""
    tuning = tone.load_tuning(tuning_path)
    if pid not in tuning.menu:
        raise ValueError(f"{pid} is not on the tuning menu")
    t = t or tone.Tone()
    tone.validate(t)
    doc = read_play_list(sequence_path)
    dates, filters = _dates_filters(conn, _frames(doc) | {pid})
    new = set_selected(doc, pid, on, dates, filters)
    if available is None:
        available = set(triage.dwell_ids())
    bad = problems(new, available, filters)
    if bad:
        raise ValueError("the play list would not check: " + "; ".join(bad))
    if t == tone.Tone():
        tuning.tones.pop(pid, None)
    else:
        tuning.tones[pid] = t
    tone.save_tuning(tuning_path, tuning)
    if new != doc:
        write_play_list(sequence_path, new)


def write_play_list(path: Path, doc: dict) -> None:
    """Swapped in by rename, so a crash leaves the old file or the new one."""
    path = Path(path)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(play_list_text(doc))
    os.replace(tmp, path)
