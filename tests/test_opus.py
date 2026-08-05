from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path

import pytest
import requests

from voyager_flyby import db, pipeline
from voyager_flyby.stages import opus

FIXTURE = Path(__file__).parent / "fixtures" / "opus" / "c3250013.json"
PRODUCT_ID = "C3250013_GEOMED"


class FakeResponse:
    def __init__(self, payload, *, error: requests.RequestException | None = None):
        self.payload = payload
        self.error = error

    def raise_for_status(self) -> None:
        if self.error is not None:
            raise self.error

    def json(self):
        if isinstance(self.payload, Exception):
            raise self.payload
        return self.payload


class FakeGet:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def __call__(self, url, *, params=None, timeout=None):
        self.calls.append((url, params, timeout))
        if not self.responses:
            raise AssertionError("unexpected request")
        return self.responses.pop(0)


def _payload() -> dict:
    return json.loads(FIXTURE.read_text())


def _cache_payload(external_dir: Path, product_id: str, payload: dict) -> Path:
    path = opus.cache_path(product_id, external_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def _connection(tmp_path: Path, product_ids=(PRODUCT_ID,)):
    connection = db.connect(tmp_path / "cache.sqlite")
    connection.execute("CREATE TABLE image_metadata (product_id TEXT PRIMARY KEY)")
    connection.executemany(
        "INSERT INTO image_metadata VALUES (?)",
        ((product_id,) for product_id in product_ids),
    )
    connection.commit()
    return connection


def test_schema_and_eligibility_match_contract(tmp_path: Path) -> None:
    connection = _connection(tmp_path, ("B_GEOMED", "A_GEOMED"))
    opus.setup_schema(connection)
    opus.setup_schema(connection)

    columns = connection.execute("PRAGMA table_info(opus_geometry)").fetchall()
    assert tuple((row["name"], row["type"]) for row in columns) == (
        ("product_id", "TEXT"),
        ("phase_angle_deg", "REAL"),
        ("sub_spacecraft_latitude_deg", "REAL"),
        ("sub_spacecraft_longitude_deg", "REAL"),
        ("ring_intercept_distance_km", "REAL"),
        ("opus_json", "TEXT"),
    )
    assert opus.eligible_product_ids(connection) == ("A_GEOMED", "B_GEOMED")


def test_parse_maps_verified_live_fields_and_preserves_complete_response() -> None:
    parsed = opus.parse_response(FIXTURE.read_bytes(), PRODUCT_ID)

    assert parsed == opus.OpusGeometry(
        product_id=PRODUCT_ID,
        phase_angle_deg=14.812,
        sub_spacecraft_latitude_deg=11.071,
        sub_spacecraft_longitude_deg=144.496,
        ring_intercept_distance_km=107_700_000.0,
        opus_json=parsed.opus_json,
    )
    preserved = json.loads(parsed.opus_json)
    assert preserved["PDS Constraints"]["opusid"] == "vg-iss-1-s-c3250013"
    assert preserved["Voyager ISS Constraints"]["VOYAGERfilter"] == "Blue"
    assert opus.GEOMETRY_FIELDS == {
        "phase_angle_deg": (
            "Saturn Surface Geometry Constraints",
            "SURFACEGEOsaturn_phase1",
        ),
        "sub_spacecraft_latitude_deg": (
            "Saturn Surface Geometry Constraints",
            "SURFACEGEOsaturn_subobserverplanetographiclatitude1",
        ),
        "sub_spacecraft_longitude_deg": (
            "Saturn Surface Geometry Constraints",
            "SURFACEGEOsaturn_subobserverIAUlongitude1",
        ),
        "ring_intercept_distance_km": (
            "Ring Geometry Constraints",
            "RINGGEOringcenterdistance1",
        ),
    }


def test_parse_accepts_absent_and_null_optional_geometry() -> None:
    payload = _payload()
    del payload["Saturn Surface Geometry Constraints"]["SURFACEGEOsaturn_phase1"]
    payload["Saturn Surface Geometry Constraints"][
        "SURFACEGEOsaturn_subobserverplanetographiclatitude1"
    ] = None
    del payload["Ring Geometry Constraints"]

    parsed = opus.parse_response(payload, PRODUCT_ID)

    assert parsed.phase_angle_deg is None
    assert parsed.sub_spacecraft_latitude_deg is None
    assert parsed.ring_intercept_distance_km is None
    assert parsed.sub_spacecraft_longitude_deg == 144.496


@pytest.mark.parametrize(
    ("mutation", "message"),
    [
        (lambda payload: payload.pop("PDS Constraints"), "lacks PDS Constraints"),
        (
            lambda payload: payload["PDS Constraints"].update(
                productid="C9999999_RAW.IMG"
            ),
            "not associated",
        ),
        (
            lambda payload: payload["Saturn Surface Geometry Constraints"].update(
                SURFACEGEOsaturn_phase1="not-a-number"
            ),
            "not numeric",
        ),
    ],
)
def test_parse_rejects_unassociated_or_malformed_responses(mutation, message) -> None:
    payload = _payload()
    mutation(payload)
    with pytest.raises(opus.OpusError, match=message):
        opus.parse_response(payload, PRODUCT_ID)


@pytest.mark.parametrize("raw", [b"not json", b"[]"])
def test_parse_rejects_malformed_cached_json(raw: bytes) -> None:
    with pytest.raises(opus.OpusError, match="malformed|not an object"):
        opus.parse_response(raw, PRODUCT_ID)


def test_fetch_resolves_opus_id_then_caches_full_metadata(tmp_path: Path) -> None:
    search = {
        "page": [["vg-iss-1-s-c3250013", "C3250013_RAW.IMG"]],
        "available": 1,
    }
    get = FakeGet([FakeResponse(search), FakeResponse(_payload())])

    path = opus.fetch(PRODUCT_ID, external_dir=tmp_path, request_get=get)

    assert json.loads(path.read_text()) == _payload()
    assert len(get.calls) == 2
    search_url, params, timeout = get.calls[0]
    assert search_url == f"{opus.OPUS_API_ROOT}/data.json"
    assert params == {
        "productid": "C3250013",
        "qtype-productid": "begins",
        "cols": "opusid,productid",
        "limit": 10,
    }
    assert timeout == opus.REQUEST_TIMEOUT_SECONDS
    assert get.calls[1][0].endswith("/metadata/vg-iss-1-s-c3250013.json")

    no_requests = FakeGet([])
    assert (
        opus.fetch(PRODUCT_ID, external_dir=tmp_path, request_get=no_requests) == path
    )
    assert no_requests.calls == []


@pytest.mark.parametrize(
    ("responses", "message"),
    [
        (
            [FakeResponse({}, error=requests.HTTPError("503 unavailable"))],
            "request failed",
        ),
        ([FakeResponse(ValueError("bad json"))], "malformed JSON"),
        ([FakeResponse({"error": "bad query"})], "no result page"),
        ([FakeResponse({"page": []})], "0 associated observations"),
        (
            [
                FakeResponse(
                    {
                        "page": [
                            ["first", "C3250013_RAW.IMG"],
                            ["second", "C3250013_CALIB.IMG"],
                        ]
                    }
                )
            ],
            "2 associated observations",
        ),
    ],
)
def test_fetch_surfaces_http_and_response_errors(
    tmp_path: Path, responses, message: str
) -> None:
    with pytest.raises(opus.OpusError, match=message):
        opus.fetch(
            PRODUCT_ID,
            external_dir=tmp_path,
            request_get=FakeGet(responses),
        )
    assert not opus.cache_path(PRODUCT_ID, tmp_path).exists()


def test_run_loads_transactionally_skips_and_reparses_after_dirty(
    tmp_path: Path,
) -> None:
    connection = _connection(tmp_path)
    external_dir = tmp_path / "external"
    cached = _cache_payload(external_dir, PRODUCT_ID, _payload())

    assert opus.run(connection=connection, external_dir=external_dir) == (PRODUCT_ID,)
    row = connection.execute(
        "SELECT * FROM opus_geometry WHERE product_id = ?", (PRODUCT_ID,)
    ).fetchone()
    assert row["phase_angle_deg"] == pytest.approx(14.812)
    assert row["sub_spacecraft_latitude_deg"] == pytest.approx(11.071)
    assert row["sub_spacecraft_longitude_deg"] == pytest.approx(144.496)
    assert row["ring_intercept_distance_km"] == pytest.approx(107_700_000.0)
    assert json.loads(row["opus_json"])["General Constraints"]["mission"] == "Voyager"
    assert db.is_complete(connection, "opus", PRODUCT_ID)

    assert opus.run(connection=connection, external_dir=external_dir) == ()

    pipeline.mark_dirty("opus", PRODUCT_ID, connection=connection)
    changed = _payload()
    changed["Saturn Surface Geometry Constraints"]["SURFACEGEOsaturn_phase1"] = "99.5"
    cached.write_text(json.dumps(changed), encoding="utf-8")
    assert opus.run(connection=connection, external_dir=external_dir) == (PRODUCT_ID,)
    assert connection.execute(
        "SELECT phase_angle_deg FROM opus_geometry WHERE product_id = ?", (PRODUCT_ID,)
    ).fetchone()[0] == pytest.approx(99.5)


def test_missing_cache_overrides_completion_and_refetches_only_missing(
    tmp_path: Path,
) -> None:
    products = (PRODUCT_ID, "C3250015_GEOMED")
    connection = _connection(tmp_path, products)
    external_dir = tmp_path / "external"
    _cache_payload(external_dir, PRODUCT_ID, _payload())
    second = deepcopy(_payload())
    second["PDS Constraints"]["productid"] = "C3250015_RAW.IMG"
    second["PDS Constraints"]["opusid"] = "vg-iss-1-s-c3250015"
    _cache_payload(external_dir, products[1], second)
    assert opus.run(connection=connection, external_dir=external_dir) == products

    opus.cache_path(products[1], external_dir).unlink()
    search = {"page": [["vg-iss-1-s-c3250015", "C3250015_RAW.IMG"]]}
    get = FakeGet([FakeResponse(search), FakeResponse(second)])
    assert opus.run(
        connection=connection,
        external_dir=external_dir,
        request_get=get,
    ) == (products[1],)
    assert len(get.calls) == 2


def test_output_and_completion_roll_back_together(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    connection = _connection(tmp_path)
    external_dir = tmp_path / "external"
    _cache_payload(external_dir, PRODUCT_ID, _payload())
    opus.setup_schema(connection)

    def fail_completion(*_args, **_kwargs):
        raise RuntimeError("completion failed")

    monkeypatch.setattr(opus.db, "record_completion", fail_completion)
    with pytest.raises(RuntimeError, match="completion failed"):
        opus.parse_and_load(
            PRODUCT_ID,
            connection=connection,
            external_dir=external_dir,
        )
    assert connection.execute("SELECT COUNT(*) FROM opus_geometry").fetchone()[0] == 0


def test_rejects_unsafe_or_non_geomed_product_ids(tmp_path: Path) -> None:
    with pytest.raises(opus.OpusError, match="unsafe"):
        opus.cache_path("../escape", tmp_path)
    with pytest.raises(opus.OpusError, match="non-GEOMED"):
        opus.fetch("C3250013_RAW", external_dir=tmp_path, request_get=FakeGet([]))


def test_missing_ingest_table_has_actionable_error(tmp_path: Path) -> None:
    connection = db.connect(tmp_path / "cache.sqlite")
    with pytest.raises(opus.OpusError, match="before ingest"):
        opus.run(connection=connection, external_dir=tmp_path)


@pytest.mark.integration
def test_live_opus_contract(tmp_path: Path) -> None:
    path = opus.fetch(PRODUCT_ID, external_dir=tmp_path)
    parsed = opus.parse_response(path.read_bytes(), PRODUCT_ID)

    assert parsed.phase_angle_deg == pytest.approx(14.812)
    assert parsed.sub_spacecraft_latitude_deg == pytest.approx(11.071)
    assert parsed.sub_spacecraft_longitude_deg == pytest.approx(144.496)
    assert parsed.ring_intercept_distance_km == pytest.approx(107_700_000.0)
