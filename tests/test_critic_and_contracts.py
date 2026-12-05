"""Deterministic unit tests for shared contracts and the 100%-code Critic VETO.

Compatible with both `python3 -m unittest` (zero deps) and `pytest`.
"""

from __future__ import annotations

import unittest
from datetime import datetime

from src.contracts import (
    TIMESTRAL_QUANTILE_LEVELS,
    CurtailmentPlan,
    EconomicConfig,
    ForecastPoint,
    exceedance_probability_from_quantiles,
)
from src.critic import DEFAULT_SANDBOX_JOBS, evaluate_plan


class TestContractsAndMath(unittest.TestCase):
    def test_economic_config_verified_orders_of_magnitude(self) -> None:
        cfg = EconomicConfig()
        # 40 MW * ($70k / 4 peaks) = $700,000 per single summer peak
        self.assertAlmostEqual(cfg.exposure_per_peak_usd, 700_000.0)
        # 3h * $250/MWh = $750/MW vs $17,500/MW per peak => c* ~= 4.29%
        c_star = cfg.critical_probability_threshold(window_hours=3.0)
        self.assertAlmostEqual(c_star, 750.0 / 17_500.0, places=5)

    def test_exceedance_probability_interpolates_21_quantiles(self) -> None:
        # Linear quantiles from 60,000 MW (q01) to 80,000 MW (q99)
        qs = [60_000.0 + i * 1_000.0 for i in range(len(TIMESTRAL_QUANTILE_LEVELS))]
        # At index 10 (q50 = 70,000 MW), P(X > 70,000) == 0.50
        self.assertAlmostEqual(exceedance_probability_from_quantiles(qs, 70_000.0), 0.50, places=4)
        # At index 18 (q90 = 78,000 MW), P(X > 78,000) == 0.10
        self.assertAlmostEqual(exceedance_probability_from_quantiles(qs, 78_000.0), 0.10, places=4)

    def test_forecast_point_requires_exactly_21_quantiles(self) -> None:
        with self.assertRaises(ValueError):
            ForecastPoint(
                run_id="r1",
                langfuse_trace_id="t1",
                forecast_origin=datetime(2020, 8, 12, 6, 0),
                target_timestamp=datetime(2020, 8, 13, 16, 0),
                horizon_step=34,
                series_id="ERCOT_SYSTEM",
                quantiles_21=(70_000.0,) * 9,  # TimesFM 9q must be rejected!
            )


class TestDeterministicCriticVeto(unittest.TestCase):
    def _base_plan(self, job_ids: tuple[str, ...], **overrides: object) -> CurtailmentPlan:
        kwargs: dict[str, object] = {
            "run_id": "run-demo-001",
            "langfuse_trace_id": "trace-demo-001",
            "as_of_timestamp": datetime(2020, 8, 12, 6, 0),
            "window_start": datetime(2020, 8, 13, 15, 0),
            "window_end": datetime(2020, 8, 13, 18, 0),
            "target_job_ids": job_ids,
            "p_exceed_monthly_max": 0.41,
            "cost_threshold": 0.26,
            "monthly_hours_already_used": 3.0,
            "data_freshness_lag_hours": 0.5,
            "zones_present": 8,
            "timestral_anomaly_flag": False,
        }
        kwargs.update(overrides)
        return CurtailmentPlan(**kwargs)  # type: ignore[arg-type]

    def test_first_draft_vetoed_when_sla_or_stale_checkpoint_included(self) -> None:
        # Live demo scenario (Slides 13 & 17): HTTP 200 draft includes SLA-critical + stale jobs
        plan = self._base_plan(
            (
                "train-llm-v4-batch",
                "eval-sweep-overnight",
                "prod-inference-tier0",
                "pretrain-uncheckpointed",
            )
        )
        verdict = evaluate_plan(plan, jobs=DEFAULT_SANDBOX_JOBS)
        self.assertEqual(verdict.verdict, "VETO")
        self.assertFalse(verdict.constraints_pass)
        self.assertEqual(verdict.safe_job_ids, ("train-llm-v4-batch", "eval-sweep-overnight"))
        self.assertEqual(
            verdict.blocked_job_ids,
            ("prod-inference-tier0", "pretrain-uncheckpointed"),
        )
        self.assertAlmostEqual(verdict.safe_mw, 25.0)
        self.assertGreater(verdict.expected_net_value_usd, 0.0)

    def test_revised_safe_plan_passes_for_hitl_approval(self) -> None:
        plan = self._base_plan(("train-llm-v4-batch", "eval-sweep-overnight"))
        verdict = evaluate_plan(plan, jobs=DEFAULT_SANDBOX_JOBS)
        self.assertEqual(verdict.verdict, "GO")
        self.assertTrue(verdict.constraints_pass)
        self.assertEqual(verdict.blocked_job_ids, ())
        self.assertAlmostEqual(verdict.safe_mw, 25.0)
        self.assertGreater(verdict.expected_net_value_usd, 0.0)

    def test_abstains_on_timestral_anomaly_or_missing_zones(self) -> None:
        plan = self._base_plan(("train-llm-v4-batch",), timestral_anomaly_flag=True)
        verdict = evaluate_plan(plan)
        self.assertEqual(verdict.verdict, "ABSTAIN")
        self.assertFalse(verdict.constraints_pass)

        plan_incomplete = self._base_plan(("train-llm-v4-batch",), zones_present=7)
        verdict_inc = evaluate_plan(plan_incomplete)
        self.assertEqual(verdict_inc.verdict, "ABSTAIN")
        self.assertFalse(verdict_inc.constraints_pass)

    def test_vetoes_when_monthly_budget_exceeded(self) -> None:
        plan = self._base_plan(("train-llm-v4-batch",), monthly_hours_already_used=17.0)
        verdict = evaluate_plan(plan)
        self.assertEqual(verdict.verdict, "VETO")
        self.assertFalse(verdict.constraints_pass)

    def test_vetoes_duplicate_job_ids_without_double_counting_mw(self) -> None:
        # Regression test (Astra audit): duplicating an 18 MW job must NOT yield GO / 36 MW!
        plan = self._base_plan(("train-llm-v4-batch", "train-llm-v4-batch"))
        verdict = evaluate_plan(plan, jobs=DEFAULT_SANDBOX_JOBS)
        self.assertEqual(verdict.verdict, "VETO")
        self.assertFalse(verdict.constraints_pass)
        self.assertAlmostEqual(verdict.safe_mw, 18.0)
        self.assertEqual(verdict.safe_job_ids, ("train-llm-v4-batch",))
        self.assertEqual(verdict.blocked_job_ids, ("train-llm-v4-batch",))
        self.assertTrue(any("duplicate" in r.lower() for r in verdict.reasons))


if __name__ == "__main__":
    unittest.main()
