"""Offline deterministic tests for Langfuse code evals, 4CP seed integrity, and Timestral anomaly scoring."""

from __future__ import annotations

import unittest
from datetime import datetime

from src.clickhouse_io import OFFICIAL_ERCOT_4CP_2018_2021
from src.contracts import TIMESTRAL_QUANTILE_LEVELS, CriticVerdict, ForecastPoint
from src.langfuse_obs import compute_deterministic_evals, evaluate_missed_4cp_green_trace
from src.timestral_engine import compute_timestral_anomaly_score


class TestLangfuseCodeEvals(unittest.TestCase):
    def test_slide13_green_trace_miss_scored_zero(self) -> None:
        score, note = evaluate_missed_4cp_green_trace(
            median_peak_mw=72_400.0,
            q90_peak_mw=76_200.0,
            running_monthly_max_mw=73_800.0,
            p_exceed_monthly_max=0.41,
            cost_threshold=0.26,
            policy_triggered_curtailment=False,
        )
        self.assertEqual(score, 0.0)
        self.assertIn("GREEN-TRACE MISS", note)

    def test_tail_signal_caught_scored_one(self) -> None:
        score, note = evaluate_missed_4cp_green_trace(
            median_peak_mw=72_400.0,
            q90_peak_mw=76_200.0,
            running_monthly_max_mw=73_800.0,
            p_exceed_monthly_max=0.41,
            cost_threshold=0.26,
            policy_triggered_curtailment=True,
        )
        self.assertEqual(score, 1.0)
        self.assertIn("TAIL SIGNAL CAUGHT", note)

    def test_bundle_reflects_critic_veto_and_go(self) -> None:
        veto = CriticVerdict(
            verdict="VETO",
            constraints_pass=False,
            proposed_mw=40.0,
            safe_mw=25.0,
            safe_job_ids=("train-llm-v4-batch",),
            blocked_job_ids=("prod-inference-tier0",),
            reasons=("SLA veto",),
            expected_net_value_usd=67_000.0,
        )
        scores = compute_deterministic_evals(
            verdict=veto,
            median_peak_mw=72_400.0,
            q90_peak_mw=76_200.0,
            running_monthly_max_mw=73_800.0,
            p_exceed_monthly_max=0.41,
            cost_threshold=0.26,
            policy_triggered_curtailment=True,
            run_cost_usd=0.0125,
        )
        self.assertEqual(scores.constraints_pass, 0.0)
        self.assertEqual(scores.missed_4cp_green_trace, 1.0)
        self.assertAlmostEqual(scores.run_cost_usd, 0.0125)


class TestOfficial4CPAndTimestralAnomaly(unittest.TestCase):
    def test_official_4cp_seed_covers_four_summers_2018_to_2021(self) -> None:
        self.assertEqual(len(OFFICIAL_ERCOT_4CP_2018_2021), 16)
        years = {row[0] for row in OFFICIAL_ERCOT_4CP_2018_2021}
        months = {row[1] for row in OFFICIAL_ERCOT_4CP_2018_2021}
        self.assertEqual(years, {2018, 2019, 2020, 2021})
        self.assertEqual(months, {6, 7, 8, 9})
        # Verify Sep 1, 2020 early 14:30 CT honest-miss benchmark is present
        sep2020 = next(r for r in OFFICIAL_ERCOT_4CP_2018_2021 if r[0] == 2020 and r[1] == 9)
        self.assertEqual(sep2020[2].replace(tzinfo=None), datetime(2020, 9, 1, 14, 30))

    def test_timestral_anomaly_flags_extreme_excursion(self) -> None:
        q21 = tuple(60_000.0 + i * 500.0 for i in range(len(TIMESTRAL_QUANTILE_LEVELS)))
        pts = [
            ForecastPoint(
                run_id="r1",
                langfuse_trace_id="t1",
                forecast_origin=datetime(2021, 2, 14, 0, 0),
                target_timestamp=datetime(2021, 2, 15, h, 0),
                horizon_step=h + 1,
                series_id="ERCOT_SYSTEM",
                quantiles_21=q21,
            )
            for h in range(4)
        ]
        # Normal values inside [q01=60000, q99=70000]
        score_ok, flag_ok = compute_timestral_anomaly_score([64_000.0, 65_000.0, 66_000.0, 65_500.0], pts)
        self.assertEqual(score_ok, 0.0)
        self.assertFalse(flag_ok)

        # Forced load shedding collapse (Uri-style drop way below q01)
        score_bad, flag_bad = compute_timestral_anomaly_score([50_000.0, 48_000.0, 49_000.0, 51_000.0], pts)
        self.assertGreater(score_bad, 0.5)
        self.assertTrue(flag_bad)


if __name__ == "__main__":
    unittest.main()
