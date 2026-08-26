"""Unit tests for the scale-continuity schedule. No DB, no images, no kernels."""

import math
from datetime import UTC, datetime, timedelta

import numpy as np
import pytest

from voyager_flyby import config
from voyager_flyby import scale_schedule as ss

R = config.PLATE_SCALE_WA / config.PLATE_SCALE_NA  # 7.4956

# Saturn's angular diameter at the five schedule epochs, measured from
# spice_geometry (turns/5/build.md §3.6).
THETA = {"start": 0.0641, "cut1": 0.4238, "closest": 38.233, "cut2": 0.4270, "end": 0.1578}


def test_plate_scale_ratio_is_the_gap_we_are_compensating():
    assert R == pytest.approx(7.4956, abs=1e-3)


def test_sigma_anchors_derive_from_the_single_dial():
    a = ss.sigma_anchors()
    assert a["start"] == config.PLATE_SCALE_NA
    assert a["closest"] == config.PLATE_SCALE_WA
    assert a["cut"] == pytest.approx(config.PLATE_SCALE_NA / config.SCALE_Z_NA_CUT)


class TestRegimeAssignment:
    def test_boundaries_are_start_inclusive(self):
        assert ss.regime_for(config.SCALE_REGIME_B_START - timedelta(seconds=1)) == "A"
        assert ss.regime_for(config.SCALE_REGIME_B_START) == "B"
        assert ss.regime_for(config.SCALE_REGIME_B_END - timedelta(seconds=1)) == "B"
        assert ss.regime_for(config.SCALE_REGIME_B_END) == "C"
        assert ss.regime_for(config.SCALE_REGIME_C_END - timedelta(seconds=1)) == "C"
        assert ss.regime_for(config.SCALE_REGIME_C_END) == "D"

    def test_the_extremes(self):
        assert ss.regime_for(datetime(1980, 8, 23, tzinfo=UTC)) == "A"
        assert ss.regime_for(datetime(1980, 12, 15, tzinfo=UTC)) == "D"


class TestSigmaSchedule:
    def _sigma(self, regime, theta):
        return ss.output_scale(theta, regime, THETA)

    def test_hits_its_anchors_exactly(self):
        a = ss.sigma_anchors()
        assert self._sigma("A", THETA["start"]) == pytest.approx(a["start"])
        assert self._sigma("A", THETA["cut1"]) == pytest.approx(a["cut"])
        assert self._sigma("B", THETA["cut1"]) == pytest.approx(a["cut"])
        assert self._sigma("B", THETA["closest"]) == pytest.approx(a["closest"])
        assert self._sigma("C", THETA["closest"]) == pytest.approx(a["closest"])
        assert self._sigma("C", THETA["cut2"]) == pytest.approx(a["cut"])
        assert self._sigma("D", THETA["cut2"]) == pytest.approx(a["cut"])
        assert self._sigma("D", THETA["end"]) == pytest.approx(a["start"])

    def test_is_continuous_across_every_regime_boundary(self):
        """The pop test. sigma has no camera term, so continuity here IS no-pop."""
        assert self._sigma("A", THETA["cut1"]) == pytest.approx(self._sigma("B", THETA["cut1"]))
        assert self._sigma("B", THETA["closest"]) == pytest.approx(
            self._sigma("C", THETA["closest"])
        )
        assert self._sigma("C", THETA["cut2"]) == pytest.approx(self._sigma("D", THETA["cut2"]))

    def test_clamps_rather_than_extrapolating(self):
        a = ss.sigma_anchors()
        assert self._sigma("A", THETA["start"] / 10) == pytest.approx(a["start"])
        assert self._sigma("A", THETA["cut1"] * 10) == pytest.approx(a["cut"])

    def test_rejects_nonpositive_theta(self):
        with pytest.raises(ValueError):
            self._sigma("A", 0.0)


class TestNoPopCondition:
    """z_WA = R * z_NA at a cutover -- the condition the whole scheme rests on."""

    def test_at_cut_1(self):
        sigma = ss.output_scale(THETA["cut1"], "A", THETA)
        z_na = ss.zoom_for(sigma, config.PLATE_SCALE_NA)
        z_wa = ss.zoom_for(sigma, config.PLATE_SCALE_WA)
        assert z_na == pytest.approx(config.SCALE_Z_NA_CUT, abs=1e-12)
        assert z_wa == pytest.approx(config.SCALE_Z_NA_CUT * R, abs=1e-12)
        assert z_wa / z_na == pytest.approx(R, abs=1e-9)

    def test_at_cut_2(self):
        sigma = ss.output_scale(THETA["cut2"], "C", THETA)
        assert ss.zoom_for(sigma, config.PLATE_SCALE_NA) == pytest.approx(config.SCALE_Z_NA_CUT)
        assert ss.zoom_for(sigma, config.PLATE_SCALE_WA) / ss.zoom_for(
            sigma, config.PLATE_SCALE_NA
        ) == pytest.approx(R, abs=1e-9)

    def test_zoom_is_one_at_the_native_anchors(self):
        a = ss.sigma_anchors()
        assert ss.zoom_for(a["start"], config.PLATE_SCALE_NA) == pytest.approx(1.0)
        assert ss.zoom_for(a["closest"], config.PLATE_SCALE_WA) == pytest.approx(1.0)

    def test_displayed_diameter_has_no_camera_term(self):
        """Same theta and sigma must give the same size whichever camera it came from."""
        sigma = ss.output_scale(THETA["cut1"], "A", THETA)
        assert ss.displayed_diameter_px(THETA["cut1"], sigma) == pytest.approx(
            THETA["cut1"] / sigma
        )


class TestMonotonicity:
    """Displayed size must never shrink while closing, nor grow while receding."""

    def _sweep(self, regime, th_a, th_b, n=200):
        thetas = np.geomspace(th_a, th_b, n)
        return np.array(
            [ss.displayed_diameter_px(t, ss.output_scale(t, regime, THETA)) for t in thetas]
        )

    def test_approach_regime_a(self):
        d = self._sweep("A", THETA["start"], THETA["cut1"])
        assert np.all(np.diff(d) > 0)

    def test_closing_regime_b(self):
        d = self._sweep("B", THETA["cut1"], THETA["closest"])
        assert np.all(np.diff(d) > 0)

    def test_receding_regime_c(self):
        d = self._sweep("C", THETA["closest"], THETA["cut2"])
        assert np.all(np.diff(d) < 0)

    def test_departure_regime_d(self):
        d = self._sweep("D", THETA["cut2"], THETA["end"])
        assert np.all(np.diff(d) < 0)

    def test_the_analytic_condition_holds(self):
        """d(log D)/d(log theta) = 1 - d(log sigma)/d(log theta) > 0."""
        for regime in ("A", "B"):
            th0, th1, s0, s1 = ss.regime_endpoints(regime, THETA)
            slope = 1 - math.log(s1 / s0) / math.log(th1 / th0)
            assert slope > 0, regime


class TestScaledPasteOffset:
    @pytest.mark.parametrize("zoom", [0.5, 0.66, 1.0, 2.0, 4.947])
    def test_saturn_lands_on_the_canvas_centre(self, zoom):
        """The correction that would otherwise break centring in proportion to zoom."""
        canvas = 2000
        sr, sc = 312.0, 738.0
        r0, c0 = ss.scaled_paste_offset(zoom, sr, sc, canvas)
        assert r0 + zoom * sr == pytest.approx(canvas / 2, abs=0.5)
        assert c0 + zoom * sc == pytest.approx(canvas / 2, abs=0.5)

    def test_unit_zoom_matches_the_unscaled_centring(self):
        canvas = 2000
        sr, sc = 400.0, 600.0
        assert ss.scaled_paste_offset(1.0, sr, sc, canvas) == (
            int(round(canvas / 2 - sr)),
            int(round(canvas / 2 - sc)),
        )

    def test_centred_saturn_at_unit_zoom_is_the_basic_offset(self):
        assert ss.scaled_paste_offset(1.0, 499.5, 499.5, 2000) == (500, 500)


class TestCropWindow:
    def test_high_zoom_needs_only_a_small_window(self):
        r_lo, r_hi, c_lo, c_hi = ss.crop_window(4.947, 500.0, 500.0, 2000, 1000)
        assert (r_hi - r_lo) < 500  # ~404 visible + margin
        assert (c_hi - c_lo) < 500

    def test_low_zoom_wants_the_whole_frame(self):
        r_lo, r_hi, c_lo, c_hi = ss.crop_window(0.66, 500.0, 500.0, 2000, 1000)
        assert (r_lo, r_hi, c_lo, c_hi) == (0, 1000, 0, 1000)

    def test_clamps_at_the_source_edges(self):
        r_lo, r_hi, c_lo, c_hi = ss.crop_window(4.947, 10.0, 990.0, 2000, 1000)
        assert r_lo == 0
        assert c_hi == 1000

    def test_far_offframe_saturn_gives_an_empty_window(self):
        r_lo, r_hi, c_lo, c_hi = ss.crop_window(4.947, 5730.0, 5730.0, 2000, 1000)
        assert r_hi - r_lo == 0 or c_hi - c_lo == 0

    def test_margin_grows_when_reducing(self):
        assert ss.crop_margin_px(2.0) == 3 + 2
        assert ss.crop_margin_px(0.5) == 6 + 2
        assert ss.crop_margin_px(1.0) == 3 + 2


class TestInterpolateTheta:
    def test_recovers_a_known_point(self):
        t = np.array([0.0, 10.0, 20.0])
        th = np.array([1.0, 2.0, 8.0])
        assert ss.interpolate_theta(t, th, 10.0) == pytest.approx(2.0)

    def test_geometric_between_samples(self):
        t = np.array([0.0, 10.0])
        th = np.array([1.0, 100.0])
        assert ss.interpolate_theta(t, th, 5.0) == pytest.approx(10.0)

    def test_clamps_outside_the_range(self):
        t = np.array([0.0, 10.0])
        th = np.array([1.0, 100.0])
        assert ss.interpolate_theta(t, th, -5.0) == pytest.approx(1.0)
        assert ss.interpolate_theta(t, th, 50.0) == pytest.approx(100.0)


def test_plate_scale_lookup():
    assert ss.plate_scale_for(config.INSTRUMENT_NA) == config.PLATE_SCALE_NA
    assert ss.plate_scale_for(config.INSTRUMENT_WA) == config.PLATE_SCALE_WA
    with pytest.raises(ValueError):
        ss.plate_scale_for("SOME OTHER CAMERA")


class TestDegradedPointingWindows:
    """Inside a C-kernel gap the pointing record is unrelated to reality, so we
    fall back to the mission's own aim: the frame centre (turn 6)."""

    INSIDE = datetime(1980, 10, 30, tzinfo=UTC)
    OUTSIDE = datetime(1980, 10, 20, tzinfo=UTC)

    def test_window_is_start_inclusive_end_exclusive(self):
        lo, hi = config.DEGRADED_POINTING_WINDOWS[0]
        assert ss.in_degraded_window(lo)
        assert ss.in_degraded_window(hi - timedelta(seconds=1))
        assert not ss.in_degraded_window(hi)
        assert not ss.in_degraded_window(lo - timedelta(seconds=1))

    def test_centering_mode(self):
        assert ss.centering_for(self.INSIDE) == "source"
        assert ss.centering_for(self.OUTSIDE) == "saturn"

    def test_a_contradicted_frame_gets_its_own_mode(self):
        """Distinct from 'source' because it is refused on different evidence.

        'source' is decided by time (the C-kernel's three-day hole, KI-7);
        'contradicted' is decided by this frame's own pixels (KI-16). Keeping
        them apart is what makes "why was this frame not centred on Saturn?"
        answerable from the table.
        """
        assert ss.centering_for(self.OUTSIDE, contradicted=True) == "contradicted"

    def test_the_window_wins_over_the_pixel_verdict(self):
        """Inside the window the pointing is already refused; the reason recorded
        is the one that came first and covers the whole span."""
        assert ss.centering_for(self.INSIDE, contradicted=True) == "source"

    def test_center_point_ignores_saturn_inside_the_window(self):
        half = (config.EXPORT_SOURCE_SIZE - 1) / 2.0
        assert ss.center_point(self.INSIDE, 812.0, 143.0) == (half, half)

    def test_center_point_follows_saturn_outside_the_window(self):
        assert ss.center_point(self.OUTSIDE, 812.0, 143.0) == (812.0, 143.0)

    def test_center_point_refuses_the_prediction_on_any_non_saturn_mode(self):
        """`!= "saturn"`, not a list of refusal modes -- so a future reason to
        distrust the pointing inherits the behaviour instead of needing an edit."""
        half = (config.EXPORT_SOURCE_SIZE - 1) / 2.0
        for mode in ("source", "contradicted", "something-invented-later"):
            assert ss.center_point(self.OUTSIDE, 812.0, 143.0, centering=mode) == (half, half)
        assert ss.center_point(self.OUTSIDE, 812.0, 143.0, centering="saturn") == (812.0, 143.0)

    def test_source_centred_frame_puts_the_frame_centre_on_the_canvas_centre(self):
        half = (config.EXPORT_SOURCE_SIZE - 1) / 2.0
        for zoom in (0.66, 1.0, 5.07):
            r0, c0 = ss.scaled_paste_offset(zoom, half, half, 2000)
            assert r0 + zoom * half == pytest.approx(1000, abs=0.5)
            assert c0 + zoom * half == pytest.approx(1000, abs=0.5)


class TestTiltTarget:
    """Turn 8: hold a constant tilt per leg, rather than standing the pole up."""

    INBOUND = datetime(1980, 9, 15, tzinfo=UTC)
    OUTBOUND = datetime(1980, 12, 1, tzinfo=UTC)

    def test_target_per_leg(self):
        assert ss.tilt_target_for(self.INBOUND) == config.TILT_INBOUND_TARGET_PA_DEG
        assert ss.tilt_target_for(self.OUTBOUND) == config.TILT_OUTBOUND_TARGET_PA_DEG

    def test_boundary_is_closest_approach_and_start_inclusive_of_outbound(self):
        b = config.TILT_SEGMENT_BOUNDARY
        assert ss.tilt_target_for(b - timedelta(seconds=1)) == config.TILT_INBOUND_TARGET_PA_DEG
        assert ss.tilt_target_for(b) == config.TILT_OUTBOUND_TARGET_PA_DEG

    def test_the_two_targets_differ(self):
        """Saturn is near-inverted on the way out; a single target would be wrong."""
        d = abs(config.TILT_OUTBOUND_TARGET_PA_DEG - config.TILT_INBOUND_TARGET_PA_DEG)
        assert d > 90


class TestRotationFor:
    """Stated in terms of the OUTCOME -- where the pole ends up -- rather than
    the arithmetic, so a sign error cannot pass."""

    INBOUND = datetime(1980, 9, 15, tzinfo=UTC)
    OUTBOUND = datetime(1980, 12, 1, tzinfo=UTC)

    @pytest.mark.parametrize("pole_pa", list(range(0, 360, 13)))
    def test_pole_lands_on_its_legs_target(self, pole_pa):
        for when in (self.INBOUND, self.OUTBOUND):
            rot = ss.rotation_for(when, float(pole_pa), "saturn")
            landed = (pole_pa + rot) % 360.0
            target = ss.tilt_target_for(when) % 360.0
            assert landed == pytest.approx(target, abs=1e-9), (when, pole_pa)

    def test_a_frame_already_on_target_is_not_rotated(self):
        assert ss.rotation_for(
            self.INBOUND, config.TILT_INBOUND_TARGET_PA_DEG, "saturn"
        ) == pytest.approx(0.0)

    def test_the_tilt_is_preserved_not_flattened(self):
        """Turn 7 stood the pole vertical; turn 8 must NOT."""
        rot = ss.rotation_for(self.INBOUND, 40.0, "saturn")
        assert (40.0 + rot) % 360 != pytest.approx(90.0)

    def test_never_turns_more_than_half_a_turn(self):
        assert all(
            -180 < ss.rotation_for(self.INBOUND, float(pa), "saturn") <= 180
            for pa in range(0, 360, 7)
        )

    def test_untrusted_pointing_is_not_rotated(self):
        """Roll from a broken record would turn a slow drift into noise.

        Every non-`saturn` mode qualifies: if a record is untrusted enough to
        stop centring on it, it is untrusted enough not to rotate by it.
        """
        assert ss.rotation_for(self.INBOUND, 45.0, "source") == 0.0
        assert ss.rotation_for(self.INBOUND, 45.0, "contradicted") == 0.0
        assert ss.rotation_for(self.INBOUND, 45.0, "something-invented-later") == 0.0
        assert ss.rotation_for(self.INBOUND, None, "saturn") == 0.0
        assert ss.rotation_for(self.INBOUND, 45.0, "saturn") != 0.0
