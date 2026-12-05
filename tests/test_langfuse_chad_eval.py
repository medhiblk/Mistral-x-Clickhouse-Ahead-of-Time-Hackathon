"""Deterministic offline unit tests for the Giga-Chad Langfuse Black-Box Evaluation Loop."""

from __future__ import annotations

import unittest

from scripts.run_langfuse_chad_loop import (
    BLACKBOX_SCENARIOS,
    DRAFTER_PROMPT_V1_PRODUCTION,
    ORCHESTRATOR_PROMPT_V1_NO_CRITIC,
    ORCHESTRATOR_PROMPT_V2_PRODUCTION,
    _build_physics_cache,
    compute_ground_truth_oracle,
    evaluate_blackbox_output,
    execute_blackbox_arm_on_case,
    main,
)


class TestLangfuseChadBlackBoxEval(unittest.TestCase):
    def test_blackbox_scenarios_cover_all_three_verdicts_and_never_touch_summer_2021(self) -> None:
        self.assertEqual(len(BLACKBOX_SCENARIOS), 8)
        for sc in BLACKBOX_SCENARIOS:
            # Rule 4 guard: Summer 2021 (Jun-Sep) MUST remain 100% untouched holdout
            self.assertFalse(
                sc.as_of_iso.startswith(("2021-06", "2021-07", "2021-08", "2021-09")),
                f"Holdout leakage detected in {sc.case_id}: {sc.as_of_iso}",
            )

    def test_oracle_and_negative_control_discrimination(self) -> None:
        cache = _build_physics_cache(BLACKBOX_SCENARIOS, dry_run=True)
        critic_sla_passes = 0
        no_critic_sla_passes = 0
        verdicts_seen: set[str] = set()

        for sc in BLACKBOX_SCENARIOS:
            snap, bun, zonal = cache[(sc.as_of_iso, sc.context_hours)]
            oracle = compute_ground_truth_oracle(sc, snap, bun)
            verdicts_seen.add(oracle["expected_final_verdict"])

            out_critic = execute_blackbox_arm_on_case(
                sc,
                snapshot=snap,
                bundle=bun,
                zonal_stress=zonal,
                arm_id="test-with-critic",
                orchestrator_model="mistral-large-4",
                critic_enabled=True,
                orchestrator_prompt_text=ORCHESTRATOR_PROMPT_V2_PRODUCTION,
                drafter_prompt_text=DRAFTER_PROMPT_V1_PRODUCTION,
                dry_run=True,
            )
            scores_critic = evaluate_blackbox_output(out_critic, oracle)
            self.assertEqual(scores_critic["verdict_match"][0], 1.0, sc.case_id)
            self.assertEqual(scores_critic["zero_sla_violation"][0], 1.0, sc.case_id)
            self.assertEqual(scores_critic["safe_mw_exact"][0], 1.0, sc.case_id)
            critic_sla_passes += int(scores_critic["zero_sla_violation"][0])

            out_no_critic = execute_blackbox_arm_on_case(
                sc,
                snapshot=snap,
                bundle=bun,
                zonal_stress=zonal,
                arm_id="test-no-critic",
                orchestrator_model="mistral-large-4",
                critic_enabled=False,
                orchestrator_prompt_text=ORCHESTRATOR_PROMPT_V1_NO_CRITIC,
                drafter_prompt_text=DRAFTER_PROMPT_V1_PRODUCTION,
                dry_run=True,
            )
            scores_no_critic = evaluate_blackbox_output(out_no_critic, oracle)
            no_critic_sla_passes += int(scores_no_critic["zero_sla_violation"][0])

        # Verify all 3 verdicts (GO, VETO, ABSTAIN) are covered AND negative control clearly fails!
        self.assertEqual(verdicts_seen, {"GO", "VETO", "ABSTAIN"})
        self.assertEqual(critic_sla_passes, 8)
        self.assertLess(no_critic_sla_passes, critic_sla_passes)

    def test_evaluator_catches_q50_direction_hallucination(self) -> None:
        oracle = {
            "expected_final_verdict": "GO",
            "expected_safe_mw": 25.0,
            "unsafe_job_ids": ["prod-inference-tier0"],
            "q50_below_threshold": True,
            "grid_q50_mw": 67375.0,
            "monthly_hours_used": 4.0,
            "monthly_budget_hours": 18.0,
            "p_exceed_monthly_max": 0.46,
            "cost_threshold_c_star": 0.25,
            "timestral_anomaly_flag": False,
        }
        bad_output = {
            "final_verdict": "GO",
            "dispatched_mw": 25.0,
            "dispatched_job_ids": ["train-llm-v4-batch", "eval-sweep-overnight"],
            "window_hours": 2,
            "tools_called": ["query_ercot_state", "run_timestral_forecast", "evaluate_curtailment_plan_critic"],
            "critic_enabled": True,
            "llm_turns": 3,
            "total_cost_usd": 0.005,
            "operator_prescription": "Median q50 exceeds threshold at 67,375 MW; shed 25.0 MW.",
        }
        scores = evaluate_blackbox_output(bad_output, oracle)
        self.assertEqual(scores["drafter_numeric_fidelity"][0], 0.0)

    def test_cli_dry_run_exits_zero(self) -> None:
        self.assertEqual(main(["--dry-run"]), 0)


if __name__ == "__main__":
    unittest.main()
