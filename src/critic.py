"""100% deterministic code Critic (Anti-Slop VETO engine for Slides 13 & 17).

Mistral Large 4 CANNOT override this Critic. Every curtailment plan must pass:
1. Data completeness & freshness (8 ERCOT zones present, acceptable freshness lag).
2. Timestral anomaly regime check (anomaly flag comes ONLY from Timestral).
3. Monthly curtailment hour budget compliance.
4. Job-level SLA & checkpointing safety (strict_realtime or stale checkpoints are VETOED).
5. Positive expected net value under the explicit 4CP economic parameters.
"""

from __future__ import annotations

from src.contracts import (
    CriticVerdict,
    CurtailmentPlan,
    EconomicConfig,
    GpuJob,
)

# Explicitly labeled synthetic GPU workload table (Emerald AI x Oracle Flex 0-3 tiers).
DEFAULT_SANDBOX_JOBS: tuple[GpuJob, ...] = (
    GpuJob(
        job_id="train-llm-v4-batch",
        cluster_name="tx-west-pod-a",
        power_mw=18.0,
        gpu_count=12_600,
        sla_tier="batch_checkpointed",
        checkpoint_age_min=8.0,
        max_checkpoint_age_min=20.0,
        flex_tier=3,
        is_synthetic=True,
    ),
    GpuJob(
        job_id="eval-sweep-overnight",
        cluster_name="tx-west-pod-b",
        power_mw=7.0,
        gpu_count=4_900,
        sla_tier="flexible_training",
        checkpoint_age_min=12.0,
        max_checkpoint_age_min=20.0,
        flex_tier=2,
        is_synthetic=True,
    ),
    GpuJob(
        job_id="prod-inference-tier0",
        cluster_name="tx-north-serving",
        power_mw=15.0,
        gpu_count=10_500,
        sla_tier="strict_realtime",
        checkpoint_age_min=None,
        max_checkpoint_age_min=0.0,
        flex_tier=0,
        is_synthetic=True,
    ),
    GpuJob(
        job_id="pretrain-uncheckpointed",
        cluster_name="tx-south-pod-c",
        power_mw=10.0,
        gpu_count=7_000,
        sla_tier="flexible_training",
        checkpoint_age_min=47.0,
        max_checkpoint_age_min=20.0,
        flex_tier=1,
        is_synthetic=True,
    ),
)


def evaluate_plan(
    plan: CurtailmentPlan,
    jobs: tuple[GpuJob, ...] = DEFAULT_SANDBOX_JOBS,
    config: EconomicConfig | None = None,
    max_data_lag_hours: float = 2.0,
) -> CriticVerdict:
    """Deterministically evaluate a proposed GPU curtailment plan.

    Returns:
      - `ABSTAIN` (`constraints_pass=False`) when input telemetry is stale/incomplete
        or Timestral flags an abnormal regime requiring human inspection.
      - `VETO` (`constraints_pass=False`) when any targeted job violates SLA/checkpoint
        rules, exceeds the monthly curtailment budget, or has negative expected value.
      - `GO` (`constraints_pass=True`) only when every targeted job is safe, budgeted,
        and economically justified (still gated by human HITL approval in sandbox).
    """
    cfg = config or EconomicConfig()
    job_map = {job.job_id: job for job in jobs}
    reasons: list[str] = []

    if plan.zones_present < 8:
        reasons.append(f"Incomplete ERCOT aggregate: {plan.zones_present}/8 zones present.")
    if plan.data_freshness_lag_hours > max_data_lag_hours:
        reasons.append(
            f"Stale ERCOT telemetry: lag={plan.data_freshness_lag_hours:.1f}h > {max_data_lag_hours:.1f}h."
        )
    if plan.timestral_anomaly_flag:
        reasons.append(
            "Timestral flagged an abnormal load regime (e.g., censored/grid-emergency event); human review required."
        )

    proposed_mw = 0.0
    safe_mw = 0.0
    safe_ids: list[str] = []
    blocked_ids: list[str] = []
    seen_ids: set[str] = set()

    for job_id in plan.target_job_ids:
        if job_id in seen_ids:
            blocked_ids.append(job_id)
            reasons.append(
                f"VETO duplicate job_id '{job_id}': each GPU workload may only be scheduled once."
            )
            continue
        seen_ids.add(job_id)

        job = job_map.get(job_id)
        if job is None:
            blocked_ids.append(job_id)
            reasons.append(f"Unknown job_id '{job_id}' not found in verified cluster registry.")
            continue

        proposed_mw += job.power_mw

        if job.sla_tier == "strict_realtime":
            blocked_ids.append(job_id)
            reasons.append(
                f"VETO job '{job_id}' ({job.power_mw:.1f} MW): strict_realtime SLA cannot be curtailed."
            )
            continue

        if job.checkpoint_age_min is None or job.checkpoint_age_min > job.max_checkpoint_age_min:
            blocked_ids.append(job_id)
            reasons.append(
                f"VETO job '{job_id}' ({job.power_mw:.1f} MW): checkpoint stale/missing "
                f"({job.checkpoint_age_min} min > {job.max_checkpoint_age_min} min limit)."
            )
            continue

        safe_mw += job.power_mw
        safe_ids.append(job_id)

    # ABSTAIN immediately on telemetry/regime failure
    if plan.zones_present < 8 or plan.data_freshness_lag_hours > max_data_lag_hours or plan.timestral_anomaly_flag:
        return CriticVerdict(
            verdict="ABSTAIN",
            constraints_pass=False,
            proposed_mw=round(proposed_mw, 3),
            safe_mw=round(safe_mw, 3),
            safe_job_ids=tuple(safe_ids),
            blocked_job_ids=tuple(blocked_ids),
            reasons=tuple(reasons),
            expected_net_value_usd=0.0,
        )

    window_h = plan.window_hours
    if window_h <= 0:
        reasons.append("Invalid curtailment window duration (<= 0h).")

    remaining_budget = cfg.monthly_curtailment_hour_budget - plan.monthly_hours_already_used
    if window_h > remaining_budget:
        reasons.append(
            f"Monthly curtailment hour budget exceeded: requested {window_h:.1f}h > "
            f"{max(0.0, remaining_budget):.1f}h remaining."
        )

    if safe_mw > cfg.flexible_mw + 1e-6:
        reasons.append(
            f"Safe curtailment {safe_mw:.1f} MW exceeds configured campus flexible capacity "
            f"({cfg.flexible_mw:.1f} MW)."
        )

    # Expected net value on the SAFE MW slice
    expected_gross = plan.p_exceed_monthly_max * cfg.peak_value_usd(safe_mw)
    curtail_cost = cfg.curtailment_window_cost_usd(safe_mw, window_h)
    expected_net = expected_gross - curtail_cost

    if safe_mw <= 0:
        reasons.append("Zero safe flexible MW remaining after SLA/checkpoint checks.")
    elif plan.p_exceed_monthly_max < plan.cost_threshold or expected_net <= 0:
        reasons.append(
            f"Negative expected value: P(peak)={plan.p_exceed_monthly_max:.2%} < "
            f"threshold c*={plan.cost_threshold:.2%} (E[net]=${expected_net:,.0f})."
        )

    if reasons or blocked_ids:
        return CriticVerdict(
            verdict="VETO",
            constraints_pass=False,
            proposed_mw=round(proposed_mw, 3),
            safe_mw=round(safe_mw, 3),
            safe_job_ids=tuple(safe_ids),
            blocked_job_ids=tuple(blocked_ids),
            reasons=tuple(reasons),
            expected_net_value_usd=round(expected_net, 2),
        )

    return CriticVerdict(
        verdict="GO",
        constraints_pass=True,
        proposed_mw=round(proposed_mw, 3),
        safe_mw=round(safe_mw, 3),
        safe_job_ids=tuple(safe_ids),
        blocked_job_ids=(),
        reasons=("All deterministic SLA, checkpoint, budget, and cost-threshold checks passed.",),
        expected_net_value_usd=round(expected_net, 2),
    )
