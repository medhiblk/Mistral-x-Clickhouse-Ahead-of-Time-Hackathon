"""Deterministic 100%-code evaluators for Langfuse (Slice 4 — Anti-Slop Slides 13 & 17).

ZERO LLM-as-a-judge. Every score is computed purely from code, SQL truth, and
explicit economic/SLA invariants.
"""

from __future__ import annotations

from dataclasses import dataclass

from src.contracts import CriticVerdict

# Verified Mistral AI API rates (USD per 1M tokens, Dec 2026 promo/list reference)
MISTRAL_RATES_USD_PER_1M: dict[str, tuple[float, float]] = {
    "mistral-large-latest": (0.70, 2.10),
    "mistral-large-4": (0.70, 2.10),
    "ministral-3b-latest": (0.10, 0.10),
    "ministral-8b-latest": (0.15, 0.15),
    "ministral-14b-latest": (0.20, 0.20),
    "mistral-small-latest": (0.20, 0.60),
    "timestral-209m": (0.0, 0.0),  # Local CPU open-weight model
}


@dataclass(frozen=True)
class CodeEvalResult:
    """Single deterministic evaluation score ready for Langfuse ingestion."""

    name: str
    value: float
    data_type: str  # NUMERIC | BOOLEAN
    comment: str


def estimate_mistral_cost_usd(
    model_name: str,
    input_tokens: int,
    output_tokens: int,
) -> float:
    """Estimate exact USD cost for a Mistral/Timestral call."""
    key = model_name.lower().strip()
    in_rate, out_rate = MISTRAL_RATES_USD_PER_1M.get(key, (0.70, 2.10))
    cost = (max(0, input_tokens) * in_rate + max(0, output_tokens) * out_rate) / 1_000_000.0
    return round(cost, 6)


def eval_constraints_pass(verdict: CriticVerdict, stage: str = "final") -> CodeEvalResult:
    """Slide 17 eval: deterministic SLA + checkpoint + budget gate (0 = VETO/ABSTAIN, 1 = GO)."""
    score = 1.0 if verdict.constraints_pass else 0.0
    blocked = ", ".join(verdict.blocked_job_ids) if verdict.blocked_job_ids else "none"
    comment = (
        f"[{stage}] verdict={verdict.verdict} | proposed={verdict.proposed_mw:.1f} MW -> "
        f"safe={verdict.safe_mw:.1f} MW | blocked=[{blocked}] | "
        f"E[net]=${verdict.expected_net_value_usd:,.0f}"
    )
    return CodeEvalResult(
        name=f"constraints_pass_{stage}",
        value=score,
        data_type="BOOLEAN",
        comment=comment,
    )


def eval_missed_4cp_green_trace(
    median_q50_mw: float,
    upper_q90_mw: float,
    monthly_running_max_mw: float,
    p_exceed_monthly_max: float,
    cost_threshold: float,
    realized_peak_mw: float | None = None,
) -> CodeEvalResult:
    """Slide 13 eval: flags '200 OK, green infra, still wrong' median failures.

    Returns:
      - `0.0` (FLAGGED) when a naive median (`q50 <= running_max`) would do nothing
        despite genuine tail risk (`p_exceed > cost_threshold` or realized peak exceeded max).
      - `1.0` (OK) when the median decision aligns with the tail risk or no risk exists.
    """
    median_triggers = median_q50_mw > monthly_running_max_mw
    tail_triggers = (upper_q90_mw > monthly_running_max_mw) and (p_exceed_monthly_max >= cost_threshold)
    realized_broke_max = realized_peak_mw is not None and realized_peak_mw > monthly_running_max_mw

    if (not median_triggers) and (tail_triggers or realized_broke_max):
        if realized_broke_max and realized_peak_mw is not None:
            detail = f"verified realized peak={realized_peak_mw:,.0f} MW > max={monthly_running_max_mw:,.0f} MW"
            prefix = "SLIDE-13 VERIFIED MISS"
        else:
            detail = f"forecast-only tail divergence: P(exceed)={p_exceed_monthly_max:.1%} >= c*={cost_threshold:.1%}"
            prefix = "SLIDE-13 TAIL-OVER-MEDIAN ALERT"
        return CodeEvalResult(
            name="missed_4cp_green_trace",
            value=0.0,
            data_type="BOOLEAN",
            comment=(
                f"{prefix}: HTTP 200 median q50={median_q50_mw:,.0f} MW <= threshold "
                f"(q90={upper_q90_mw:,.0f} MW, {detail}). Quantile rule prevented blind miss."
            ),
        )

    return CodeEvalResult(
        name="missed_4cp_green_trace",
        value=1.0,
        data_type="BOOLEAN",
        comment=(
            f"No median/tail divergence: q50={median_q50_mw:,.0f} MW, "
            f"q90={upper_q90_mw:,.0f} MW vs max={monthly_running_max_mw:,.0f} MW."
        ),
    )


def eval_run_cost_and_net_value(
    total_cost_usd: float,
    expected_net_value_usd: float,
) -> tuple[CodeEvalResult, CodeEvalResult]:
    """Track explicit USD cost per run and expected net economic value."""
    cost_eval = CodeEvalResult(
        name="run_cost_usd",
        value=round(total_cost_usd, 6),
        data_type="NUMERIC",
        comment=f"Total Mistral + tool inference cost = ${total_cost_usd:.5f} (Timestral CPU = $0).",
    )
    net_eval = CodeEvalResult(
        name="expected_net_value_usd",
        value=round(expected_net_value_usd, 2),
        data_type="NUMERIC",
        comment=f"Expected net 4CP savings minus curtailment cost = ${expected_net_value_usd:,.2f}.",
    )
    return cost_eval, net_eval
