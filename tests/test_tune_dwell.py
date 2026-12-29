"""Tests for `tune_dwell.py`: saving a grey still, and its selection in the play list."""

import json
import sqlite3
from datetime import UTC, datetime

import pytest

from voyager_flyby import config, tone, tune_dwell

FRAMES = {  # product -> (time, filter)
    "EARLY": ("1980-11-12T09:00:00+00:00", "CLEAR"),
    "A": ("1980-11-12T10:00:00+00:00", "CLEAR"),
    "V": ("1980-11-12T10:30:00+00:00", "VIOLET"),
    "MID": ("1980-11-12T10:32:00+00:00", "CLEAR"),
    "G": ("1980-11-12T10:35:00+00:00", "GREEN"),
    "B": ("1980-11-12T10:40:00+00:00", "CLEAR"),
    "C": ("1980-11-12T12:00:00+00:00", "CLEAR"),
    "LATE": ("1980-11-12T13:00:00+00:00", "CLEAR"),
}
DOC = {
    "description": "play list",
    "sequence": [
        {"product_id": "A", "hold_seconds": 4},
        {"colour": ["V", "G"], "note": "a colour still"},
        {"product_id": "C"},
    ],
}


@pytest.fixture
def conn():
    c = sqlite3.connect(":memory:")
    c.execute(
        "CREATE TABLE image_metadata (product_id TEXT, image_time TEXT, "
        "instrument_name TEXT, filter_name TEXT, exposure_duration REAL)"
    )
    c.executemany(
        "INSERT INTO image_metadata VALUES (?, ?, ?, ?, 0.5)",
        [(p, t, config.INSTRUMENT_WA, f) for p, (t, f) in FRAMES.items()],
    )
    return c


def dates_filters():
    return (
        {p: datetime.fromisoformat(t) for p, (t, _) in FRAMES.items()},
        {p: f for p, (_, f) in FRAMES.items()},
    )


def order(doc):
    return [e.get("product_id") or "+".join(e["colour"]) for e in doc["sequence"]]


@pytest.mark.parametrize(
    "pid, expected",
    [
        ("EARLY", ["EARLY", "A", "V+G", "C"]),
        ("B", ["A", "V+G", "B", "C"]),
        # the colour still is dated by its reference channel (GREEN, 10:35), not its
        # first frame (VIOLET, 10:30), so a still at 10:32 goes before it
        ("MID", ["A", "MID", "V+G", "C"]),
        ("LATE", ["A", "V+G", "C", "LATE"]),
    ],
)
def test_selecting_inserts_in_chronological_place(pid, expected):
    new = tune_dwell.set_selected(DOC, pid, True, *dates_filters())
    assert order(new) == expected
    assert {"product_id": pid} in new["sequence"]
    assert order(DOC) == ["A", "V+G", "C"]  # the input is not modified


def test_selecting_leaves_every_other_entry_alone():
    new = tune_dwell.set_selected(DOC, "B", True, *dates_filters())
    assert [e for e in new["sequence"] if e.get("product_id") != "B"] == DOC["sequence"]
    assert new["description"] == DOC["description"]


def test_selecting_a_benched_entry_re_enables_it_and_keeps_its_hold():
    doc = {"sequence": [{"product_id": "B", "enabled": False, "hold_seconds": 7}]}
    new = tune_dwell.set_selected(doc, "B", True, *dates_filters())
    assert new["sequence"] == [{"product_id": "B", "hold_seconds": 7}]


def test_selecting_twice_changes_nothing_and_deselecting_removes():
    once = tune_dwell.set_selected(DOC, "B", True, *dates_filters())
    assert tune_dwell.set_selected(once, "B", True, *dates_filters()) == once
    assert tune_dwell.set_selected(once, "B", False, *dates_filters()) == DOC


def test_a_colour_channel_is_not_a_selected_grey_still():
    assert tune_dwell.selected(DOC) == {"A", "C"}
    # deselecting G as a grey still leaves the colour still that uses it alone
    assert tune_dwell.set_selected(DOC, "G", False, *dates_filters()) == DOC


def test_benched_entries_are_not_selected():
    doc = {"sequence": [{"product_id": "B", "enabled": False}, {"product_id": "C"}]}
    assert tune_dwell.selected(doc) == {"C"}


def test_the_checked_in_play_list_round_trips_byte_for_byte():
    text = config.DWELL_SEQUENCE_JSON.read_text()
    assert tune_dwell.play_list_text(json.loads(text)) == text


# --------------------------------------------------------------------------
# save
# --------------------------------------------------------------------------


@pytest.fixture
def files(tmp_path):
    tuning = tmp_path / "tuning.json"
    seq = tmp_path / "sequence.json"
    tone.save_tuning(tuning, tone.Tuning("menu", ["B", "C", "MID"], {}, {"B": "a note"}))
    tune_dwell.write_play_list(seq, DOC)
    return tuning, seq


AVAILABLE = set(FRAMES)
T = tone.Tone("power", 0, 900, {"g": 0.7})


def test_save_writes_the_tone_and_the_selection(conn, files):
    tuning, seq = files
    tune_dwell.save(conn, "B", T, True, tuning, seq, AVAILABLE)
    assert tone.load_tuning(tuning).tones == {"B": T}
    assert order(json.loads(seq.read_text())) == ["A", "V+G", "B", "C"]


def test_save_untuned_drops_the_tone_but_keeps_the_note(conn, files):
    tuning, seq = files
    tune_dwell.save(conn, "B", T, False, tuning, seq, AVAILABLE)
    tune_dwell.save(conn, "B", None, False, tuning, seq, AVAILABLE)
    t = tone.load_tuning(tuning)
    assert t.tones == {} and t.notes == {"B": "a note"}


def test_save_rereads_the_files_so_a_hand_edit_survives(conn, files):
    tuning, seq = files
    doc = json.loads(seq.read_text())
    doc["sequence"][0]["note"] = "edited by hand while the tool was open"
    seq.write_text(json.dumps(doc))
    tune_dwell.save(conn, "B", T, True, tuning, seq, AVAILABLE)
    after = json.loads(seq.read_text())["sequence"]
    assert after[0]["note"] == "edited by hand while the tool was open"


def test_save_refuses_a_play_list_that_would_not_check(conn, files):
    tuning, seq = files
    before = tuning.read_text(), seq.read_text()
    with pytest.raises(ValueError, match="B is not flagged dwell_candidate"):
        tune_dwell.save(conn, "B", T, True, tuning, seq, AVAILABLE - {"B"})
    assert (tuning.read_text(), seq.read_text()) == before


def test_save_refuses_a_play_list_it_could_not_write_back_whole(conn, files):
    tuning, seq = files
    seq.write_text(json.dumps({**DOC, "version": 2}))
    before = tuning.read_text(), seq.read_text()
    with pytest.raises(ValueError, match=r"cannot keep: \['version'\]"):
        tune_dwell.save(conn, "B", T, True, tuning, seq, AVAILABLE)
    assert (tuning.read_text(), seq.read_text()) == before


def test_save_refuses_a_still_not_on_the_menu(conn, files):
    tuning, seq = files
    with pytest.raises(ValueError, match="not on the tuning menu"):
        tune_dwell.save(conn, "A", T, True, tuning, seq, AVAILABLE)


def test_still_info(conn):
    info = tune_dwell.still_info(conn, ["B", "NOPE"])
    assert info == {
        "B": {"time": FRAMES["B"][0], "camera": "WA", "filter": "CLEAR", "exposure": 0.5}
    }


def test_dates_read_back_as_aware_datetimes(conn):
    dates, filters = tune_dwell._dates_filters(conn, {"G", "B"})
    assert dates["G"] == datetime(1980, 11, 12, 10, 35, tzinfo=UTC) and filters["G"] == "GREEN"
