"""Zero-dependency HTTP JSON API server exposing the live ERCOT 4CP backend for any UI frontend.

Allows the UI team (React, Next.js, vanilla HTML/JS, Node, or Streamlit) to plug directly into:
- Live ClickHouse Cloud (:443) 1.24M ERCOT rows + 4 SQL analytics views
- Live Timestral-209M (21 quantiles, ~55 ms CPU)
- Live Mistral Large 4 + Ministral-14B multi-turn VETO loop (with deterministic numeric fidelity guard)
- Live Langfuse Cloud public traces + deterministic code evaluators + HITL ANNOTATION

Run:
  .venv/bin/python -m src.api --port 8000
"""

from __future__ import annotations

import argparse
import json
import logging
from datetime import datetime, timedelta
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

from src.agents import run_ercot_4cp_pipeline
from src.clickhouse_client import (
    ClickHouseERCOTClient,
    InMemoryERCOTStore,
    load_official_4cp_peaks,
)
from src.contracts import AgentOutputRecord, EconomicConfig, HitlDecision
from src.critic import DEFAULT_SANDBOX_JOBS
from src.observability import RunTracer

logger = logging.getLogger(__name__)
ROOT = Path(__file__).resolve().parent.parent
BACKTEST_JSON = ROOT / "data" / "backtest_results_2018_2020.json"
OOD_2024_JSON = ROOT / "data" / "stress_test_2024_ood.json"
WEATHER_ABLATION_JSON = ROOT / "data" / "weather_ablation_2020.json"
TIMESTRAL_ABLATION_JSON = ROOT / "data" / "timestral_superpowers_ablation.json"
MOONSHOT_JSON = ROOT / "data" / "moonshot_4summer_nasa_2880h.json"
# Static Optimistral Web UI (served read-only; strict path-traversal guard in `_send_static`)
FRONTEND_DIR = ROOT / "frontend"
FIGURES_DIR = ROOT / "outputs" / "forecasting" / "figures"
STATIC_CONTENT_TYPES: dict[str, str] = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".png": "image/png",
    ".svg": "image/svg+xml",
    ".json": "application/json; charset=utf-8",
}
# Authoritative in-memory ledger of executed runs so /api/hitl enforces real Critic verdicts
_RUN_REGISTRY: dict[str, dict[str, Any]] = {}

TEXAS_GPU_HUB_LABELS: dict[str, str] = {
    "NORTH_C": "NORTH_C · Dallas–Fort Worth",
    "COAST": "COAST · Houston",
    "SOUTH_C": "SOUTH_C · Austin / San Antonio",
    "WEST": "WEST · Abilene",
    "FAR_WEST": "FAR_WEST · Permian AI Hubs",
    "SOUTHERN": "SOUTHERN · Rio Grande",
    "EAST": "EAST · East Texas",
    "NORTH": "NORTH · North Texas",
}

SCENARIO_PRESETS: list[dict[str, Any]] = [
    {
        "id": "slide13_2020_06_08",
        "label": "VETO -> GO · Slide-13 Hero · 2020-06-08 (q50 missed 67.8 GW, 21q caught)",
        "as_of": "2020-06-08T06:00:00",
        "official_4cp_ct": "2020-06-08 18:00",
        "official_mw": 67839.0,
        "category": "slide13_win",
        "expected_verdict": "GO",
    },
    {
        "id": "calm_no_action_2020_07_02",
        "label": "NO-ACTION (Calm Day) · 2020-07-02 (P=7.8% < 25% — Critic blocks unnecessary shed)",
        "as_of": "2020-07-02T06:00:00",
        "official_4cp_ct": None,
        "official_mw": None,
        "category": "critic_no_action",
        "expected_verdict": "VETO",
    },
    {
        "id": "uri_abstain_2021_02_15",
        "label": "ABSTAIN (Winter Storm Uri) · 2021-02-15 (Timestral anomaly flag — censored grid emergency)",
        "as_of": "2021-02-15T06:00:00",
        "official_4cp_ct": None,
        "official_mw": None,
        "category": "critic_abstain",
        "expected_verdict": "ABSTAIN",
    },
    {
        "id": "slide13_2018_06_27",
        "label": "Slide-13 · 2018-06-27 (q50 missed 69.3 GW, 21q caught)",
        "as_of": "2018-06-27T06:00:00",
        "official_4cp_ct": "2018-06-27 17:00",
        "official_mw": 69255.0,
        "category": "slide13_win",
    },
    {
        "id": "audit_2018_09_19",
        "label": "15-min vs 1h Audit · 2018-09-19 (intra-hour spike)",
        "as_of": "2018-09-19T06:00:00",
        "official_4cp_ct": "2018-09-19 16:30",
        "official_mw": 64693.0,
        "category": "slide13_win",
    },
    {
        "id": "early_peak_2020_09_01",
        "label": "Early Peak Stress · 2020-09-01 (14:30 CT beats fixed 16-19h)",
        "as_of": "2020-09-01T06:00:00",
        "official_4cp_ct": "2020-09-01 14:30",
        "official_mw": 64829.0,
        "category": "stress_test",
    },
    {
        "id": "honest_miss_2019_07_30",
        "label": "Honest Miss · 2019-07-30 (sudden heatwave without weather)",
        "as_of": "2019-07-30T06:00:00",
        "official_4cp_ct": "2019-07-30 16:00",
        "official_mw": 70899.0,
        "category": "honest_miss",
    },
    {
        "id": "holdout_2021_07_26",
        "label": "Untouched 2021 Holdout · 2021-07-26",
        "as_of": "2021-07-26T06:00:00",
        "official_4cp_ct": "2021-07-26 17:00",
        "official_mw": 73022.0,
        "category": "holdout_2021",
    },
]


def _load_dotenv_if_present() -> None:
    try:
        from dotenv import load_dotenv  # type: ignore[import-not-found]

        load_dotenv(ROOT / ".env", override=True)
    except ImportError:
        pass


def get_backtest_payload() -> dict[str, Any]:
    """Return measured 2018-2020 backtest JSON enriched with live ClickHouse SQL views if reachable."""
    base: dict[str, Any] = (
        json.loads(BACKTEST_JSON.read_text(encoding="utf-8")) if BACKTEST_JSON.exists() else {}
    )
    sql_views: dict[str, Any] = {"connected": False}
    try:
        from src.clickhouse_io import get_write_client

        c = get_write_client(timeout_s=10)
        cal = c.query("SELECT * FROM v_ercot_backtest_calibration_sql").result_rows
        cqr_sql = c.query("SELECT * FROM v_ercot_cqr_vs_raw_sql").result_rows
        ood_sql = c.query("SELECT * FROM v_ercot_2024_ood_sql").result_rows
        score = c.query("SELECT * FROM v_ercot_policy_scoreboard_sql").result_rows
        zonal = c.query("SELECT * FROM v_ercot_zonal_stress_sql").result_rows
        align = c.query("SELECT * FROM v_ercot_4cp_alignment_audit_sql").result_rows
        tot_ercot = int(c.query("SELECT count() FROM ercot").result_rows[0][0])
        tot_rev = int(c.query("SELECT count() FROM ercot_observation_revisions").result_rows[0][0])
        sql_views = {
            "connected": True,
            "total_ercot_rows": tot_ercot + tot_rev,
            "total_forecast_rows": int(c.query("SELECT count() FROM forecasts").result_rows[0][0]),
            "total_series": int(c.query("SELECT uniqExact(series_id) FROM forecasts").result_rows[0][0]),
            "calibration_sql": [list(r) for r in cal],
            "cqr_vs_raw_sql": [list(r) for r in cqr_sql],
            "ood_2024_sql": [list(r) for r in ood_sql],
            "scoreboard_sql": [list(r) for r in score],
            "zonal_sql": [
                {
                    "zone_id": str(r[0]),
                    "origins": int(r[1]),
                    "forecast_rows": int(r[2]),
                    "zone_mae_mw": float(r[3]),
                    "max_q90_mw": float(r[4]),
                    "coverage_80": float(r[5]),
                }
                for r in zonal
            ],
            "alignment_sql": [
                {
                    "year": int(r[0]),
                    "month": int(r[1]),
                    "official_4cp_15m_ct": str(r[2]),
                    "official_mw": float(r[3]),
                    "ch_hourly_peak_ct": str(r[4]),
                    "ch_hourly_max_mw": float(r[5]),
                    "delta_mw": float(r[6]),
                    "status": str(r[7]),
                    "source": str(r[8]),
                }
                for r in align
            ],
        }
    except Exception as exc:  # noqa: BLE001 - serve cached backtest cleanly if CH offline
        sql_views["error"] = str(exc)

    return {
        "backtest_2018_2020": base,
        "clickhouse_sql_views": sql_views,
        "official_4cp_peaks": [
            {
                "year": p.year,
                "month": p.month,
                "interval_end_ct": p.interval_end_ct.isoformat(),
                "official_mw": p.official_mw,
                "source_doc": p.source_doc,
            }
            for p in load_official_4cp_peaks()
        ],
        "sandbox_jobs": [
            {
                "job_id": j.job_id,
                "cluster_name": j.cluster_name,
                "power_mw": j.power_mw,
                "gpu_count": j.gpu_count,
                "sla_tier": j.sla_tier,
                "flex_tier": j.flex_tier,
                "checkpoint_age_min": j.checkpoint_age_min,
                "is_synthetic": j.is_synthetic,
            }
            for j in DEFAULT_SANDBOX_JOBS
        ],
    }


def get_ood_2024_payload() -> dict[str, Any]:
    """Return the strictly separated Summer 2024 Out-Of-Distribution zero-shot stress test JSON."""
    if OOD_2024_JSON.exists():
        return json.loads(OOD_2024_JSON.read_text(encoding="utf-8"))
    return {"available": False, "note": "Run scripts/run_2024_ood_stress.py to generate."}


def get_weather_ablation_payload() -> dict[str, Any]:
    """Return the isolated NASA POWER + ClickHouse ASOF JOIN 3-arm Timestral-209M ablation JSON."""
    if WEATHER_ABLATION_JSON.exists():
        return json.loads(WEATHER_ABLATION_JSON.read_text(encoding="utf-8"))
    return {"available": False, "note": "Run `.venv/bin/python -m src.weather_ablation` to generate."}


def get_timestral_ablation_payload() -> dict[str, Any]:
    """Return the native Timestral-209M 4-arm 366-origin causal ablation JSON."""
    if TIMESTRAL_ABLATION_JSON.exists():
        return json.loads(TIMESTRAL_ABLATION_JSON.read_text(encoding="utf-8"))
    return {"available": False, "note": "Run `scripts/run_timestral_superpowers_ablation.py` to generate."}


def get_moonshot_payload() -> dict[str, Any]:
    """Return the 4-summer 2,880h + NASA POWER ClickHouse ASOF JOIN moonshot JSON."""
    if MOONSHOT_JSON.exists():
        return json.loads(MOONSHOT_JSON.read_text(encoding="utf-8"))
    return {"available": False, "note": "Run `scripts/run_moonshot_4summer_nasa_2880h.py` to generate."}


def _build_joint_zone_forecasts(
    store: ClickHouseERCOTClient | InMemoryERCOTStore,
    as_of: datetime,
    horizon: int,
    run_id: str,
    trace_id: str,
    dry_run: bool,
) -> tuple[list[dict[str, Any]], float]:
    """TOP ADD #1: Joint multivariate `(1, 8, 336)` Timestral-209M across all 8 ERCOT weather zones.

    Persists all 8 zones x horizon rows to ClickHouse `forecasts` and returns ISA-101 stress cards
    for the Texas SVG Choropleth Map (4CP decision remains strictly univariate on ERCOT_SYSTEM).
    """
    if dry_run or not isinstance(store, ClickHouseERCOTClient):
        fixture_zones = [
            ("NORTH_C", 21_400.0, 25_100.0, 26_900.0, 26_200.0),
            ("COAST", 16_800.0, 19_400.0, 20_650.0, 20_400.0),
            ("SOUTH_C", 10_100.0, 11_900.0, 12_650.0, 12_900.0),
            ("WEST", 2_150.0, 2_550.0, 2_760.0, 2_650.0),
            ("FAR_WEST", 3_950.0, 4_280.0, 4_520.0, 4_400.0),
            ("SOUTHERN", 4_900.0, 5_850.0, 6_250.0, 6_450.0),
            ("EAST", 2_250.0, 2_720.0, 2_900.0, 3_050.0),
            ("NORTH", 1_450.0, 1_780.0, 1_910.0, 2_050.0),
        ]
        peak_iso = (as_of + timedelta(hours=11)).isoformat()
        cards = []
        for z_id, cur_mw, q50, q90, p95 in fixture_zones:
            ratio = round(q90 / p95, 4)
            level = "CRITICAL" if ratio >= 1.02 else ("ELEVATED" if ratio >= 0.94 else "NORMAL")
            cards.append(
                {
                    "zone_id": z_id,
                    "gpu_hub_label": TEXAS_GPU_HUB_LABELS.get(z_id, z_id),
                    "current_mw": cur_mw,
                    "peak_q50_mw": q50,
                    "peak_q90_mw": q90,
                    "peak_timestamp": peak_iso,
                    "hist_p95_mw": p95,
                    "stress_ratio": ratio,
                    "stress_level": level,
                }
            )
        return cards, 0.0

    try:
        from src.timestral_engine import forecast_multivariate_zones

        as_of_s = as_of.strftime("%Y-%m-%d %H:%M:%S")
        start_s = (as_of - timedelta(hours=336)).strftime("%Y-%m-%d %H:%M:%S")
        rows = store.query(
            "zonal_multivariate_336h",
            f"""
            SELECT {store.series_col} AS zone_id, {store.timestamp_col} AS ts, {store.value_col} AS mw
            FROM {store.ercot_table}
            WHERE {store.timestamp_col} > toDateTime('{start_s}')
              AND {store.timestamp_col} <= toDateTime('{as_of_s}')
            ORDER BY zone_id ASC, ts ASC
            """,
        ).result_rows
        p95_rows = store.query(
            "zonal_causal_p95",
            f"""
            SELECT {store.series_col} AS zone_id, quantileExact(0.95)({store.value_col}) AS p95_mw
            FROM {store.ercot_table}
            WHERE {store.timestamp_col} <= toDateTime('{as_of_s}')
              AND toMonth({store.timestamp_col}) BETWEEN 6 AND 9
            GROUP BY zone_id
            """,
        ).result_rows
        p95_map = {str(r[0]): max(1.0, float(r[1])) for r in p95_rows}
        series_map: dict[str, list[float]] = {}
        for r in rows:
            series_map.setdefault(str(r[0]), []).append(float(r[2]))
        if len(series_map) < 8:
            return [], 0.0

        zone_pts_map, latency_ms = forecast_multivariate_zones(
            series_map,
            forecast_origin=as_of,
            horizon=horizon,
            run_id=run_id,
            langfuse_trace_id=trace_id,
            local_files_only=True,
        )
        all_z_pts = [pt for pts in zone_pts_map.values() for pt in pts]
        try:
            store.insert_forecasts(all_z_pts)
        except Exception as exc:  # noqa: BLE001 - non-fatal zonal storage
            logger.warning("Zonal multivariate insert skipped: %s", exc)

        cards: list[dict[str, Any]] = []
        for z_id in sorted(zone_pts_map.keys()):
            day_pts = zone_pts_map[z_id][:24]
            pk = max(day_pts, key=lambda p: p.q90)
            p95 = p95_map.get(z_id, max(1.0, pk.q90))
            ratio = round(pk.q90 / p95, 4)
            level = "CRITICAL" if ratio >= 1.02 else ("ELEVATED" if ratio >= 0.94 else "NORMAL")
            cards.append(
                {
                    "zone_id": z_id,
                    "gpu_hub_label": TEXAS_GPU_HUB_LABELS.get(z_id, z_id),
                    "current_mw": round(series_map[z_id][-1], 1),
                    "peak_q50_mw": round(pk.q50, 1),
                    "peak_q90_mw": round(pk.q90, 1),
                    "peak_timestamp": pk.target_timestamp.isoformat(),
                    "hist_p95_mw": round(p95, 1),
                    "stress_ratio": ratio,
                    "stress_level": level,
                }
            )
        cards.sort(key=lambda c: c["stress_ratio"], reverse=True)
        return cards, latency_ms
    except Exception as exc:  # noqa: BLE001 - optional enrichment never blocks primary forecast
        logger.warning("Joint multivariate 8-zone forecast skipped: %s", exc)
        return [], 0.0


def execute_run_payload(body: dict[str, Any]) -> dict[str, Any]:
    """Run the live (or dry-run) 5-agent pipeline and return complete chart + VETO + Langfuse JSON."""
    _load_dotenv_if_present()
    as_of = datetime.fromisoformat(str(body.get("as_of", "2020-06-08T06:00:00")))
    horizon = int(body.get("horizon", 48))
    window_hours = int(body.get("window_hours", 2))
    hours_used = float(body.get("monthly_hours_used", 4.0))
    dry_run = bool(body.get("dry_run", False))
    series_id = str(body.get("series_id", "ERCOT_SYSTEM"))
    apply_cqr = bool(body.get("apply_cqr_conformal", False))
    context_hours = max(168, min(2880, int(body.get("context_hours", 720))))

    cfg = EconomicConfig(
        tariff_4cp_usd_per_mw_year=float(body.get("tariff_4cp_usd_per_mw_year", 70_000.0)),
        flexible_mw=float(body.get("flexible_mw", 40.0)),
        curtailment_cost_usd_per_mwh=float(body.get("curtailment_cost_usd_per_mwh", 250.0)),
        monthly_curtailment_hour_budget=int(body.get("monthly_curtailment_hour_budget", 18)),
        peaks_per_year=int(body.get("peaks_per_year", 4)),
        marginal_peaker_tco2_per_mwh=float(body.get("marginal_peaker_tco2_per_mwh", 0.48)),
    )

    store: ClickHouseERCOTClient | InMemoryERCOTStore = (
        InMemoryERCOTStore() if dry_run else ClickHouseERCOTClient()
    )
    realized_map: dict[datetime, float] = {}
    if isinstance(store, ClickHouseERCOTClient):
        store.inspect_ercot_table()
        try:
            start_s = as_of.strftime("%Y-%m-%d %H:%M:%S")
            end_s = (as_of + timedelta(hours=horizon)).strftime("%Y-%m-%d %H:%M:%S")
            r_rows = store.query(
                "realized_overlay",
                f"""
                SELECT timestamp, system_mw
                FROM ercot_system_hourly
                WHERE timestamp > toDateTime('{start_s}')
                  AND timestamp <= toDateTime('{end_s}')
                ORDER BY timestamp ASC
                """,
            ).result_rows
            realized_map = {r[0].replace(tzinfo=None): float(r[1]) for r in r_rows}
        except Exception:  # noqa: BLE001 - optional post-hoc overlay
            realized_map = {}

    res = run_ercot_4cp_pipeline(
        as_of_timestamp=as_of,
        store=store,
        horizon=horizon,
        series_id=series_id,
        monthly_hours_used=hours_used,
        window_hours=window_hours,
        config=cfg,
        use_live_llm=not dry_run,
        use_live_sql_forecast=not dry_run,
        enable_remote_langfuse=not dry_run,
        human_decision="PENDING",
        apply_cqr_conformal=apply_cqr,
        context_hours=context_hours,
    )

    zone_forecasts, joint_zonal_ms = _build_joint_zone_forecasts(
        store=store,
        as_of=as_of,
        horizon=horizon,
        run_id=res.run_id,
        trace_id=res.langfuse_trace_id,
        dry_run=dry_run,
    )

    response_payload: dict[str, Any] = {
        "run_id": res.run_id,
        "langfuse_trace_id": res.langfuse_trace_id,
        "langfuse_url": res.langfuse_url,
        "orchestrator_mode": res.orchestrator_mode,
        "forecast_backend": res.forecast.backend,
        "as_of_timestamp": res.as_of_timestamp.isoformat(),
        "causal_4cp_threshold_mw": round(res.snapshot.monthly_running_max_mw, 1),
        "latest_system_mw": round(res.snapshot.latest_system_mw, 1),
        "zones_present": res.snapshot.zones_present,
        "zone_forecasts": zone_forecasts,
        "joint_multivariate_latency_ms": joint_zonal_ms,
        "peak_forecast": {
            "target_timestamp": res.forecast.peak_step.target_timestamp.isoformat(),
            "q05_mw": round(res.forecast.peak_step.q05, 1),
            "q10_mw": round(res.forecast.peak_step.q10, 1),
            "q50_mw": round(res.forecast.peak_step.q50, 1),
            "q90_mw": round(res.forecast.peak_step.q90, 1),
            "q95_mw": round(res.forecast.peak_step.q95, 1),
            "p_exceed_monthly_max": res.forecast.peak_exceedance_prob,
            "cost_threshold_c_star": round(res.revised_plan.cost_threshold, 4),
        },
        "window": {
            "start": res.revised_plan.window_start.isoformat(),
            "end": res.revised_plan.window_end.isoformat(),
            "hours": res.revised_plan.window_hours,
        },
        "initial_critic": res.initial_verdict.to_dict(),
        "final_critic": res.final_verdict.to_dict(),
        "operator_prescription": res.operator_prescription,
        "human_decision": res.human_decision,
        "total_cost_usd": res.total_cost_usd,
        "elapsed_ms": res.elapsed_ms,
        "context_hours": context_hours,
        "avoided_peaker_tco2": res.avoided_peaker_tco2,
        "projected_peaker_tco2": res.avoided_peaker_tco2,
        "co2_status": (
            "projected_pending_hitl"
            if (res.final_verdict.verdict == "GO" and res.final_verdict.constraints_pass and res.human_decision == "PENDING")
            else ("confirmed" if (res.final_verdict.verdict == "GO" and res.human_decision in ("APPROVED", "REDUCED")) else "none")
        ),
        "cqr_applied": res.cqr_applied,
        "agent_turns": list(res.agent_turns),
        "zonal_stress": list(res.zonal_stress),
        "langfuse_scores": list(res.scores),
        "sql": {"data_sql": res.snapshot.sql_query, "forecast_sql": res.forecast.sql_query},
        "forecast_series": [
            {
                "timestamp": p.target_timestamp.isoformat(),
                "horizon_step": p.horizon_step,
                "q05": round(p.q05, 1),
                "q10": round(p.q10, 1),
                "q50": round(p.q50, 1),
                "q90": round(p.q90, 1),
                "q95": round(p.q95, 1),
                "realized_mw": realized_map.get(p.target_timestamp),
            }
            for p in res.forecast.points
        ],
    }
    _RUN_REGISTRY[res.run_id] = {
        "langfuse_trace_id": res.langfuse_trace_id,
        "as_of_timestamp": res.as_of_timestamp,
        "series_id": res.series_id,
        "proposed_mw": res.initial_verdict.proposed_mw,
        "safe_mw": res.final_verdict.safe_mw,
        "window_start": res.revised_plan.window_start,
        "window_end": res.revised_plan.window_end,
        "p_exceed_max": res.forecast.peak_exceedance_prob,
        "cost_threshold": res.revised_plan.cost_threshold,
        "critic_verdict": res.final_verdict.verdict,
        "constraints_pass": bool(res.final_verdict.constraints_pass),
    }
    return response_payload


def record_hitl_payload(body: dict[str, Any]) -> dict[str, Any]:
    """Record operator HITL sandbox approval directly into ClickHouse + Langfuse ANNOTATION.

    Enforces deterministic Critic safety:
    - `decision` MUST be explicitly provided (`APPROVED`, `REDUCED`, or `REJECTED`); never defaults to APPROVED.
    - `APPROVED` / `REDUCED` are strictly rejected unless the recorded run passed Critic (`GO` + `constraints_pass=True`).
    """
    _load_dotenv_if_present()
    run_id = str(body.get("run_id", "")).strip()
    if not run_id:
        raise ValueError("Missing required field: run_id")
    raw_decision = str(body.get("decision", "")).strip().upper()
    if raw_decision not in ("APPROVED", "REDUCED", "REJECTED"):
        raise ValueError(
            "Explicit `decision` required: must be one of APPROVED, REDUCED, REJECTED (never defaults to APPROVED)."
        )
    decision: HitlDecision = raw_decision  # type: ignore[assignment]
    note = str(body.get("operator_note", "Operator HITL click via Web Cockpit"))
    dry_run = bool(body.get("dry_run", False))

    stored_run = _RUN_REGISTRY.get(run_id)
    if decision in ("APPROVED", "REDUCED"):
        if stored_run is None:
            raise PermissionError(
                f"Cannot grant {decision}: run_id `{run_id}` was not verified by this server's Critic."
            )
        if stored_run["critic_verdict"] != "GO" or not stored_run["constraints_pass"]:
            raise PermissionError(
                f"Cannot grant {decision}: deterministic Critic verdict is `{stored_run['critic_verdict']}` "
                f"(constraints_pass={stored_run['constraints_pass']}). Only REJECTED is permitted."
            )

    trace_id = str(
        stored_run["langfuse_trace_id"] if stored_run is not None else body.get("langfuse_trace_id", "")
    ).strip()
    if not trace_id:
        raise ValueError("Missing required field: langfuse_trace_id")

    verified_verdict = stored_run["critic_verdict"] if stored_run is not None else "VETO"
    verified_pass = bool(stored_run["constraints_pass"]) if stored_run is not None else False

    tracer = RunTracer(name="hitl_annotation", run_id=run_id, enable_remote=not dry_run)
    tracer.trace_id = trace_id
    score = tracer.record_hitl_annotation(decision, operator_note=note)
    tracer.flush()

    ch_saved = False
    if not dry_run:
        try:
            as_of = (
                stored_run["as_of_timestamp"]
                if stored_run is not None
                else datetime.fromisoformat(str(body.get("as_of_timestamp", "2020-06-08T06:00:00")))
            )
            win_start = (
                stored_run["window_start"]
                if stored_run is not None
                else datetime.fromisoformat(str(body.get("window_start", "2020-06-08T16:00:00")))
            )
            win_end = (
                stored_run["window_end"]
                if stored_run is not None
                else datetime.fromisoformat(str(body.get("window_end", "2020-06-08T18:00:00")))
            )
            ClickHouseERCOTClient().insert_agent_output(
                AgentOutputRecord(
                    run_id=run_id,
                    langfuse_trace_id=trace_id,
                    agent_role="hitl",
                    model_name="human-operator",
                    as_of_timestamp=as_of,
                    series_id=str(stored_run["series_id"] if stored_run else body.get("series_id", "ERCOT_SYSTEM")),
                    proposed_mw=float(stored_run["proposed_mw"] if stored_run else body.get("proposed_mw", 0.0)),
                    safe_mw=float(stored_run["safe_mw"] if stored_run else body.get("safe_mw", 0.0)),
                    window_start=win_start,
                    window_end=win_end,
                    p_exceed_max=float(stored_run["p_exceed_max"] if stored_run else body.get("p_exceed_max", 0.0)),
                    cost_threshold=float(
                        stored_run["cost_threshold"] if stored_run else body.get("cost_threshold", 0.25)
                    ),
                    critic_verdict=verified_verdict,
                    constraints_pass=verified_pass,
                    human_decision=decision,
                    payload={"operator_note": note, "annotation_score": score.value},
                )
            )
            ch_saved = True
        except Exception as exc:  # noqa: BLE001
            logger.warning("ClickHouse HITL persistence skipped: %s", exc)

    return {
        "status": "recorded",
        "run_id": run_id,
        "langfuse_trace_id": trace_id,
        "decision": decision,
        "critic_verdict": verified_verdict,
        "constraints_pass": verified_pass,
        "annotation_score": score.value,
        "clickhouse_persisted": ch_saved,
    }


def execute_timestral_udf_payload(body: dict[str, Any]) -> dict[str, Any]:
    """ClickHouse Cloud `url()` / ngrok HTTP UDF bridge for live Timestral-209M 21-quantile inference.

    Allows ClickHouse Cloud SQL (`SELECT * FROM url('https://<tunnel>/api/timestral-udf', 'JSONEachRow', ...)`)
    to invoke the local Timestral-209M 21-quantile model directly when ClickHouse Cloud has no native UDF.
    """
    from src.timestral_engine import forecast_hourly_series

    series_id = str(body.get("series_id", "ERCOT_SYSTEM"))
    horizon = max(1, min(168, int(body.get("horizon", 48))))
    as_of = datetime.fromisoformat(str(body.get("forecast_origin", "2020-06-08T06:00:00")))
    history = body.get("history")
    if not isinstance(history, list) or len(history) < 24:
        raise ValueError("`history` must be a numeric list of >= 24 hourly load values.")
    values = [float(x) for x in history]
    dry_run = bool(body.get("dry_run", False))

    if dry_run:
        last_v = values[-1]
        rows = [
            {
                "series_id": series_id,
                "forecast_origin": as_of.isoformat(),
                "target_timestamp": (as_of + timedelta(hours=h)).isoformat(),
                "horizon_step": h,
                "q05": round(last_v * 0.94, 1),
                "q10": round(last_v * 0.96, 1),
                "q50": round(last_v, 1),
                "q90": round(last_v * 1.05, 1),
                "q95": round(last_v * 1.07, 1),
                "quantiles_21": [round(last_v * (0.94 + 0.006 * i), 1) for i in range(21)],
                "latency_ms": 0.1,
                "backend": "dry_run_udf",
            }
            for h in range(1, horizon + 1)
        ]
        return {"backend": "dry_run_udf", "latency_ms": 0.1, "series_id": series_id, "rows": rows}

    fc_res = forecast_hourly_series(
        values,
        forecast_origin=as_of,
        horizon=horizon,
        run_id=f"ch-udf-{series_id}",
        langfuse_trace_id="clickhouse-url-udf",
        series_id=series_id,
        local_files_only=True,
    )
    rows = [
        {
            "series_id": p.series_id,
            "forecast_origin": p.forecast_origin.isoformat(),
            "target_timestamp": p.target_timestamp.isoformat(),
            "horizon_step": p.horizon_step,
            "q05": round(p.q05, 1),
            "q10": round(p.q10, 1),
            "q50": round(p.q50, 1),
            "q90": round(p.q90, 1),
            "q95": round(p.q95, 1),
            "quantiles_21": [round(q, 1) for q in p.quantiles_21],
            "latency_ms": fc_res.latency_ms,
            "backend": fc_res.backend,
        }
        for p in fc_res.points
    ]
    return {
        "backend": fc_res.backend,
        "latency_ms": fc_res.latency_ms,
        "series_id": series_id,
        "context_length": fc_res.context_length,
        "rows": rows,
    }


def execute_timestral_udf_get_rows(query_params: dict[str, list[str]]) -> list[dict[str, Any]]:
    """ClickHouse Cloud `SELECT * FROM url('.../api/timestral-udf?...', 'JSONEachRow')` GET handler.

    Returns one JSON object per forecast horizon step (ClickHouse `JSONEachRow` / NDJSON).
    """
    _load_dotenv_if_present()
    series_id = (query_params.get("series_id") or ["ERCOT_SYSTEM"])[0]
    as_of_s = (query_params.get("as_of") or ["2020-06-08T06:00:00"])[0]
    horizon = max(1, min(168, int((query_params.get("horizon") or ["48"])[0])))
    context_hours = max(24, min(2880, int((query_params.get("context_hours") or ["720"])[0])))
    dry_flag = (query_params.get("dry_run") or ["0"])[0].lower() in ("1", "true", "yes")
    as_of = datetime.fromisoformat(as_of_s)

    if dry_flag:
        store: ClickHouseERCOTClient | InMemoryERCOTStore = InMemoryERCOTStore()
    else:
        store = ClickHouseERCOTClient()
        store.inspect_ercot_table()
    snap = store.query_ercot_state(as_of_timestamp=as_of, history_hours=context_hours, series_id=series_id)
    out = execute_timestral_udf_payload(
        {
            "series_id": series_id,
            "forecast_origin": as_of.isoformat(),
            "horizon": horizon,
            "history": list(snap.history_values_mw),
            "dry_run": dry_flag,
        }
    )
    return list(out["rows"])


class ErcotApiHandler(BaseHTTPRequestHandler):
    """Minimal CORS-enabled JSON API handler for any frontend."""

    def _send_json(self, status: int, payload: Any) -> None:
        encoded = json.dumps(payload, default=str).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(encoded)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()
        self.wfile.write(encoded)

    def _send_ndjson(self, status: int, rows: list[dict[str, Any]]) -> None:
        encoded = ("\n".join(json.dumps(r, default=str) for r in rows) + ("\n" if rows else "")).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
        self.send_header("Content-Length", str(len(encoded)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(encoded)

    def _send_static(self, base_dir: Path, rel_name: str) -> None:
        """Serve one file from `base_dir`, rejecting any path that resolves outside it."""
        base = base_dir.resolve()
        rel = unquote(rel_name).lstrip("/")
        target = (base / rel).resolve() if rel else base
        content_type = STATIC_CONTENT_TYPES.get(target.suffix.lower())
        if not target.is_relative_to(base) or not target.is_file() or content_type is None:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Static file not found: {rel_name}"})
            return
        data = target.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)

    def do_OPTIONS(self) -> None:
        self._send_json(HTTPStatus.NO_CONTENT, {})

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        if path in ("/", "/index.html"):
            self._send_static(FRONTEND_DIR, "index.html")
        elif path.startswith("/static/"):
            self._send_static(FRONTEND_DIR, path[len("/static/") :])
        elif path.startswith("/figures/"):
            self._send_static(FIGURES_DIR, path[len("/figures/") :])
        elif path == "/api/health":
            self._send_json(HTTPStatus.OK, {"status": "ok", "track": "Track 3 - ERCOT 4CP"})
        elif path == "/api/scenarios":
            self._send_json(HTTPStatus.OK, {"scenarios": SCENARIO_PRESETS})
        elif path == "/api/backtest":
            self._send_json(HTTPStatus.OK, get_backtest_payload())
        elif path == "/api/ood2024":
            self._send_json(HTTPStatus.OK, get_ood_2024_payload())
        elif path == "/api/weather-ablation":
            self._send_json(HTTPStatus.OK, get_weather_ablation_payload())
        elif path == "/api/timestral-ablation":
            self._send_json(HTTPStatus.OK, get_timestral_ablation_payload())
        elif path == "/api/moonshot":
            self._send_json(HTTPStatus.OK, get_moonshot_payload())
        elif path == "/api/timestral-udf":
            try:
                q_params = parse_qs(urlparse(self.path).query)
                self._send_ndjson(HTTPStatus.OK, execute_timestral_udf_get_rows(q_params))
            except ValueError as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            except Exception as exc:  # noqa: BLE001
                self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})
        else:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Unknown GET route: {path}"})

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length) if length > 0 else b"{}"
        try:
            body = json.loads(raw.decode("utf-8"))
        except ValueError:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid JSON body"})
            return

        try:
            if path == "/api/run":
                self._send_json(HTTPStatus.OK, execute_run_payload(body))
            elif path == "/api/hitl":
                self._send_json(HTTPStatus.OK, record_hitl_payload(body))
            elif path == "/api/timestral-udf":
                self._send_json(HTTPStatus.OK, execute_timestral_udf_payload(body))
            else:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Unknown POST route: {path}"})
        except ValueError as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
        except PermissionError as exc:
            self._send_json(HTTPStatus.CONFLICT, {"error": str(exc)})
        except Exception as exc:  # noqa: BLE001
            self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})


def main() -> int:
    parser = argparse.ArgumentParser(description="Run COUPE LES GPU JSON API server for the UI team.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    _load_dotenv_if_present()
    server = ThreadingHTTPServer((args.host, args.port), ErcotApiHandler)
    print(f"COUPE LES GPU API listening on http://{args.host}:{args.port} (CORS enabled)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
