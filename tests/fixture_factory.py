"""Deterministic PDS fixtures used by parser and ingest tests."""

from __future__ import annotations

import io
import tarfile
from datetime import datetime
from pathlib import Path

import numpy as np

from voyager_flyby import config


def label_text(
    product_id: str,
    *,
    instrument: str = config.INSTRUMENT_NA,
    target: str = "SATURN",
    image_time: str = "1980-10-01T00:00:00.00",
) -> str:
    return f'''PDS_VERSION_ID = PDS3
^IMAGE = ("{product_id}", 2)
PRODUCT_ID = "{product_id}"
INSTRUMENT_NAME = "{instrument}"
TARGET_NAME = "{target}"
IMAGE_ID = "TEST-{Path(product_id).stem}"
IMAGE_TIME = {image_time}
SCAN_MODE_ID = "1:1"
GAIN_MODE_ID = "LOW"
EDIT_MODE_ID = "1:1"
FILTER_NAME = "ORANGE"
EXPOSURE_DURATION = 2.880 <SECOND>
END
'''


def vicar_bytes(image: np.ndarray) -> bytes:
    if image.shape != (1000, 1000):
        raise ValueError(image.shape)
    system = (
        "LBLSIZE=2000 FORMAT='HALF' TYPE='IMAGE' BUFSIZ=20000 DIM=3 "
        "EOL=0 RECSIZE=2000 ORG='BSQ' NL=1000 NS=1000 NB=1 N1=1000 "
        "N2=1000 N3=1 N4=0 NBB=0 NLB=0 HOST='X86-LINUX' INTFMT='LOW' "
        "REALFMT='RIEEE'"
    ).encode("ascii")
    return system.ljust(2000, b" ") + image.astype("<i2").tobytes()


def _add(archive: tarfile.TarFile, name: str, content: bytes) -> None:
    info = tarfile.TarInfo(name)
    info.size = len(content)
    info.mtime = 0
    archive.addfile(info, io.BytesIO(content))


def build_mini_volume(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    products = (
        (
            "A_GEOMED.IMG",
            config.INSTRUMENT_NA,
            "SATURN",
            "1980-10-01T00:00:00.00",
            np.arange(1_000_000, dtype=np.int16).reshape(1000, 1000) % 4096,
        ),
        (
            "B_GEOMED.IMG",
            config.INSTRUMENT_WA,
            "SATURN",
            "1980-11-10T00:00:00.00",
            np.pad(
                np.full((200, 200), 600, dtype=np.int16),
                400,
                constant_values=100,
            ),
        ),
        (
            "C_GEOMED.IMG",
            config.INSTRUMENT_NA,
            "JUPITER",
            "1980-12-01T00:00:00.00",
            np.full((1000, 1000), 50, dtype=np.int16),
        ),
    )
    with tarfile.open(path, "w:gz", format=tarfile.PAX_FORMAT) as archive:
        for product_id, instrument, target, image_time, image in products:
            label = label_text(
                product_id,
                instrument=instrument,
                target=target,
                image_time=image_time,
            ).encode("ascii")
            stem = Path(product_id).stem
            _add(
                archive,
                f"MINI/BROWSE/{stem}.LBL",
                b"PDS_VERSION_ID = PDS3\nEND\n",
            )
            _add(archive, f"MINI/DATA/{stem}.LBL", label)
            _add(archive, f"MINI/DATA/{product_id}", vicar_bytes(image))

        rejected = label_text(
            "NONISS_GEOMED.IMG", instrument="ULTRAVIOLET SPECTROMETER"
        ).encode("ascii")
        _add(archive, "MINI/DATA/NONISS_GEOMED.LBL", rejected)
        unknown_time = label_text(
            "DARK_GEOMED.IMG", target="DARK", image_time='"UNK"'
        ).encode("ascii")
        _add(archive, "MINI/DATA/DARK_GEOMED.LBL", unknown_time)
        _add(
            archive,
            "MINI/DATA/DARK_GEOMED.IMG",
            vicar_bytes(np.zeros((1000, 1000), dtype=np.int16)),
        )
        _add(
            archive,
            "MINI/DATA/NONGEOMED.LBL",
            b'PDS_VERSION_ID = PDS3\nPRODUCT_ID = "NONGEOMED.IMG"\nEND\n',
        )
    return path


def horizons_fixture() -> str:
    return """JPL/HORIZONS
$$SOE
2444518.500000000, A.D. 1980-Oct-01 00:00:00.0000, 1, 2, 3, 4, 5, 6,
2444518.506944444, A.D. 1980-Oct-01 00:10:00.0000, 11, 12, 13, 14, 15, 16,
$$EOE
"""


def insert_metadata(
    connection,
    product_id: str,
    *,
    target: str = "SATURN",
    instrument: str = config.INSTRUMENT_NA,
    image_time: datetime | None = None,
    used: int | None = 1,
) -> None:
    from datetime import UTC

    from voyager_flyby.stages import ingest

    ingest.setup(connection)
    connection.execute(
        """
        INSERT INTO image_metadata(
            product_id, image_id, target_name, instrument_name, filter_name,
            image_time, exposure_duration, scan_mode_id, gain_mode_id,
            edit_mode_id, pvl_json, is_hand_flagged_bad, is_saturn_target, is_used
        ) VALUES (?, ?, ?, ?, 'ORANGE', ?, 1.0, '1:1', 'LOW', '1:1', '{}', 0, ?, ?)
        """,
        (
            product_id,
            f"TEST-{product_id}",
            target,
            instrument,
            image_time or datetime(1980, 10, 1, tzinfo=UTC),
            int(target == "SATURN"),
            used,
        ),
    )
    connection.commit()


def utc(year: int, month: int, day: int) -> datetime:
    from datetime import UTC

    return datetime(year, month, day, tzinfo=UTC)
