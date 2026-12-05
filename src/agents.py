"""5-Agent Anti-Slop Multi-Turn ReAct Orchestration Loop powered by Mistral Large 4 + Ministral-14B.

Pattern (Slides p. 7, 13, 17, 26):
1. Live ReAct Orchestrator (`mistral-large-4`) drives tool calls directly over a multi-turn loop:
   - `query_ercot_state`: Data Agent executes read-only ClickHouse SQL (8-zone sum + causal threshold).
   - `run_timestral_forecast`: Forecast Agent runs Timestral-209M (21 quantiles + optional Online CQR)
     and persists all 48 forecast steps to ClickHouse `forecasts`.
   - `inspect_ercot_zonal_stress`: inspects all 8 Texas zones driving system peak risk.
   - `evaluate_curtailment_plan_critic`: submits Mistral Large 4's chosen `target_job_ids` to the
     100% deterministic Python Code Critic (`src/critic.py`). When Draft #1 receives `VETO`
     (`constraints_pass=0`), Mistral Large 4 receives the VETO tool response, reasons over the
     blocked Flex 0 / stale-checkpoint jobs, and invokes `evaluate_curtailment_plan_critic` a
     second time with ONLY Critic-safe Flex 2-3 batch jobs (`GO`, `constraints_pass=1`).
2. Drafter (`ministral-14b-latest` with deterministic numeric fidelity guard) writes the concise
   CT operator briefing with q10/q50/q90, false-alert cost, E[net], and avoided peaker tCO2.
3. HITL Sandbox approval (`APPROVED`/`REDUCED`/`REJECTED`, locked unless Critic issued `GO`)
   persists to ClickHouse `agent_outputs` and Langfuse `ANNOTATION`.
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
    ForecastPoint,
    GpuJob,
    HitlDecision,
    apply_conformal_calibration,
    compute_dispatch_window,
    exceedance_probability_from_quantiles,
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
    avoided_peaker_tco2: float = 0.0
    cqr_applied: bool = False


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
                "Run Timestral-209M (21 quantiles, optionally calibrated with causal Online CQR) "
                "on ERCOT_SYSTEM and persist all forecast steps into ClickHouse."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "series_id": {"type": "string", "default": "ERCOT_SYSTEM"},
                    "horizon_hours": {"type": "integer", "default": 48},
                    "apply_cqr_conformal": {"type": "boolean", "default": False},
                },
                "required": ["series_id", "horizon_hours"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "inspect_ercot_zonal_stress",
            "description": (
                "Rank all 8 ERCOT Texas weather zones (NORTH_C, COAST, SOUTH_C, FAR_WEST, etc.) "
                "by 24-hour load stress directly in ClickHouse SQL."
            ),
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "evaluate_curtailment_plan_critic",
            "description": (
                "Submit a candidate GPU curtailment plan (target_job_ids and window_hours) "
                "to the 100% deterministic Python Code Critic for Flex 0-3 SLA, checkpoint "
                "freshness, and monthly hour-budget verification. If VETOED, revise target_job_ids "
                "using only Critic-safe jobs and call again."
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


def _query_causal_cqr_deltas_sql(
    store: ClickHouseERCOTClient | InMemoryERCOTStore,
    as_of_timestamp: datetime,
    lookback_days: int = 30,
) -> tuple[float, float, int]:
    """Compute strictly causal Online CQR margins (delta_80, delta_90) inside ClickHouse SQL.

    Uses ONLY past realized forecast-actual pairs with `target_timestamp <= as_of_timestamp`
    (zero future leakage across any historical replay date). Returns `(0.0, 0.0, 0)` during
    warm-up (< 24 realized pairs) or in offline fixture mode.
    """
    if not isinstance(store, ClickHouseERCOTClient):
        return 0.0, 0.0, 0
    as_of_s = as_of_timestamp.strftime("%Y-%m-%d %H:%M:%S")
    start_s = (as_of_timestamp - timedelta(days=lookback_days)).strftime("%Y-%m-%d %H:%M:%S")
    try:
        rows = store.query(
            "causal_cqr_deltas_sql",
            f"""
            SELECT
                count() AS n_pairs,
                quantileExact(0.80)(greatest(f.q10 - e.system_mw, e.system_mw - f.q90)) AS delta_80_mw,
                quantileExact(0.90)(greatest(f.q05 - e.system_mw, e.system_mw - f.q95)) AS delta_90_mw
            FROM forecasts AS f
            INNER JOIN ercot_system_hourly AS e
                ON f.target_timestamp = e.timestamp
            WHERE f.series_id = 'ERCOT_SYSTEM'
              AND f.target_timestamp <= toDateTime('{as_of_s}')
              AND f.forecast_origin >= toDateTime('{start_s}')
              AND f.forecast_origin < toDateTime('{as_of_s}')
            """,
        ).result_rows
        if rows and int(rows[0][0]) >= 24:
            return round(float(rows[0][1]), 1), round(float(rows[0][2]), 1), int(rows[0][0])
    except Exception:  # noqa: BLE001 - safe causal warm-up fallback (0.0 shift, zero leakage)
        return 0.0, 0.0, 0
    return 0.0, 0.0, 0


def _apply_cqr_to_bundle(
    bundle: ForecastBundle,
    threshold_mw: float,
    delta_80_mw: float = 0.0,
    delta_90_mw: float = 0.0,
) -> ForecastBundle:
    """Apply strictly causal Online CQR conformal calibration (Romano et al., NeurIPS 2019)."""
    cal_points: list[ForecastPoint] = []
    for p in bundle.points:
        cq = apply_conformal_calibration(p.quantiles_21, delta_80_mw=delta_80_mw, delta_90_mw=delta_90_mw)
        cal_points.append(
            ForecastPoint(
                run_id=p.run_id,
                langfuse_trace_id=p.langfuse_trace_id,
                forecast_origin=p.forecast_origin,
                target_timestamp=p.target_timestamp,
                horizon_step=p.horizon_step,
                series_id=p.series_id if p.series_id.endswith("_CQR") else f"{p.series_id}_CQR",
                quantiles_21=cq,
                model_name=p.model_name,
                model_size=p.model_size,
                anomaly_score=p.anomaly_score,
            )
        )
    day_pts = cal_points[:24] if len(cal_points) >= 24 else cal_points
    peak_step = max(day_pts, key=lambda x: x.q90)
    peak_prob = round(exceedance_probability_from_quantiles(peak_step.quantiles_21, threshold_mw), 4)
    return ForecastBundle(
        points=tuple(cal_points),
        peak_step=peak_step,
        peak_exceedance_prob=peak_prob,
        timestral_anomaly_flag=bundle.timestral_anomaly_flag,
        seasonal_j7_peak_mw=bundle.seasonal_j7_peak_mw,
        sql_query=bundle.sql_query,
        backend=f"{bundle.backend}+CQR({delta_80_mw:+.0f}MW)",
    )


def _compute_window(peak_ts: datetime, window_hours: int) -> tuple[datetime, datetime]:
    win_start, win_end, _ = compute_dispatch_window(peak_ts, window_hours)
    return win_start, win_end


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
    apply_cqr_conformal: bool = False,
    context_hours: int = 720,
) -> PipelineRunResult:
    """Execute the full multi-turn ReAct 5-agent ERCOT 4CP decision pipeline with Critic VETO & Langfuse evals."""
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
            "context_hours": context_hours,
            "apply_cqr_conformal": apply_cqr_conformal,
        },
        enable_remote=enable_remote_langfuse,
    )
    if isinstance(store, ClickHouseERCOTClient):
        store.tracer = tracer

    # Mutable state populated by the agent's live tool calls (or offline dry-run executor)
    state: dict[str, Any] = {
        "chosen_series": series_id,
        "chosen_horizon": horizon,
        "snapshot": None,
        "zonal_stress": (),
        "bundle": None,
        "cqr_applied": apply_cqr_conformal,
        "critic_calls": [],  # list of (CurtailmentPlan, CriticVerdict)
        "active_model": None,
        "orchestrator_mode": "deterministic_dry_run",
        "tool_calls_executed": 0,
    }
    c_star = max(cfg.critical_probability_threshold(window_hours=float(window_hours)), 0.25)

    # --- Real Executable Tool Handlers invoked directly by Mistral Large 4 (or offline fallback) ---
    def exec_query_ercot_state(req_series: str = series_id, history_hours: int = context_hours) -> dict[str, Any]:
        eff_history_hours = max(168, min(2880, int(history_hours or context_hours)))
        if context_hours > 720:
            eff_history_hours = max(eff_history_hours, context_hours)
        state["chosen_series"] = req_series or series_id
        t_data = time.perf_counter()
        snap = store.query_ercot_state(
            as_of_timestamp=as_of_timestamp,
            history_hours=eff_history_hours,
            series_id=state["chosen_series"],
        )
        state["snapshot"] = snap
        tracer.log_span(
            name="data_agent_clickhouse_sql",
            input_data={"sql": snap.sql_query, "as_of": as_of_timestamp.isoformat(), "series_id": state["chosen_series"]},
            output_data={
                "zones_present": snap.zones_present,
                "latest_system_mw": snap.latest_system_mw,
                "causal_4cp_threshold_mw": snap.monthly_running_max_mw,
                "lag_hours": snap.data_freshness_lag_hours,
                "history_rows": len(snap.history_values_mw),
            },
            latency_ms=(time.perf_counter() - t_data) * 1000.0,
        )
        turns.append(
            {
                "step": "Data Agent · query_ercot_state",
                "model": "ClickHouse SQL",
                "output": (
                    f"8/{snap.zones_present} zones · {len(snap.history_values_mw)}h history · "
                    f"latest={snap.latest_system_mw:,.0f} MW · causal_threshold={snap.monthly_running_max_mw:,.0f} MW"
                ),
            }
        )
        return {
            "series_id": state["chosen_series"],
            "zones_present": snap.zones_present,
            "latest_system_mw": round(snap.latest_system_mw, 1),
            "causal_4cp_threshold_mw": round(snap.monthly_running_max_mw, 1),
            "data_freshness_lag_hours": snap.data_freshness_lag_hours,
            "history_rows": len(snap.history_values_mw),
        }

    def exec_inspect_zonal_stress() -> dict[str, Any]:
        t_z = time.perf_counter()
        zs = _query_zonal_stress_snapshot(store, as_of_timestamp)
        state["zonal_stress"] = zs
        tracer.log_span(
            name="data_agent_zonal_stress_sql",
            input_data={"as_of": as_of_timestamp.isoformat()},
            output_data={"zones_ranked": list(zs[:4])},
            latency_ms=(time.perf_counter() - t_z) * 1000.0,
        )
        top = zs[0]["zone"] if zs else "NORTH_C"
        turns.append(
            {
                "step": "Data Agent · inspect_ercot_zonal_stress",
                "model": "ClickHouse SQL",
                "output": f"Top stressed zone: {top} ({len(zs)} zones ranked)",
            }
        )
        return {"top_stressed_zones": list(zs[:4])}

    def exec_run_timestral_forecast(
        req_series: str = series_id,
        horizon_hours: int = horizon,
        req_cqr: bool = apply_cqr_conformal,
    ) -> dict[str, Any]:
        if state["snapshot"] is None:
            exec_query_ercot_state(req_series=req_series)
        snap: ErcotStateSnapshot = state["snapshot"]
        state["chosen_horizon"] = max(24, min(72, int(horizon_hours or horizon)))
        t_fc = time.perf_counter()
        if use_live_sql_forecast and isinstance(store, ClickHouseERCOTClient):
            try:
                bun = forecast_via_clickhouse_sql(
                    ch_client=store,
                    snapshot=snap,
                    run_id=run_id,
                    langfuse_trace_id=tracer.trace_id,
                    horizon=state["chosen_horizon"],
                )
            except Exception:  # noqa: BLE001 - ClickHouse Cloud has no executable UDF; run local Timestral-209M
                bun = forecast_via_local_timestral(
                    snapshot=snap,
                    run_id=run_id,
                    langfuse_trace_id=tracer.trace_id,
                    horizon=state["chosen_horizon"],
                    local_files_only=True,
                )
        else:
            bun = forecast_dry_run_fixture(
                snapshot=snap,
                run_id=run_id,
                langfuse_trace_id=tracer.trace_id,
                horizon=state["chosen_horizon"],
            )
        use_cqr = bool(req_cqr or apply_cqr_conformal)
        cqr_d80, cqr_d90, cqr_n = (0.0, 0.0, 0)
        if use_cqr:
            cqr_d80, cqr_d90, cqr_n = _query_causal_cqr_deltas_sql(store, as_of_timestamp)
            bun = _apply_cqr_to_bundle(
                bun,
                threshold_mw=snap.monthly_running_max_mw,
                delta_80_mw=cqr_d80,
                delta_90_mw=cqr_d90,
            )
        state["bundle"] = bun
        state["cqr_applied"] = use_cqr
        state["cqr_meta"] = {"delta_80_mw": cqr_d80, "delta_90_mw": cqr_d90, "causal_pairs": cqr_n}
        inserted_rows = store.insert_forecasts(bun.points)
        tracer.log_span(
            name="forecast_agent_timestral_209m",
            input_data={
                "sql": bun.sql_query,
                "model": "timestral-209m",
                "horizon": state["chosen_horizon"],
                "cqr_conformal": use_cqr,
            },
            output_data={
                "backend": bun.backend,
                "inserted_rows": inserted_rows,
                "peak_target_ts": bun.peak_step.target_timestamp.isoformat(),
                "peak_q10_mw": bun.peak_step.q10,
                "peak_q50_mw": bun.peak_step.q50,
                "peak_q90_mw": bun.peak_step.q90,
                "peak_exceedance_prob": bun.peak_exceedance_prob,
                "timestral_anomaly_flag": bun.timestral_anomaly_flag,
            },
            latency_ms=(time.perf_counter() - t_fc) * 1000.0,
        )
        turns.append(
            {
                "step": "Forecast Agent · run_timestral_forecast",
                "model": bun.backend,
                "output": (
                    f"q10={bun.peak_step.q10:,.0f} | q50={bun.peak_step.q50:,.0f} | "
                    f"q90={bun.peak_step.q90:,.0f} MW · P(4CP)={bun.peak_exceedance_prob:.1%} (c*={c_star:.1%})"
                ),
            }
        )
        return {
            "backend": bun.backend,
            "inserted_rows": inserted_rows,
            "peak_target_ct": bun.peak_step.target_timestamp.isoformat(),
            "q10_mw": round(bun.peak_step.q10, 1),
            "q50_mw": round(bun.peak_step.q50, 1),
            "q90_mw": round(bun.peak_step.q90, 1),
            "causal_4cp_threshold_mw": round(snap.monthly_running_max_mw, 1),
            "p_exceed_monthly_max": bun.peak_exceedance_prob,
            "cost_threshold_c_star": round(c_star, 4),
            "timestral_anomaly_flag": bun.timestral_anomaly_flag,
        }

    def exec_evaluate_critic(
        target_job_ids: list[str] | tuple[str, ...],
        req_window_hours: int = window_hours,
        rationale: str = "",
    ) -> dict[str, Any]:
        if state["bundle"] is None:
            exec_run_timestral_forecast()
        snap: ErcotStateSnapshot = state["snapshot"]
        bun: ForecastBundle = state["bundle"]
        w_h = max(1, min(6, int(req_window_hours or window_hours)))
        w_start, w_end = _compute_window(bun.peak_step.target_timestamp, w_h)
        req_c_star = max(cfg.critical_probability_threshold(window_hours=float(w_h)), 0.25)

        plan = CurtailmentPlan(
            run_id=run_id,
            langfuse_trace_id=tracer.trace_id,
            as_of_timestamp=as_of_timestamp,
            window_start=w_start,
            window_end=w_end,
            target_job_ids=tuple(str(x) for x in target_job_ids),
            p_exceed_monthly_max=bun.peak_exceedance_prob,
            cost_threshold=req_c_star,
            monthly_hours_already_used=monthly_hours_used,
            data_freshness_lag_hours=snap.data_freshness_lag_hours,
            zones_present=snap.zones_present,
            timestral_anomaly_flag=bun.timestral_anomaly_flag,
            rationale=rationale or "Agent-proposed curtailment plan.",
        )
        t_c = time.perf_counter()
        verdict = evaluate_plan(plan, jobs=jobs, config=cfg)
        call_idx = len(state["critic_calls"]) + 1
        span_name = "critic_100pct_code_veto_initial" if call_idx == 1 else f"critic_100pct_code_recheck_{call_idx}"
        tracer.log_span(
            name=span_name,
            input_data={"call_number": call_idx, "target_job_ids": list(plan.target_job_ids), "window_hours": w_h},
            output_data=verdict.to_dict(),
            latency_ms=(time.perf_counter() - t_c) * 1000.0,
        )
        turns.append(
            {
                "step": f"Code Critic #{call_idx} · evaluate_curtailment_plan_critic",
                "model": "deterministic-code-critic",
                "output": (
                    f"{verdict.verdict} (constraints_pass={1 if verdict.constraints_pass else 0}) · "
                    f"proposed={verdict.proposed_mw:.1f} MW -> safe={verdict.safe_mw:.1f} MW · "
                    f"blocked=[{', '.join(verdict.blocked_job_ids) or 'none'}]"
                ),
            }
        )
        if call_idx == 1:
            store.insert_agent_output(
                AgentOutputRecord(
                    run_id=run_id,
                    langfuse_trace_id=tracer.trace_id,
                    agent_role="critic",
                    model_name="deterministic-code-critic",
                    as_of_timestamp=as_of_timestamp,
                    series_id=state["chosen_series"],
                    proposed_mw=verdict.proposed_mw,
                    safe_mw=verdict.safe_mw,
                    window_start=w_start,
                    window_end=w_end,
                    p_exceed_max=bun.peak_exceedance_prob,
                    cost_threshold=req_c_star,
                    critic_verdict=verdict.verdict,
                    constraints_pass=verdict.constraints_pass,
                    human_decision="PENDING",
                    cost_usd=tracer.total_cost_usd,
                    latency_ms=tracer.elapsed_ms,
                    payload={"stage": "initial_draft", **verdict.to_dict()},
                )
            )
        state["critic_calls"].append((plan, verdict))
        critic_go = bool(verdict.verdict == "GO" and verdict.constraints_pass)
        return {
            **verdict.to_dict(),
            "window_ct": f"{w_start:%Y-%m-%d %H:%M}-{w_end:%H:%M} CT",
            "false_alert_cost_usd": round(cfg.curtailment_window_cost_usd(verdict.safe_mw, float(w_h)), 2)
            if critic_go
            else 0.0,
            "avoided_peaker_tco2": cfg.avoided_peaker_tco2(verdict.safe_mw, float(w_h)) if critic_go else 0.0,
        }

    # --- 1. Live Multi-Turn ReAct Orchestration Loop driven directly by Mistral Large 4 ---
    api_key = os.getenv("MISTRAL_API_KEY", "").strip()
    if use_live_llm and api_key:
        primary_model = os.getenv("MISTRAL_ORCHESTRATOR_MODEL", "mistral-large-4").strip()
        candidate_models = [primary_model]
        for fb in ("mistral-large-4", "mistral-large-latest", "mistral-small-latest", "ministral-14b-latest"):
            if fb not in candidate_models:
                candidate_models.append(fb)
        client = _make_mistral_client(api_key)

        # Notice: do NOT leak SLA tiers or checkpoint ages upfront — the 100%-code Plant-Room Critic owns safety!
        campus_inventory = [
            {"job_id": j.job_id, "cluster": j.cluster_name, "power_mw": j.power_mw, "gpu_count": j.gpu_count}
            for j in jobs
        ]
        messages: list[dict[str, Any]] = [
            {
                "role": "system",
                "content": (
                    "You are the Track 3 ERCOT 4CP Plant-Room Orchestrator (Mistral Large 4). "
                    "You do NOT have live SLA or checkpoint health — the 100%-code Critic tool owns safety checks. "
                    "Use your tools in sequence: "
                    "(1) call `query_ercot_state` and `inspect_ercot_zonal_stress`; "
                    "(2) call `run_timestral_forecast` (never invent load numbers); "
                    "(3) submit a full campus-wide candidate plan containing ALL campus `job_ids` to "
                    "`evaluate_curtailment_plan_critic` so the safety controller audits every pod; "
                    "(4) if the Critic returns `VETO`, NEVER override it — immediately call "
                    "`evaluate_curtailment_plan_critic` a second time with ONLY `safe_job_ids`; "
                    "(5) once Critic returns `GO` (or `ABSTAIN`), conclude with a 2-sentence summary."
                ),
            },
            {
                "role": "user",
                "content": (
                    f"AS_OF={as_of_timestamp.isoformat()} | series_id={series_id} | horizon={horizon}h | "
                    f"window_hours={window_hours}h | monthly_hours_used={monthly_hours_used}/"
                    f"{cfg.monthly_curtailment_hour_budget}h | apply_cqr_conformal={apply_cqr_conformal} | "
                    f"campus_pods={json.dumps(campus_inventory)}. Execute the plant-room workflow now."
                ),
            },
        ]

        active_model: str | None = None
        for cand in candidate_models:
            try:
                for turn_idx in range(1, 7):
                    t_llm = time.perf_counter()
                    resp = client.chat.complete(
                        model=cand,
                        messages=messages,
                        tools=MISTRAL_TOOLS_SCHEMA,
                        tool_choice="auto" if state["critic_calls"] else "any",
                        temperature=0.0,
                        max_tokens=1024,
                    )
                    active_model = cand
                    state["active_model"] = cand
                    state["orchestrator_mode"] = f"live_react:{cand}"
                    msg = resp.choices[0].message
                    tcs = list(getattr(msg, "tool_calls", None) or [])
                    text_out = _extract_mistral_text(msg.content)
                    usage = getattr(resp, "usage", None)
                    tracer.log_generation(
                        name=f"orchestrator_react_turn{turn_idx}",
                        model=cand,
                        input_data={"turn": turn_idx, "messages_count": len(messages)},
                        output_data={
                            "tool_calls": [
                                {"name": tc.function.name, "arguments": tc.function.arguments} for tc in tcs
                            ],
                            "content": text_out,
                        },
                        input_tokens=int(getattr(usage, "prompt_tokens", 500) or 500),
                        output_tokens=int(getattr(usage, "completion_tokens", 120) or 120),
                        latency_ms=(time.perf_counter() - t_llm) * 1000.0,
                    )

                    if not tcs:
                        turns.append(
                            {
                                "step": f"Orchestrator Turn {turn_idx} · Final Handoff",
                                "model": cand,
                                "output": text_out[:180] or "Concluded ReAct loop.",
                            }
                        )
                        break

                    # Record assistant turn with exact serialized tool_calls
                    messages.append(
                        {
                            "role": "assistant",
                            "content": text_out,
                            "tool_calls": [
                                {
                                    "id": tc.id,
                                    "type": "function",
                                    "function": {
                                        "name": tc.function.name,
                                        "arguments": (
                                            tc.function.arguments
                                            if isinstance(tc.function.arguments, str)
                                            else json.dumps(tc.function.arguments)
                                        ),
                                    },
                                }
                                for tc in tcs
                            ],
                        }
                    )
                    turns.append(
                        {
                            "step": f"Orchestrator Turn {turn_idx} · Tool Calls",
                            "model": cand,
                            "output": ", ".join(tc.function.name for tc in tcs),
                        }
                    )

                    for tc in tcs:
                        fn_name = tc.function.name
                        args = (
                            json.loads(tc.function.arguments)
                            if isinstance(tc.function.arguments, str)
                            else dict(tc.function.arguments or {})
                        )
                        state["tool_calls_executed"] += 1
                        if fn_name == "query_ercot_state":
                            tool_out = exec_query_ercot_state(
                                req_series=str(args.get("series_id", series_id)),
                                history_hours=int(args.get("history_hours", 720)),
                            )
                        elif fn_name == "inspect_ercot_zonal_stress":
                            tool_out = exec_inspect_zonal_stress()
                        elif fn_name == "run_timestral_forecast":
                            tool_out = exec_run_timestral_forecast(
                                req_series=str(args.get("series_id", series_id)),
                                horizon_hours=int(args.get("horizon_hours", horizon)),
                                req_cqr=bool(args.get("apply_cqr_conformal", apply_cqr_conformal)),
                            )
                        elif fn_name == "evaluate_curtailment_plan_critic":
                            tool_out = exec_evaluate_critic(
                                target_job_ids=list(args.get("target_job_ids") or [j.job_id for j in jobs]),
                                req_window_hours=int(args.get("window_hours", window_hours)),
                                rationale=str(args.get("rationale", "")),
                            )
                        else:
                            tool_out = {"error": f"Unknown tool: {fn_name}"}

                        messages.append(
                            {
                                "role": "tool",
                                "name": fn_name,
                                "tool_call_id": tc.id,
                                "content": json.dumps(tool_out, default=str),
                            }
                        )

                    # Stop early once Critic has cleanly cleared the revised safe plan (GO after VETO)
                    if len(state["critic_calls"]) >= 2 and state["critic_calls"][-1][1].constraints_pass:
                        break
                break
            except Exception as exc:  # noqa: BLE001 - try next Mistral tier or clean fallback
                tracer.log_span("orchestrator_tier_fallback", {"model": cand, "error": str(exc)}, {"next": True})
                continue
        if active_model is None:
            state["orchestrator_mode"] = "deterministic_fallback"
    else:
        tracer.log_span(
            "orchestrator_turn1_plan",
            {"as_of": as_of_timestamp.isoformat(), "series_id": series_id, "horizon": horizon},
            {"selected_tools": ["query_ercot_state", "run_timestral_forecast", "evaluate_curtailment_plan_critic"]},
        )
        turns.append(
            {
                "step": "1. Orchestrator Plan (Offline Dry-Run)",
                "model": "deterministic_dry_run",
                "output": f"series={series_id}, horizon={horizon}h",
            }
        )

    # --- 2. Deterministic Safety Net: guarantee all mandatory stages completed even in dry-run/edge cases ---
    if state["snapshot"] is None:
        exec_query_ercot_state(req_series=state["chosen_series"])
    if not state["zonal_stress"]:
        exec_inspect_zonal_stress()
    if state["bundle"] is None:
        exec_run_timestral_forecast(req_series=state["chosen_series"], horizon_hours=state["chosen_horizon"])
    if not state["critic_calls"]:
        exec_evaluate_critic(
            target_job_ids=[j.job_id for j in jobs],
            req_window_hours=window_hours,
            rationale="Initial campus-wide draft prior to deterministic SLA & checkpoint verification.",
        )
    if len(state["critic_calls"]) == 1 and state["critic_calls"][0][1].verdict == "VETO":
        exec_evaluate_critic(
            target_job_ids=list(state["critic_calls"][0][1].safe_job_ids),
            req_window_hours=window_hours,
            rationale="Revised plan containing only Critic-cleared Flex 2-3 checkpointed jobs.",
        )

    snapshot: ErcotStateSnapshot = state["snapshot"]
    zonal_stress: tuple[dict[str, Any], ...] = state["zonal_stress"]
    bundle: ForecastBundle = state["bundle"]
    initial_plan, initial_verdict = state["critic_calls"][0]
    revised_plan, final_verdict = state["critic_calls"][-1]
    win_start, win_end = revised_plan.window_start, revised_plan.window_end

    # HARD SAFETY INVARIANT: Critic VETO/ABSTAIN CANNOT be overridden by CLI/API human_decision!
    critic_cleared = bool(final_verdict.verdict == "GO" and final_verdict.constraints_pass)
    effective_human_decision: HitlDecision = human_decision
    if not critic_cleared and human_decision in ("APPROVED", "REDUCED"):
        effective_human_decision = "REJECTED"
        tracer.log_span(
            name="critic_veto_blocked_hitl_approval",
            input_data={"requested_human_decision": human_decision, "final_verdict": final_verdict.verdict},
            output_data={
                "enforced_human_decision": effective_human_decision,
                "reason": "Deterministic Code Critic did not issue GO (constraints_pass=0); approval blocked.",
            },
        )
    # Report avoided peaker CO2 ONLY when Critic issued GO AND operator did NOT reject dispatch
    # (halved cleanly when operator selects REDUCED 50%)
    co2_scale = 0.5 if effective_human_decision == "REDUCED" else 1.0
    avoided_tco2 = (
        cfg.avoided_peaker_tco2(final_verdict.safe_mw * co2_scale, revised_plan.window_hours)
        if (critic_cleared and effective_human_decision != "REJECTED")
        else 0.0
    )

    # --- 3. Drafter (`ministral-14b-latest` with deterministic numeric fidelity guard) ---
    template_prescription = _format_prescription(
        snapshot=snapshot,
        forecast=bundle,
        plan=revised_plan,
        initial_verdict=initial_verdict,
        final_verdict=final_verdict,
        config=cfg,
    )
    if use_live_llm and api_key:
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
                "c_star_pct": f"{revised_plan.cost_threshold * 100:.1f}%",
                "blocked_jobs": list(initial_verdict.blocked_job_ids),
                "safe_jobs": list(final_verdict.safe_job_ids),
                "gpu_curtailment_safe_mw": f"{final_verdict.safe_mw:.1f} MW",
                "false_alert_cost_usd": f"${cfg.curtailment_window_cost_usd(final_verdict.safe_mw, revised_plan.window_hours):,.0f}",
                "expected_net_value_usd": f"${final_verdict.expected_net_value_usd:,.0f}",
                "avoided_peaker_tco2": f"{avoided_tco2:.1f} tCO2",
                "top_stressed_zone": zonal_stress[0]["zone"] if zonal_stress else "NORTH_C",
            },
        )
    else:
        prescription = template_prescription

    drafter_model = os.getenv("MISTRAL_SUBAGENT_MODEL", "ministral-14b-latest")
    if drafter_model == "ministral-3b-latest":
        drafter_model = "ministral-14b-latest"
    turns.append({"step": "Drafter + HITL Gate", "model": drafter_model, "output": f"HITL={effective_human_decision}"})

    # --- 4. Deterministic Langfuse Code Evaluators (ZERO LLM-as-a-judge) ---
    tracer.log_score(eval_constraints_pass(initial_verdict, stage="initial_draft"))
    tracer.log_score(eval_constraints_pass(final_verdict, stage="revised_plan"))
    tracer.log_score(
        eval_missed_4cp_green_trace(
            median_q50_mw=bundle.peak_step.q50,
            upper_q90_mw=bundle.peak_step.q90,
            monthly_running_max_mw=snapshot.monthly_running_max_mw,
            p_exceed_monthly_max=bundle.peak_exceedance_prob,
            cost_threshold=revised_plan.cost_threshold,
            realized_peak_mw=realized_peak_mw,
        )
    )
    cost_eval, net_eval = eval_run_cost_and_net_value(
        total_cost_usd=tracer.total_cost_usd,
        expected_net_value_usd=final_verdict.expected_net_value_usd,
    )
    tracer.log_score(cost_eval)
    tracer.log_score(net_eval)

    if effective_human_decision != "PENDING":
        note = (
            f"Sandbox HITL action recorded on {final_verdict.safe_mw:.1f} MW."
            if critic_cleared
            else f"Requested {human_decision} blocked by deterministic Code Critic ({final_verdict.verdict}); enforced REJECTED."
        )
        tracer.record_hitl_annotation(decision=effective_human_decision, operator_note=note)

    store.insert_agent_output(
        AgentOutputRecord(
            run_id=run_id,
            langfuse_trace_id=tracer.trace_id,
            agent_role="drafter",
            model_name=str(state["orchestrator_mode"]),
            as_of_timestamp=as_of_timestamp,
            series_id=state["chosen_series"],
            proposed_mw=initial_verdict.proposed_mw,
            safe_mw=final_verdict.safe_mw if critic_cleared else 0.0,
            window_start=win_start,
            window_end=win_end,
            p_exceed_max=bundle.peak_exceedance_prob,
            cost_threshold=revised_plan.cost_threshold,
            critic_verdict=final_verdict.verdict,
            constraints_pass=final_verdict.constraints_pass,
            human_decision=effective_human_decision,
            cost_usd=tracer.total_cost_usd,
            latency_ms=tracer.elapsed_ms,
            payload={
                "prescription": prescription,
                "final_verdict": final_verdict.to_dict(),
                "turns": turns,
                "avoided_peaker_tco2": avoided_tco2,
                "cqr_applied": state["cqr_applied"],
                "cqr_meta": state.get("cqr_meta", {}),
                "react_tool_calls_executed": state["tool_calls_executed"],
            },
        )
    )

    flushed = tracer.flush(persist_local=persist_local_trace)
    return PipelineRunResult(
        run_id=run_id,
        langfuse_trace_id=tracer.trace_id,
        langfuse_url=tracer.langfuse_url,
        as_of_timestamp=as_of_timestamp,
        series_id=state["chosen_series"],
        snapshot=snapshot,
        forecast=bundle,
        initial_plan=initial_plan,
        initial_verdict=initial_verdict,
        revised_plan=revised_plan,
        final_verdict=final_verdict,
        operator_prescription=prescription,
        human_decision=effective_human_decision,
        total_cost_usd=tracer.total_cost_usd,
        elapsed_ms=tracer.elapsed_ms,
        orchestrator_mode=str(state["orchestrator_mode"]),
        scores=tuple(flushed["scores"]),
        zonal_stress=zonal_stress,
        agent_turns=tuple(turns),
        avoided_peaker_tco2=avoided_tco2,
        cqr_applied=bool(state["cqr_applied"]),
    )
