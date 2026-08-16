"""Regenerate the small committed archive fixture."""

from __future__ import annotations

import io
import tarfile
from pathlib import Path

import numpy as np

from tests.helpers import make_pvl_label, make_vicar
from voyager_flyby import config

FIXTURE_PATH = Path(__file__).parent / "fixtures/mini_volume.tar.gz"


def _add_bytes(archive: tarfile.TarFile, name: str, payload: bytes) -> None:
    info = tarfile.TarInfo(name)
    info.size = len(payload)
    info.mtime = 0
    archive.addfile(info, io.BytesIO(payload))


def build() -> None:
    FIXTURE_PATH.parent.mkdir(parents=True, exist_ok=True)
    products = (
        (
            "FULL_GEOMED.IMG",
            config.INSTRUMENT_NA,
            "SATURN",
            "1980-11-12T12:00:00",
            np.full((1000, 1000), 7, dtype=np.int16),
            1000,
        ),
        (
            "UNKNOWN_TIME_GEOMED.IMG",
            config.INSTRUMENT_WA,
            "DARK",
            "UNK",
            np.zeros((1000, 1000), dtype=np.int16),
            1000,
        ),
        (
            "ODD_GEOMED.IMG",
            config.INSTRUMENT_NA,
            "IAPETUS",
            "1980-11-12T12:10:00",
            np.ones((800, 800), dtype=np.int16),
            1000,
        ),
    )
    with tarfile.open(FIXTURE_PATH, "w:gz") as archive:
        for product_id, instrument, target, image_time, image, label_lines in products:
            stem = product_id.removesuffix(".IMG")
            base = f"MINI/DATA/C00000XX/{stem}"
            label = make_pvl_label(
                product_id=product_id,
                instrument_name=instrument,
                target_name=target,
                image_time=image_time,
                lines=label_lines,
                samples=label_lines,
            )
            _add_bytes(archive, f"{base}.LBL", label.encode("ascii"))
            _add_bytes(archive, f"{base}.IMG", make_vicar(image, label_size=512))

        non_iss_label = make_pvl_label(
            product_id="NON_ISS_GEOMED.IMG",
            instrument_name="ULTRAVIOLET SPECTROMETER",
        )
        _add_bytes(
            archive,
            "MINI/DATA/C00000XX/NON_ISS_GEOMED.LBL",
            non_iss_label.encode("ascii"),
        )
        _add_bytes(
            archive,
            "MINI/DATA/C00000XX/NON_ISS_GEOMED.IMG",
            make_vicar(np.ones((2, 2), dtype=np.int16)),
        )
        _add_bytes(
            archive,
            "MINI/BROWSE/C00000XX/PREVIEW_GEOMED.LBL",
            b"PDS_VERSION_ID = PDS3\nEND\n",
        )


if __name__ == "__main__":
    build()
