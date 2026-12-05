"""Langfuse v5 observability + 100% deterministic code evaluators (Zero LLM-as-a-Judge).

Implements the 3 rubric-critical code evaluators from COUPE_LES_GPU.md §7:
1. `missed_4cp_green_trace` (Slide 13): flags HTTP 200 median policies that miss upper-tail peaks.
2. `constraints_pass` (Slide 17): deterministic Critic pass/fail score (0 on VETO/ABSTAIN, 1 on GO).
3. `net_value_usd` & `run_cost_usd`: business value & per-run cost tracking.
Plus HITL human `ANNOTATION` scoring and public trace sharing for judges.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any

from src.contracts import CriticVerdict, HitlDecision


@dataclass(frozen=True)
class DeterministicEvalScores:
    missed_4cp_green_trace: float  # 1.0 = no silent median miss; 0.0 = green trace missed 4CP signal
    constraints_pass: float        # 1.0 = Critic GO; 0.0 = Critic VETO / ABSTAIN
    expected_net_value_usd: float
    run_cost_usd: float
    comment: str


def evaluate_missed_4cp_green_trace(
    *,
    median_peak_mw: float,
    q90_peak_mw: float,
    running_monthly_max_mw: float,
    p_exceed_monthly_max: float,
    cost_threshold: float,
    policy_triggered_curtailment: bool,
) -> tuple[float, str]:
    """Slide 13 evaluator: detect '200 OK, green metrics, wrong decision' under median forecasting.

    Scores 0.0 if the run did NOT trigger curtailment even though Timestral's upper tail
    (p_exceed >= c* or q90 > running_max) clearly signaled 4CP peak risk while q50 stayed below.
    """
    tail_signals_risk = (
        p_exceed_monthly_max >= cost_threshold
        and q90_peak_mw > running_monthly_max_mw
    )
    median_missed = median_peak_mw <= running_monthly_max_mw

    if tail_signals_risk and not policy_triggered_curtailment:
        reason = (
            f"GREEN-TRACE MISS (Slide 13): q50={median_peak_mw:,.0f} MW <= running_max="
            f"{running_monthly_max_mw:,.0f} MW, but Timestral tail showed q90={q90_peak_mw:,.0f} MW "
            f"(P={p_exceed_monthly_max:.1%} >= c*={cost_threshold:.1%}) and no curtailment fired."
        )
        return 0.0, reason

    if tail_signals_risk and median_missed and policy_triggered_curtailment:
        reason = (
            f"TAIL SIGNAL CAUGHT: q50={median_peak_mw:,.0f} MW was below running_max="
            f"{running_monthly_max_mw:,.0f} MW, but quantile policy (P={p_exceed_monthly_max:.1%} "
            f">= c*={cost_threshold:.1%}) triggered curtailment."
        )
        return 1.0, reason

    return 1.0, "Decision consistent with Timestral 21-quantile exceedance probability."


def compute_deterministic_evals(
    *,
    verdict: CriticVerdict,
    median_peak_mw: float,
    q90_peak_mw: float,
    running_monthly_max_mw: float,
    p_exceed_monthly_max: float,
    cost_threshold: float,
    policy_triggered_curtailment: bool,
    run_cost_usd: float = 0.0,
) -> DeterministicEvalScores:
    """Bundle all deterministic code-only Langfuse evaluation scores."""
    green_score, green_note = evaluate_missed_4cp_green_trace(
        median_peak_mw=median_peak_mw,
        q90_peak_mw=q90_peak_mw,
        running_monthly_max_mw=running_monthly_max_mw,
        p_exceed_monthly_max=p_exceed_monthly_max,
        cost_threshold=cost_threshold,
        policy_triggered_curtailment=policy_triggered_curtailment,
    )
    c_pass = 1.0 if verdict.constraints_pass else 0.0
    comment = f"{green_note} | Critic={verdict.verdict} (safe={verdict.safe_mw:.1f} MW)"
    return DeterministicEvalScores(
        missed_4cp_green_trace=green_score,
        constraints_pass=c_pass,
        expected_net_value_usd=float(verdict.expected_net_value_usd),
        run_cost_usd=round(float(run_cost_usd), 6),
        comment=comment,
    )


def get_langfuse_client() -> Any | None:
    """Instantiate Langfuse v5 client if credentials exist in environment."""
    pub = os.environ.get("LANGFUSE_PUBLIC_KEY", "").strip()
    sec = os.environ.get("LANGFUSE_SECRET_KEY", "").strip()
    host = (
        os.environ.get("LANGFUSE_HOST")
        or os.environ.get("LANGFUSE_BASE_URL")
        or "https://cloud.langfuse.com"
    ).strip()
    if not pub or not sec:
        return None
    from langfuse import Langfuse

    return Langfuse(public_key=pub, secret_key=sec, host=host)


def push_eval_scores(
    client: Any,
    trace_id: str,
    scores: DeterministicEvalScores,
) -> None:
    """Record deterministic code evaluation scores on a Langfuse trace."""
    client.create_score(
        trace_id=trace_id,
        name="missed_4cp_green_trace",
        value=scores.missed_4cp_green_trace,
        data_type="NUMERIC",
        comment=scores.comment,
    )
    client.create_score(
        trace_id=trace_id,
        name="constraints_pass",
        value=scores.constraints_pass,
        data_type="NUMERIC",
        comment=scores.comment,
    )
    client.create_score(
        trace_id=trace_id,
        name="expected_net_value_usd",
        value=scores.expected_net_value_usd,
        data_type="NUMERIC",
    )
    client.create_score(
        trace_id=trace_id,
        name="run_cost_usd",
        value=scores.run_cost_usd,
        data_type="NUMERIC",
    )


def record_hitl_annotation(
    client: Any,
    trace_id: str,
    decision: HitlDecision,
    operator_note: str = "",
) -> None:
    """Push operator HITL approval/rejection as a Langfuse score on the exact trace."""
    numeric_map: dict[HitlDecision, float] = {
        "APPROVED": 1.0,
        "REDUCED": 0.5,
        "REJECTED": 0.0,
        "PENDING": 0.0,
    }
    client.create_score(
        trace_id=trace_id,
        name="hitl_operator_decision",
        value=decision,
        data_type="CATEGORICAL",
        comment=operator_note or f"Sandbox operator clicked {decision}",
    )
    client.create_score(
        trace_id=trace_id,
        name="hitl_approval_score",
        value=numeric_map[decision],
        data_type="NUMERIC",
        comment=operator_note or f"Sandbox operator clicked {decision}",
    )
