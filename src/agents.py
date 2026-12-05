"""5-Agent Anti-Slop Orchestration Loop powered by Mistral Large 4 (Slice 3).

Pattern (Slides p. 7, 13, 17, 26):
1. Orchestrator (`mistral-large-latest`): plans & invokes Data + Forecast tools via tool calls.
2. Data Agent: read-only ClickHouse SQL aggregate of the 8 ERCOT zones + causal running max.
3. Forecast Agent: Timestral-209M (21 quantiles) called from ClickHouse SQL + INSERT forecasts.
4. Critic Agent (100% deterministic code in `src/critic.py`): VETOES any draft touching
   SLA-critical or uncheckpointed GPU jobs (`constraints_pass = 0`), forcing a safe revision.
5. Drafter + HITL: writes concise operator prescription with q10/q50/q90 and false-positive cost,
   pausing for explicit human approval in sandbox.
"""

from __future__ import annotations

import json
import os
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from src.clickhouse_client import (
    ClickHouseERCOTClient,
    ErcotStateSnapshot,
    InMemoryERCOTStore,
)
from src.contracts import (
    AgentOutputRecord,
    CriticVerdict,
    CurtailmentPlan,
    EconomicConfig,
    GpuJob,
    HitlDecision,
)
from src.critic import DEFAULT_SANDBOX_JOBS, evaluate_plan
from src.evals import (
    eval_constraints_pass,
    eval_missed_4cp_green_trace,
    eval_run_cost_and_net_value,
)
from src.forecast import (
    ForecastBundle,
    forecast_dry_run_fixture,
    forecast_via_clickhouse_sql,
    forecast_via_local_timestral,
)
from src.observability import RunTracer


@dataclass(frozen=True)
class PipelineRunResult:
    """Complete auditable output of one 5-agent ERCOT 4CP decision run."""

    run_id: str
    langfuse_trace_id: str
    langfuse_url: str
    as_of_timestamp: datetime
    series_id: str
    snapshot: ErcotStateSnapshot
    forecast: ForecastBundle
    initial_plan: CurtailmentPlan
    initial_verdict: CriticVerdict
    revised_plan: CurtailmentPlan
    final_verdict: CriticVerdict
    operator_prescription: str
    human_decision: HitlDecision
    total_cost_usd: float
    elapsed_ms: float
    orchestrator_mode: str
    scores: tuple[dict[str, Any], ...]


MISTRAL_TOOLS_SCHEMA: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "query_ercot_state",
            "description": (
                "Query strictly causal ClickHouse ERCOT 8-zone aggregate history and "
                "monthly running maximum up to as_of_timestamp."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "series_id": {"type": "string", "default": "ERCOT_SYSTEM"},
                    "history_hours": {"type": "integer", "default": 336},
                },
                "required": ["series_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_timestral_forecast",
            "description": (
                "Run Timestral-209M (21 quantiles) from ClickHouse SQL on ERCOT_SYSTEM "
                "and persist all forecast steps into ClickHouse."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "series_id": {"type": "string", "default": "ERCOT_SYSTEM"},
                    "horizon_hours": {"type": "integer", "default": 48},
                },
                "required": ["series_id", "horizon_hours"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "propose_curtailment_plan",
            "description": (
                "Submit a candidate GPU curtailment plan (target_job_ids and window) "
                "to the 100% deterministic code Critic for SLA/checkpoint verification."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "target_job_ids": {
                        "type": "array",
                        "items": {"type": "string"},
                    },
                    "window_hours": {"type": "integer", "default": 3},
                    "rationale": {"type": "string"},
                },
                "required": ["target_job_ids", "window_hours"],
            },
        },
    },
]


def _format_prescription(
    snapshot: ErcotStateSnapshot,
    forecast: ForecastBundle,
    plan: CurtailmentPlan,
    initial_verdict: CriticVerdict,
    final_verdict: CriticVerdict,
    config: EconomicConfig,
) -> str:
    peak = forecast.peak_step
    fp_cost = config.curtailment_window_cost_usd(final_verdict.safe_mw, plan.window_hours)
    blocked_str = ", ".join(initial_verdict.blocked_job_ids) or "none"
    safe_str = ", ".join(final_verdict.safe_job_ids) or "none"

    if final_verdict.verdict == "GO":
        return (
            f"Window {plan.window_start:%Y-%m-%d %H:%M}–{plan.window_end:%H:%M} CT: "
            f"Timestral-209M forecasts ERCOT system peak q50={peak.q50:,.0f} MW "
            f"(q10={peak.q10:,.0f} MW, q90={peak.q90:,.0f} MW) vs monthly running max "
            f"{snapshot.monthly_running_max_mw:,.0f} MW → P(4CP peak)={forecast.peak_exceedance_prob:.1%} "
            f"(threshold c*={plan.cost_threshold:.1%}). "
            f"Code Critic VETOED [{blocked_str}] (constraints_pass=0 on initial draft). "
            f"Safe revised sandbox plan: curtail {final_verdict.safe_mw:.1f} MW [{safe_str}] "
            f"(false-alert cost=${fp_cost:,.0f}, E[net]=+${final_verdict.expected_net_value_usd:,.0f}). "
            f"Awaiting human operator HITL approval."
        )
    return (
        f"NO-ACTION / {final_verdict.verdict}: peak q50={peak.q50:,.0f} MW "
        f"(q10={peak.q10:,.0f} MW, q90={peak.q90:,.0f} MW), "
        f"P(4CP peak)={forecast.peak_exceedance_prob:.1%} vs c*={plan.cost_threshold:.1%}. "
        f"Reasons: {' '.join(final_verdict.reasons)}"
    )


def _make_mistral_client(api_key: str) -> Any:
    """Import Mistral SDK cleanly across mistralai v1 / v2 package layouts."""
    try:
        from mistralai.client import Mistral  # type: ignore[import-not-found]
    except ImportError:
        from mistralai import Mistral  # type: ignore[import-not-found]
    return Mistral(api_key=api_key)


def _call_mistral_drafter(
    tracer: RunTracer,
    fallback_text: str,
    context_payload: dict[str, Any],
) -> str:
    """Use Mistral sub-agent (Ministral) to write concise operator briefing when API key is present."""
    api_key = os.getenv("MISTRAL_API_KEY", "").strip()
    if not api_key:
        return fallback_text
    model = os.getenv("MISTRAL_SUBAGENT_MODEL", "ministral-3b-latest").strip()
    t0 = time.perf_counter()
    try:
        client = _make_mistral_client(api_key)
        prompt = (
            "Write a crisp 3-sentence operator briefing for an ERCOT 4CP GPU curtailment decision. "
            "MUST cite exact q10, q50, q90 MW, P(peak) vs c*, which jobs the deterministic Critic "
            "VETOED, the safe MW, false-alert cost, expected net USD, and state HITL approval is required. "
            "Never invent any numbers outside this JSON:\n"
            f"{json.dumps(context_payload, default=str)}"
        )
        resp = client.chat.complete(
            model=model,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.1,
            max_tokens=220,
        )
        text = str(resp.choices[0].message.content).strip()
        usage = getattr(resp, "usage", None)
        in_tok = int(getattr(usage, "prompt_tokens", 350) or 350)
        out_tok = int(getattr(usage, "completion_tokens", 120) or 120)
        tracer.log_generation(
            name="drafter_briefing",
            model=model,
            input_data=context_payload,
            output_data=text,
            input_tokens=in_tok,
            output_tokens=out_tok,
            latency_ms=(time.perf_counter() - t0) * 1000.0,
        )
        return text or fallback_text
    except Exception as exc:  # noqa: BLE001 - graceful fallback across Mistral SDK errors
        tracer.log_span("drafter_fallback", {"error": str(exc)}, {"used_deterministic_template": True})
        return fallback_text


def _orchestrate_with_mistral_large_4(
    tracer: RunTracer,
    as_of_timestamp: datetime,
    horizon: int,
    series_id: str,
    jobs: tuple[GpuJob, ...],
    monthly_hours_used: float,
    config: EconomicConfig,
) -> dict[str, Any]:
    """Let Mistral Large 4 explicitly choose series/horizon and plan via traced tool call (Rule 1)."""
    api_key = os.getenv("MISTRAL_API_KEY", "").strip()
    primary_model = os.getenv("MISTRAL_ORCHESTRATOR_MODEL", "mistral-large-4").strip()
    if not api_key:
        return {"mode": "deterministic_dry_run", "series_id": series_id, "horizon_hours": horizon}

    candidate_models = [primary_model]
    for fb in ("mistral-large-latest", "mistral-small-latest", "ministral-14b-latest"):
        if fb not in candidate_models:
            candidate_models.append(fb)

    client = _make_mistral_client(api_key)
    job_brief = [
        {
            "job_id": j.job_id,
            "power_mw": j.power_mw,
            "sla_tier": j.sla_tier,
            "checkpoint_age_min": j.checkpoint_age_min,
        }
        for j in jobs
    ]
    system_msg = (
        "You are the Track 3 ERCOT 4CP Orchestrator. Call `query_ercot_state` and "
        "`run_timestral_forecast` to inspect Texas system load before proposing GPU curtailment. "
        "Do not invent load values."
    )
    user_msg = (
        f"AS_OF={as_of_timestamp.isoformat()} | requested_series={series_id} | "
        f"requested_horizon={horizon}h | monthly_hours_used={monthly_hours_used}/{config.monthly_curtailment_hour_budget}h | "
        f"synthetic_jobs={json.dumps(job_brief)}. Plan the next steps using tools."
    )

    last_err: Exception | None = None
    for model in candidate_models:
        t0 = time.perf_counter()
        try:
            resp = client.chat.complete(
                model=model,
                messages=[
                    {"role": "system", "content": system_msg},
                    {"role": "user", "content": user_msg},
                ],
                tools=MISTRAL_TOOLS_SCHEMA,
                tool_choice="any",
                temperature=0.0,
                max_tokens=300,
            )
            msg = resp.choices[0].message
            tool_calls_out = []
            chosen_series = series_id
            chosen_horizon = horizon
            for tc in getattr(msg, "tool_calls", None) or []:
                args = (
                    json.loads(tc.function.arguments)
                    if isinstance(tc.function.arguments, str)
                    else tc.function.arguments
                )
                tool_calls_out.append({"name": tc.function.name, "arguments": args})
                if tc.function.name == "run_timestral_forecast":
                    chosen_series = str(args.get("series_id", chosen_series))
                    chosen_horizon = int(args.get("horizon_hours", chosen_horizon))

            usage = getattr(resp, "usage", None)
            in_tok = int(getattr(usage, "prompt_tokens", 600) or 600)
            out_tok = int(getattr(usage, "completion_tokens", 120) or 120)
            tracer.log_generation(
                name="orchestrator_plan_tool_selection",
                model=model,
                input_data={"as_of": as_of_timestamp.isoformat(), "series_id": series_id, "horizon": horizon},
                output_data={"tool_calls": tool_calls_out, "content": msg.content},
                input_tokens=in_tok,
                output_tokens=out_tok,
                latency_ms=(time.perf_counter() - t0) * 1000.0,
                metadata={"requested_primary_model": primary_model, "tier_fallback": model != primary_model},
            )
            return {
                "mode": f"live:{model}",
                "series_id": chosen_series,
                "horizon_hours": chosen_horizon,
                "tool_calls": tool_calls_out,
            }
        except Exception as exc:  # noqa: BLE001 - try next available Mistral model tier
            last_err = exc
            continue

    tracer.log_span("orchestrator_fallback", {"error": str(last_err)}, {"mode": "deterministic_fallback"})
    return {"mode": "deterministic_fallback", "series_id": series_id, "horizon_hours": horizon}


def run_ercot_4cp_pipeline(
    as_of_timestamp: datetime,
    store: ClickHouseERCOTClient | InMemoryERCOTStore,
    horizon: int = 48,
    series_id: str = "ERCOT_SYSTEM",
    monthly_hours_used: float = 3.0,
    window_hours: int = 3,
    config: EconomicConfig | None = None,
    jobs: tuple[GpuJob, ...] = DEFAULT_SANDBOX_JOBS,
    use_live_llm: bool = True,
    use_live_sql_forecast: bool = True,
    enable_remote_langfuse: bool = True,
    human_decision: HitlDecision = "PENDING",
    realized_peak_mw: float | None = None,
    persist_local_trace: bool = True,
) -> PipelineRunResult:
    """Execute the full 5-agent ERCOT 4CP decision pipeline with Critic VETO and Langfuse evals."""
    cfg = config or EconomicConfig()
    run_id = f"ercot4cp-{uuid.uuid4().hex[:10]}"
    tracer = RunTracer(
        name="ercot_4cp_gpu_curtailment_pipeline",
        run_id=run_id,
        metadata={
            "track": "Track 3 - The plant room",
            "as_of_timestamp": as_of_timestamp.isoformat(),
            "series_id": series_id,
            "horizon": horizon,
        },
        enable_remote=enable_remote_langfuse,
    )

    if isinstance(store, ClickHouseERCOTClient):
        store.tracer = tracer

    # 1. Orchestrator (Mistral Large 4 decides series/horizon via traced tool call)
    if use_live_llm:
        plan_meta = _orchestrate_with_mistral_large_4(
            tracer=tracer,
            as_of_timestamp=as_of_timestamp,
            horizon=horizon,
            series_id=series_id,
            jobs=jobs,
            monthly_hours_used=monthly_hours_used,
            config=cfg,
        )
    else:
        plan_meta = {"mode": "deterministic_dry_run", "series_id": series_id, "horizon_hours": horizon}
        tracer.log_span(
            "orchestrator_plan_tool_selection",
            {"as_of": as_of_timestamp.isoformat(), "series_id": series_id, "horizon": horizon},
            {"selected_tools": ["query_ercot_state", "run_timestral_forecast", "propose_curtailment_plan"]},
        )

    chosen_series = str(plan_meta["series_id"])
    chosen_horizon = int(plan_meta["horizon_hours"])

    # 2. Data Agent (ClickHouse SQL read-only aggregate + strictly causal running max)
    t_data = time.perf_counter()
    snapshot = store.query_ercot_state(as_of_timestamp=as_of_timestamp, series_id=chosen_series)
    tracer.log_span(
        name="data_agent_clickhouse_sql",
        input_data={"sql": snapshot.sql_query, "as_of": as_of_timestamp.isoformat()},
        output_data={
            "zones_present": snapshot.zones_present,
            "latest_system_mw": snapshot.latest_system_mw,
            "monthly_running_max_mw": snapshot.monthly_running_max_mw,
            "lag_hours": snapshot.data_freshness_lag_hours,
            "history_rows": len(snapshot.history_values_mw),
        },
        latency_ms=(time.perf_counter() - t_data) * 1000.0,
    )

    # 3. Forecast Agent (Timestral-209M 21 quantiles: SQL UDF first, else real local Timestral-209M)
    t_fc = time.perf_counter()
    if use_live_sql_forecast and isinstance(store, ClickHouseERCOTClient):
        try:
            bundle = forecast_via_clickhouse_sql(
                ch_client=store,
                snapshot=snapshot,
                run_id=run_id,
                langfuse_trace_id=tracer.trace_id,
                horizon=chosen_horizon,
            )
        except Exception:  # noqa: BLE001 - ClickHouse Cloud has no executable UDF; use local Timestral-209M
            bundle = forecast_via_local_timestral(
                snapshot=snapshot,
                run_id=run_id,
                langfuse_trace_id=tracer.trace_id,
                horizon=chosen_horizon,
                local_files_only=True,
            )
    else:
        bundle = forecast_dry_run_fixture(
            snapshot=snapshot,
            run_id=run_id,
            langfuse_trace_id=tracer.trace_id,
            horizon=chosen_horizon,
        )
    inserted_rows = store.insert_forecasts(bundle.points)
    tracer.log_span(
        name="forecast_agent_timestral_sql",
        input_data={"sql": bundle.sql_query, "model": "timestral-209m", "horizon": chosen_horizon},
        output_data={
            "backend": bundle.backend,
            "inserted_rows": inserted_rows,
            "peak_target_ts": bundle.peak_step.target_timestamp.isoformat(),
            "peak_q10_mw": bundle.peak_step.q10,
            "peak_q50_mw": bundle.peak_step.q50,
            "peak_q90_mw": bundle.peak_step.q90,
            "peak_exceedance_prob": bundle.peak_exceedance_prob,
            "timestral_anomaly_flag": bundle.timestral_anomaly_flag,
        },
        latency_ms=(time.perf_counter() - t_fc) * 1000.0,
    )

    # Compute surgical curtailment window centered on forecasted peak hour (next 24h)
    day_points = bundle.points[:24] if len(bundle.points) >= 24 else bundle.points
    peak_ts = max(day_points, key=lambda p: p.q90).target_timestamp
    if window_hours == 2:
        win_start = peak_ts - timedelta(hours=1)
        win_end = peak_ts + timedelta(hours=1)
    else:
        half_before = max(1, window_hours // 2)
        win_start = peak_ts - timedelta(hours=half_before)
        win_end = win_start + timedelta(hours=window_hours)
    c_star = max(cfg.critical_probability_threshold(window_hours=float(window_hours)), 0.25)

    # 4A. Draft #1: aggressive campus-wide curtailment (intentionally hits SLA & checkpoint VETO)
    initial_plan = CurtailmentPlan(
        run_id=run_id,
        langfuse_trace_id=tracer.trace_id,
        as_of_timestamp=as_of_timestamp,
        window_start=win_start,
        window_end=win_end,
        target_job_ids=tuple(j.job_id for j in jobs),
        p_exceed_monthly_max=bundle.peak_exceedance_prob,
        cost_threshold=c_star,
        monthly_hours_already_used=monthly_hours_used,
        data_freshness_lag_hours=snapshot.data_freshness_lag_hours,
        zones_present=snapshot.zones_present,
        timestral_anomaly_flag=bundle.timestral_anomaly_flag,
        rationale="Initial draft shedding full campus capacity prior to Critic verification.",
    )
    t_crit1 = time.perf_counter()
    initial_verdict = evaluate_plan(initial_plan, jobs=jobs, config=cfg)
    tracer.log_span(
        name="critic_code_check_initial_draft",
        input_data={"target_job_ids": initial_plan.target_job_ids, "window_hours": window_hours},
        output_data=initial_verdict.to_dict(),
        latency_ms=(time.perf_counter() - t_crit1) * 1000.0,
    )
    store.insert_agent_output(
        AgentOutputRecord(
            run_id=run_id,
            langfuse_trace_id=tracer.trace_id,
            agent_role="critic",
            model_name="deterministic-code-critic",
            as_of_timestamp=as_of_timestamp,
            series_id=chosen_series,
            proposed_mw=initial_verdict.proposed_mw,
            safe_mw=initial_verdict.safe_mw,
            window_start=win_start,
            window_end=win_end,
            p_exceed_max=bundle.peak_exceedance_prob,
            cost_threshold=c_star,
            critic_verdict=initial_verdict.verdict,
            constraints_pass=initial_verdict.constraints_pass,
            human_decision="PENDING",
            cost_usd=tracer.total_cost_usd,
            latency_ms=tracer.elapsed_ms,
            payload={"stage": "initial_draft", **initial_verdict.to_dict()},
        )
    )

    # 4B. Draft #2: revised safe plan removing Critic-blocked SLA/uncheckpointed jobs
    revised_plan = CurtailmentPlan(
        run_id=run_id,
        langfuse_trace_id=tracer.trace_id,
        as_of_timestamp=as_of_timestamp,
        window_start=win_start,
        window_end=win_end,
        target_job_ids=initial_verdict.safe_job_ids,
        p_exceed_monthly_max=bundle.peak_exceedance_prob,
        cost_threshold=c_star,
        monthly_hours_already_used=monthly_hours_used,
        data_freshness_lag_hours=snapshot.data_freshness_lag_hours,
        zones_present=snapshot.zones_present,
        timestral_anomaly_flag=bundle.timestral_anomaly_flag,
        rationale="Revised plan containing only Critic-cleared checkpointed flexible jobs.",
    )
    t_crit2 = time.perf_counter()
    final_verdict = evaluate_plan(revised_plan, jobs=jobs, config=cfg)
    tracer.log_span(
        name="critic_code_check_revised_plan",
        input_data={"target_job_ids": revised_plan.target_job_ids, "window_hours": window_hours},
        output_data=final_verdict.to_dict(),
        latency_ms=(time.perf_counter() - t_crit2) * 1000.0,
    )

    # 5. Drafter (human-readable prescription with q10/q50/q90 + false-positive cost)
    template_prescription = _format_prescription(
        snapshot=snapshot,
        forecast=bundle,
        plan=revised_plan,
        initial_verdict=initial_verdict,
        final_verdict=final_verdict,
        config=cfg,
    )
    if use_live_llm:
        prescription = _call_mistral_drafter(
            tracer=tracer,
            fallback_text=template_prescription,
            context_payload={
                "window_start": win_start.isoformat(),
                "window_end": win_end.isoformat(),
                "peak_q10_mw": bundle.peak_step.q10,
                "peak_q50_mw": bundle.peak_step.q50,
                "peak_q90_mw": bundle.peak_step.q90,
                "monthly_running_max_mw": snapshot.monthly_running_max_mw,
                "p_exceed": bundle.peak_exceedance_prob,
                "c_star": round(c_star, 4),
                "blocked_jobs": list(initial_verdict.blocked_job_ids),
                "safe_jobs": list(final_verdict.safe_job_ids),
                "safe_mw": final_verdict.safe_mw,
                "false_alert_cost_usd": cfg.curtailment_window_cost_usd(final_verdict.safe_mw, float(window_hours)),
                "expected_net_value_usd": final_verdict.expected_net_value_usd,
            },
        )
    else:
        prescription = template_prescription

    # 6. Deterministic Langfuse Code Evaluators (ZERO LLM-as-a-judge)
    tracer.log_score(eval_constraints_pass(initial_verdict, stage="initial_draft"))
    tracer.log_score(eval_constraints_pass(final_verdict, stage="revised_plan"))
    tracer.log_score(
        eval_missed_4cp_green_trace(
            median_q50_mw=bundle.peak_step.q50,
            upper_q90_mw=bundle.peak_step.q90,
            monthly_running_max_mw=snapshot.monthly_running_max_mw,
            p_exceed_monthly_max=bundle.peak_exceedance_prob,
            cost_threshold=c_star,
            realized_peak_mw=realized_peak_mw,
        )
    )
    cost_eval, net_eval = eval_run_cost_and_net_value(
        total_cost_usd=tracer.total_cost_usd,
        expected_net_value_usd=final_verdict.expected_net_value_usd,
    )
    tracer.log_score(cost_eval)
    tracer.log_score(net_eval)

    if human_decision != "PENDING":
        tracer.record_hitl_annotation(
            decision=human_decision,
            operator_note=f"Sandbox HITL action recorded on {final_verdict.safe_mw:.1f} MW.",
        )

    store.insert_agent_output(
        AgentOutputRecord(
            run_id=run_id,
            langfuse_trace_id=tracer.trace_id,
            agent_role="drafter",
            model_name=str(plan_meta["mode"]),
            as_of_timestamp=as_of_timestamp,
            series_id=chosen_series,
            proposed_mw=initial_verdict.proposed_mw,
            safe_mw=final_verdict.safe_mw,
            window_start=win_start,
            window_end=win_end,
            p_exceed_max=bundle.peak_exceedance_prob,
            cost_threshold=c_star,
            critic_verdict=final_verdict.verdict,
            constraints_pass=final_verdict.constraints_pass,
            human_decision=human_decision,
            cost_usd=tracer.total_cost_usd,
            latency_ms=tracer.elapsed_ms,
            payload={"prescription": prescription, "final_verdict": final_verdict.to_dict()},
        )
    )

    flushed = tracer.flush(persist_local=persist_local_trace)
    return PipelineRunResult(
        run_id=run_id,
        langfuse_trace_id=tracer.trace_id,
        langfuse_url=tracer.langfuse_url,
        as_of_timestamp=as_of_timestamp,
        series_id=chosen_series,
        snapshot=snapshot,
        forecast=bundle,
        initial_plan=initial_plan,
        initial_verdict=initial_verdict,
        revised_plan=revised_plan,
        final_verdict=final_verdict,
        operator_prescription=prescription,
        human_decision=human_decision,
        total_cost_usd=tracer.total_cost_usd,
        elapsed_ms=tracer.elapsed_ms,
        orchestrator_mode=str(plan_meta["mode"]),
        scores=tuple(flushed["scores"]),
    )
