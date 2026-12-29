"""Turn 44: dwell candidates grouped into runs, colour sets, and the composed still."""

from datetime import UTC, datetime, timedelta

import numpy as np
import pytest

from voyager_flyby import config, dwell_runs
from voyager_flyby.dwell_runs import Frame

T0 = datetime(1980, 11, 13, 15, 19, tzinfo=UTC)


def fr(minutes, filt="GREEN", camera="WA", row=500.0, col=500.0, pid=None):
    t = T0 + timedelta(minutes=minutes)
    return Frame(pid or f"C{minutes:07.0f}_GEOMED", t, camera, filt, None, row, col)


# ---------------------------------------------------------------- runs


def test_runs_split_on_a_long_gap_and_on_a_camera_change():
    frames = [fr(0), fr(5), fr(10), fr(30), fr(35, camera="NA"), fr(40, camera="NA")]
    runs = dwell_runs.split_runs(frames, max_gap_s=15 * 60)
    assert [[f.t for f in r] for r in runs] == [
        [frames[0].t, frames[1].t, frames[2].t],
        [frames[3].t],
        [frames[4].t, frames[5].t],
    ]


def test_runs_are_time_ordered_whatever_the_input_order():
    frames = [fr(10), fr(0), fr(5)]
    (run,) = dwell_runs.split_runs(frames, max_gap_s=15 * 60)
    assert [f.t for f in run] == sorted(f.t for f in frames)


# ---------------------------------------------------------------- colour sets


def test_a_repeated_filter_starts_a_new_set_and_clear_and_methane_are_skipped():
    run = [
        fr(0, "VIOLET"),
        fr(5, "ORANGE"),
        fr(10, "GREEN"),
        fr(15, "CH4_JS"),
        fr(16, "CLEAR"),
        fr(20, "VIOLET"),
        fr(25, "ORANGE"),
    ]
    sets = dwell_runs.colour_sets(run)
    assert [dwell_runs.filters_label(s) for s in sets] == ["VOG", "VO"]


def test_a_set_breaks_when_the_aim_moves_too_far():
    far = config.DWELL_COLOUR_MAX_AIM_PX + 1
    run = [fr(0, "GREEN"), fr(3, "BLUE", col=500 + far / 2), fr(6, "ORANGE", col=500 + far)]
    assert [dwell_runs.filters_label(s) for s in dwell_runs.colour_sets(run)] == ["GB", "O"]


def test_a_set_breaks_when_it_spans_too_long():
    late = config.COLOUR_MAX_DT_S / 60 + 1
    run = [fr(0, "GREEN"), fr(late, "BLUE")]
    assert [dwell_runs.filters_label(s) for s in dwell_runs.colour_sets(run)] == ["G", "B"]


def test_a_frame_without_pointing_never_joins_a_set():
    run = [fr(0, "GREEN"), fr(3, "BLUE", row=None, col=None)]
    assert len(dwell_runs.colour_sets(run)) == 2


@pytest.mark.parametrize(
    "filters, still",
    [("GB", True), ("OV", True), ("GOV", True), ("GO", False), ("BV", False), ("V", False)],
)
def test_a_still_needs_a_reference_and_a_blue(filters, still):
    names = {"G": "GREEN", "O": "ORANGE", "B": "BLUE", "V": "VIOLET"}
    s = [fr(i, names[c]) for i, c in enumerate(filters)]
    assert dwell_runs.is_still(s) is still


# ---------------------------------------------------------------- names


def test_file_and_directory_names_sort_chronologically():
    run = [fr(m, f) for m, f in [(0, "CLEAR"), (5, "VIOLET"), (10, "GREEN"), (65, "BLUE")]]
    names = [dwell_runs.frame_file_name(j, f) for j, f in enumerate(run, 1)]
    assert names == sorted(names)
    assert names[0] == "01_1519_CLEAR_C0000000.png"
    early = dwell_runs.run_dir_name(2, [fr(0)])
    late = dwell_runs.run_dir_name(10, [fr(60 * 24)])
    assert early < late
    assert early == "run_02_1980-11-13_1519_WA_1frame"
    assert dwell_runs.run_dir_name(3, run) == "run_03_1980-11-13_1519-1624_WA_4frames"


def test_colour_stills_sort_after_the_frames():
    s = [fr(5, "VIOLET"), fr(10, "GREEN")]
    still = dwell_runs.still_file_name(1, s)
    assert still == "colour_1_1524-1529_VG.png"
    assert sorted([still, "17_1530_GREEN_C1.png"])[-1] == still


# ---------------------------------------------------------------- the still, rendered


def _scene() -> np.ndarray:
    """A lit limb with cloud bands and a ring: grey, so an aligned still is grey."""
    yy, xx = np.mgrid[0:1000, 0:1000].astype(np.float32)
    r = np.hypot(yy - 1100, xx - 700)
    disc = (r < 650).astype(np.float32) * (0.6 + 0.25 * np.sin(yy / 23.0))
    ring = ((np.abs((yy - 0.35 * xx) - 150) < 18) & (r > 660)).astype(np.float32) * 0.5
    return 1000 * (disc + ring) + 5


def _shifted(a: np.ndarray, drow: int, dcol: int) -> np.ndarray:
    out = np.zeros_like(a)
    out[max(drow, 0) : 1000 + min(drow, 0), max(dcol, 0) : 1000 + min(dcol, 0)] = a[
        max(-drow, 0) : 1000 + min(-drow, 0), max(-dcol, 0) : 1000 + min(-dcol, 0)
    ]
    return np.where(out == 0, 5, out)


def test_a_still_aligns_channels_whose_pointing_is_off(monkeypatch):
    monkeypatch.setattr(config, "COLOUR_CANVAS_PX", 1000)
    scene = _scene()
    # true scene motion (rows, cols) per channel, and what the pointing says
    true = {"GREEN": (0, 0), "ORANGE": (30, -40), "BLUE": (-25, 20)}
    error = {"GREEN": (0, 0), "ORANGE": (9, -7), "BLUE": (-6, 11)}
    frames, images = [], {}
    for i, (name, (dr, dc)) in enumerate(true.items()):
        er, ec = error[name]
        pid = f"C000000{i}_GEOMED"
        images[pid] = _shifted(scene, dr, dc)
        frames.append(fr(3 * i, name, row=500.0 + dr + er, col=500.0 + dc + ec, pid=pid))
    masks = {cam: np.zeros((1000, 1000), bool) for cam in ("WAC", "NAC")}

    bgr, record = dwell_runs.compose_still(frames, images.__getitem__, masks)

    assert bgr is not None, record
    assert record["channels"] == "OGB"
    for name in ("ORANGE", "BLUE"):
        dx, dy = (float(v) for v in record[f"{name}_correction"].split(" ")[0].split(","))
        er, ec = error[name]
        assert dx == pytest.approx(-ec, abs=0.5) and dy == pytest.approx(-er, abs=0.5), name
    # grey in, grey out: no colour fringe along the limb or the ring
    lit = bgr.max(axis=-1) > 40
    spread = bgr.max(axis=-1).astype(int) - bgr.min(axis=-1).astype(int)
    assert np.percentile(spread[lit], 99) < 12


def test_a_channel_that_cannot_be_aligned_is_left_out(monkeypatch):
    monkeypatch.setattr(config, "COLOUR_CANVAS_PX", 1000)
    monkeypatch.setattr(config, "DWELL_COLOUR_MAX_CORRECTION_PX", 2.0)
    scene = _scene()
    images = {"C0000000_GEOMED": scene, "C0000001_GEOMED": _shifted(scene, 0, 20)}
    frames = [
        fr(0, "GREEN", pid="C0000000_GEOMED"),
        fr(3, "BLUE", pid="C0000001_GEOMED"),  # pointing says no move: 20 px off
    ]
    masks = {cam: np.zeros((1000, 1000), bool) for cam in ("WAC", "NAC")}
    bgr, record = dwell_runs.compose_still(frames, images.__getitem__, masks)
    assert bgr is None
    assert record["unaligned"] == "C0000001_GEOMED"
    assert record["skipped"] == "too few channels could be aligned"
