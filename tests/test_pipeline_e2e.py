"""End-to-end deterministic tests for the full 5-agent ERCOT 4CP pipeline,
Timestral 21q enforcement, equal-budget backtest, and holdout CLI.
"""

from __future__ import annotations

import io
import json
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timedelta

from src.agents import run_ercot_4cp_pipeline
from src.api import (
    SCENARIO_PRESETS,
    execute_run_payload,
    execute_timestral_udf_get_rows,
    execute_timestral_udf_payload,
    get_backtest_payload,
    get_moonshot_payload,
    get_ood_2024_payload,
    get_timestral_ablation_payload,
    get_weather_ablation_payload,
    record_hitl_payload,
)
from src.backtest import compare_policies_equal_budget
from src.clickhouse_client import InMemoryERCOTStore, load_official_4cp_peaks
from src.contracts import (
    TIMESTRAL_QUANTILE_LEVELS,
    EconomicConfig,
    ForecastPoint,
    apply_conformal_calibration,
)
from src.forecast import _extract_21_quantiles_from_udf_step
from src.run_holdout import main as run_holdout_main


class TestEndToEndPipeline(unittest.TestCase):
    def test_official_4cp_csv_contains_verified_2018_to_2021_peaks(self) -> None:
        peaks = load_official_4cp_peaks()
        self.assertEqual(len(peaks), 16)
        sept_2020 = next(p for p in peaks if p.year == 2020 and p.month == 9)
        self.assertEqual(sept_2020.interval_end_ct, datetime(2020, 9, 1, 14, 30))
        self.assertAlmostEqual(sept_2020.official_mw, 64_829.0)

    def test_udf_parser_rejects_default_timesfm_9_quantiles(self) -> None:
        timesfm_9q_tuple = (70_000.0, 68_000.0, 72_000.0, [68_000.0 + i * 500 for i in range(9)])
        with self.assertRaisesRegex(RuntimeError, "TimesFM"):
            _extract_21_quantiles_from_udf_step(timesfm_9q_tuple)

        timestral_21q_tuple = (70_000.0, 66_000.0, 74_000.0, [65_000.0 + i * 500 for i in range(21)])
        parsed = _extract_21_quantiles_from_udf_step(timestral_21q_tuple)
        self.assertEqual(len(parsed), 21)

    def test_full_5_agent_pipeline_veto_revision_and_evals(self) -> None:
        store = InMemoryERCOTStore()
        result = run_ercot_4cp_pipeline(
            as_of_timestamp=datetime(2020, 8, 12, 6, 0),
            store=store,
            horizon=48,
            use_live_llm=False,
            use_live_sql_forecast=False,
            enable_remote_langfuse=False,
            human_decision="APPROVED",
            persist_local_trace=False,
        )
        # Rule 2: 48 forecast steps + 2 agent records persisted in ClickHouse store
        self.assertEqual(len(store.forecasts), 48)
        self.assertEqual(len(store.agent_outputs), 2)

        # Slides 13 & 17: initial draft MUST be VETOED (constraints_pass=False), revised passes
        self.assertEqual(result.initial_verdict.verdict, "VETO")
        self.assertFalse(result.initial_verdict.constraints_pass)
        self.assertIn("prod-inference-tier0", result.initial_verdict.blocked_job_ids)
        self.assertIn("pretrain-uncheckpointed", result.initial_verdict.blocked_job_ids)

        self.assertEqual(result.final_verdict.verdict, "GO")
        self.assertTrue(result.final_verdict.constraints_pass)
        self.assertAlmostEqual(result.final_verdict.safe_mw, 25.0)

        # Langfuse deterministic code evaluators logged (Slide 13 + Slide 17 + HITL)
        score_map = {s["name"]: s["value"] for s in result.scores}
        self.assertEqual(score_map["constraints_pass_initial_draft"], 0.0)
        self.assertEqual(score_map["constraints_pass_revised_plan"], 1.0)
        self.assertEqual(score_map["missed_4cp_green_trace"], 0.0)
        self.assertEqual(score_map["hitl_operator_approval"], 1.0)

    def test_equal_budget_backtest_shows_tail_quantiles_catch_missed_median_peak(self) -> None:
        peaks = load_official_4cp_peaks()
        aug_2020 = next(p for p in peaks if p.year == 2020 and p.month == 8)
        origin = datetime(2020, 8, 13, 6, 0)
        peak_hour = datetime(2020, 8, 13, 16, 0)  # covers 16:45 interval end

        # Build 21 quantiles where q50 (72,500) < running_max (73,000) < q90 (75,000)
        qs = tuple(67_500.0 + i * 416.67 for i in range(len(TIMESTRAL_QUANTILE_LEVELS)))
        fp_peak = ForecastPoint(
            run_id="bt-1",
            langfuse_trace_id="tr-1",
            forecast_origin=origin,
            target_timestamp=peak_hour,
            horizon_step=10,
            series_id="ERCOT_SYSTEM",
            quantiles_21=qs,
        )
        # Non-peak calm hour
        calm_hour = datetime(2020, 8, 13, 10, 0)
        qs_calm = tuple(52_000.0 + i * 200.0 for i in range(len(TIMESTRAL_QUANTILE_LEVELS)))
        fp_calm = ForecastPoint(
            run_id="bt-1",
            langfuse_trace_id="tr-1",
            forecast_origin=origin,
            target_timestamp=calm_hour,
            horizon_step=4,
            series_id="ERCOT_SYSTEM",
            quantiles_21=qs_calm,
        )

        summaries = compare_policies_equal_budget(
            forecasts=[fp_calm, fp_peak],
            running_max_by_origin={origin: 73_000.0},
            seasonal_j7_by_ts={peak_hour: 71_000.0, calm_hour: 55_000.0},
            official_peaks=(aug_2020,),
            actuals_by_ts={peak_hour: 74_235.0, calm_hour: 54_000.0},
            config=EconomicConfig(),
        )
        by_name = {s.policy_name: s for s in summaries}
        # Median & J-7 miss the tail peak (0 hits); q90 and c* catch it (1 hit, positive net $)
        self.assertEqual(by_name["seasonal_j7"].official_4cp_hits, 0)
        self.assertEqual(by_name["timestral_q50"].official_4cp_hits, 0)
        self.assertEqual(by_name["timestral_q90"].official_4cp_hits, 1)
        self.assertEqual(by_name["timestral_c_star"].official_4cp_hits, 1)
        self.assertGreater(by_name["timestral_c_star"].net_value_usd, 600_000.0)

    def test_holdout_cli_dry_run_outputs_valid_json(self) -> None:
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = run_holdout_main(
                ["--as-of", "2020-08-12T06:00:00", "--horizon", "24", "--dry-run", "--approve", "APPROVED"]
            )
        self.assertEqual(code, 0)
        payload = json.loads(buf.getvalue())
        self.assertEqual(payload["initial_critic"]["verdict"], "VETO")
        self.assertEqual(payload["final_critic"]["verdict"], "GO")
        self.assertEqual(payload["human_decision"], "APPROVED")
        # Ensure timestamp delta check works cleanly
        self.assertIsInstance(datetime.fromisoformat(payload["peak_forecast"]["target_timestamp"]) - timedelta(hours=1), datetime)

    def test_api_dry_run_hitl_and_backtest_payloads(self) -> None:
        bt = get_backtest_payload()
        self.assertIn("backtest_2018_2020", bt)
        self.assertEqual(len(bt["sandbox_jobs"]), 4)
        self.assertTrue(all(j["is_synthetic"] for j in bt["sandbox_jobs"]))

        run_out = execute_run_payload(
            {
                "as_of": "2020-08-12T06:00:00",
                "horizon": 24,
                "window_hours": 2,
                "monthly_hours_used": 4,
                "dry_run": True,
            }
        )
        self.assertEqual(run_out["initial_critic"]["verdict"], "VETO")
        self.assertEqual(run_out["final_critic"]["verdict"], "GO")
        self.assertEqual(len(run_out["forecast_series"]), 24)
        self.assertAlmostEqual(run_out["final_critic"]["safe_mw"], 25.0)
        # TOP ADD #1: Joint 8-zone Texas choropleth stress cards present
        self.assertEqual(len(run_out["zone_forecasts"]), 8)
        self.assertIn("stress_level", run_out["zone_forecasts"][0])
        # TOP ADD #2: Isolated NASA POWER ASOF JOIN 3-arm weather ablation exposed
        wa = get_weather_ablation_payload()
        self.assertIn("arms", wa)
        self.assertEqual(len(wa["arms"]), 3)

        hitl_out = record_hitl_payload(
            {
                "run_id": run_out["run_id"],
                "langfuse_trace_id": run_out["langfuse_trace_id"],
                "decision": "APPROVED",
                "safe_mw": 25.0,
                "dry_run": True,
            }
        )
        self.assertEqual(hitl_out["status"], "recorded")
        self.assertEqual(hitl_out["decision"], "APPROVED")
        self.assertEqual(hitl_out["critic_verdict"], "GO")
        self.assertTrue(hitl_out["constraints_pass"])
        self.assertEqual(hitl_out["annotation_score"], 1.0)

        # Safety invariant: omitting `decision` MUST NOT default to APPROVED
        with self.assertRaises(ValueError):
            record_hitl_payload({"run_id": run_out["run_id"], "dry_run": True})

        # Safety invariant: approving an unverified or VETOED run MUST be blocked
        with self.assertRaises(PermissionError):
            record_hitl_payload(
                {
                    "run_id": "unverified-vetoed-run",
                    "langfuse_trace_id": "tr-veto",
                    "decision": "APPROVED",
                    "dry_run": True,
                }
            )

    def test_12cp_regulatory_parameterization_puct_58000(self) -> None:
        cfg_4cp = EconomicConfig(peaks_per_year=4)
        cfg_12cp = EconomicConfig(peaks_per_year=12)
        # Moving 4CP -> 12CP divides each monthly peak value by 3 without changing architecture
        self.assertAlmostEqual(cfg_4cp.peak_value_usd(40.0) / 3.0, cfg_12cp.peak_value_usd(40.0))
        self.assertGreater(
            cfg_12cp.critical_probability_threshold(2.0), cfg_4cp.critical_probability_threshold(2.0)
        )
        # Verify CO2 marginal gas-peaker avoidance math
        self.assertAlmostEqual(cfg_4cp.avoided_peaker_tco2(25.0, 2.0), 24.0)

    def test_online_cqr_conformal_calibration_preserves_q50_and_monotonicity(self) -> None:
        raw_q21 = tuple(60_000.0 + i * 500.0 for i in range(len(TIMESTRAL_QUANTILE_LEVELS)))
        cal_q21 = apply_conformal_calibration(raw_q21, delta_80_mw=500.0, delta_90_mw=650.0)
        self.assertEqual(len(cal_q21), 21)
        # Median q50 (index 10) is strictly preserved
        self.assertAlmostEqual(cal_q21[10], raw_q21[10])
        # Outer quantiles widen symmetrically by delta_80 (q10 idx 2, q90 idx 18) and delta_90 (q05 idx 1, q95 idx 19)
        self.assertAlmostEqual(cal_q21[2], raw_q21[2] - 500.0)
        self.assertAlmostEqual(cal_q21[18], raw_q21[18] + 500.0)
        self.assertAlmostEqual(cal_q21[1], raw_q21[1] - 650.0)
        self.assertAlmostEqual(cal_q21[19], raw_q21[19] + 650.0)
        # Monotonic non-decreasing guaranteed
        self.assertTrue(all(cal_q21[i] <= cal_q21[i + 1] for i in range(len(cal_q21) - 1)))

        # Negative conformal margin MUST still preserve exact q50 (index 10) and monotonicity
        neg_q21 = apply_conformal_calibration(raw_q21, delta_80_mw=-2_000.0, delta_90_mw=-2_500.0)
        self.assertAlmostEqual(neg_q21[10], raw_q21[10])
        self.assertTrue(all(neg_q21[i] <= neg_q21[i + 1] for i in range(len(neg_q21) - 1)))

        # Verify API exposes 2024 OOD stress test & CQR dry-run cleanly (separate _CQR series_id)
        ood = get_ood_2024_payload()
        self.assertIn("calibration_cqr", ood)
        cqr_run = execute_run_payload(
            {"as_of": "2020-08-12T06:00:00", "horizon": 24, "apply_cqr_conformal": True, "dry_run": True}
        )
        self.assertTrue(cqr_run["cqr_applied"])
        self.assertGreater(cqr_run["avoided_peaker_tco2"], 0.0)

    def test_exhausted_budget_veto_blocks_pipeline_approval_and_zeroes_co2(self) -> None:
        # Exact regression test for adversarial repro: Critic VETO CANNOT record APPROVED or CO2 savings!
        res = run_ercot_4cp_pipeline(
            as_of_timestamp=datetime(2020, 8, 12, 6, 0),
            store=InMemoryERCOTStore(),
            monthly_hours_used=18.0,
            human_decision="APPROVED",
            use_live_llm=False,
            use_live_sql_forecast=False,
            enable_remote_langfuse=False,
            persist_local_trace=False,
        )
        self.assertEqual(res.final_verdict.verdict, "VETO")
        self.assertFalse(res.final_verdict.constraints_pass)
        self.assertEqual(res.human_decision, "REJECTED")
        self.assertEqual(res.avoided_peaker_tco2, 0.0)

        # Explicit human REJECTED on a GO plan MUST also report 0.0 avoided CO2
        rej = run_ercot_4cp_pipeline(
            as_of_timestamp=datetime(2020, 8, 12, 6, 0),
            store=InMemoryERCOTStore(),
            human_decision="REJECTED",
            use_live_llm=False,
            use_live_sql_forecast=False,
            enable_remote_langfuse=False,
            persist_local_trace=False,
        )
        self.assertEqual(rej.final_verdict.verdict, "GO")
        self.assertEqual(rej.avoided_peaker_tco2, 0.0)

        # Operator REDUCED (50% shed) MUST halve avoided CO2 cleanly (24.0 -> 12.0 tCO2)
        red = run_ercot_4cp_pipeline(
            as_of_timestamp=datetime(2020, 8, 12, 6, 0),
            store=InMemoryERCOTStore(),
            human_decision="REDUCED",
            use_live_llm=False,
            use_live_sql_forecast=False,
            enable_remote_langfuse=False,
            persist_local_trace=False,
        )
        self.assertEqual(red.final_verdict.verdict, "GO")
        self.assertAlmostEqual(red.avoided_peaker_tco2, 12.0)

        # Configuring flexible_mw=1.0 MW MUST VETO a 25.0 MW dispatch
        tiny_cap = run_ercot_4cp_pipeline(
            as_of_timestamp=datetime(2020, 8, 12, 6, 0),
            store=InMemoryERCOTStore(),
            config=EconomicConfig(flexible_mw=1.0),
            use_live_llm=False,
            use_live_sql_forecast=False,
            enable_remote_langfuse=False,
            persist_local_trace=False,
        )
        self.assertEqual(tiny_cap.final_verdict.verdict, "VETO")
        self.assertFalse(tiny_cap.final_verdict.constraints_pass)
        self.assertEqual(tiny_cap.avoided_peaker_tco2, 0.0)

    def test_all_three_critic_verdicts_exposed_in_presets_and_api(self) -> None:
        # Verify API exposes all 3 Critic verdict presets (VETO->GO, NO-ACTION, ABSTAIN)
        categories = {p.get("category") for p in SCENARIO_PRESETS}
        self.assertIn("slide13_win", categories)
        self.assertIn("critic_no_action", categories)
        self.assertIn("critic_abstain", categories)
        # Verify /api/timestral-ablation route handler returns valid dict
        ta = get_timestral_ablation_payload()
        self.assertIsInstance(ta, dict)

        # Deterministic ABSTAIN check via InMemoryERCOTStore with incomplete zones (7 < 8)
        from dataclasses import replace as dc_replace

        class _DegradedZoneStore(InMemoryERCOTStore):
            def query_ercot_state(
                self,
                as_of_timestamp: datetime,
                history_hours: int = 720,
                series_id: str = "ERCOT_SYSTEM",
            ):
                snap = super().query_ercot_state(
                    as_of_timestamp, history_hours=history_hours, series_id=series_id
                )
                return dc_replace(snap, zones_present=7)

        abstain_res = run_ercot_4cp_pipeline(
            as_of_timestamp=datetime(2020, 8, 12, 6, 0),
            store=_DegradedZoneStore(),
            human_decision="APPROVED",
            use_live_llm=False,
            use_live_sql_forecast=False,
            enable_remote_langfuse=False,
            persist_local_trace=False,
        )
        self.assertEqual(abstain_res.final_verdict.verdict, "ABSTAIN")
        self.assertFalse(abstain_res.final_verdict.constraints_pass)
        self.assertEqual(abstain_res.human_decision, "REJECTED")
        self.assertEqual(abstain_res.avoided_peaker_tco2, 0.0)

        # Verify ClickHouse url() SQL UDF HTTP bridge & CO2 pending semantics
        udf_out = execute_timestral_udf_payload(
            {
                "series_id": "ERCOT_SYSTEM",
                "forecast_origin": "2020-06-08T06:00:00",
                "horizon": 6,
                "history": [50_000.0 + i * 100.0 for i in range(48)],
                "dry_run": True,
            }
        )
        self.assertEqual(len(udf_out["rows"]), 6)
        self.assertEqual(len(udf_out["rows"][0]["quantiles_21"]), 21)

        # Verify ClickHouse url() GET JSONEachRow rows handler
        udf_get_rows = execute_timestral_udf_get_rows(
            {
                "series_id": ["ERCOT_SYSTEM"],
                "as_of": ["2020-08-12T06:00:00"],
                "horizon": ["4"],
                "dry_run": ["1"],
            }
        )
        self.assertEqual(len(udf_get_rows), 4)
        self.assertEqual(len(udf_get_rows[0]["quantiles_21"]), 21)
        self.assertIn("latency_ms", udf_get_rows[0])
        self.assertIn("backend", udf_get_rows[0])

        # Verify /api/moonshot route handler & run_holdout --context-hours 2880 --cqr CLI
        self.assertIsInstance(get_moonshot_payload(), dict)
        buf2 = io.StringIO()
        with redirect_stdout(buf2):
            rc2 = run_holdout_main(
                [
                    "--as-of",
                    "2020-08-12T06:00:00",
                    "--horizon",
                    "24",
                    "--context-hours",
                    "2880",
                    "--cqr",
                    "--dry-run",
                ]
            )
        self.assertEqual(rc2, 0)
        ho2 = json.loads(buf2.getvalue())
        self.assertEqual(ho2["context_hours"], 2880)
        self.assertTrue(ho2["cqr_applied"])

        run_ctx = execute_run_payload(
            {
                "as_of": "2020-08-12T06:00:00",
                "horizon": 24,
                "context_hours": 2880,
                "dry_run": True,
            }
        )
        self.assertEqual(run_ctx["context_hours"], 2880)
        self.assertEqual(run_ctx["co2_status"], "projected_pending_hitl")
        self.assertAlmostEqual(run_ctx["projected_peaker_tco2"], run_ctx["avoided_peaker_tco2"])


if __name__ == "__main__":
    unittest.main()
