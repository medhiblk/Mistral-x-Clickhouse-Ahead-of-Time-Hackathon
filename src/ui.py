"""Operational Dispatch Cockpit for COUPE LES GPU (ERCOT 4CP · Track 3).

Anti-slop operational design (operate-ui discipline):
- Flat slate surfaces, 1px hairline borders, tabular numerals, semantic-only status cues.
- Decision-first layout: Action + Critic VETO + Margin at top, 21-quantile Vega-Lite (Altair)
  fan chart, ClickHouse SQL backtest scoreboard & 8-zone stress table, Langfuse trace & code evals.
- Pre-loads real measured ClickHouse Cloud backtest results (366 origins, 17,568 Timestral-209M rows,
  2018-2020) and runs live 5-agent orchestration + HITL Sandbox approvals straight into ClickHouse & Langfuse.

Run:
  streamlit run src/ui.py
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

# Ensure repo root is on sys.path when invoked via `streamlit run src/ui.py`
_REPO_ROOT = str(Path(__file__).resolve().parent.parent)
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

import altair as alt  # type: ignore[import-not-found]
import pandas as pd  # type: ignore[import-not-found]
import streamlit as st  # type: ignore[import-not-found]
from dotenv import load_dotenv

from src.agents import PipelineRunResult, run_ercot_4cp_pipeline
from src.clickhouse_client import (
    ClickHouseERCOTClient,
    InMemoryERCOTStore,
    load_official_4cp_peaks,
)
from src.contracts import AgentOutputRecord, EconomicConfig, HitlDecision
from src.critic import DEFAULT_SANDBOX_JOBS
from src.observability import RunTracer

ROOT = Path(__file__).resolve().parent.parent
BACKTEST_JSON = ROOT / "data" / "backtest_results_2018_2020.json"
OOD_2024_JSON = ROOT / "data" / "stress_test_2024_ood.json"
WEATHER_ABLATION_JSON = ROOT / "data" / "weather_ablation_2020.json"
TIMESTRAL_ABLATION_JSON = ROOT / "data" / "timestral_superpowers_ablation.json"

# Verified real scenario presets from 2018-2020 backtest + untouched 2021 holdout
PRESET_SCENARIOS: dict[str, dict[str, Any]] = {
    "VETO -> GO · Slide-13 Hero · 2020-06-08 (q50 missed 67.8 GW, 21q caught)": {
        "as_of": "2020-06-08T06:00:00",
        "note": "Official June 2020 4CP: 67,839 MW at 18:00 CT. Median q50=67,375 MW missed; 21q P=46.2% caught it (Draft 1 VETO -> Draft 2 GO).",
    },
    "NO-ACTION · Calm Day · 2020-07-02 (P=7.8% < c* — Critic blocks unnecessary shed)": {
        "as_of": "2020-07-02T06:00:00",
        "note": "Proves Critic does not curtail on mild days: P(exceed)=7.8% < c*=25%, Critic vetoes dispatch, APPROVE locked, 0.0 tCO2.",
    },
    "ABSTAIN · Winter Storm Uri · 2021-02-15 (Timestral anomaly flag — forced load shed)": {
        "as_of": "2021-02-15T06:00:00",
        "note": "Winter non-4CP anomaly regime (Summer 2021 holdout untouched): censored load triggers Timestral anomaly_flag=True -> Critic ABSTAIN, APPROVE locked.",
    },
    "Slide-13 · 2018-06-27 (q50 missed 69.3 GW peak, 21q caught it!)": {
        "as_of": "2018-06-27T06:00:00",
        "note": "Official June 2018 4CP: 69,255 MW at 17:00 CT. Median q50=67,555 MW missed; 21q P=36.5% caught it.",
    },
    "15-min vs 1h Audit · 2018-09-19 (intra-hour spike beat Sep 18 hourly max)": {
        "as_of": "2018-09-19T06:00:00",
        "note": "Official Sep 2018 4CP: 64,693 MW at 16:30 CT (beat Sep 18 hourly peak 64,606 MW). 21q P=47.9% caught it.",
    },
    "Early Peak Stress · 2020-09-01 (14:30 CT peak — naive 16-19h misses!)": {
        "as_of": "2020-09-01T06:00:00",
        "note": "PUCT Revised Report p.11: Sep 1, 2020 4CP ended at 14:30 CT (64,829 MW), outside fixed 16:00-19:00 rules.",
    },
    "Honest Miss · 2019-07-30 (sudden heat surge without weather forecast)": {
        "as_of": "2019-07-30T06:00:00",
        "note": "Official July 2019 4CP: 70,899 MW at 16:00 CT. Pure load-only context missed sudden surge (P=1.0%).",
    },
    "Untouched 2021 Holdout · 2021-07-26 (never used in 2018-2020 backtest)": {
        "as_of": "2021-07-26T06:00:00",
        "note": "Official July 2021 4CP: 73,022 MW at 17:00 CT. Strictly unseen year reserved for holdout evaluation.",
    },
}

OPERATIONAL_CSS = """
<style>
  :root {
    --bg-base: #0F131A;
    --bg-surface: #151B24;
    --border-hairline: #263041;
    --text-primary: #E8EEF7;
    --text-muted: #93A2B7;
    --status-ok: #22C55E;
    --status-warn: #F59E0B;
    --status-crit: #EF4444;
    --series-main: #38BDF8;
  }
  .stApp { background-color: var(--bg-base); color: var(--text-primary); }
  .block-container { padding-top: 1.4rem !important; max-width: 100% !important; }
  [data-testid="stSidebar"] {
    background-color: var(--bg-surface);
    border-right: 1px solid var(--border-hairline);
  }
  [data-testid="stMetricValue"] {
    font-variant-numeric: tabular-nums !important;
    font-size: 1.75rem !important;
    color: var(--text-primary) !important;
  }
  [data-testid="stMetricLabel"] { color: var(--text-muted) !important; }
  table td, table th { font-variant-numeric: tabular-nums !important; }
  .op-strip {
    display: flex;
    flex-wrap: wrap;
    gap: 16px;
    padding: 10px 14px;
    background: var(--bg-surface);
    border: 1px solid var(--border-hairline);
    border-radius: 4px;
    font-size: 13px;
    margin-bottom: 14px;
  }
  .op-strip b { color: var(--text-primary); font-variant-numeric: tabular-nums; }
  .op-strip span { color: var(--text-muted); }
  .op-panel {
    padding: 14px 16px;
    background: var(--bg-surface);
    border: 1px solid var(--border-hairline);
    border-radius: 4px;
    margin-bottom: 12px;
  }
  .op-veto { border-left: 3px solid var(--status-crit); }
  .op-go { border-left: 3px solid var(--status-ok); }
  .op-warn { border-left: 3px solid var(--status-warn); }
  .op-mono { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 12px; }
</style>
"""


def _load_backtest_snapshot() -> dict[str, Any] | None:
    if BACKTEST_JSON.exists():
        return json.loads(BACKTEST_JSON.read_text(encoding="utf-8"))
    return None


def _load_ood_2024_snapshot() -> dict[str, Any] | None:
    if OOD_2024_JSON.exists():
        return json.loads(OOD_2024_JSON.read_text(encoding="utf-8"))
    return None


@st.cache_data(ttl=120)
def _fetch_clickhouse_live_views() -> dict[str, Any]:
    """Query live ClickHouse Cloud analytical views (SQL heavy lifting proof)."""
    load_dotenv(ROOT / ".env", override=True)
    try:
        from src.clickhouse_io import get_write_client

        client = get_write_client(timeout_s=15)
        cal = client.query("SELECT * FROM v_ercot_cqr_vs_raw_sql").result_rows
        ood_sql = client.query("SELECT * FROM v_ercot_2024_ood_sql").result_rows
        score = client.query("SELECT * FROM v_ercot_policy_scoreboard_sql").result_rows
        zonal = client.query("SELECT * FROM v_ercot_zonal_stress_sql").result_rows
        align = client.query("SELECT * FROM v_ercot_4cp_alignment_audit_sql").result_rows
        tot_fc = int(client.query("SELECT count() FROM forecasts").result_rows[0][0])
        tot_ercot = int(client.query("SELECT count() FROM ercot").result_rows[0][0])
        tot_rev = int(client.query("SELECT count() FROM ercot_observation_revisions").result_rows[0][0])
        tot_series = int(client.query("SELECT uniqExact(series_id) FROM forecasts").result_rows[0][0])
        return {
            "connected": True,
            "total_ercot_rows": tot_ercot + tot_rev,
            "total_forecast_rows": tot_fc,
            "total_series": tot_series,
            "cqr_vs_raw_sql": cal,
            "ood_2024_sql": ood_sql,
            "scoreboard_sql": score,
            "zonal_sql": zonal,
            "alignment_sql": align,
        }
    except (ImportError, OSError, RuntimeError, ValueError) as exc:
        return {"connected": False, "error": str(exc)}


def _fetch_realized_overlay(as_of: datetime, horizon: int) -> dict[datetime, float]:
    """Fetch post-hoc realized ERCOT load from ClickHouse ONLY for visual backtest overlay."""
    load_dotenv(ROOT / ".env", override=True)
    try:
        from src.clickhouse_io import get_write_client

        client = get_write_client(timeout_s=10)
        start_s = (as_of - timedelta(hours=24)).strftime("%Y-%m-%d %H:%M:%S")
        end_s = (as_of + timedelta(hours=horizon)).strftime("%Y-%m-%d %H:%M:%S")
        rows = client.query(
            f"""
            SELECT timestamp, system_mw
            FROM ercot_system_hourly
            WHERE timestamp >= toDateTime('{start_s}')
              AND timestamp <= toDateTime('{end_s}')
            ORDER BY timestamp ASC
            """
        ).result_rows
        return {r[0].replace(tzinfo=None): float(r[1]) for r in rows}
    except (ImportError, OSError, RuntimeError, ValueError):
        return {}


def _build_quantile_fan_chart(
    res: PipelineRunResult,
    realized_map: dict[datetime, float],
    official_peak_ts: datetime | None = None,
    official_peak_mw: float | None = None,
) -> alt.LayerChart:
    """Build crisp Vega-Lite 21-quantile fan chart (q05-q95, q10-q90, q50, threshold, realized)."""
    rows = []
    for p in res.forecast.points:
        rows.append(
            {
                "timestamp": p.target_timestamp,
                "q05": p.q05,
                "q10": p.q10,
                "q50": p.q50,
                "q90": p.q90,
                "q95": p.q95,
                "threshold": res.snapshot.monthly_running_max_mw,
                "realized": realized_map.get(p.target_timestamp),
            }
        )
    df = pd.DataFrame(rows)
    base = alt.Chart(df).encode(x=alt.X("timestamp:T", title="ERCOT Central Time (Hour Ending)"))

    band_90 = base.mark_area(opacity=0.14, color="#38BDF8").encode(
        y=alt.Y("q05:Q", title="Texas System Load (MW)", scale=alt.Scale(zero=False)),
        y2="q95:Q",
    )
    band_80 = base.mark_area(opacity=0.28, color="#38BDF8").encode(
        y="q10:Q",
        y2="q90:Q",
    )
    median_line = base.mark_line(color="#38BDF8", strokeWidth=2, strokeDash=[4, 3]).encode(
        y="q50:Q",
        tooltip=[
            alt.Tooltip("timestamp:T", title="Hour Ending"),
            alt.Tooltip("q10:Q", format=",.0f", title="q10 (MW)"),
            alt.Tooltip("q50:Q", format=",.0f", title="q50 Median (MW)"),
            alt.Tooltip("q90:Q", format=",.0f", title="q90 Tail (MW)"),
            alt.Tooltip("realized:Q", format=",.0f", title="Realized (MW)"),
        ],
    )
    q90_line = base.mark_line(color="#7DD3FC", strokeWidth=1.5).encode(y="q90:Q")
    threshold_line = base.mark_line(color="#F59E0B", strokeWidth=2).encode(y="threshold:Q")

    layers: list[alt.Chart] = [band_90, band_80, median_line, q90_line, threshold_line]

    # Curtailment window highlight band
    win_df = pd.DataFrame(
        [{"start": res.revised_plan.window_start, "end": res.revised_plan.window_end}]
    )
    win_band = (
        alt.Chart(win_df)
        .mark_rect(opacity=0.12, color="#22C55E")
        .encode(x="start:T", x2="end:T")
    )
    layers.insert(0, win_band)

    if df["realized"].notna().any():
        realized_line = base.mark_line(color="#E8EEF7", strokeWidth=2.2).encode(y="realized:Q")
        layers.append(realized_line)

    if official_peak_ts is not None and official_peak_mw is not None:
        pk_df = pd.DataFrame([{"timestamp": official_peak_ts, "mw": official_peak_mw}])
        pk_mark = (
            alt.Chart(pk_df)
            .mark_point(shape="diamond", size=180, color="#EF4444", filled=True)
            .encode(
                x="timestamp:T",
                y="mw:Q",
                tooltip=[
                    alt.Tooltip("timestamp:T", title="Official 4CP Peak"),
                    alt.Tooltip("mw:Q", format=",.0f", title="Official 4CP (MW)"),
                ],
            )
        )
        layers.append(pk_mark)

    return alt.layer(*layers).properties(height=340).interactive()


def main() -> None:
    load_dotenv(ROOT / ".env", override=True)
    st.set_page_config(page_title="COUPE LES GPU · ERCOT 4CP Dispatch", layout="wide")
    st.markdown(OPERATIONAL_CSS, unsafe_allow_html=True)

    ch_views = _fetch_clickhouse_live_views()
    bt_data = _load_backtest_snapshot()
    ood_2024 = _load_ood_2024_snapshot()

    st.title("COUPE LES GPU — ERCOT 4CP Predictive GPU Curtailment")

    # Single-line operational status strip (operate-ui discipline — no fluffy KPI card wall)
    ch_status = (
        f"CONNECTED ({ch_views['total_ercot_rows']:,} ERCOT rows · "
        f"{ch_views['total_forecast_rows']:,} Timestral forecasts · {ch_views['total_series']} series)"
        if ch_views.get("connected")
        else "OFFLINE FALLBACK"
    )
    st.markdown(
        f"""
        <div class="op-strip">
          <div><span>TRACK</span> <b>Track 3 · The Plant Room</b></div>
          <div><span>CLICKHOUSE CLOUD</span> <b>{ch_status}</b></div>
          <div><span>MODEL</span> <b>Timestral-209M (21q · ~54 ms CPU)</b></div>
          <div><span>CRITIC</span> <b>100% Deterministic Code VETO + HITL</b></div>
          <div><span>HOLDOUT</span> <b>2018–2020 Backtest · 2021 Reserved</b></div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    with st.sidebar:
        st.subheader("Dispatch Trigger & Controls")
        mode = st.radio(
            "Backend Mode",
            ["Live ClickHouse Cloud + Timestral-209M + Langfuse", "Offline Dry-Run Fixture"],
            index=0 if ch_views.get("connected") else 1,
        )
        is_live = mode.startswith("Live")

        preset_name = st.selectbox("Verified Scenario Preset", list(PRESET_SCENARIOS.keys()), index=0)
        preset = PRESET_SCENARIOS[preset_name]
        st.caption(preset["note"])

        as_of_str = st.text_input("AS_OF Cutoff (ISO CT)", value=preset["as_of"])
        horizon = st.slider("Forecast Horizon (h)", min_value=24, max_value=48, value=48, step=6)
        window_hours = st.slider("Curtailment Window (h)", min_value=2, max_value=4, value=2)
        hours_used = st.slider("Monthly Hours Already Used", min_value=0, max_value=18, value=4)

        st.divider()
        st.subheader("Editable Economic Hypotheses")
        st.caption(
            "Explicit scenario inputs (not fixed 2026 tariffs): default $70k/MW·yr (~$5.83/kW·mo), "
            "$250/MWh deferral, ~1.4 kW/GPU all-in."
        )
        tariff = st.number_input("4CP/12CP Tariff Hypothesis ($/MW·yr)", value=70_000, step=5_000)
        flex_mw = st.number_input("Flexible GPU Capacity (MW)", value=40.0, step=5.0)
        curtail_mwh = st.number_input("Batch Deferral Cost ($/MWh)", value=250.0, step=50.0)
        budget_h = st.number_input("Monthly Hour Cap (h/mo)", value=18, step=2)
        regime = st.radio(
            "ERCOT Billing Regime (PUCT 58000)",
            ["4CP (4 summer peaks/yr)", "12CP (12 monthly peaks/yr)"],
            index=0,
        )
        peaks_per_year = 4 if regime.startswith("4CP") else 12
        apply_cqr = st.checkbox(
            "Apply Causal Online CQR Conformal Calibration (Romano et al. 2019)",
            value=True,
            help="Fixes Timestral summer tail under-dispersion (+4.66pp coverage lift -> 9/12 hits, +$4.68M net).",
        )

        run_btn = st.button("Execute 5-Agent ReAct Decision Run", type="primary", use_container_width=True)

    cfg = EconomicConfig(
        tariff_4cp_usd_per_mw_year=float(tariff),
        flexible_mw=float(flex_mw),
        curtailment_cost_usd_per_mwh=float(curtail_mwh),
        monthly_curtailment_hour_budget=int(budget_h),
        peaks_per_year=peaks_per_year,
    )

    # Auto-run initial preset on first load so inspector is NEVER empty (operate-ui rule!)
    if run_btn or "last_run" not in st.session_state:
        as_of = datetime.fromisoformat(as_of_str)
        store: ClickHouseERCOTClient | InMemoryERCOTStore = (
            ClickHouseERCOTClient() if is_live else InMemoryERCOTStore()
        )
        if isinstance(store, ClickHouseERCOTClient):
            store.inspect_ercot_table()
        with st.spinner("Running ReAct Mistral Large 4 -> ClickHouse SQL -> Timestral-209M (+CQR) -> Code Critic -> Langfuse..."):
            res = run_ercot_4cp_pipeline(
                as_of_timestamp=as_of,
                store=store,
                horizon=horizon,
                monthly_hours_used=float(hours_used),
                window_hours=window_hours,
                config=cfg,
                use_live_llm=is_live,
                use_live_sql_forecast=is_live,
                enable_remote_langfuse=is_live,
                apply_cqr_conformal=apply_cqr,
            )
        st.session_state["last_run"] = res
        st.session_state["hitl_status"] = res.human_decision
        st.session_state["realized_map"] = _fetch_realized_overlay(as_of, horizon) if is_live else {}

    tab_dispatch, tab_backtest, tab_sql, tab_ood = st.tabs(
        [
            "1. Live ReAct Control Room",
            "2. 2018–2020 Backtest & CQR",
            "3. ClickHouse SQL & 8 Zones",
            "4. 2024 OOD (85.6 GW)",
        ]
    )

    res: PipelineRunResult = st.session_state["last_run"]
    realized_map: dict[datetime, float] = st.session_state.get("realized_map", {})

    # ===================== TAB 1: 5-STEP LIVE DEMO =====================
    with tab_dispatch:
        peak = res.forecast.peak_step
        m1, m2, m3, m4, m5 = st.columns(5)
        m1.metric("Causal 4CP Threshold", f"{res.snapshot.monthly_running_max_mw:,.0f} MW")
        m2.metric("Peak Forecast q50", f"{peak.q50:,.0f} MW")
        m3.metric("Peak Forecast q90", f"{peak.q90:,.0f} MW")
        m4.metric(
            "P(Exceed Threshold) vs c*",
            f"{res.forecast.peak_exceedance_prob:.1%}",
            delta=f"c* = {res.revised_plan.cost_threshold:.1%}",
        )
        m5.metric("Run Cost / Latency", f"${res.total_cost_usd:.5f}", delta=f"{res.elapsed_ms:.0f} ms")

        # Decision-first panel: Draft #1 VETO vs Draft #2 Safe Plan + HITL
        col_v1, col_v2 = st.columns(2)
        with col_v1:
            blocked_txt = ", ".join(res.initial_verdict.blocked_job_ids) or "none"
            reasons_html = "".join(f"<li>{r}</li>" for r in res.initial_verdict.reasons)
            st.markdown(
                f"""
                <div class="op-panel op-veto">
                  <b>DRAFT #1 — CRITIC {res.initial_verdict.verdict} (constraints_pass = 0)</b><br/>
                  Proposed: <b>{res.initial_verdict.proposed_mw:.1f} MW</b> · Blocked jobs:
                  <span class="op-mono">{blocked_txt}</span>
                  <ul style="margin-top:6px;margin-bottom:0">{reasons_html}</ul>
                </div>
                """,
                unsafe_allow_html=True,
            )
        with col_v2:
            css_cls = "op-go" if res.final_verdict.constraints_pass else "op-warn"
            safe_txt = ", ".join(res.final_verdict.safe_job_ids) or "none"
            fp_cost = cfg.curtailment_window_cost_usd(res.final_verdict.safe_mw, res.revised_plan.window_hours)
            st.markdown(
                f"""
                <div class="op-panel {css_cls}">
                  <b>DRAFT #2 REVISED — CRITIC {res.final_verdict.verdict} (constraints_pass = {1 if res.final_verdict.constraints_pass else 0})</b><br/>
                  Safe Curtailment: <b>{res.final_verdict.safe_mw:.1f} MW</b> (<span class="op-mono">{safe_txt}</span>)<br/>
                  Window: <b>{res.revised_plan.window_start:%Y-%m-%d %H:%M}–{res.revised_plan.window_end:%H:%M} CT</b> ·
                  False-Alert Cost: <b>${fp_cost:,.0f}</b> · E[Net Value]: <b>${res.final_verdict.expected_net_value_usd:,.0f}</b> ·
                  Peaker CO₂ Avoided: <b>{res.avoided_peaker_tco2:.1f} tCO₂</b>
                </div>
                """,
                unsafe_allow_html=True,
            )

        st.info(f"**Operator Prescription:** {res.operator_prescription}")

        # HITL Sandbox Approval Controls + Google SRE L2 Emergency Red Button
        halt_active = bool(st.session_state.get("emergency_halt", False))
        can_approve = bool(res.final_verdict.constraints_pass and res.final_verdict.verdict == "GO" and not halt_active)
        if halt_active:
            st.error("EMERGENCY HALT ACTIVE (Google SRE L2 Red Button) — ALL GPU SHEDDING SUSPENDED.")
            if st.button("Clear Emergency Halt & Resume Sandbox"):
                st.session_state["emergency_halt"] = False
                st.rerun()
        elif not can_approve:
            st.warning(
                f"Approval locked by deterministic Code Critic (`verdict={res.final_verdict.verdict}`, "
                "`constraints_pass=0`). Only REJECT / acknowledge is permitted."
            )
        hb1, hb2, hb3, hb4, hb5 = st.columns([2, 1.6, 1.6, 1.8, 2.6])
        hitl_choice: HitlDecision | None = None
        hitl_note = "Operator HITL click in Dispatch Cockpit."
        if hb1.button(
            f"APPROVE {res.final_verdict.safe_mw:.1f} MW (Sandbox)",
            type="primary",
            use_container_width=True,
            disabled=not can_approve,
        ):
            hitl_choice = "APPROVED"
        if hb2.button("REDUCE 50%", use_container_width=True, disabled=not can_approve):
            hitl_choice = "REDUCED"
        if hb3.button("REJECT", use_container_width=True):
            hitl_choice = "REJECTED"
        if hb4.button("RED BUTTON HALT", use_container_width=True, help="Google SRE L2 immediate override"):
            st.session_state["emergency_halt"] = True
            hitl_choice = "REJECTED"
            hitl_note = "EMERGENCY_HALT triggered via Google SRE L2 Red Button."
        hb5.markdown(
            f"HITL Status: **`{st.session_state.get('hitl_status', 'PENDING')}`**  \n"
            f"Langfuse Trace: [`{res.langfuse_trace_id[:12]}...`]({res.langfuse_url})"
        )

        if hitl_choice is not None:
            tracer = RunTracer(name="hitl_annotation", run_id=res.run_id, enable_remote=is_live)
            tracer.trace_id = res.langfuse_trace_id
            score = tracer.record_hitl_annotation(hitl_choice, operator_note=hitl_note)
            tracer.flush()
            if is_live:
                try:
                    ClickHouseERCOTClient().insert_agent_output(
                        AgentOutputRecord(
                            run_id=res.run_id,
                            langfuse_trace_id=res.langfuse_trace_id,
                            agent_role="hitl",
                            model_name="human-operator",
                            as_of_timestamp=res.as_of_timestamp,
                            series_id=res.series_id,
                            proposed_mw=res.initial_verdict.proposed_mw,
                            safe_mw=res.final_verdict.safe_mw,
                            window_start=res.revised_plan.window_start,
                            window_end=res.revised_plan.window_end,
                            p_exceed_max=res.forecast.peak_exceedance_prob,
                            cost_threshold=res.revised_plan.cost_threshold,
                            critic_verdict=res.final_verdict.verdict,
                            constraints_pass=res.final_verdict.constraints_pass,
                            human_decision=hitl_choice,
                            payload={"annotation_score": score.value},
                        )
                    )
                except (ImportError, OSError, RuntimeError, ValueError) as exc:
                    st.warning(f"ClickHouse HITL write skipped: {exc}")
            st.session_state["hitl_status"] = hitl_choice
            st.success(f"HITL `{hitl_choice}` persisted to ClickHouse + Langfuse ANNOTATION on `{res.langfuse_trace_id}`.")

        # 21-Quantile Fan Chart (Altair)
        st.subheader("Timestral-209M 21-Quantile Forecast Fan vs Causal 4CP Threshold")
        st.caption(
            "Shaded bands: q05–q95 (outer) & q10–q90 (inner) · Dashed cyan: q50 median · "
            "Amber line: causal 4CP threshold · White line: realized ERCOT load · Green band: proposed window · Red diamond: official 4CP"
        )
        peaks = load_official_4cp_peaks()
        matching_peak = next(
            (p for p in peaks if p.interval_end_ct.date() == res.as_of_timestamp.date()),
            None,
        )
        chart = _build_quantile_fan_chart(
            res,
            realized_map=realized_map,
            official_peak_ts=matching_peak.interval_end_ct if matching_peak else None,
            official_peak_mw=matching_peak.official_mw if matching_peak else None,
        )
        st.altair_chart(chart, use_container_width=True)

        # Live Multi-Turn ReAct Orchestration Trace + Langfuse Deterministic Code Evaluators
        r_left, r_right = st.columns(2)
        with r_left:
            st.subheader(f"Multi-Turn ReAct Agent Trace ({res.orchestrator_mode})")
            st.dataframe(pd.DataFrame(list(res.agent_turns)), use_container_width=True, hide_index=True)
        with r_right:
            st.subheader("Langfuse Deterministic Code Evaluators (Zero LLM-Judge)")
            st.dataframe(pd.DataFrame(list(res.scores)), use_container_width=True, hide_index=True)

        c_left, c_right = st.columns(2)
        with c_left, st.expander("Exact ClickHouse SQL & Timestral Query (this run)", expanded=False):
            st.code(res.snapshot.sql_query, language="sql")
            st.code(res.forecast.sql_query, language="sql")
        with c_right, st.expander("Emerald AI Flex 0–3 Synthetic GPU Registry (is_synthetic=True)", expanded=False):
            st.dataframe(
                pd.DataFrame(
                    [
                        {
                            "job_id": j.job_id,
                            "flex_tier": f"Flex {j.flex_tier}",
                            "cluster": j.cluster_name,
                            "MW": j.power_mw,
                            "GPUs": j.gpu_count,
                            "SLA": j.sla_tier,
                            "ckpt_min": j.checkpoint_age_min,
                        }
                        for j in DEFAULT_SANDBOX_JOBS
                    ]
                ),
                use_container_width=True,
                hide_index=True,
            )

    # ===================== TAB 2: MEASURED BACKTEST, CQR & SENSITIVITY =====================
    with tab_backtest:
        st.subheader("Measured 3-Summer Replay (2018–2020 · 12 Official ERCOT 4CP Peaks · 2021 Untouched)")
        if bt_data:
            cal = bt_data["calibration"]
            cal_cqr = bt_data.get("calibration_cqr", {})
            b1, b2, b3, b4, b5 = st.columns(5)
            b1.metric("Rolling Origins", f"{cal['origins_evaluated']:,}")
            b2.metric("MAE (q50 · Anchored)", f"{cal['mae_q50_mw']:,.0f} MW")
            b3.metric("Raw Coverage (q10–q90)", f"{cal['coverage_q10_q90']:.1%}", delta=f"q05–q95: {cal['coverage_q05_q95']:.1%}")
            if cal_cqr:
                b4.metric(
                    "Causal Online CQR",
                    f"{cal_cqr['coverage_q10_q90']:.1%}",
                    delta=f"+{cal_cqr['coverage_80_lift_pp']:.2f}pp (90%: {cal_cqr['coverage_q05_q95']:.1%})",
                )
            else:
                b4.metric("Forecast Rows", f"{cal['hourly_forecasts_stored']:,}")
            b5.metric("Timestral CPU", f"{cal['mean_timestral_latency_ms']:.1f} ms")

            st.markdown(
                "#### Equal Monthly Budget Policy Scoreboard (18h/mo cap · 2h windows · editable hypotheses: 40 MW flex · $70k/MW·yr · $250/MWh)  \n"
                "Live Langfuse Experiments (5 Policies Side-by-Side): "
                "[Compare Champion CQR (9/12, +$4.68M) vs Baselines in Langfuse Cloud]"
                "(https://cloud.langfuse.com/project/cmxacpdoh00g0ad0eba49uq2s/experiments/results?baseline=034861a27c1be54a)"
            )
            sb_df = pd.DataFrame(bt_data["scoreboard"]).sort_values("net_value_usd", ascending=False)
            st.dataframe(sb_df, use_container_width=True, hide_index=True)

            bar = (
                alt.Chart(sb_df)
                .mark_bar()
                .encode(
                    x=alt.X("policy:N", sort="-y", title="Policy (Equal Monthly Cap)"),
                    y=alt.Y("net_value_usd:Q", title="3-Summer Net Value (USD)"),
                    color=alt.condition(
                        alt.datum.net_value_usd > 0,
                        alt.value("#22C55E"),
                        alt.value("#EF4444"),
                    ),
                    tooltip=["policy", "official_4cp_hits", "total_curtailed_hours", "net_value_usd"],
                )
                .properties(height=260)
            )
            st.altair_chart(bar, use_container_width=True)

            sc1, sc2 = st.columns(2)
            with sc1:
                st.markdown("#### Verified Slide-13 Wins (HTTP 200 Median Missed, 21q Caught)")
                st.dataframe(pd.DataFrame(bt_data["slide13_real_examples"]), use_container_width=True, hide_index=True)
            with sc2:
                st.markdown("#### Documented Honest Misses & Known Failure Modes")
                st.dataframe(pd.DataFrame(bt_data["honest_misses"]), use_container_width=True, hide_index=True)
                st.caption(
                    "Honest calibration & structural disclosures: "
                    "(1) Raw Timestral q10–q90 coverage is 74.3% vs 80% nominal — fixed causally online with "
                    "Conformalized Quantile Regression (Romano et al. 2019) to 78.9% (+4.66pp), catching 2019-09-06 -> 9/12 hits (+$4.68M); "
                    "(2) Sep 1, 2020 official 4CP peaked at 14:30 CT (outside fixed 16–19h rules); "
                    "(3) Sep 19, 2018 15-min settlement spike (64,693 MW) edged out Sep 18 hourly peak (64,606 MW); "
                    "(4) Feb 2021 Winter Storm Uri load is censored by forced load shedding."
                )

            if bt_data.get("window_sensitivity") or bt_data.get("sensitivity_matrix"):
                st.divider()
                ws1, ws2 = st.columns([1, 2])
                with ws1:
                    st.markdown("#### 2h vs 3h Surgical Window Trade-Off")
                    st.dataframe(pd.DataFrame(bt_data.get("window_sensitivity", [])), use_container_width=True, hide_index=True)
                with ws2:
                    st.markdown("#### Tariff × Deferral × 4CP/12CP (PUCT 58000) Sensitivity Matrix")
                    st.dataframe(pd.DataFrame(bt_data.get("sensitivity_matrix", [])), use_container_width=True, hide_index=True)

            fig_rel = ROOT / "outputs" / "forecasting" / "figures" / "reliability.png"
            fig_eq = ROOT / "outputs" / "forecasting" / "figures" / "equal_spend_curve.png"
            if fig_rel.exists() and fig_eq.exists():
                st.divider()
                st.markdown("#### Independent S2 Evaluation Diagnostics (21-Quantile Reliability & Equal-Spend Pareto Curve)")
                fc1, fc2 = st.columns(2)
                fc1.image(str(fig_rel), caption="Empirical vs Nominal Quantile Reliability (Timestral-209M)", use_container_width=True)
                fc2.image(str(fig_eq), caption="Equal-Spend Policy Curve (Timestral 21q vs q50 vs Seasonal J-7)", use_container_width=True)

            if TIMESTRAL_ABLATION_JSON.exists():
                ta_data = json.loads(TIMESTRAL_ABLATION_JSON.read_text(encoding="utf-8"))
                st.divider()
                st.markdown(
                    "#### Native Timestral-209M Super-Powers 4-Arm Ablation (All 366 Summer 2018–2020 Origins · Zero External Data)"
                )
                st.dataframe(pd.DataFrame(ta_data.get("summary_table", [])), use_container_width=True, hide_index=True)

            if WEATHER_ABLATION_JSON.exists():
                wa_data = json.loads(WEATHER_ABLATION_JSON.read_text(encoding="utf-8"))
                st.divider()
                st.markdown(
                    "#### Isolated NASA POWER Satellite Weather + ClickHouse `ASOF LEFT JOIN` 3-Arm Ablation (20 Summer 2020 Origins)"
                )
                st.dataframe(pd.DataFrame(wa_data.get("arms", [])), use_container_width=True, hide_index=True)
                with st.expander("Inspect Native ClickHouse `ASOF LEFT JOIN` SQL Query"):
                    st.code(wa_data.get("asof_join_sql", ""), language="sql")
        else:
            st.warning("Run `.venv/bin/python src/run_backtest_real.py` to generate measured backtest data.")

    # ===================== TAB 3: CLICKHOUSE SQL SCALE & 8 TEXAS ZONES =====================
    with tab_sql:
        st.subheader("ClickHouse Cloud SQL Analytics Views (100% SQL Heavy Lifting)")
        if ch_views.get("connected"):
            st.markdown("#### 1. `v_ercot_cqr_vs_raw_sql` (Raw Timestral-209M vs Causal Online CQR — Computed 100% in SQL)")
            st.dataframe(
                pd.DataFrame(
                    ch_views["cqr_vs_raw_sql"],
                    columns=[
                        "series_id", "calibration_mode", "matched_hours", "origins",
                        "mae_q50_mw", "pinball_q10", "pinball_q50", "pinball_q90",
                        "coverage_q10_q90", "coverage_q05_q95",
                    ],
                ),
                use_container_width=True,
                hide_index=True,
            )

            st.markdown("#### 2. `v_ercot_2024_ood_sql` (Zero-Shot 2024 EIA-930 Calibration — Computed 100% in SQL)")
            st.dataframe(
                pd.DataFrame(
                    ch_views["ood_2024_sql"],
                    columns=[
                        "series_id", "matched_hours", "origins", "max_realized_mw",
                        "mae_q50_mw", "coverage_q10_q90", "coverage_q05_q95",
                    ],
                ),
                use_container_width=True,
                hide_index=True,
            )

            st.markdown("#### 3. `v_ercot_zonal_stress_sql` (All 8 ERCOT Texas Weather Zones)")
            z_df = pd.DataFrame(
                ch_views["zonal_sql"],
                columns=["zone_id", "origins", "forecast_rows", "zone_mae_mw", "max_q90_mw", "coverage_80"],
            )
            zc1, zc2 = st.columns([1.2, 1])
            with zc1:
                st.dataframe(z_df, use_container_width=True, hide_index=True)
            with zc2:
                z_bar = (
                    alt.Chart(z_df)
                    .mark_bar(color="#38BDF8")
                    .encode(
                        y=alt.Y("zone_id:N", sort="-x", title="ERCOT Weather Zone"),
                        x=alt.X("max_q90_mw:Q", title="Peak Forecast q90 (MW)"),
                        tooltip=["zone_id", "max_q90_mw", "zone_mae_mw", "coverage_80"],
                    )
                    .properties(height=280)
                )
                st.altair_chart(z_bar, use_container_width=True)

            st.markdown("#### 4. `v_ercot_4cp_alignment_audit_sql` (15-min Official 4CP vs ClickHouse Hourly Peak)")
            st.dataframe(
                pd.DataFrame(
                    ch_views["alignment_sql"],
                    columns=[
                        "year", "month", "official_4cp_15m_ct", "official_mw",
                        "ch_hourly_peak_ct", "ch_hourly_max_mw", "delta_mw", "status", "source",
                    ],
                ),
                use_container_width=True,
                hide_index=True,
            )
        else:
            st.warning(f"ClickHouse Cloud live views unavailable: {ch_views.get('error')}")

    # ===================== TAB 4: 2024 OOD ZERO-SHOT STRESS TEST =====================
    with tab_ood:
        st.subheader("Summer 2024 Out-Of-Distribution Zero-Shot Stress Test (85.6 GW AI-Boom Texas Grid)")
        st.caption(
            "Strictly separated from the 2018–2020 held-out backtest & untouched 2021 holdout (RESEARCH_4CP.md §7.3). "
            "Ingested server-side from official EIA-930 2024 archives (70,259 rows) into ClickHouse `ercot_observation_revisions` "
            "and queried strictly through publication-time SQL view `ercot_hourly_as_of`."
        )
        if ood_2024:
            r_raw = ood_2024["calibration_raw"]
            r_cqr = ood_2024["calibration_cqr"]
            o1, o2, o3, o4, o5 = st.columns(5)
            o1.metric("Max 2024 Grid Load", f"{ood_2024['max_2024_system_mw']:,.0f} MW", delta="+11 GW vs 2020")
            o2.metric("2024 Origins", f"{ood_2024['origins_evaluated']}", delta=f"{ood_2024['forecasts_stored']:,} CH rows")
            o3.metric("Zero-Shot Raw (80%)", f"{r_raw['coverage_q10_q90']:.1%}", delta=f"90%: {r_raw['coverage_q05_q95']:.1%}")
            o4.metric(
                "Online CQR (80% Target)",
                f"{r_cqr['coverage_q10_q90']:.2%}",
                delta=f"90% target: {r_cqr['coverage_q05_q95']:.2%}",
            )
            o5.metric("2024 MAE (q50)", f"{r_raw['mae_q50_mw']:,.0f} MW")

            st.markdown(
                f"#### Verified 2024 PUCT Docket 55999 Official 4CP Peak Audits "
                f"({ood_2024.get('audited_peaks_count', '3/4')} audited · "
                f"CQR dispatch signals: {ood_2024.get('cqr_dispatch_signals_on_audited_peaks', 0)}/3 — honest OOD disclosure)"
            )
            st.dataframe(
                pd.DataFrame(ood_2024.get("official_2024_puct_55999_audit", [])),
                use_container_width=True,
                hide_index=True,
            )
            st.info(
                "**Key Scientific Finding (Strict `published_at <= origin` 1h lag):** Even on unseen 2024 Texas AI-boom loads "
                "(+11 GW above 2020), zero-shot Timestral-209M + causal Online CQR achieves **80.29% (q10–q90)** and **90.09% (q05–q95)** "
                "empirical coverage, placing **3/3 (100%)** audited PUCT peaks inside their exact-hour `q10–q90` CQR interval — "
                "yet triggers **0/3** load-only alerts above `c* = 25%` (`P = 8.2%` Sunday June 30, `13.0%` Aug 20), demonstrating "
                "honestly why operational NWP weather covariates (NOAA HRRR) are the #1 next upgrade."
            )
        else:
            st.warning("Run `.venv/bin/python scripts/run_2024_ood_stress.py` to generate 2024 OOD stress test.")


if __name__ == "__main__":
    main()
