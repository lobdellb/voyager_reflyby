"""Unit tests for the dwell sequence and its rendering."""

import json

import numpy as np
import pytest

from voyager_flyby import config, dwell, export, tone


def write_sequence(tmp_path, entries):
    p = tmp_path / "dwell_sequence.json"
    p.write_text(json.dumps({"sequence": entries}))
    return p


def test_missing_file_means_no_dwell_section(tmp_path):
    """An absent sequence must be a valid configuration -- it is what every
    recipe did before the dwell section existed."""
    assert dwell.load_sequence(tmp_path / "nope.json") == []


def test_disabled_entries_are_left_out(tmp_path):
    p = write_sequence(
        tmp_path,
        [
            {"product_id": "A_GEOMED", "enabled": True},
            {"product_id": "B_GEOMED", "enabled": False},
            {"product_id": "C_GEOMED"},  # default is enabled
        ],
    )
    assert [e.product_id for e in dwell.load_sequence(p)] == ["A_GEOMED", "C_GEOMED"]


def test_defaults_are_applied(tmp_path):
    p = write_sequence(tmp_path, [{"product_id": "A_GEOMED"}])
    (e,) = dwell.load_sequence(p)
    assert e.hold_seconds == dwell.DEFAULT_HOLD_SECONDS
    assert e.tone == tone.Tone()  # untuned until check() reads the tuning file


def test_a_grey_entry_takes_no_stretch(tmp_path):
    """Turn 46: a grey still's look lives in the tuning file, not the play list."""
    p = write_sequence(tmp_path, [{"product_id": "A_GEOMED", "stretch": "flat"}])
    with pytest.raises(ValueError, match="dwell entry 1: a grey still takes no stretch"):
        dwell.load_sequence(p)


def test_hold_converts_to_a_whole_number_of_frames():
    e = dwell.DwellEntry("A_GEOMED", 3.0, 2.0, "")
    assert e.frame_count(30) == 90
    assert e.frame_count(24) == 72
    # a hold shorter than one frame still shows for one frame, never zero
    assert dwell.DwellEntry("A", 0.001, 2.0, "").frame_count(30) == 1


def test_validate_catches_typos_duplicates_and_bad_holds():
    entries = [
        dwell.DwellEntry("A_GEOMED", 3.0, 2.0, ""),
        dwell.DwellEntry("A_GEOMED", 3.0, 2.0, ""),
        dwell.DwellEntry("TYPO_GEOMED", 3.0, 2.0, ""),
        dwell.DwellEntry("B_GEOMED", 0.0, 2.0, ""),
    ]
    problems = dwell.validate(entries, {"A_GEOMED", "B_GEOMED"})
    assert any("more than once" in p for p in problems)
    assert any("TYPO_GEOMED" in p and "not flagged" in p for p in problems)
    assert any("positive" in p for p in problems)


def test_total_seconds():
    entries = [dwell.DwellEntry(f"{c}_GEOMED", 3.0, 2.0, "") for c in "ABCDE"]
    assert dwell.total_seconds(entries) == 15.0


def test_sequence_loads_in_file_order(tmp_path):
    """The file decides the order the stills play in (turn 45); nothing sorts it."""
    p = write_sequence(
        tmp_path,
        [
            {"product_id": "C_GEOMED"},
            {"colour": ["G_GEOMED", "B_GEOMED"]},
            {"product_id": "A_GEOMED"},
        ],
    )
    assert [e.frames for e in dwell.load_sequence(p)] == [
        ("C_GEOMED",),
        ("G_GEOMED", "B_GEOMED"),
        ("A_GEOMED",),
    ]


# --------------------------------------------------------------------------
# colour stills (turn 45)
# --------------------------------------------------------------------------

FILTERS = {
    "G_GEOMED": "GREEN",
    "O_GEOMED": "ORANGE",
    "B_GEOMED": "BLUE",
    "V_GEOMED": "VIOLET",
    "C_GEOMED": "CLEAR",
    "G2_GEOMED": "GREEN",
}


def colour_entry(*pids, hold=3.0):
    return dwell.DwellEntry("", hold, dwell.DEFAULT_ZOOM, "", tuple(pids))


def test_a_colour_entry_loads_with_its_frames_and_no_reference_yet(tmp_path):
    p = write_sequence(tmp_path, [{"colour": ["V_GEOMED", "G_GEOMED"], "hold_seconds": 10}])
    (e,) = dwell.load_sequence(p)
    assert e.colour == ("V_GEOMED", "G_GEOMED")
    assert e.frames == ("V_GEOMED", "G_GEOMED")
    assert e.product_id == ""  # filled in by check()
    assert e.hold_seconds == 10.0


@pytest.mark.parametrize(
    "entry",
    [
        {"product_id": "A_GEOMED", "colour": ["G_GEOMED", "B_GEOMED"]},
        {"hold_seconds": 3},
    ],
)
def test_an_entry_names_exactly_one_kind(tmp_path, entry):
    p = write_sequence(tmp_path, [{"product_id": "A_GEOMED"}, entry])
    with pytest.raises(ValueError, match="dwell entry 2: give exactly one"):
        dwell.load_sequence(p)


def test_an_empty_colour_list_is_rejected(tmp_path):
    p = write_sequence(tmp_path, [{"colour": []}])
    with pytest.raises(ValueError, match="dwell entry 1: colour lists no frames"):
        dwell.load_sequence(p)


@pytest.mark.parametrize("field", [{"stretch": "flat"}, {"zoom": 1.5}])
def test_a_colour_entry_takes_no_stretch_or_zoom(tmp_path, field):
    p = write_sequence(tmp_path, [{"colour": ["G_GEOMED", "B_GEOMED"], **field}])
    with pytest.raises(ValueError, match="takes no stretch or zoom"):
        dwell.load_sequence(p)


@pytest.mark.parametrize(
    "pids, message",
    [
        (("G_GEOMED", "C_GEOMED", "B_GEOMED"), "not a colour filter"),
        (("G_GEOMED", "G2_GEOMED", "B_GEOMED"), "a filter repeats"),
        (("G_GEOMED", "O_GEOMED"), "needs GREEN or ORANGE, and BLUE or VIOLET"),
        (("B_GEOMED", "V_GEOMED"), "needs GREEN or ORANGE, and BLUE or VIOLET"),
    ],
)
def test_validate_applies_the_colour_rules(pids, message):
    problems = dwell.validate([colour_entry(*pids)], set(FILTERS), FILTERS)
    assert any(message in p for p in problems), problems


def test_validate_names_a_colour_frame_that_is_not_a_candidate():
    problems = dwell.validate([colour_entry("G_GEOMED", "B_GEOMED")], {"G_GEOMED"}, FILTERS)
    assert any("B_GEOMED is not flagged dwell_candidate" in p for p in problems), problems


def test_duplicates_compare_whole_entries():
    grey = dwell.DwellEntry("G_GEOMED", 3.0, 2.0, "")
    # a frame used by a colour still may also be a grey still of its own
    assert dwell.validate([grey, colour_entry("G_GEOMED", "B_GEOMED")], set(FILTERS), FILTERS) == []
    # the same set twice, in any order, is a duplicate
    twice = [colour_entry("G_GEOMED", "B_GEOMED"), colour_entry("B_GEOMED", "G_GEOMED")]
    assert any("more than once" in p for p in dwell.validate(twice, set(FILTERS), FILTERS))


@pytest.mark.parametrize(
    "pids, reference",
    [
        (("V_GEOMED", "G_GEOMED", "O_GEOMED"), "G_GEOMED"),
        (("B_GEOMED", "V_GEOMED", "O_GEOMED"), "O_GEOMED"),
    ],
)
def test_check_sets_the_reference_channel_green_else_orange(pids, reference):
    grey = dwell.DwellEntry("C_GEOMED", 3.0, 2.0, "")
    (g, c), problems = dwell.check([grey, colour_entry(*pids)], set(FILTERS), FILTERS, tones={})
    assert problems == []
    assert g == grey
    assert c.product_id == reference
    assert c.colour == pids
    assert c.tone == tone.Tone()  # untuned: the grey film's stand-in is linear 1%/99%


def test_check_gives_each_still_its_frames_tuning():
    """A grey still gets its own tone; a colour still gets its reference channel's,
    which is what the grey film's stand-in is drawn with (KI-78)."""
    t_grey, t_ref = tone.Tone("power", 0, 900, {"g": 0.7}), tone.Tone("linear", 5, 800)
    grey = dwell.DwellEntry("C_GEOMED", 3.0, 2.0, "")
    colour = colour_entry("V_GEOMED", "G_GEOMED", "O_GEOMED")
    tones = {"C_GEOMED": t_grey, "G_GEOMED": t_ref}
    (g, c), problems = dwell.check([grey, colour], set(FILTERS), FILTERS, tones=tones)
    assert problems == [] and g.tone == t_grey and c.tone == t_ref


def test_check_reads_the_tuning_file_when_not_given_tones(tmp_path, monkeypatch):
    path = tmp_path / "tuning.json"
    t = tone.Tone("bump", 0, 100, {"centre": 0.3, "width": 0.1, "amount": 2.0})
    tone.save_tuning(path, tone.Tuning("", ["C_GEOMED"], {"C_GEOMED": t}, {}))
    monkeypatch.setattr(config, "DWELL_GREY_TUNING_JSON", path)
    (g,), problems = dwell.check(
        [dwell.DwellEntry("C_GEOMED", 3.0, 2.0, "")], set(FILTERS), FILTERS
    )
    assert problems == [] and g.tone == t


def test_check_returns_problems_and_leaves_entries_unfilled():
    entries = [colour_entry("G_GEOMED", "O_GEOMED")]
    out, problems = dwell.check(entries, set(FILTERS), FILTERS, tones={})
    assert problems and out == entries


def test_default_zoom_fills_the_canvas():
    assert dwell.DEFAULT_ZOOM * config.EXPORT_SOURCE_SIZE == config.EXPORT_CANVAS_SIZE


def test_zoomed_dwell_canvas_fills_the_frame():
    image = np.zeros((config.EXPORT_SOURCE_SIZE,) * 2, dtype=np.float32)
    image[:] = np.linspace(0, 1000, config.EXPORT_SOURCE_SIZE, dtype=np.float32)[None, :]
    canvas = export.render_dwell_canvas(image, tone.Tone(), zoom=dwell.DEFAULT_ZOOM)
    assert canvas.shape == (config.EXPORT_CANVAS_SIZE,) * 2
    # no black margin left anywhere on the canvas edge
    assert canvas[0, :].max() > 0 and canvas[-1, :].max() > 0


# --------------------------------------------------------------------------
# rendering
# --------------------------------------------------------------------------


def test_dwell_canvas_is_source_centred_and_unzoomed():
    image = np.zeros((config.EXPORT_SOURCE_SIZE,) * 2, dtype=np.float32)
    image[500, 500] = 1000.0
    canvas = export.render_dwell_canvas(image, tone.Tone("linear", 0, 1000), zoom=1.0)
    assert canvas.shape == (config.EXPORT_CANVAS_SIZE,) * 2
    half = (config.EXPORT_CANVAS_SIZE - config.EXPORT_SOURCE_SIZE) // 2
    # the source's centre lands on the canvas centre, at 1:1
    assert canvas[half + 500, half + 500] == 255
    # and nothing is drawn outside the source's footprint
    assert canvas[:half, :].max() == 0


def test_dwell_canvas_is_the_tone_render_placed():
    """The film's grey still is `tone.render`'s picture, zoomed and pasted: the
    same pixels `inv tune-dwell` shows enter the film's placement."""
    rng = np.random.default_rng(1)
    image = rng.integers(-5, 900, (config.EXPORT_SOURCE_SIZE,) * 2).astype(np.float32)
    t = tone.Tone("s_curve", 10, 800, {"centre": 0.4, "strength": 6.0})
    for zoom in (1.0, dwell.DEFAULT_ZOOM):
        want = export.place_dwell(tone.render(image, t), zoom)
        assert np.array_equal(export.render_dwell_canvas(image, t, zoom), want)


def test_checked_in_sequence_is_valid():
    """Every frame the checked-in file names is a dwell candidate, and every
    colour still meets the colour rules -- by the labels file's filters, so a
    typo fails here rather than at the start of a render."""
    from voyager_flyby import triage

    labels = triage.load_labels()
    filters = {pid: v["filter"] for pid, v in labels.items()}
    entries = dwell.load_sequence()
    _, problems = dwell.check(entries, set(triage.dwell_ids()), filters)
    assert problems == []


def test_dwell_window_brackets_the_chosen_endpoints():
    assert config.DWELL_WINDOW_START < config.DWELL_WINDOW_END


# --------------------------------------------------------------------------
# the colour film's still pass (export_colour.dwell_still)
# --------------------------------------------------------------------------


def _frames(*names, aimed=True):
    from datetime import UTC, datetime

    from voyager_flyby import dwell_runs

    t = datetime(1980, 11, 12, tzinfo=UTC)
    row = 500.0 if aimed else None
    return [dwell_runs.Frame(f"{n[0]}_GEOMED", t, "WA", n, None, row, 500.0) for n in names]


@pytest.fixture
def composer(monkeypatch):
    """dwell_still with the frame lookup and the composer stubbed: returns a
    setter for what compose_still will hand back."""
    from voyager_flyby import dwell_runs

    out = {}
    monkeypatch.setattr(dwell_runs, "load_frames", lambda conn, pids: out["frames"])
    monkeypatch.setattr(dwell_runs, "compose_still", lambda s, load, masks: out["result"])

    def set_(frames, bgr, **record):
        out["frames"] = frames
        out["result"] = (bgr, {"dropped": "", "skipped": "", **record})

    return set_


def test_a_colour_still_is_what_the_composer_made(composer):
    from voyager_flyby.export_colour import dwell_still

    bgr = np.zeros((10, 10, 3), np.uint8)
    composer(_frames("GREEN", "BLUE"), bgr, unaligned="", channels="GB")
    out, record = dwell_still(colour_entry("G_GEOMED", "B_GEOMED"), None, None, {})
    assert out is bgr and record["channels"] == "GB"


@pytest.mark.parametrize(
    "bgr, record, message",
    [
        (None, {"skipped": "frames barely overlap"}, "frames barely overlap"),
        (np.zeros((2, 2, 3), np.uint8), {"dropped": "V_GEOMED"}, "left out V_GEOMED"),
        (np.zeros((2, 2, 3), np.uint8), {"unaligned": "B_GEOMED"}, "left out B_GEOMED"),
    ],
)
def test_a_colour_still_that_cannot_be_made_as_listed_stops_the_render(
    composer, bgr, record, message
):
    """The film shows exactly the channels the entry names, or nothing."""
    from voyager_flyby.export_colour import dwell_still

    composer(_frames("GREEN", "BLUE", "VIOLET"), bgr, **record)
    entry = colour_entry("G_GEOMED", "B_GEOMED", "V_GEOMED")
    with pytest.raises(RuntimeError, match=f"cannot be made as listed: {message}"):
        dwell_still(entry, None, None, {})


def test_a_colour_still_needs_pointing_for_every_frame(composer):
    from voyager_flyby.export_colour import dwell_still

    composer(_frames("GREEN", "BLUE", aimed=False), np.zeros((2, 2, 3), np.uint8))
    with pytest.raises(RuntimeError, match="no spice_geometry pointing"):
        dwell_still(colour_entry("G_GEOMED", "B_GEOMED"), None, None, {})


def test_a_grey_still_is_drawn_with_its_tone_at_the_colour_canvas(monkeypatch):
    from voyager_flyby.export_colour import dwell_still

    monkeypatch.setattr(config, "COLOUR_CANVAS_PX", 500)
    image = np.zeros((config.EXPORT_SOURCE_SIZE,) * 2, dtype=np.float32)
    image[:, 500:] = 1000.0
    entry = dwell.DwellEntry("A_GEOMED", 3.0, dwell.DEFAULT_ZOOM, "")  # untuned: 1%/99%
    bgr, record = dwell_still(entry, None, lambda pid: image, {})
    assert bgr.shape == (500, 500, 3) and record == {"stretch": "default"}
    assert bgr[:, :240].max() == 0 and bgr[:, 260:].min() == 255


def test_still_file_names_carry_what_decides_the_pixels():
    from voyager_flyby.export_colour import dwell_png_name

    grey = dwell.DwellEntry("C1_GEOMED", 3.0, dwell.DEFAULT_ZOOM, "")
    assert dwell_png_name(grey) == "dwell_C1_default.png"
    assert dwell_png_name(dwell.DwellEntry("C1_GEOMED", 3.0, 1.5, "")) == (
        "dwell_C1_default_zoom1.5.png"
    )
    # re-tuning a still renames it, so a resumed run never reuses the old picture
    t = tone.Tone("power", 0, 500, {"g": 0.8})
    tuned = dwell.DwellEntry("C1_GEOMED", 3.0, dwell.DEFAULT_ZOOM, "", tone=t)
    assert dwell_png_name(tuned) == f"dwell_C1_{tone.slug(t)}.png" != dwell_png_name(grey)
    # the hold changes how long a still shows, not its picture
    assert dwell_png_name(dwell.DwellEntry("C1_GEOMED", 9.0, 2.0, "")) == "dwell_C1_default.png"
    assert dwell_png_name(colour_entry("V1_GEOMED", "G1_GEOMED")) == "dwell_colour_V1_G1.png"
