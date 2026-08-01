"""Horizons parse-and-load tests."""

from datetime import UTC, datetime

import pytest

from voyager_flyby.stages.horizons import parse_horizons_vectors
from voyager_flyby.stages.horizons import run as run_horizons

FIXTURE = """
API VERSION: 1.2
*******************************************************************************
$$SOE
2444560.500000000, A.D. 1980-Nov-12 00:00:00.0000,  1.0E+06,  2.0E+06,  3.0E+06,  1.0,  2.0,  3.0,
2444560.506944444, A.D. 1980-Nov-12 00:10:00.0000,  1.1E+06,  2.1E+06,  3.1E+06,  1.1,  2.1,  3.1,
$$EOE
*******************************************************************************
"""


def test_parse_vectors():
    rows = parse_horizons_vectors(FIXTURE)
    assert len(rows) == 2
    assert rows[0]["x_km"] == 1e6
    assert rows[0]["time"].year == 1980
    assert rows[0]["time"].tzinfo is not None


def test_load_stage(mem_db, tmp_dirs):
    mem_db.execute(
        """
        INSERT INTO image_metadata (product_id, instrument_name, image_time)
        VALUES ('P1.IMG', 'NA', ?)
        """,
        (datetime(1980, 11, 12, 0, 5, tzinfo=UTC),),
    )
    mem_db.commit()
    result = run_horizons(
        mem_db,
        external_dir=tmp_dirs["external"],
        fetch=False,
        raw_text=FIXTURE,
    )
    assert result["rows"] == 2
    n = mem_db.execute("SELECT COUNT(*) AS n FROM horizons_state").fetchone()["n"]
    assert n == 2
    assert mem_db.execute(
        "SELECT 1 FROM pipeline_state WHERE stage = 'horizons' AND product_id = ''"
    ).fetchone()


@pytest.mark.integration
def test_live_horizons_fetch():
    from voyager_flyby.stages.horizons import fetch_horizons_text

    start = datetime(1980, 11, 12, tzinfo=UTC)
    stop = datetime(1980, 11, 12, 1, 0, tzinfo=UTC)
    text = fetch_horizons_text(start, stop)
    assert "$$SOE" in text
