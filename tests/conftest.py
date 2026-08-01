"""Shared fixtures and mini-volume factory."""

from __future__ import annotations

import io
import sqlite3
import tarfile
from pathlib import Path

import numpy as np
import pytest

from voyager_flyby import config as cfg
from voyager_flyby import db
from voyager_flyby.io.vicar import build_vicar_bytes


@pytest.fixture
def mem_db() -> sqlite3.Connection:
    conn = db.connect(":memory:")
    db.ensure_schema(conn)
    yield conn
    conn.close()


@pytest.fixture
def tmp_dirs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Path]:
    """Point config paths at a temporary tree."""
    cache = tmp_path / "cache"
    images = cache / "images"
    external = tmp_path / "external"
    source = tmp_path / "source"
    inputs = tmp_path / "inputs"
    output = tmp_path / "output"
    for p in (cache, images, external, source, inputs, output):
        p.mkdir(parents=True, exist_ok=True)

    monkeypatch.setattr(cfg, "DB_PATH", cache / "voyager_cache.sqlite")
    monkeypatch.setattr(cfg, "IMAGES_DIR", images)
    monkeypatch.setattr(cfg, "EXTERNAL_DIR", external)
    monkeypatch.setattr(cfg, "SOURCE_FILES_DIR", source)
    monkeypatch.setattr(cfg, "OUTPUT_DIR", output)
    monkeypatch.setattr(cfg, "SATURN_BAD_IMAGES_JSON", inputs / "saturn_bad_images.json")
    (inputs / "saturn_bad_images.json").write_text("[]", encoding="utf-8")
    return {
        "cache": cache,
        "images": images,
        "external": external,
        "source": source,
        "inputs": inputs,
        "output": output,
        "tmp": tmp_path,
    }


def _make_pvl(
    *,
    product_id: str,
    instrument: str,
    target: str = "SATURN",
    image_time: str | None = "1980-11-12T12:00:00",
    lines: int = 1000,
    line_samples: int = 1000,
    filter_name: str = "CLEAR",
    extra: str = "",
) -> str:
    time_line = (
        f'IMAGE_TIME                      = "{image_time}"'
        if image_time is not None
        else 'IMAGE_TIME                      = "UNK"'
    )
    return f"""PDS_VERSION_ID                  = PDS3
RECORD_TYPE                     = FIXED_LENGTH
RECORD_BYTES                    = {line_samples * 2}
FILE_RECORDS                    = {lines + 1}
PRODUCT_ID                      = "{product_id}"
INSTRUMENT_NAME                 = "{instrument}"
TARGET_NAME                     = "{target}"
FILTER_NAME                     = "{filter_name}"
IMAGE_ID                        = "TEST"
{time_line}
EXPOSURE_DURATION               = 0.960 <SECOND>
SCAN_MODE_ID                    = "1:1"
GAIN_MODE_ID                    = "LOW"
EDIT_MODE_ID                    = "1:1"
LINES                           = {lines}
LINE_SAMPLES                    = {line_samples}
{extra}
END
"""


def make_geomed_pair(
    *,
    product_stem: str,
    shape: tuple[int, int] = (1000, 1000),
    instrument: str | None = None,
    target: str = "SATURN",
    image_time: str | None = "1980-11-12T12:00:00",
    label_claims_shape: tuple[int, int] | None = None,
    fill: float = 100.0,
) -> tuple[str, bytes, str, bytes]:
    """Return (label_name, label_bytes, img_name, img_bytes)."""
    instrument = instrument or cfg.INSTRUMENT_NA
    product_id = f"{product_stem}_GEOMED.IMG"
    nl, ns = shape
    claim = label_claims_shape or shape
    label = _make_pvl(
        product_id=product_id,
        instrument=instrument,
        target=target,
        image_time=image_time,
        lines=claim[0],
        line_samples=claim[1],
    )
    array = np.full((nl, ns), fill, dtype=np.float32)
    # add a bright pixel for CoG tests
    array[nl // 2, ns // 2] = fill + 500
    img_bytes = build_vicar_bytes(array, format="HALF")
    base = f"{product_stem}_GEOMED"
    return f"{base}.LBL", label.encode("ascii"), f"{base}.IMG", img_bytes


def build_mini_volume(path: Path) -> Path:
    """Write a mini_volume.tar.gz exercising ingest edge cases."""
    members: list[tuple[str, bytes]] = []

    def add(rel: str, data: bytes) -> None:
        members.append((rel, data))

    # 1) Full-size Saturn NA
    ln, lb, imn, imb = make_geomed_pair(
        product_stem="C1000001",
        shape=(1000, 1000),
        image_time="1980-10-01T00:00:00",
    )
    add(f"MINI/DATA/C10000XX/{ln}", lb)
    add(f"MINI/DATA/C10000XX/{imn}", imb)

    # 2) Full-size Saturn WA
    ln, lb, imn, imb = make_geomed_pair(
        product_stem="C1000002",
        shape=(1000, 1000),
        instrument=cfg.INSTRUMENT_WA,
        image_time="1980-11-10T00:00:00",
    )
    add(f"MINI/DATA/C10000XX/{ln}", lb)
    add(f"MINI/DATA/C10000XX/{imn}", imb)

    # 3) Full-size Saturn NA later
    ln, lb, imn, imb = make_geomed_pair(
        product_stem="C1000003",
        shape=(1000, 1000),
        image_time="1980-12-01T00:00:00",
    )
    add(f"MINI/DATA/C10000XX/{ln}", lb)
    add(f"MINI/DATA/C10000XX/{imn}", imb)

    # 4) IMAGE_TIME = UNK (dark)
    ln, lb, imn, imb = make_geomed_pair(
        product_stem="C2783018",
        shape=(1000, 1000),
        target="DARK",
        image_time=None,
    )
    add(f"MINI/DATA/C27830XX/{ln}", lb)
    add(f"MINI/DATA/C27830XX/{imn}", imb)

    # 5) 800x800 with lying label claiming 1000x1000
    ln, lb, imn, imb = make_geomed_pair(
        product_stem="C3497646",
        shape=(800, 800),
        target="IAPETUS",
        image_time="1980-11-12T01:00:00",
        label_claims_shape=(1000, 1000),
        fill=50.0,
    )
    add(f"MINI/DATA/C34976XX/{ln}", lb)
    add(f"MINI/DATA/C34976XX/{imn}", imb)

    # 6) non-ISS instrument (should be dropped)
    non_iss = _make_pvl(
        product_id="C9999999_GEOMED.IMG",
        instrument="SOME OTHER CAMERA",
        target="SATURN",
    )
    add("MINI/DATA/C99999XX/C9999999_GEOMED.LBL", non_iss.encode("ascii"))
    add(
        "MINI/DATA/C99999XX/C9999999_GEOMED.IMG",
        build_vicar_bytes(np.zeros((64, 64), dtype=np.float32)),
    )

    # 7) BROWSE preview label (should be ignored even if named _GEOMED)
    browse = """PDS_VERSION_ID = PDS3
/* browse preview - no PRODUCT_ID / INSTRUMENT_NAME */
END
"""
    add("MINI/BROWSE/C10000XX/C1000001_GEOMED.LBL", browse.encode("ascii"))

    path.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(path, "w:gz") as tf:
        for name, data in members:
            info = tarfile.TarInfo(name=name)
            info.size = len(data)
            tf.addfile(info, io.BytesIO(data))
    return path


@pytest.fixture
def mini_volume(tmp_dirs: dict[str, Path]) -> Path:
    return build_mini_volume(tmp_dirs["source"] / "mini_volume.tar.gz")
