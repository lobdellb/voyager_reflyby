from datetime import UTC, datetime

import pytest
from conftest import fixture_text

from voyager_flyby import db
from voyager_flyby.stages.horizons import HorizonsStage, parse_vector_table
from voyager_flyby.stages.ingest import SCHEMA as METADATA_SCHEMA


def test_parse_vector_table():
    rows = parse_vector_table(fixture_text("horizons_response.txt"))
    assert len(rows) == 145  # 24h at 10-minute cadence, inclusive
    t, x, y, z, vx, vy, vz = rows[0]
    assert t == datetime(1980, 11, 11, 0, 0, tzinfo=UTC)
    assert x == pytest.approx(2.781096104700834e06)
    assert vz == pytest.approx(7.153420766389346e-01)
    assert rows[-1][0] == datetime(1980, 11, 12, 0, 0, tzinfo=UTC)


def test_parse_rejects_empty_response():
    with pytest.raises(ValueError, match="SOE"):
        parse_vector_table("no data here")


def _prepare(conn, tmp_path, image_times):
    conn.execute(METADATA_SCHEMA)
    for i, t in enumerate(image_times):
        conn.execute(
            "INSERT INTO image_metadata (product_id, image_time) VALUES (?, ?)",
            (f"P{i}_GEOMED", t),
        )
    conn.commit()
    stage = HorizonsStage(external_dir=tmp_path)
    stage.raw_file.parent.mkdir(parents=True)
    stage.raw_file.write_text(fixture_text("horizons_response.txt"))
    return stage


def test_load_from_existing_raw_file(conn, tmp_path, capsys):
    stage = _prepare(conn, tmp_path, [datetime(1980, 11, 11, 12, 0, tzinfo=UTC)])
    stage.run(conn)
    n = conn.execute("SELECT COUNT(*) FROM horizons_state").fetchone()[0]
    assert n == 145
    assert db.done_ids(conn, "horizons") == {""}
    assert "all image times inside" in capsys.readouterr().out
    # interpolation helper works against the loaded table
    state, reason = db.horizons_state_at(conn, datetime(1980, 11, 11, 0, 5, tzinfo=UTC))
    assert reason is None
    assert state[0] == pytest.approx((2.781096104700834e06 + 2.771804169057972e06) / 2, rel=1e-9)


def test_coverage_check_warns_but_does_not_fail(conn, tmp_path, capsys):
    stage = _prepare(
        conn,
        tmp_path,
        [
            datetime(1980, 11, 11, 12, 0, tzinfo=UTC),
            datetime(1981, 1, 1, tzinfo=UTC),  # outside the fetched range
        ],
    )
    stage.run(conn)  # must not raise
    out = capsys.readouterr().out
    assert "WARNING" in out and "1 image_time" in out
    assert db.done_ids(conn, "horizons") == {""}


def test_second_run_skips(conn, tmp_path, capsys):
    stage = _prepare(conn, tmp_path, [datetime(1980, 11, 11, 12, 0, tzinfo=UTC)])
    stage.run(conn)
    capsys.readouterr()
    stage.run(conn)
    assert "complete, skipping" in capsys.readouterr().out


def test_missing_raw_file_overrides_done(conn, tmp_path):
    stage = _prepare(conn, tmp_path, [datetime(1980, 11, 11, 12, 0, tzinfo=UTC)])
    stage.run(conn)
    stage.raw_file.unlink()
    fetched = []
    stage._fetch = lambda c: (
        fetched.append(True),
        stage.raw_file.write_text(fixture_text("horizons_response.txt")),
    )
    stage.run(conn)
    assert fetched == [True]


@pytest.mark.integration
def test_live_fetch(conn, tmp_path):
    conn.execute(METADATA_SCHEMA)
    conn.execute(
        "INSERT INTO image_metadata (product_id, image_time) VALUES (?, ?)",
        ("P1_GEOMED", datetime(1980, 11, 12, 5, 0, tzinfo=UTC)),
    )
    conn.commit()
    stage = HorizonsStage(external_dir=tmp_path)
    stage.run(conn)
    n = conn.execute("SELECT COUNT(*) FROM horizons_state").fetchone()[0]
    assert n > 200  # 2 padded days at 10-minute cadence
