"""Deterministically (re)generate the synthetic test fixtures.

Run standalone (`uv run python tests/fixtures/make_fixtures.py`) or let
conftest.py invoke it when tests/fixtures/mini_volume.tar.gz is missing.

mini_volume.tar.gz mimics a PDS VGISS volume:
- 3 accepted GEOMED products (2 narrow-angle, 1 wide-angle; one with
  IMAGE_TIME = "UNK")
- 1 non-GEOMED (CALIB) product         -> dropped by the GEOMED-only rule
- 1 non-ISS GEOMED product             -> dropped by the instrument rule
- 1 BROWSE decoy label                 -> dropped by the DATA/-only rule
- 1 800x800 GEOMED product             -> rejected in Pass 2 (label claims
  1000x1000 but the VICAR data is smaller, as in the real dataset)
"""

import io
import tarfile
from pathlib import Path

import numpy as np

FIXTURES_DIR = Path(__file__).resolve().parent
MINI_VOLUME = FIXTURES_DIR / "mini_volume.tar.gz"
SIZE = 1000

LBL_TEMPLATE = """\
PDS_VERSION_ID                  = PDS3
RECORD_TYPE                     = FIXED_LENGTH
RECORD_BYTES                    = 2000
FILE_RECORDS                    = 1001

PRODUCT_ID                      = "{product_id}.IMG"
PRODUCT_TYPE                    = GEOMETRICALLY_CORRECTED_IMAGE

INSTRUMENT_HOST_NAME            = "VOYAGER 1"
INSTRUMENT_HOST_ID              = VG1
INSTRUMENT_NAME                 = "{instrument_name}"
MISSION_PHASE_NAME              = "SATURN ENCOUNTER"
TARGET_NAME                     = "{target_name}"
IMAGE_ID                        = "0000X1+000"
IMAGE_TIME                      = {image_time}
SCAN_MODE_ID                    = "3:1"
SHUTTER_MODE_ID                 = "NAONLY"
GAIN_MODE_ID                    = "LOW"
EDIT_MODE_ID                    = "1:1"
FILTER_NAME                     = "{filter_name}"
FILTER_NUMBER                   = "0"
EXPOSURE_DURATION               = {exposure} <SECOND>
END
"""

INSTRUMENT_NA = "IMAGING SCIENCE SUBSYSTEM - NARROW ANGLE"
INSTRUMENT_WA = "IMAGING SCIENCE SUBSYSTEM - WIDE ANGLE"
INSTRUMENT_NON_ISS = "PHOTOPOLARIMETER SUBSYSTEM"

# (product_id, instrument, target, image_time literal, filter, base pixel value)
PRODUCTS = [
    ("CTEST001_GEOMED", INSTRUMENT_NA, "SATURN", "1980-10-01T00:00:00.00", "CLEAR", 100),
    ("CTEST002_GEOMED", INSTRUMENT_NA, "DARK", '"UNK"', "CLEAR", 5),
    ("CTEST003_GEOMED", INSTRUMENT_WA, "SATURN", "1980-11-05T12:00:00.00", "ORANGE", 200),
]
NON_GEOMED = ("CTEST004_CALIB", INSTRUMENT_NA, "SATURN", "1980-10-02T00:00:00.00", "CLEAR", 50)
NON_ISS = ("CTEST005_GEOMED", INSTRUMENT_NON_ISS, "SATURN", "1980-10-03T00:00:00.00", "CLEAR", 60)
SMALL = ("CTEST006_GEOMED", INSTRUMENT_NA, "SATURN", "1980-10-04T00:00:00.00", "CLEAR", 70)
SMALL_SIZE = 800


def make_vicar(base_value: int, size: int = SIZE) -> bytes:
    header = (
        f"LBLSIZE=2000            FORMAT='HALF'  TYPE='IMAGE'  BUFSIZ=20480  DIM=3  EOL=0"
        f"  RECSIZE=2000  ORG='BSQ'  NL={size}  NS={size}  NB=1  N1={size}  N2={size}  N3=1"
        f"  N4=0  NBB=0  NLB=0  HOST='AXP-VMS'  INTFMT='LOW'  REALFMT='VAX'"
    )
    header_bytes = header.encode("ascii").ljust(2000, b" ")
    pixels = np.full((size, size), base_value, dtype="<i2")
    pixels[400:600, 300:500] = base_value + 1000  # a bright block, off-center
    return header_bytes + pixels.tobytes()


def make_lbl(product_id: str, instrument: str, target: str, time: str, filt: str) -> bytes:
    return LBL_TEMPLATE.format(
        product_id=product_id,
        instrument_name=instrument,
        target_name=target,
        image_time=time,
        filter_name=filt,
        exposure="0.360",
    ).encode("ascii")


def build_mini_volume(path: Path = MINI_VOLUME) -> Path:
    entries: list[tuple[str, bytes]] = []
    for pid, instrument, target, time, filt, value in [*PRODUCTS, NON_GEOMED, NON_ISS, SMALL]:
        size = SMALL_SIZE if pid == SMALL[0] else SIZE  # SMALL's label still claims 1000
        subdir = f"VGISS_MINI/DATA/{pid[:7]}XX"
        entries.append((f"{subdir}/{pid}.IMG", make_vicar(value, size=size)))
        entries.append((f"{subdir}/{pid}.LBL", make_lbl(pid, instrument, target, time, filt)))
    # BROWSE decoy: same product name as an accepted one, must be ignored by path
    entries.append(
        (
            "VGISS_MINI/BROWSE/CTEST00XX/CTEST001_GEOMED.LBL",
            make_lbl("CTEST001_GEOMED", INSTRUMENT_NA, "DECOY", '"UNK"', "DECOY"),
        )
    )
    with tarfile.open(path, "w:gz") as tf:
        for name, data in sorted(entries):
            info = tarfile.TarInfo(name)
            info.size = len(data)
            info.mtime = 0  # deterministic output
            tf.addfile(info, io.BytesIO(data))
    return path


if __name__ == "__main__":
    out = build_mini_volume()
    print(f"wrote {out} ({out.stat().st_size} bytes)")
