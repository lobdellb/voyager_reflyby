"""SPICE stage tests.

Everything here needs the real kernels (~40 MB) and, for the coverage checks,
a populated cache DB -- so it is all marked `integration` and excluded from the
default (and pre-commit) run. The kernel-free maths lives in test_spice_geom.py.
"""

import json

import numpy as np
import pytest

from voyager_flyby import config, db
from voyager_flyby.stages.spice import SpiceStage, compute_geometry, coverage_summary

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def furnished():
    import spiceypy as sp

    stage = SpiceStage()
    missing = stage.missing_kernels()
    if missing:
        pytest.skip(f"kernels not present: {[p.name for p in missing]}; run `inv spice`")
    stage.furnish()
    return sp


@pytest.fixture(scope="module")
def cache_conn():
    if not config.DB_PATH.exists():
        pytest.skip("no cache DB; run the pipeline first")
    conn = db.connect()
    yield conn
    conn.close()


def test_ck_segment_ids_are_the_camera_ids_not_the_instrument_kernel_ids(furnished):
    """The IK uses -31101/-31102; those do NOT work with ckgp. Guards a real trap."""
    sp = furnished
    na = list(sp.ckobj(str(SpiceStage().spice_dir / "vg1_sat_qmw_na.bc")))
    wa = list(sp.ckobj(str(SpiceStage().spice_dir / "vg1_sat_qmw_wa.bc")))
    assert na == [-31001]
    assert wa == [-31002]
    assert -31101 not in na + wa
    assert -31102 not in na + wa


def test_ck_covers_the_whole_saturn_encounter(furnished):
    sp = furnished
    cov = sp.ckcov(
        str(SpiceStage().spice_dir / "vg1_sat_qmw_na.bc"), -31001, False, "SEGMENT", 0.0, "TDB"
    )
    start, _ = sp.wnfetd(cov, 0)
    _, stop = sp.wnfetd(cov, sp.wncard(cov) - 1)
    assert sp.et2utc(start, "ISOC", 0) < "1980-08-23T12:43:45"
    assert sp.et2utc(stop, "ISOC", 0) > "1980-12-15T23:00:00"


def test_known_frame_reproduces_the_proof_of_concept(furnished, cache_conn):
    """C3317515_GEOMED is the worked example in turns/3/about_spice.md §3."""
    sp = furnished
    row = cache_conn.execute(
        "SELECT image_time, instrument_name, pvl_json FROM image_metadata "
        "WHERE product_id = 'C3317515_GEOMED'"
    ).fetchone()
    if row is None:
        pytest.skip("C3317515_GEOMED not ingested")
    from datetime import UTC

    et = sp.utc2et(row["image_time"].astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%f"))
    tps = sp.sce2c(config.SPICE_SC_ID, et + 1.0) - sp.sce2c(config.SPICE_SC_ID, et)
    cmat, _ = sp.ckgp(
        config.SPICE_CK_ID[row["instrument_name"]],
        sp.sce2c(config.SPICE_SC_ID, et),
        config.SPICE_CK_TOLERANCE_SEC * tps,
        config.SPICE_REF_FRAME,
    )
    scale = json.loads(row["pvl_json"])["IMAGE"]["HORIZONTAL_PIXEL_FOV"]
    g = compute_geometry(cmat, et, scale, tuple(sp.bodvrd("SATURN", "RADII", 3)[1]))

    assert g["saturn_col"] == pytest.approx(471.6, abs=0.5)
    assert g["saturn_row"] == pytest.approx(490.5, abs=0.5)
    assert g["saturn_eq_radius_px"] == pytest.approx(98.3, abs=0.2)
    assert g["distance_km"] / 1e6 == pytest.approx(78.131, abs=0.01)
    assert g["boresight_ra_deg"] == pytest.approx(194.2061, abs=0.001)
    assert g["boresight_dec_deg"] == pytest.approx(-3.2213, abs=0.001)
    # Saturn is oblate: the projected limb must be visibly flattened
    assert g["saturn_polar_radius_px"] < g["saturn_eq_radius_px"] * 0.95


def test_pointing_coverage_is_essentially_complete(cache_conn):
    total = cache_conn.execute("SELECT COUNT(*) FROM image_metadata WHERE is_used = 1").fetchone()[
        0
    ]
    rows = cache_conn.execute("SELECT COUNT(*) FROM spice_geometry").fetchone()[0]
    with_pointing = cache_conn.execute(
        "SELECT COUNT(*) FROM spice_geometry WHERE has_pointing = 1"
    ).fetchone()[0]
    # Coverage, not equality: products flagged bad after the stage ran leave
    # orphan rows behind, which are never selected and so are harmless.
    missing = cache_conn.execute(
        """
        SELECT COUNT(*) FROM image_metadata m
        WHERE m.is_used = 1
          AND NOT EXISTS (SELECT 1 FROM spice_geometry g WHERE g.product_id = m.product_id)
        """
    ).fetchone()[0]
    assert missing == 0, "every is_used image must get a row"
    assert rows >= total
    assert with_pointing / total > 0.99


def test_december_is_covered_where_opus_is_empty(cache_conn):
    """The whole point of preferring SPICE: OPUS has nothing after 1980-11-21 (KI-4)."""
    n = cache_conn.execute(
        """
        SELECT COUNT(*) FROM spice_geometry s JOIN image_metadata m USING (product_id)
        WHERE m.image_time >= '1980-12-01' AND s.has_pointing = 1
        """
    ).fetchone()[0]
    assert n > 3000


def test_agreement_with_opus_where_both_exist(cache_conn):
    """Validates our arithmetic. NOT the pointing -- OPUS derives from the same SEDR."""
    rows = cache_conn.execute(
        """
        SELECT s.phase_angle_deg, o.phase_angle_deg FROM spice_geometry s
        JOIN opus_geometry o USING (product_id)
        WHERE o.phase_angle_deg IS NOT NULL AND s.phase_angle_deg IS NOT NULL
        """
    ).fetchall()
    assert len(rows) > 5000
    diffs = np.array([abs(a - b) for a, b in rows])
    assert np.percentile(diffs, 90) < 0.05


def test_ring_and_pole_position_angles_are_perpendicular_near_the_optical_axis(cache_conn):
    """Exactly 90 deg only near the axis: a gnomonic projection does not preserve
    angles far off it, which is why the tolerance is keyed to off-axis distance."""
    rows = cache_conn.execute(
        """
        SELECT ring_pos_angle_deg, pole_pos_angle_deg FROM spice_geometry
        WHERE ring_pos_angle_deg IS NOT NULL
          AND ABS(saturn_col - 499.5) * plate_scale_deg_px < 0.25
          AND ABS(saturn_row - 499.5) * plate_scale_deg_px < 0.25
        LIMIT 2000
        """
    ).fetchall()
    assert len(rows) > 500
    dev = np.array([abs(((r - p) % 360) - 90.0) for r, p in rows])
    assert dev.max() < 0.01


def test_sub_spacecraft_latitude_equals_the_ring_opening_angle(cache_conn):
    """The rings lie in Saturn's equatorial plane, so these are the same quantity."""
    rows = cache_conn.execute(
        "SELECT sub_sc_lat_deg, ring_opening_deg FROM spice_geometry "
        "WHERE sub_sc_lat_deg IS NOT NULL LIMIT 5000"
    ).fetchall()
    assert max(abs(a - b) for a, b in rows) < 1e-9


def test_ring_opening_angle_changes_sign_at_the_ring_plane_crossing(cache_conn):
    rows = cache_conn.execute(
        """
        SELECT s.ring_opening_deg FROM spice_geometry s JOIN image_metadata m USING (product_id)
        WHERE m.image_time >= '1980-11-11' AND m.image_time < '1980-11-14'
          AND s.ring_opening_deg IS NOT NULL ORDER BY m.image_time
        """
    ).fetchall()
    signs = np.sign([r[0] for r in rows])
    assert (np.diff(signs) != 0).sum() >= 1


def test_phase_angle_traces_approach_to_crescent(cache_conn):
    def median_phase(day: str) -> float:
        return cache_conn.execute(
            """
            SELECT AVG(s.phase_angle_deg) FROM spice_geometry s
            JOIN image_metadata m USING (product_id)
            WHERE m.image_time >= ? AND m.image_time < datetime(?, '+1 day')
            """,
            (day, day),
        ).fetchone()[0]

    assert median_phase("1980-09-15") < 25
    assert median_phase("1980-11-13") > 100
    assert 90 < median_phase("1980-12-15") < 140


def test_saturn_may_legitimately_fall_outside_the_frame(cache_conn):
    """Near closest approach the planet fills far more than the field of view."""
    n = cache_conn.execute(
        "SELECT COUNT(*) FROM spice_geometry WHERE saturn_col < 0 OR saturn_col > 999"
    ).fetchone()[0]
    biggest = cache_conn.execute("SELECT MAX(saturn_eq_radius_px) FROM spice_geometry").fetchone()[
        0
    ]
    assert n > 0
    assert biggest > 1000


def test_raw_cmatrix_round_trips_to_the_stored_pixel_position(cache_conn):
    """The stored raw values must be sufficient to rebuild the geometry without kernels."""
    from voyager_flyby import spice_geom

    rows = cache_conn.execute(
        "SELECT saturn_col, saturn_row, plate_scale_deg_px, cmatrix_json, state_json "
        "FROM spice_geometry WHERE cmatrix_json IS NOT NULL LIMIT 50"
    ).fetchall()
    for r in rows:
        cmat = np.array(json.loads(r["cmatrix_json"])).reshape(3, 3)
        pos = np.array(json.loads(r["state_json"])["saturn_pos_km"])
        col, row = spice_geom.project_to_pixel(cmat, pos, r["plate_scale_deg_px"])
        assert col == pytest.approx(r["saturn_col"], abs=1e-6)
        assert row == pytest.approx(r["saturn_row"], abs=1e-6)


def test_kernel_provenance_is_recorded(cache_conn):
    rows = cache_conn.execute("SELECT filename, bytes, sha256 FROM spice_kernels").fetchall()
    assert len(rows) == len(config.SPICE_KERNELS)
    assert all(len(r["sha256"]) == 64 and r["bytes"] > 0 for r in rows)


def test_coverage_summary_reports_the_buckets(cache_conn):
    text = coverage_summary(cache_conn)
    assert "spice pointing coverage" in text
    assert "fresh" in text and "borrowed" in text
