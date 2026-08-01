"""Ingest stage tests against mini_volume factory."""

import pickle

import numpy as np
import pytest

from voyager_flyby.io.pvl import parse_pvl
from voyager_flyby.io.vicar import build_vicar_bytes
from voyager_flyby.pipeline import run_stage
from voyager_flyby.stages.ingest import _label_to_row


def test_ingest_mini_volume(mem_db, tmp_dirs, mini_volume):
    result = run_stage(
        "ingest",
        conn=mem_db,
        archives=[mini_volume],
        images_dir=tmp_dirs["images"],
    )
    assert result["new"] >= 4

    rows = mem_db.execute("SELECT * FROM image_metadata").fetchall()
    pids = {r["product_id"] for r in rows}
    assert "C9999999_GEOMED.IMG" not in pids  # non-ISS dropped
    assert "C1000001_GEOMED.IMG" in pids
    assert "C2783018_GEOMED.IMG" in pids
    assert "C3497646_GEOMED.IMG" in pids

    unk = mem_db.execute(
        "SELECT image_time, pvl_json FROM image_metadata WHERE product_id = ?",
        ("C2783018_GEOMED.IMG",),
    ).fetchone()
    assert unk["image_time"] is None
    assert "UNK" in unk["pvl_json"] or '"IMAGE_TIME": null' in unk["pvl_json"]

    off = mem_db.execute(
        """
        SELECT image_lines, image_line_samples FROM image_metadata
        WHERE product_id = ?
        """,
        ("C3497646_GEOMED.IMG",),
    ).fetchone()
    assert off["image_lines"] == 800
    assert off["image_line_samples"] == 800

    with open(tmp_dirs["images"] / "C3497646_GEOMED.IMG.pkl", "rb") as f:
        arr = pickle.load(f)
    assert arr.shape == (800, 800)
    assert arr.dtype == np.float32

    with open(tmp_dirs["images"] / "C1000001_GEOMED.IMG.pkl", "rb") as f:
        arr2 = pickle.load(f)
    assert arr2.shape == (1000, 1000)
    assert arr2.dtype == np.float32


def test_missing_required_field_raises():
    parsed = parse_pvl('TARGET_NAME = "SATURN"\nEND\n')
    with pytest.raises(ValueError, match="PRODUCT_ID"):
        _label_to_row(parsed)


def test_truncated_img_raises(mem_db, tmp_dirs, tmp_path):
    import io
    import tarfile

    from voyager_flyby import config as cfg

    label = f'''PDS_VERSION_ID = PDS3
PRODUCT_ID = "C1111111_GEOMED.IMG"
INSTRUMENT_NAME = "{cfg.INSTRUMENT_NA}"
TARGET_NAME = "SATURN"
IMAGE_TIME = "1980-11-01T00:00:00"
END
'''
    good = build_vicar_bytes(np.ones((32, 32), dtype=np.float32))
    bad = good[:50]
    tar_path = tmp_path / "bad.tar.gz"
    with tarfile.open(tar_path, "w:gz") as tf:
        for name, data in [
            ("V/DATA/X/C1111111_GEOMED.LBL", label.encode()),
            ("V/DATA/X/C1111111_GEOMED.IMG", bad),
        ]:
            info = tarfile.TarInfo(name=name)
            info.size = len(data)
            tf.addfile(info, io.BytesIO(data))

    with pytest.raises(RuntimeError, match="decoding|truncated|VICAR"):
        run_stage(
            "ingest",
            conn=mem_db,
            archives=[tar_path],
            images_dir=tmp_dirs["images"],
        )
