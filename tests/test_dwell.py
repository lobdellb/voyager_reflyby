"""Unit tests for the dwell sequence and its rendering."""

import json

import numpy as np
import pytest

from voyager_flyby import config, dwell, export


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
    assert e.stretch == dwell.DEFAULT_STRETCH


def test_hold_converts_to_a_whole_number_of_frames():
    e = dwell.DwellEntry("A_GEOMED", 3.0, "equalized", 2.0, "")
    assert e.frame_count(30) == 90
    assert e.frame_count(24) == 72
    # a hold shorter than one frame still shows for one frame, never zero
    assert dwell.DwellEntry("A", 0.001, "equalized", 2.0, "").frame_count(30) == 1


def test_validate_catches_typos_duplicates_and_bad_holds():
    entries = [
        dwell.DwellEntry("A_GEOMED", 3.0, "equalized", 2.0, ""),
        dwell.DwellEntry("A_GEOMED", 3.0, "equalized", 2.0, ""),
        dwell.DwellEntry("TYPO_GEOMED", 3.0, "equalized", 2.0, ""),
        dwell.DwellEntry("B_GEOMED", 0.0, "equalized", 2.0, ""),
    ]
    problems = dwell.validate(entries, {"A_GEOMED", "B_GEOMED"})
    assert any("more than once" in p for p in problems)
    assert any("TYPO_GEOMED" in p and "not flagged" in p for p in problems)
    assert any("positive" in p for p in problems)


def test_total_seconds():
    entries = [dwell.DwellEntry(f"{c}_GEOMED", 3.0, "equalized", 2.0, "") for c in "ABCDE"]
    assert dwell.total_seconds(entries) == 15.0


def test_sequence_plays_in_capture_order_whatever_the_file_says():
    """Reordering the hand-edited JSON must not reorder the film."""
    entries = [
        dwell.DwellEntry("C_GEOMED", 3.0, "equalized", 2.0, ""),
        dwell.DwellEntry("A_GEOMED", 3.0, "equalized", 2.0, ""),
        dwell.DwellEntry("B_GEOMED", 3.0, "equalized", 2.0, ""),
    ]
    times = {"A_GEOMED": 10, "B_GEOMED": 20, "C_GEOMED": 30}
    assert [e.product_id for e in dwell.sort_chronologically(entries, times)] == [
        "A_GEOMED",
        "B_GEOMED",
        "C_GEOMED",
    ]


def test_entries_with_no_known_time_sort_last_in_file_order():
    entries = [
        dwell.DwellEntry("X_GEOMED", 3.0, "equalized", 2.0, ""),
        dwell.DwellEntry("B_GEOMED", 3.0, "equalized", 2.0, ""),
        dwell.DwellEntry("Y_GEOMED", 3.0, "equalized", 2.0, ""),
        dwell.DwellEntry("A_GEOMED", 3.0, "equalized", 2.0, ""),
    ]
    times = {"A_GEOMED": 10, "B_GEOMED": 20}
    assert [e.product_id for e in dwell.sort_chronologically(entries, times)] == [
        "A_GEOMED",
        "B_GEOMED",
        "X_GEOMED",
        "Y_GEOMED",
    ]


def test_default_zoom_fills_the_canvas():
    assert dwell.DEFAULT_ZOOM * config.EXPORT_SOURCE_SIZE == config.EXPORT_CANVAS_SIZE


def test_zoomed_dwell_canvas_fills_the_frame():
    image = np.zeros((config.EXPORT_SOURCE_SIZE,) * 2, dtype=np.float32)
    image[:] = np.linspace(0, 1000, config.EXPORT_SOURCE_SIZE, dtype=np.float32)[None, :]
    canvas = export.render_dwell_canvas(image, "pipeline", zoom=dwell.DEFAULT_ZOOM)
    assert canvas.shape == (config.EXPORT_CANVAS_SIZE,) * 2
    # no black margin left anywhere on the canvas edge
    assert canvas[0, :].max() > 0 and canvas[-1, :].max() > 0


# --------------------------------------------------------------------------
# rendering
# --------------------------------------------------------------------------


def test_dwell_canvas_is_source_centred_and_unzoomed():
    image = np.zeros((config.EXPORT_SOURCE_SIZE,) * 2, dtype=np.float32)
    image[500, 500] = 1000.0
    canvas = export.render_dwell_canvas(image, "equalized", zoom=1.0)
    assert canvas.shape == (config.EXPORT_CANVAS_SIZE,) * 2
    half = (config.EXPORT_CANVAS_SIZE - config.EXPORT_SOURCE_SIZE) // 2
    # the source's centre lands on the canvas centre, at 1:1
    assert canvas[half + 500, half + 500] == 255
    # and nothing is drawn outside the source's footprint
    assert canvas[:half, :].max() == 0


def test_unknown_stretch_is_rejected_by_name():
    image = np.zeros((config.EXPORT_SOURCE_SIZE,) * 2, dtype=np.float32)
    with pytest.raises(ValueError, match="unknown dwell stretch"):
        export.render_dwell_canvas(image, "sepia")


def test_every_stretch_named_in_the_checked_in_sequence_exists():
    """Guards the checked-in file against a typo that would fail mid-render."""
    from voyager_flyby import triage

    doc = json.loads(config.DWELL_SEQUENCE_JSON.read_text())
    for entry in doc["sequence"]:
        assert entry.get("stretch", dwell.DEFAULT_STRETCH) in triage.STRETCH_BY_NAME


def test_checked_in_sequence_only_names_dwell_candidates():
    from voyager_flyby import triage

    available = set(triage.dwell_ids())
    doc = json.loads(config.DWELL_SEQUENCE_JSON.read_text())
    named = {e["product_id"] for e in doc["sequence"]}
    assert named <= available, named - available


def test_dwell_window_brackets_the_chosen_endpoints():
    assert config.DWELL_WINDOW_START < config.DWELL_WINDOW_END
