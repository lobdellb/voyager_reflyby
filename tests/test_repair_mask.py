"""`repair_mask`: the reseau-mark and blemish repairs, from synthetic archives."""

import io
import tarfile

import numpy as np
import pytest

from voyager_flyby import config, db
from voyager_flyby.stages.ingest import SCHEMA as METADATA_SCHEMA
from voyager_flyby.stages.repair_mask import (
    RepairMaskStage,
    build_mask,
    load_masks,
    read_product,
)

# Tie points on a 50 px RAW grid, mapped to GEOMED by a plain 1.25x scale.
GRID = np.arange(1.0, 801.0, 50.0)
TIE = np.array([(1.25 * r, 1.25 * c, r, c) for r in GRID for c in GRID])
MARKS = np.array([(101.0, 101.0), (401.0, 651.0)])  # two of the tie points' inputs


def _files(stem: str, blemishes: list[tuple[int, int, int]]) -> dict[str, bytes]:
    """A product's four members. `blemishes`: (line, sample, size) blocks, 1-based
    centre, where CLEANED differs from RAW."""
    raw = np.full((800, 800), 40, np.uint8)
    cln = raw.copy()
    for line, sample, size in blemishes:
        h = size // 2
        cln[line - 1 - h : line + h, sample - 1 - h : sample + h] = 90
    prefix = np.zeros((800, 224), np.uint8)
    raw_img = bytes(3 * 1024) + np.hstack([prefix, raw]).tobytes()
    cln_img = bytes(2 * 800) + cln.tobytes()
    resloc = "".join(f"{i}, {r}, {c}, 0\n" for i, (r, c) in enumerate(MARKS))
    geoma = "".join(f"{i}, {a}, {b}, {c}, {d}\n" for i, (a, b, c, d) in enumerate(TIE))
    return {
        f"{stem}_RAW.IMG": raw_img,
        f"{stem}_CLEANED.IMG": cln_img,
        f"{stem}_RESLOC.TAB": resloc.encode(),
        f"{stem}_GEOMA.TAB": geoma.encode(),
    }


def _archive(path, products: dict[str, list]) -> None:
    with tarfile.open(path, "w:gz") as tf:
        for pid, blem in products.items():
            stem = pid.removesuffix("_GEOMED")
            decoy = tarfile.TarInfo(f"VG_TEST/DOCUMENT/{stem}_RAW.IMG")  # first, not under DATA/
            decoy.size = 3
            tf.addfile(decoy, io.BytesIO(b"bad"))
            for name, data in _files(stem, blem).items():
                info = tarfile.TarInfo(f"VG_TEST/DATA/C1/{name}")
                info.size = len(data)
                tf.addfile(info, io.BytesIO(data))


FIXED = (300, 200, 5)  # in both products: the camera's
ONE_OFF = (600, 600, 5)  # in one product only
NEAR_MARK = (105, 104, 5)  # within REPAIR_BLEMISH_MIN_MARK_DIST_RAW_PX of a mark
TINY = (500, 300, 1)  # one pixel: under REPAIR_BLEMISH_MIN_AREA_RAW_PX


def test_read_product_parses_the_four_members(tmp_path):
    path = tmp_path / "a.tar.gz"
    _archive(path, {"C1_GEOMED": [FIXED, ONE_OFF, NEAR_MARK, TINY]})
    marks, tie, blem = read_product(path, "C1_GEOMED")
    assert np.array_equal(marks, MARKS)
    assert len(tie) == len(TIE)
    assert sorted(map(tuple, blem.round())) == [(300.0, 200.0), (600.0, 600.0)]


def test_build_mask_places_marks_and_shared_blemishes_in_geomed_pixels():
    mask, discs = build_mask(
        MARKS, TIE, np.array([[300.0, 200.0], [600.0, 600.0]]), np.array([[301.0, 201.0]])
    )
    kinds = [d[0] for d in discs]
    assert kinds.count("reseau") == 2 and kinds.count("blemish") == 1
    (_, r, c, radius), *_ = (d for d in discs if d[0] == "blemish")
    assert (r, c) == pytest.approx((1.25 * 300 - 1, 1.25 * 200 - 1))
    assert radius == config.REPAIR_BLEMISH_RADIUS_PX
    assert mask[int(round(1.25 * 101 - 1)), int(round(1.25 * 101 - 1))]  # a mark
    assert mask[374, 249]  # the shared blemish
    assert not mask[749, 749], "a one-off repair is not the camera's"


def test_the_stage_writes_both_masks_and_its_discs(tmp_path, monkeypatch):
    products = {
        config.INSTRUMENT_WA: ("W1_GEOMED", "W2_GEOMED"),
        config.INSTRUMENT_NA: ("N1_GEOMED", "N2_GEOMED"),
    }
    monkeypatch.setattr(config, "REPAIR_MASK_PRODUCTS", products)
    src = tmp_path / "source"
    src.mkdir()
    _archive(src / "one.tar.gz", {"W1_GEOMED": [FIXED, ONE_OFF], "N1_GEOMED": [FIXED]})
    _archive(src / "two.tar.gz", {"W2_GEOMED": [FIXED], "N2_GEOMED": [FIXED]})
    conn = db.connect(tmp_path / "t.sqlite")
    conn.executescript(METADATA_SCHEMA)
    for pid, arch in [("W1", "one"), ("N1", "one"), ("W2", "two"), ("N2", "two")]:
        conn.execute(
            "INSERT INTO image_metadata (product_id, source_archive) VALUES (?, ?)",
            (f"{pid}_GEOMED", f"{arch}.tar.gz"),
        )
    conn.commit()
    stage = RepairMaskStage(source_dir=src, out_dir=tmp_path / "masks")
    assert stage.pending(conn)
    stage.run(conn)
    assert stage.pending(conn) == set()
    masks = load_masks(tmp_path / "masks")
    assert set(masks) == {"WAC", "NAC"} and masks["WAC"].shape == (1000, 1000)
    rows = conn.execute("SELECT camera, kind, COUNT(*) FROM repair_mask GROUP BY 1, 2").fetchall()
    assert sorted(map(tuple, rows)) == [
        ("NAC", "blemish", 1),
        ("NAC", "reseau", 2),
        ("WAC", "blemish", 1),
        ("WAC", "reseau", 2),
    ]
    (tmp_path / "masks" / "NAC.npy").unlink()
    assert stage.pending(conn), "a missing mask file makes the stage pending"
