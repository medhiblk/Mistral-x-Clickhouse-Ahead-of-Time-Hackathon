"""Deterministic tests for S2 risk math and evaluation helpers (no model, no network)."""

from __future__ import annotations

import math
import unittest
from datetime import datetime, timedelta

try:
    import numpy as np
    import pandas as pd

    from src.forecast_eval import (
        DecisionTable,
        exceed_prob_vec,
        forecast_metrics,
        hour_ending_label,
        online_policy,
        pinball,
    )

    HAS_NUMPY_PANDAS = True
except ImportError:
    np = None  # type: ignore[assignment]
    pd = None  # type: ignore[assignment]
    HAS_NUMPY_PANDAS = False

from src.contracts import TIMESTRAL_QUANTILE_LEVELS, EconomicConfig, ForecastPoint
from src.risk import (
    assess_exceedance_risk,
    cdf_at,
    exceedance_probability,
    window_exceedance_bounds,
)

LEVELS = TIMESTRAL_QUANTILE_LEVELS
LINEAR_Q = tuple(60_000.0 + 10_000.0 * t for t in LEVELS)  # q(tau) = 60k + 10k * tau


class TestExceedanceMath(unittest.TestCase):
    def test_interpolation_inside_grid(self) -> None:
        self.assertAlmostEqual(exceedance_probability(LINEAR_Q, 65_000.0), 0.5, places=9)
        self.assertAlmostEqual(exceedance_probability(LINEAR_Q, 69_000.0), 0.1, places=9)
        self.assertAlmostEqual(cdf_at(LINEAR_Q, 62_500.0), 0.25, places=9)

    def test_tail_extrapolation_is_monotone_and_bounded(self) -> None:
        p_q99 = exceedance_probability(LINEAR_Q, LINEAR_Q[-1])
        p_far = exceedance_probability(LINEAR_Q, LINEAR_Q[-1] + 50.0)
        self.assertAlmostEqual(p_q99, 0.01, places=9)
        self.assertLess(p_far, p_q99)
        self.assertEqual(exceedance_probability(LINEAR_Q, 1e9), 0.0)
        self.assertEqual(exceedance_probability(LINEAR_Q, 0.0), 1.0)

    def test_quantile_crossing_is_repaired(self) -> None:
        crossed = list(LINEAR_Q)
        crossed[12], crossed[13] = crossed[13], crossed[12]
        p = exceedance_probability(crossed, 65_500.0)
        self.assertTrue(0.0 <= p <= 1.0)

    @unittest.skipUnless(HAS_NUMPY_PANDAS, "numpy/pandas not installed in minimal stdlib CI")
    def test_vectorised_matches_scalar(self) -> None:
        thr = np.array([55_000.0, 61_234.0, 65_000.0, 69_950.0, 80_000.0])
        qq = np.tile(np.array(LINEAR_Q), (len(thr), 1))
        vec = exceed_prob_vec(qq, thr)
        for t, v in zip(thr, vec):
            self.assertAlmostEqual(v, exceedance_probability(LINEAR_Q, float(t)), places=9)

    def test_window_bounds_ordering(self) -> None:
        b = window_exceedance_bounds([0.2, 0.3, 0.1])
        self.assertAlmostEqual(b["lower_comonotone"], 0.3)
        self.assertAlmostEqual(b["upper_independent"], round(1 - 0.8 * 0.7 * 0.9, 4))
        self.assertAlmostEqual(b["upper_boole"], 0.6)
        self.assertLessEqual(b["lower_comonotone"], b["upper_independent"])
        self.assertLessEqual(b["upper_independent"], b["upper_boole"])


class TestRiskAssessmentHandoff(unittest.TestCase):
    def test_structured_output_for_decision_layer(self) -> None:
        origin = datetime(2020, 8, 13, 6)
        pts = [
            ForecastPoint(
                run_id="r", langfuse_trace_id="", forecast_origin=origin,
                target_timestamp=origin + timedelta(hours=s), horizon_step=s, series_id="ERCOT_SYSTEM",
                quantiles_21=tuple(v + (3_000.0 if s == 11 else 0.0) for v in LINEAR_Q),
            )
            for s in range(1, 49)
        ]
        ra = assess_exceedance_risk(pts, 68_000.0, config=EconomicConfig()).to_dict()
        self.assertEqual(len(ra["hourly"]), 48)
        self.assertEqual(ra["peak_hour_q90"], (origin + timedelta(hours=11)).isoformat())
        self.assertEqual(ra["top_risk_hours"][0], ra["peak_hour_q90"])
        self.assertGreaterEqual(ra["window_48h"]["upper_independent"], ra["window_48h"]["lower_comonotone"])
        self.assertTrue(ra["caveats"])

    def test_rejects_invalid_threshold_and_empty_forecast(self) -> None:
        with self.assertRaises(ValueError):
            assess_exceedance_risk([], 60_000.0)
        pt = ForecastPoint("r", "", datetime(2020, 1, 1), datetime(2020, 1, 1, 1), 1, "S", LINEAR_Q)
        with self.assertRaises(ValueError):
            assess_exceedance_risk([pt], float("nan"))


@unittest.skipUnless(HAS_NUMPY_PANDAS, "numpy/pandas not installed in minimal stdlib CI")
class TestEvaluationHelpers(unittest.TestCase):
    def test_hour_ending_mapping_of_official_intervals(self) -> None:
        self.assertEqual(hour_ending_label(datetime(2020, 8, 13, 16, 45)), pd.Timestamp("2020-08-13 17:00"))
        self.assertEqual(hour_ending_label(datetime(2020, 7, 13, 17, 0)), pd.Timestamp("2020-07-13 17:00"))
        self.assertEqual(hour_ending_label(datetime(2020, 9, 1, 14, 30)), pd.Timestamp("2020-09-01 15:00"))

    def test_pinball_and_metrics_perfect_forecast(self) -> None:
        self.assertEqual(float(pinball(np.array([10.0]), np.array([8.0]), 0.9)[0]), 1.8)
        self.assertAlmostEqual(float(pinball(np.array([10.0]), np.array([12.0]), 0.9)[0]), 0.2)
        actual = np.full((2, 3), 65_000.0)
        q = np.tile(np.array(LINEAR_Q), (2, 3, 1))
        m = forecast_metrics(q, actual, actual + 1_000.0)
        self.assertEqual(m["timestral_q50_mae_mw"], 0.0)
        self.assertEqual(m["seasonal_j7_mae_mw"], 1_000.0)
        self.assertEqual(m["coverage_q10_q90_nominal_0.80"], 1.0)

    def test_online_policy_respects_cap_and_counts_hit(self) -> None:
        rows = []
        peak = pd.Timestamp("2020-08-13 17:00")
        for d in range(4, 14):
            origin = pd.Timestamp(2020, 8, d, 6)
            for s in range(1, 25):
                t = origin + pd.Timedelta(hours=s)
                rows.append({
                    "lead": "intraday", "origin": origin, "target": t, "year": 2020, "month": 8,
                    "threshold_mw": 70_000.0, "actual_mw": 71_000.0 if t == peak else 60_000.0,
                    "j7_mw": 60_000.0, "q50": 69_000.0, "q90": 72_000.0,
                    "p_exceed": 0.9 if t == peak else 0.4,
                })
        dt = DecisionTable(pd.DataFrame(rows))
        cfg = EconomicConfig(monthly_curtailment_hour_budget=6)
        r = online_policy(dt, {(2020, 8): peak}, "intraday", "timestral_risk", cfg, 0.3, max_hours_per_day=1)
        self.assertLessEqual(r["curtailed_hours"], 6)
        self.assertEqual(r["official_4cp_hits"], 0)  # cap exhausted on Aug 4-9, before the Aug 13 peak
        cfg12 = EconomicConfig(monthly_curtailment_hour_budget=24)
        r2 = online_policy(dt, {(2020, 8): peak}, "intraday", "timestral_risk", cfg12, 0.3, max_hours_per_day=1)
        self.assertEqual(r2["official_4cp_hits"], 1)
        self.assertEqual(r2["false_alert_hours"], r2["curtailed_hours"] - 1)
        j7 = online_policy(dt, {(2020, 8): peak}, "intraday", "seasonal_j7", cfg12, 0.3)
        self.assertEqual(j7["curtailed_hours"], 0)
        self.assertTrue(math.isclose(j7["simulated_net_usd"], 0.0))


if __name__ == "__main__":
    unittest.main()


@unittest.skipUnless(HAS_NUMPY_PANDAS, "numpy/pandas not installed in minimal stdlib CI")
class TestImprovementHelpers(unittest.TestCase):
    def test_level_shifts_recalibrate_a_biased_forecast(self) -> None:
        from src.forecast_eval import apply_level_shifts, fit_level_shifts

        rng = np.random.default_rng(0)
        n = 4000
        actual = rng.normal(0.0, 1.0, size=(n, 1))
        # Forecast quantiles of N(-0.5, 0.5): biased low and too narrow
        from statistics import NormalDist

        nd = NormalDist(-0.5, 0.5)
        q = np.tile(np.array([nd.inv_cdf(t) for t in LEVELS]), (n, 1, 1))
        groups = np.zeros((n, 1), dtype=np.int64)
        sh = fit_level_shifts(q, actual, groups, n_groups=1)
        qc = apply_level_shifts(q, groups, sh)
        for k in (2, 10, 18):  # q10, q50, q90
            self.assertAlmostEqual(float(np.mean(actual[:, 0] <= qc[:, 0, k])), LEVELS[k], delta=0.02)
        self.assertTrue(np.all(np.diff(qc, axis=-1) >= 0))

    def test_expanding_recalibration_uses_only_prior_years(self) -> None:
        from src.forecast_eval import expanding_year_recalibration

        origins = [pd.Timestamp(2016, 7, d, 6) for d in range(1, 30)] + [
            pd.Timestamp(2017, 7, d, 6) for d in range(1, 30)
        ]
        q = np.tile(np.array(LINEAR_Q), (len(origins), 2, 1))
        actual = np.full((len(origins), 2), 65_000.0)
        actual[29:] = 1e9  # 2017 actuals must never influence the 2017 calibration
        out, used = expanding_year_recalibration(q, actual, origins, first_fit_year=2016)
        self.assertTrue(np.allclose(out[:29], q[:29]))  # 2016: no prior summer -> unchanged
        self.assertIn(2017, used)
        self.assertLess(float(out[29:].max()), 1e6)

    def test_brier_score(self) -> None:
        from src.forecast_eval import brier_and_logloss

        r = brier_and_logloss(np.array([1.0, 0.0, 0.5]), np.array([1.0, 0.0, 1.0]))
        self.assertAlmostEqual(r["brier"], round(((1e-4) ** 2 * 2 + 0.25) / 3, 5), places=4)
        self.assertEqual(r["n"], 3)


class TestRecalibrateHandoff(unittest.TestCase):
    def test_recalibrate_points_uses_group_shifts_and_stays_monotone(self) -> None:
        from src.risk import load_latest_level_shifts, recalibrate_points

        origin = datetime(2020, 8, 13, 6)
        pts = [
            ForecastPoint("r", "", origin, origin + timedelta(hours=s), s, "ERCOT_SYSTEM", LINEAR_Q)
            for s in (1, 11, 30, 35)
        ]
        shifts = [[float(g)] * len(LEVELS) for g in range(4)]
        out = recalibrate_points(pts, shifts)
        self.assertAlmostEqual(out[0].q50 - pts[0].q50, 0.0)  # 07:00, step 1 -> group 0
        self.assertAlmostEqual(out[1].q50 - pts[1].q50, 1.0)  # 17:00, step 11 -> group 1
        self.assertAlmostEqual(out[2].q50 - pts[2].q50, 2.0)  # 12:00 next day, step 30 -> group 2
        self.assertAlmostEqual(out[3].q50 - pts[3].q50, 3.0)  # 17:00 next day, step 35 -> group 3
        shipped = load_latest_level_shifts()
        self.assertEqual((len(shipped), len(shipped[0])), (4, len(LEVELS)))
