"""Export recipe unit tests."""

from datetime import UTC, datetime

import numpy as np

from voyager_flyby import config, db
from voyager_flyby.export import (
    export_basic,
    paste_source_centered,
    rescale_to_uint8,
    select_basic_rows,
)


def test_rescale():
    img = np.array([[0.0, 50.0], [100.0, 200.0]], dtype=np.float32)
    out = rescale_to_uint8(img, 0.0, 100.0)
    assert out[0, 0] == 0
    assert out[1, 0] == 255
    assert out.dtype == np.uint8


def test_paste_centered():
    src = np.full((1000, 1000), 128, dtype=np.uint8)
    canvas = paste_source_centered(src)
    assert canvas.shape == (2000, 2000)
    assert canvas[500, 500] == 128
    assert canvas[0, 0] == 0


def test_camera_filter_and_export(mem_db, tmp_dirs):
    # NA outside window, WA inside window, NA outside after
    rows = [
        ("NA1.IMG", datetime(1980, 10, 1, tzinfo=UTC), config.INSTRUMENT_NA, 0.0, 100.0),
        ("WA1.IMG", datetime(1980, 11, 10, tzinfo=UTC), config.INSTRUMENT_WA, 0.0, 100.0),
        ("NA2.IMG", datetime(1980, 11, 10, tzinfo=UTC), config.INSTRUMENT_NA, 0.0, 100.0),
        ("NA3.IMG", datetime(1980, 12, 1, tzinfo=UTC), config.INSTRUMENT_NA, 0.0, 100.0),
    ]
    for pid, t, inst, p01, p99 in rows:
        mem_db.execute(
            """
            INSERT INTO image_metadata (
                product_id, instrument_name, image_time, is_used,
                image_lines, image_line_samples
            ) VALUES (?, ?, ?, 1, 1000, 1000)
            """,
            (pid, inst, t),
        )
        mem_db.execute(
            "INSERT INTO histogram_norm (product_id, p01, p99) VALUES (?, ?, ?)",
            (pid, p01, p99),
        )
        arr = np.full((1000, 1000), 50.0, dtype=np.float32)
        db.save_image_pickle(pid, arr, images_dir=tmp_dirs["images"])
    mem_db.commit()

    selected = select_basic_rows(mem_db)
    pids = [r["product_id"] for r in selected]
    assert pids == ["NA1.IMG", "WA1.IMG", "NA3.IMG"]
    assert "NA2.IMG" not in pids

    out = export_basic(
        mem_db,
        annotate=True,
        images_dir=tmp_dirs["images"],
        output_root=tmp_dirs["output"],
        write_video=False,
        now=datetime(1980, 11, 12, 15, 30, 0, tzinfo=UTC),
    )
    assert out.name.startswith("export_basic_")
    frames = list((out / "images").glob("image_*.png"))
    assert len(frames) == 3
