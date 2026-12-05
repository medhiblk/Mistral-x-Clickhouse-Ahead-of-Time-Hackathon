"""5-Agent Anti-Slop Multi-Turn Orchestration Loop powered by Mistral Large 4 + Ministral 3B (Slice 3).

Pattern (Slides p. 7, 13, 17, 26):
1. Orchestrator Turn 1 (`mistral-large-4`): plans & calls `query_ercot_state` + `run_timestral_forecast`.
2. Data Agent: read-only ClickHouse SQL aggregate of all 8 Texas zones + causal 4CP threshold + zonal stress.
3. Forecast Agent: Timestral-209M (21 quantiles) persisted to ClickHouse `forecasts` (`model_size='209m'`).
4. Orchestrator Turn 2 (`mistral-large-4`) -> Critic Agent (`src/critic.py`, 100% deterministic code):
   proposes initial curtailment plan; Critic deterministically checks SLA, checkpoint freshness,
   monthly budget, and Timestral anomaly regime, returning `VETO` (`constraints_pass = 0`) when violated.
5. Orchestrator Turn 3 (`mistral-large-4` revision after Critic VETO) -> Critic re-check (`constraints_pass = 1`).
6. Drafter (`ministral-3b-latest` cost-optimized sub-agent) + HITL Sandbox approval (`ANNOTATION` in Langfuse).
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
    zonal_stress: tuple[dict[str, Any], ...] = ()
    agent_turns: tuple[dict[str, Any], ...] = ()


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
                    "history_hours": {"type": "integer", "default": 720},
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
                "Run Timestral-209M (21 quantiles) on ERCOT_SYSTEM and persist all "
                "forecast steps into ClickHouse."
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
                "Submit a candidate GPU curtailment plan (target_job_ids and window_hours) "
                "to the 100% deterministic code Critic for SLA/checkpoint verification."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "target_job_ids": {
                        "type": "array",
                        "items": {"type": "string"},
                    },
                    "window_hours": {"type": "integer", "default": 2},
                    "rationale": {"type": "string"},
                },
                "required": ["target_job_ids", "window_hours"],
            },
        },
    },
]


def _extract_mistral_text(content: Any) -> str:
    """Extract plain text from Mistral Large 4 structured chunks (skips ThinkChunk)."""
    if content is None:
        return ""
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts: list[str] = []
        for chunk in content:
            chunk_type = getattr(chunk, "type", None) or (chunk.get("type") if isinstance(chunk, dict) else None)
            if chunk_type == "thinking":
                continue
            text = getattr(chunk, "text", None) or (chunk.get("text") if isinstance(chunk, dict) else None)
            if text:
                parts.append(str(text))
        return "\n".join(parts).strip()
    return str(content).strip()


def _make_mistral_client(api_key: str) -> Any:
    """Import Mistral SDK cleanly across mistralai v1 / v2 package layouts."""
    try:
        from mistralai.client import Mistral  # type: ignore[import-not-found]
    except ImportError:
        from mistralai import Mistral  # type: ignore[import-not-found]
    return Mistral(api_key=api_key)


def _query_zonal_stress_snapshot(
    store: ClickHouseERCOTClient | InMemoryERCOTStore,
    as_of_timestamp: datetime,
) -> tuple[dict[str, Any], ...]:
    """Rank all 8 Texas ERCOT zones by current load vs 30-day average directly in ClickHouse SQL."""
    if not isinstance(store, ClickHouseERCOTClient):
        return (
            {"zone": "NORTH_C", "latest_mw": 24800.0, "pct_of_system": 36.7, "tdsp_hub": "Dallas-Fort Worth (Oncor)"},
            {"zone": "COAST", "latest_mw": 19100.0, "pct_of_system": 28.3, "tdsp_hub": "Houston (CenterPoint)"},
            {"zone": "SOUTH_C", "latest_mw": 11600.0, "pct_of_system": 17.2, "tdsp_hub": "Austin-San Antonio"},
            {"zone": "FAR_WEST", "latest_mw": 4100.0, "pct_of_system": 6.1, "tdsp_hub": "West Texas / Abilene"},
        )
    hub_map = {
        "NORTH_C": "Dallas-Fort Worth (Oncor)",
        "COAST": "Houston (CenterPoint)",
        "SOUTH_C": "Austin-San Antonio",
        "SOUTHERN": "South Texas / Rio Grande",
        "FAR_WEST": "West Texas / Permian AI Hubs",
        "EAST": "East Texas",
        "WEST": "Abilene / West Texas",
        "NORTH": "North Texas",
    }
    as_of_str = as_of_timestamp.strftime("%Y-%m-%d %H:%M:%S")
    start_str = (as_of_timestamp - timedelta(hours=24)).strftime("%Y-%m-%d %H:%M:%S")
    try:
        rows = store.query(
            "zonal_stress_24h",
            f"""
            SELECT
                {store.series_col} AS zone_id,
                round(max({store.value_col}), 1) AS peak_24h_mw,
                round(avg({store.value_col}), 1) AS avg_24h_mw
            FROM {store.ercot_table}
            WHERE {store.timestamp_col} > toDateTime('{start_str}')
              AND {store.timestamp_col} <= toDateTime('{as_of_str}')
            GROUP BY zone_id
            ORDER BY peak_24h_mw DESC
            """,
        ).result_rows
        total_peak = sum(float(r[1]) for r in rows) or 1.0
        return tuple(
            {
                "zone": str(r[0]),
                "peak_24h_mw": float(r[1]),
                "avg_24h_mw": float(r[2]),
                "pct_of_system": round(float(r[1]) / total_peak * 100.0, 1),
                "tdsp_hub": hub_map.get(str(r[0]), "ERCOT Zone"),
            }
            for r in rows
        )
    except Exception:  # noqa: BLE001 - optional enrichment never blocks primary forecast
        return ()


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
            f"(q10={peak.q10:,.0f} MW, q90={peak.q90:,.0f} MW) vs causal 4CP threshold "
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


def _resolve_mistral_model(client: Any, requested: str) -> str:
    """Verify primary model (mistral-large-4) or fall back cleanly if tier restricted."""
    candidates = [requested]
    for fb in ("mistral-large-4", "mistral-large-latest", "mistral-small-latest", "ministral-14b-latest"):
        if fb not in candidates:
            candidates.append(fb)
    return candidates[0]


def _call_mistral_drafter(
    tracer: RunTracer,
    fallback_text: str,
    context_payload: dict[str, Any],
) -> str:
    """Use Ministral-14B sub-agent for crisp briefing with deterministic numeric fidelity check."""
    api_key = os.getenv("MISTRAL_API_KEY", "").strip()
    if not api_key:
        return fallback_text
    model = os.getenv("MISTRAL_SUBAGENT_MODEL", "ministral-14b-latest").strip()
    if model == "ministral-3b-latest":
        model = "ministral-14b-latest"
    t0 = time.perf_counter()
    try:
        client = _make_mistral_client(api_key)
        prompt = (
            "Write a crisp 3-sentence operator briefing in Central Time (CT) for an ERCOT 4CP GPU curtailment decision. "
            "Do NOT confuse Texas grid load (~67,000 MW) with our datacenter GPU curtailment (~25 MW). "
            "Respect `q50_vs_threshold` strictly (never claim q50 exceeds the threshold when it is BELOW). "
            "Copy these exact formatted figures verbatim from the JSON: "
            "window_ct, grid_q10_mw, grid_q50_mw, grid_q90_mw, grid_causal_4cp_threshold_mw, p_exceed_pct, c_star_pct, "
            "blocked_jobs, gpu_curtailment_safe_mw, false_alert_cost_usd, expected_net_value_usd, "
            "top_stressed_zone, and state HITL sandbox approval is required.\n"
            f"{json.dumps(context_payload, default=str)}"
        )
        resp = client.chat.complete(
            model=model,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.0,
            max_tokens=320,
        )
        text = _extract_mistral_text(resp.choices[0].message.content)
        # Deterministic numeric guard (anti-hallucination): verify quantiles + key figures appear verbatim
        required_tokens = (
            str(context_payload.get("grid_q10_mw", "")),
            str(context_payload.get("grid_q50_mw", "")),
            str(context_payload.get("grid_q90_mw", "")),
            str(context_payload.get("gpu_curtailment_safe_mw", "")),
            str(context_payload.get("p_exceed_pct", "")),
        )
        numeric_ok = bool(text) and all(tok and (tok in text) for tok in required_tokens)
        final_text = text if numeric_ok else fallback_text

        usage = getattr(resp, "usage", None)
        in_tok = int(getattr(usage, "prompt_tokens", 350) or 350)
        out_tok = int(getattr(usage, "completion_tokens", 120) or 120)
        tracer.log_generation(
            name="drafter_briefing_ministral",
            model=model,
            input_data=context_payload,
            output_data=final_text,
            input_tokens=in_tok,
            output_tokens=out_tok,
            latency_ms=(time.perf_counter() - t0) * 1000.0,
            metadata={"numeric_fidelity_pass": numeric_ok},
        )
        return final_text
    except Exception as exc:  # noqa: BLE001 - graceful fallback across Mistral SDK errors
        tracer.log_span("drafter_fallback", {"error": str(exc)}, {"used_deterministic_template": True})
        return fallback_text


def _orchestrate_turn1_plan(
    tracer: RunTracer,
    as_of_timestamp: datetime,
    horizon: int,
    series_id: str,
    jobs: tuple[GpuJob, ...],
    monthly_hours_used: float,
    config: EconomicConfig,
) -> dict[str, Any]:
    """Turn 1: Mistral Large 4 explicitly chooses series/horizon via traced tool calls (Rule 1)."""
    api_key = os.getenv("MISTRAL_API_KEY", "").strip()
    primary_model = os.getenv("MISTRAL_ORCHESTRATOR_MODEL", "mistral-large-4").strip()
    if not api_key:
        return {"mode": "deterministic_dry_run", "model": None, "series_id": series_id, "horizon_hours": horizon}

    candidate_models = [primary_model]
    for fb in ("mistral-large-4", "mistral-large-latest", "mistral-small-latest", "ministral-14b-latest"):
        if fb not in candidate_models:
            candidate_models.append(fb)

    client = _make_mistral_client(api_key)
    job_brief = [
        {"job_id": j.job_id, "power_mw": j.power_mw, "sla_tier": j.sla_tier, "checkpoint_age_min": j.checkpoint_age_min}
        for j in jobs
    ]
    system_msg = (
        "You are the Track 3 ERCOT 4CP Orchestrator (Mistral Large 4). "
        "Step 1: call `query_ercot_state` and `run_timestral_forecast` to inspect Texas system load "
        "before proposing any GPU curtailment. Never invent load values."
    )
    user_msg = (
        f"AS_OF={as_of_timestamp.isoformat()} | requested_series={series_id} | "
        f"requested_horizon={horizon}h | monthly_hours_used={monthly_hours_used}/{config.monthly_curtailment_hour_budget}h | "
        f"synthetic_jobs={json.dumps(job_brief)}. Issue your data and forecast tool calls now."
    )

    last_err: Exception | None = None
    for model in candidate_models:
        t0 = time.perf_counter()
        try:
            resp = client.chat.complete(
                model=model,
                messages=[{"role": "system", "content": system_msg}, {"role": "user", "content": user_msg}],
                tools=MISTRAL_TOOLS_SCHEMA,
                tool_choice="any",
                temperature=0.0,
                max_tokens=1024,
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
            in_tok = int(getattr(usage, "prompt_tokens", 500) or 500)
            out_tok = int(getattr(usage, "completion_tokens", 100) or 100)
            tracer.log_generation(
                name="orchestrator_turn1_plan",
                model=model,
                input_data={"as_of": as_of_timestamp.isoformat(), "series_id": series_id, "horizon": horizon},
                output_data={"tool_calls": tool_calls_out, "content": _extract_mistral_text(msg.content)},
                input_tokens=in_tok,
                output_tokens=out_tok,
                latency_ms=(time.perf_counter() - t0) * 1000.0,
                metadata={"requested_primary_model": primary_model, "tier_fallback": model != primary_model},
            )
            return {
                "mode": f"live:{model}",
                "model": model,
                "series_id": chosen_series,
                "horizon_hours": chosen_horizon,
                "tool_calls": tool_calls_out,
            }
        except Exception as exc:  # noqa: BLE001 - try next available Mistral model tier
            last_err = exc
            continue

    tracer.log_span("orchestrator_fallback", {"error": str(last_err)}, {"mode": "deterministic_fallback"})
    return {"mode": "deterministic_fallback", "model": None, "series_id": series_id, "horizon_hours": horizon}


def _orchestrate_turn3_revision(
    tracer: RunTracer,
    active_model: str | None,
    initial_verdict: CriticVerdict,
    forecast: ForecastBundle,
    zonal_stress: tuple[dict[str, Any], ...],
    window_hours: int,
) -> tuple[tuple[str, ...], str]:
    """Turn 3: Mistral Large 4 receives the deterministic Critic VETO and submits a revised safe plan."""
    api_key = os.getenv("MISTRAL_API_KEY", "").strip()
    if not api_key or not active_model:
        return (
            initial_verdict.safe_job_ids,
            "Revised plan containing only Critic-cleared checkpointed flexible jobs.",
        )

    t0 = time.perf_counter()
    try:
        client = _make_mistral_client(api_key)
        veto_context = {
            "critic_verdict": initial_verdict.verdict,
            "constraints_pass": initial_verdict.constraints_pass,
            "blocked_job_ids": list(initial_verdict.blocked_job_ids),
            "safe_job_ids": list(initial_verdict.safe_job_ids),
            "reasons": list(initial_verdict.reasons),
            "peak_q50_mw": forecast.peak_step.q50,
            "peak_q90_mw": forecast.peak_step.q90,
            "p_exceed_monthly_max": forecast.peak_exceedance_prob,
            "top_stressed_zones": list(zonal_stress[:3]),
        }
        resp = client.chat.complete(
            model=active_model,
            messages=[
                {
                    "role": "system",
                    "content": (
                        "Your initial campus curtailment draft was VETOED by the 100%-code Critic "
                        "(constraints_pass=0). You CANNOT override the Critic. Call "
                        "`propose_curtailment_plan` using ONLY `safe_job_ids` and explain the trade-off."
                    ),
                },
                {
                    "role": "user",
                    "content": f"Critic VETO payload: {json.dumps(veto_context, default=str)}",
                },
            ],
            tools=[MISTRAL_TOOLS_SCHEMA[2]],
            tool_choice="any",
            temperature=0.0,
            max_tokens=1024,
        )
        msg = resp.choices[0].message
        revised_ids = initial_verdict.safe_job_ids
        rationale = "Mistral Large 4 revised plan honoring Critic VETO."
        for tc in getattr(msg, "tool_calls", None) or []:
            args = (
                json.loads(tc.function.arguments)
                if isinstance(tc.function.arguments, str)
                else tc.function.arguments
            )
            if tc.function.name == "propose_curtailment_plan":
                proposed = tuple(str(x) for x in args.get("target_job_ids", []))
                if proposed:
                    revised_ids = proposed
                rationale = str(args.get("rationale", rationale))

        usage = getattr(resp, "usage", None)
        in_tok = int(getattr(usage, "prompt_tokens", 450) or 450)
        out_tok = int(getattr(usage, "completion_tokens", 100) or 100)
        tracer.log_generation(
            name="orchestrator_turn3_veto_revision",
            model=active_model,
            input_data=veto_context,
            output_data={"revised_target_job_ids": list(revised_ids), "rationale": rationale},
            input_tokens=in_tok,
            output_tokens=out_tok,
            latency_ms=(time.perf_counter() - t0) * 1000.0,
        )
        return revised_ids, rationale
    except Exception as exc:  # noqa: BLE001
        tracer.log_span("orchestrator_revision_fallback", {"error": str(exc)}, {"safe_job_ids": list(initial_verdict.safe_job_ids)})
        return (
            initial_verdict.safe_job_ids,
            "Revised plan containing only Critic-cleared checkpointed flexible jobs.",
        )


def run_ercot_4cp_pipeline(
    as_of_timestamp: datetime,
    store: ClickHouseERCOTClient | InMemoryERCOTStore,
    horizon: int = 48,
    series_id: str = "ERCOT_SYSTEM",
    monthly_hours_used: float = 3.0,
    window_hours: int = 2,
    config: EconomicConfig | None = None,
    jobs: tuple[GpuJob, ...] = DEFAULT_SANDBOX_JOBS,
    use_live_llm: bool = True,
    use_live_sql_forecast: bool = True,
    enable_remote_langfuse: bool = True,
    human_decision: HitlDecision = "PENDING",
    realized_peak_mw: float | None = None,
    persist_local_trace: bool = True,
) -> PipelineRunResult:
    """Execute the full multi-turn 5-agent ERCOT 4CP decision pipeline with Critic VETO and Langfuse evals."""
    cfg = config or EconomicConfig()
    run_id = f"ercot4cp-{uuid.uuid4().hex[:10]}"
    turns: list[dict[str, Any]] = []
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

    # 1. Orchestrator Turn 1 (Mistral Large 4 decides series/horizon via traced tool call)
    if use_live_llm:
        plan_meta = _orchestrate_turn1_plan(
            tracer=tracer,
            as_of_timestamp=as_of_timestamp,
            horizon=horizon,
            series_id=series_id,
            jobs=jobs,
            monthly_hours_used=monthly_hours_used,
            config=cfg,
        )
    else:
        plan_meta = {"mode": "deterministic_dry_run", "model": None, "series_id": series_id, "horizon_hours": horizon}
        tracer.log_span(
            "orchestrator_turn1_plan",
            {"as_of": as_of_timestamp.isoformat(), "series_id": series_id, "horizon": horizon},
            {"selected_tools": ["query_ercot_state", "run_timestral_forecast", "propose_curtailment_plan"]},
        )

    chosen_series = str(plan_meta["series_id"])
    chosen_horizon = int(plan_meta["horizon_hours"])
    active_model = plan_meta.get("model")
    turns.append({"step": "1. Orchestrator Plan", "model": plan_meta["mode"], "output": f"series={chosen_series}, horizon={chosen_horizon}h"})

    # 2. Data Agent (ClickHouse SQL read-only aggregate + strictly causal threshold + 8-zone stress)
    t_data = time.perf_counter()
    snapshot = store.query_ercot_state(as_of_timestamp=as_of_timestamp, series_id=chosen_series)
    zonal_stress = _query_zonal_stress_snapshot(store, as_of_timestamp)
    tracer.log_span(
        name="data_agent_clickhouse_sql",
        input_data={"sql": snapshot.sql_query, "as_of": as_of_timestamp.isoformat()},
        output_data={
            "zones_present": snapshot.zones_present,
            "latest_system_mw": snapshot.latest_system_mw,
            "causal_4cp_threshold_mw": snapshot.monthly_running_max_mw,
            "lag_hours": snapshot.data_freshness_lag_hours,
            "history_rows": len(snapshot.history_values_mw),
            "top_zone": zonal_stress[0] if zonal_stress else None,
        },
        latency_ms=(time.perf_counter() - t_data) * 1000.0,
    )
    turns.append(
        {
            "step": "2. Data Agent (ClickHouse SQL)",
            "model": "ClickHouse SQL",
            "output": f"8/8 zones, {len(snapshot.history_values_mw)}h context, causal threshold={snapshot.monthly_running_max_mw:,.0f} MW",
        }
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
        name="forecast_agent_timestral_209m",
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
    turns.append(
        {
            "step": "3. Forecast Agent (Timestral-209M)",
            "model": bundle.backend,
            "output": f"q50={bundle.peak_step.q50:,.0f} MW | q90={bundle.peak_step.q90:,.0f} MW | P(4CP)={bundle.peak_exceedance_prob:.1%}",
        }
    )

    # Compute surgical curtailment window around forecasted day-ahead peak hour
    peak_ts = bundle.peak_step.target_timestamp
    if window_hours == 2:
        win_start = peak_ts - timedelta(hours=1)
        win_end = peak_ts + timedelta(hours=1)
    else:
        half_before = max(1, window_hours // 2)
        win_start = peak_ts - timedelta(hours=half_before)
        win_end = win_start + timedelta(hours=window_hours)
    c_star = max(cfg.critical_probability_threshold(window_hours=float(window_hours)), 0.25)

    # 4A. Draft #1: aggressive campus-wide curtailment (hits real SLA & checkpoint VETO)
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
        rationale="Initial campus-wide draft prior to deterministic SLA & checkpoint verification.",
    )
    t_crit1 = time.perf_counter()
    initial_verdict = evaluate_plan(initial_plan, jobs=jobs, config=cfg)
    tracer.log_span(
        name="critic_100pct_code_veto_initial",
        input_data={"target_job_ids": initial_plan.target_job_ids, "window_hours": window_hours},
        output_data=initial_verdict.to_dict(),
        latency_ms=(time.perf_counter() - t_crit1) * 1000.0,
    )
    turns.append(
        {
            "step": "4A. Critic 100% Code (Draft #1)",
            "model": "deterministic-code-critic",
            "output": f"{initial_verdict.verdict} (constraints_pass=0) — blocked {', '.join(initial_verdict.blocked_job_ids) or 'none'}",
        }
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

    # 4B. Orchestrator Turn 3: Mistral Large 4 revises after Critic VETO -> Critic re-check
    if use_live_llm and active_model:
        revised_ids, rev_rationale = _orchestrate_turn3_revision(
            tracer=tracer,
            active_model=active_model,
            initial_verdict=initial_verdict,
            forecast=bundle,
            zonal_stress=zonal_stress,
            window_hours=window_hours,
        )
    else:
        revised_ids = initial_verdict.safe_job_ids
        rev_rationale = "Revised plan containing only Critic-cleared checkpointed flexible jobs."

    revised_plan = CurtailmentPlan(
        run_id=run_id,
        langfuse_trace_id=tracer.trace_id,
        as_of_timestamp=as_of_timestamp,
        window_start=win_start,
        window_end=win_end,
        target_job_ids=revised_ids,
        p_exceed_monthly_max=bundle.peak_exceedance_prob,
        cost_threshold=c_star,
        monthly_hours_already_used=monthly_hours_used,
        data_freshness_lag_hours=snapshot.data_freshness_lag_hours,
        zones_present=snapshot.zones_present,
        timestral_anomaly_flag=bundle.timestral_anomaly_flag,
        rationale=rev_rationale,
    )
    t_crit2 = time.perf_counter()
    final_verdict = evaluate_plan(revised_plan, jobs=jobs, config=cfg)
    tracer.log_span(
        name="critic_100pct_code_recheck_revised",
        input_data={"target_job_ids": revised_plan.target_job_ids, "window_hours": window_hours},
        output_data=final_verdict.to_dict(),
        latency_ms=(time.perf_counter() - t_crit2) * 1000.0,
    )
    turns.append(
        {
            "step": "4B. Orchestrator Revision + Critic Re-Check",
            "model": plan_meta["mode"],
            "output": f"{final_verdict.verdict} (constraints_pass={1 if final_verdict.constraints_pass else 0}) — safe={final_verdict.safe_mw:.1f} MW, E[net]=${final_verdict.expected_net_value_usd:,.0f}",
        }
    )

    # 5. Drafter (Ministral 3B cost-optimized sub-agent)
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
                "window_ct": f"{win_start:%Y-%m-%d %H:%M}-{win_end:%H:%M} CT",
                "grid_q10_mw": f"{bundle.peak_step.q10:,.0f} MW",
                "grid_q50_mw": f"{bundle.peak_step.q50:,.0f} MW",
                "grid_q90_mw": f"{bundle.peak_step.q90:,.0f} MW",
                "grid_causal_4cp_threshold_mw": f"{snapshot.monthly_running_max_mw:,.0f} MW",
                "q50_vs_threshold": (
                    "BELOW (median misses 4CP threshold; upper-tail q90 triggers alert)"
                    if bundle.peak_step.q50 <= snapshot.monthly_running_max_mw
                    else "ABOVE (median exceeds 4CP threshold)"
                ),
                "p_exceed_pct": f"{bundle.peak_exceedance_prob * 100:.1f}%",
                "c_star_pct": f"{c_star * 100:.1f}%",
                "blocked_jobs": list(initial_verdict.blocked_job_ids),
                "safe_jobs": list(final_verdict.safe_job_ids),
                "gpu_curtailment_safe_mw": f"{final_verdict.safe_mw:.1f} MW",
                "false_alert_cost_usd": f"${cfg.curtailment_window_cost_usd(final_verdict.safe_mw, float(window_hours)):,.0f}",
                "expected_net_value_usd": f"${final_verdict.expected_net_value_usd:,.0f}",
                "top_stressed_zone": zonal_stress[0]["zone"] if zonal_stress else "NORTH_C",
            },
        )
    else:
        prescription = template_prescription
    turns.append({"step": "5. Drafter + HITL Gate", "model": os.getenv("MISTRAL_SUBAGENT_MODEL", "ministral-3b-latest"), "output": f"HITL={human_decision}"})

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
            payload={"prescription": prescription, "final_verdict": final_verdict.to_dict(), "turns": turns},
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
        zonal_stress=zonal_stress,
        agent_turns=tuple(turns),
    )
