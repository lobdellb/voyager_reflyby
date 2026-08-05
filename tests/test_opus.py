"""Tests for OPUS fetch, raw caching, parsing, and transactional load."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from unittest.mock import Mock

import pytest
import requests

from voyager_flyby.db import (
    delete_completion_rows,
    list_completed_product_ids,
    transaction,
)
from voyager_flyby.stages import opus as opus_module
from voyager_flyby.stages.opus import (
    OPUS_METADATA_URL,
    OPUS_REQUEST_TIMEOUT,
    OPUS_SEARCH_URL,
    OpusFetchError,
    OpusGeometry,
    OpusResponseError,
    OpusStage,
    parse_opus_metadata,
)

FIXTURES = Path(__file__).parent / "fixtures" / "opus"


def load_fixture(name: str) -> dict[str, object]:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def create_metadata_table(connection: sqlite3.Connection) -> None:
    connection.execute(
        """
        CREATE TABLE image_metadata (
          product_id TEXT PRIMARY KEY,
          is_used INTEGER
        )
        """
    )


def add_products(connection: sqlite3.Connection, *rows: tuple[str, int]) -> None:
    connection.executemany("INSERT INTO image_metadata VALUES (?, ?)", rows)
    connection.commit()


def response_with_json(payload: object) -> Mock:
    response = Mock(spec=requests.Response)
    response.json.return_value = payload
    response.raise_for_status.return_value = None
    return response


def configured_stage(
    tmp_path: Path, payload: object | None = None
) -> tuple[OpusStage, Mock]:
    metadata = load_fixture("complete_metadata.json") if payload is None else payload
    http_get = Mock(
        side_effect=[
            response_with_json(
                {"available": 1, "count": 1, "page": [["vg-iss-1-s-c3250013"]]}
            ),
            response_with_json(metadata),
        ]
    )
    return OpusStage(external_dir=tmp_path / "external", http_get=http_get), http_get


def run_pending(stage: OpusStage, connection: sqlite3.Connection) -> tuple[str, ...]:
    stage.setup(connection)
    pending = stage.pending_product_ids(connection)
    if pending:
        stage.process(connection, pending)
    return pending


def test_schema_input_set_and_all_curated_fields(
    db_connection: sqlite3.Connection, tmp_path: Path
) -> None:
    create_metadata_table(db_connection)
    add_products(db_connection, ("C3250013_GEOMED", 0))
    stage, http_get = configured_stage(tmp_path)

    assert run_pending(stage, db_connection) == ("C3250013_GEOMED",)

    columns = db_connection.execute("PRAGMA table_info(opus_geometry)").fetchall()
    assert [column["name"] for column in columns] == [
        "product_id",
        "phase_angle_deg",
        "sub_spacecraft_latitude_deg",
        "sub_spacecraft_longitude_deg",
        "ring_intercept_distance_km",
        "opus_json",
    ]
    row = db_connection.execute("SELECT * FROM opus_geometry").fetchone()
    assert row["product_id"] == "C3250013_GEOMED"
    assert row["phase_angle_deg"] == pytest.approx(14.812)
    assert row["sub_spacecraft_latitude_deg"] == pytest.approx(11.071)
    assert row["sub_spacecraft_longitude_deg"] == pytest.approx(144.496)
    assert row["ring_intercept_distance_km"] == pytest.approx(107700000.0)
    assert json.loads(row["opus_json"])["fixture_note"].startswith("Sanitized")
    assert list_completed_product_ids(db_connection, "opus") == ["C3250013_GEOMED"]

    search_call, metadata_call = http_get.call_args_list
    assert search_call.args == (OPUS_SEARCH_URL,)
    assert search_call.kwargs == {
        "params": {"productid": "C3250013", "cols": "opusid", "limit": 2},
        "timeout": OPUS_REQUEST_TIMEOUT,
    }
    assert metadata_call.args == (
        OPUS_METADATA_URL.format(opus_id="vg-iss-1-s-c3250013"),
    )
    assert metadata_call.kwargs == {
        "params": None,
        "timeout": OPUS_REQUEST_TIMEOUT,
    }


def test_input_set_includes_used_and_unused_metadata(
    db_connection: sqlite3.Connection, tmp_path: Path
) -> None:
    create_metadata_table(db_connection)
    add_products(db_connection, ("B_GEOMED", 0), ("A_GEOMED", 1))
    stage = OpusStage(external_dir=tmp_path / "external")
    stage.setup(db_connection)

    assert tuple(stage.input_product_ids(db_connection)) == (
        "A_GEOMED",
        "B_GEOMED",
    )


def test_nullable_geometry_values_are_loaded() -> None:
    payload = load_fixture("nullable_metadata.json")

    assert parse_opus_metadata(payload) == OpusGeometry(None, None, None, None)


@pytest.mark.parametrize(
    "fixture_name", ["empty_metadata.json", "malformed_metadata.txt"]
)
def test_malformed_or_empty_cached_response_never_marks_complete(
    db_connection: sqlite3.Connection,
    tmp_path: Path,
    fixture_name: str,
) -> None:
    create_metadata_table(db_connection)
    product_id = "BAD_GEOMED"
    add_products(db_connection, (product_id, 1))
    stage = OpusStage(external_dir=tmp_path / "external")
    stage.raw_dir.mkdir(parents=True)
    stage.raw_path(product_id).write_bytes((FIXTURES / fixture_name).read_bytes())

    with pytest.raises(OpusResponseError):
        run_pending(stage, db_connection)

    assert list_completed_product_ids(db_connection, "opus") == []
    row_count = db_connection.execute("SELECT COUNT(*) FROM opus_geometry").fetchone()[
        0
    ]
    assert row_count == 0


@pytest.mark.parametrize("failure", ["timeout", "http"])
def test_fetch_timeout_and_http_failure_leave_no_raw_or_state(
    db_connection: sqlite3.Connection,
    tmp_path: Path,
    failure: str,
) -> None:
    create_metadata_table(db_connection)
    product_id = "FAIL_GEOMED"
    add_products(db_connection, (product_id, 1))
    if failure == "timeout":
        http_get = Mock(side_effect=requests.Timeout("timed out"))
    else:
        response = response_with_json({})
        response.raise_for_status.side_effect = requests.HTTPError("503 unavailable")
        http_get = Mock(return_value=response)
    stage = OpusStage(external_dir=tmp_path / "external", http_get=http_get)

    with pytest.raises(OpusFetchError, match="FAIL_GEOMED"):
        run_pending(stage, db_connection)

    assert not stage.raw_path(product_id).exists()
    assert not list(stage.raw_dir.glob("*.tmp"))
    assert list_completed_product_ids(db_connection, "opus") == []


def test_raw_cache_rerun_dirty_reparse_and_missing_artifact_override(
    db_connection: sqlite3.Connection, tmp_path: Path
) -> None:
    create_metadata_table(db_connection)
    product_id = "C3250013_GEOMED"
    add_products(db_connection, (product_id, 1))
    stage, http_get = configured_stage(tmp_path)

    assert run_pending(stage, db_connection) == (product_id,)
    assert http_get.call_count == 2
    assert run_pending(stage, db_connection) == ()
    assert http_get.call_count == 2

    with transaction(db_connection):
        delete_completion_rows(db_connection, "opus", product_id)
    assert run_pending(stage, db_connection) == (product_id,)
    assert http_get.call_count == 2

    stage.raw_path(product_id).unlink()
    assert stage.pending_product_ids(db_connection) == (product_id,)

    replacement = load_fixture("nullable_metadata.json")
    http_get.side_effect = [
        response_with_json(
            {"available": 1, "count": 1, "page": [["vg-iss-1-s-nullable"]]}
        ),
        response_with_json(replacement),
    ]
    assert run_pending(stage, db_connection) == (product_id,)
    assert http_get.call_count == 4
    row = db_connection.execute("SELECT * FROM opus_geometry").fetchone()
    assert row["phase_angle_deg"] is None


def test_data_and_state_write_are_transactional(
    db_connection: sqlite3.Connection,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    create_metadata_table(db_connection)
    product_id = "C3250013_GEOMED"
    add_products(db_connection, (product_id, 1))
    stage, _ = configured_stage(tmp_path)

    def fail_mark_complete(*args: object, **kwargs: object) -> None:
        del args, kwargs
        raise RuntimeError("state write failed")

    monkeypatch.setattr(opus_module, "mark_complete", fail_mark_complete)
    with pytest.raises(RuntimeError, match="state write failed"):
        run_pending(stage, db_connection)

    row_count = db_connection.execute("SELECT COUNT(*) FROM opus_geometry").fetchone()[
        0
    ]
    assert row_count == 0
    assert list_completed_product_ids(db_connection, "opus") == []
    assert stage.raw_path(product_id).is_file()


def test_invalid_numeric_field_is_rejected() -> None:
    payload = load_fixture("complete_metadata.json")
    surface = payload["Saturn Surface Geometry Constraints"]
    assert isinstance(surface, dict)
    surface["SURFACEGEOsaturn_phase1"] = "not-a-number"

    with pytest.raises(OpusResponseError, match="SURFACEGEOsaturn_phase1"):
        parse_opus_metadata(payload)


@pytest.mark.integration
def test_live_opus_metadata_uses_verified_field_names(tmp_path: Path) -> None:
    stage = OpusStage(external_dir=tmp_path / "external")

    payload = stage._fetch_complete_metadata("C3250013_GEOMED")
    geometry = parse_opus_metadata(payload)

    assert geometry.phase_angle_deg is not None
    assert geometry.sub_spacecraft_latitude_deg is not None
    assert geometry.sub_spacecraft_longitude_deg is not None
    assert geometry.ring_intercept_distance_km is not None
