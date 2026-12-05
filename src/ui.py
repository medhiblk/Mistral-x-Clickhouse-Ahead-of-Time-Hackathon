"""Plain, evidence-first Streamlit operational cockpit for COUPE LES GPU (Slice 5).

Follows the exact 5-step judging demo flow (Slides p. 28):
1. Operator Trigger & AS_OF cutoff
2. Mistral Large 4 plan & multi-agent delegation
3. ClickHouse SQL + Timestral-209M 21-quantile forecast
4. Decision + Critic VETO (Slides 13 & 17) + Human-in-the-Loop Sandbox Approval
5. Live Langfuse trace_id, latency, USD cost, deterministic code evals & honest misses

Run:
  streamlit run src/ui.py
"""

from __future__ import annotations

from datetime import datetime

import pandas as pd  # type: ignore[import-not-found]
import streamlit as st  # type: ignore[import-not-found]

from src.agents import PipelineRunResult, run_ercot_4cp_pipeline
from src.clickhouse_client import (
    ClickHouseERCOTClient,
    InMemoryERCOTStore,
    load_official_4cp_peaks,
)
from src.contracts import AgentOutputRecord, EconomicConfig, HitlDecision
from src.critic import DEFAULT_SANDBOX_JOBS
from src.observability import RunTracer


def main() -> None:
    st.set_page_config(page_title="COUPE LES GPU · ERCOT 4CP", layout="wide")
    st.title("COUPE LES GPU — ERCOT 4CP Predictive Curtailment Cockpit")
    st.caption(
        "Track 3 (The Plant Room) · ClickHouse SQL × Timestral-209M (21 quantiles) × "
        "Mistral Large 4 × 100%-Code Critic VETO × Langfuse"
    )

    with st.sidebar:
        st.header("1. Run Trigger & Parameters")
        mode = st.radio(
            "Execution Mode",
            ["Dry-Run Fixture (offline)", "Live ClickHouse + Mistral + Langfuse"],
            index=0,
        )
        is_live = mode.startswith("Live")
        as_of_str = st.text_input("AS_OF Cutoff (ISO)", value="2020-08-12T06:00:00")
        horizon = st.slider("Forecast Horizon (hours)", min_value=24, max_value=72, value=48, step=6)
        window_hours = st.slider("Curtailment Window (hours)", min_value=1, max_value=6, value=3)
        hours_used = st.slider("Monthly Hours Already Used", min_value=0, max_value=12, value=3)

        st.divider()
        st.header("Explicit 4CP Economics (Editable)")
        tariff = st.number_input("4CP Tariff ($/MW·yr, Oncor ref ~70k)", value=70_000, step=5_000)
        flex_mw = st.number_input("Flexible GPU Capacity (MW)", value=40.0, step=5.0)
        curtail_mwh = st.number_input("Curtailment Cost ($/MWh)", value=1_500.0, step=100.0)
        budget_h = st.number_input("Monthly Curtailment Cap (h)", value=12, step=1)

        run_btn = st.button("Run 5-Agent Decision Pipeline", type="primary", use_container_width=True)

    cfg = EconomicConfig(
        tariff_4cp_usd_per_mw_year=float(tariff),
        flexible_mw=float(flex_mw),
        curtailment_cost_usd_per_mwh=float(curtail_mwh),
        monthly_curtailment_hour_budget=int(budget_h),
    )

    if run_btn:
        as_of = datetime.fromisoformat(as_of_str)
        store: ClickHouseERCOTClient | InMemoryERCOTStore = (
            ClickHouseERCOTClient() if is_live else InMemoryERCOTStore()
        )
        if isinstance(store, ClickHouseERCOTClient):
            store.inspect_ercot_table()
        with st.spinner("Running Orchestrator → ClickHouse SQL → Timestral-209M → Code Critic → Langfuse..."):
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
            )
        st.session_state["last_run"] = res
        st.session_state["hitl_status"] = res.human_decision

    res: PipelineRunResult | None = st.session_state.get("last_run")
    if res is None:
        st.info("Configure AS_OF and click **Run 5-Agent Decision Pipeline** to execute the 5-step demo.")
        _render_official_4cp_and_misses()
        return

    # KPI Row
    peak = res.forecast.peak_step
    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("Monthly Running Max", f"{res.snapshot.monthly_running_max_mw:,.0f} MW")
    c2.metric("Peak Forecast q50 (Median)", f"{peak.q50:,.0f} MW")
    c3.metric("Peak Forecast q90 (Tail)", f"{peak.q90:,.0f} MW")
    c4.metric(
        "P(Break Monthly Max) vs c*",
        f"{res.forecast.peak_exceedance_prob:.1%}",
        delta=f"c* = {res.revised_plan.cost_threshold:.1%}",
    )
    c5.metric("Run Cost / Latency", f"${res.total_cost_usd:.5f}", delta=f"{res.elapsed_ms:.0f} ms")

    # Step 3: Timestral 21-quantile trajectory + SQL
    st.subheader("Step 3 — ClickHouse SQL & Timestral-209M 21-Quantile Forecast")
    fc_df = pd.DataFrame(
        [
            {
                "timestamp": p.target_timestamp,
                "q10_mw": p.q10,
                "q50_mw": p.q50,
                "q90_mw": p.q90,
                "monthly_running_max_mw": res.snapshot.monthly_running_max_mw,
            }
            for p in res.forecast.points
        ]
    ).set_index("timestamp")
    st.line_chart(fc_df)

    with st.expander("View exact ClickHouse SQL & Timestral UDF query"):
        st.code(res.snapshot.sql_query, language="sql")
        st.code(res.forecast.sql_query, language="sql")

    # Step 4: Critic VETO + Revised Safe Plan + HITL Sandbox
    st.subheader("Step 4 — Deterministic Code Critic VETO (Slides 13 & 17) & HITL Sandbox")
    left, right = st.columns(2)
    with left:
        st.error(
            f"**Draft #1 — {res.initial_verdict.verdict} (`constraints_pass = 0`)**\n\n"
            f"Proposed: {res.initial_verdict.proposed_mw:.1f} MW across all campus jobs.\n\n"
            f"Blocked jobs: `{', '.join(res.initial_verdict.blocked_job_ids) or 'none'}`"
        )
        for reason in res.initial_verdict.reasons:
            st.write(f"- {reason}")

    with right:
        if res.final_verdict.constraints_pass:
            st.success(
                f"**Draft #2 Revised — {res.final_verdict.verdict} (`constraints_pass = 1`)**\n\n"
                f"Safe flexible curtailment: **{res.final_verdict.safe_mw:.1f} MW** "
                f"(`{', '.join(res.final_verdict.safe_job_ids)}`)\n\n"
                f"Expected Net Value: **${res.final_verdict.expected_net_value_usd:,.0f}**"
            )
        else:
            st.warning(
                f"**Draft #2 — {res.final_verdict.verdict} (`constraints_pass = 0`)**\n\n"
                + "\n".join(f"- {r}" for r in res.final_verdict.reasons)
            )

    st.info(f"**Operator Prescription:** {res.operator_prescription}")

    with st.expander("Synthetic Sandbox GPU Job Registry (explicitly labeled is_synthetic=True)"):
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "job_id": j.job_id,
                        "cluster": j.cluster_name,
                        "power_mw": j.power_mw,
                        "gpus": j.gpu_count,
                        "sla_tier": j.sla_tier,
                        "checkpoint_age_min": j.checkpoint_age_min,
                        "is_synthetic": j.is_synthetic,
                    }
                    for j in DEFAULT_SANDBOX_JOBS
                ]
            ),
            use_container_width=True,
        )

    b1, b2, b3 = st.columns(3)
    hitl_choice: HitlDecision | None = None
    if b1.button(f"APPROVE {res.final_verdict.safe_mw:.1f} MW (Sandbox HITL)", type="primary"):
        hitl_choice = "APPROVED"
    if b2.button("REDUCE 50% (Sandbox HITL)"):
        hitl_choice = "REDUCED"
    if b3.button("REJECT (Keep Running)"):
        hitl_choice = "REJECTED"

    if hitl_choice is not None:
        tracer = RunTracer(name="hitl_annotation", run_id=res.run_id, enable_remote=is_live)
        tracer.trace_id = res.langfuse_trace_id
        score = tracer.record_hitl_annotation(hitl_choice, operator_note="Clicked via Streamlit HITL gate.")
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
        st.success(f"HITL `{hitl_choice}` recorded → Langfuse ANNOTATION logged on trace `{res.langfuse_trace_id}`.")

    # Step 5: Langfuse Trace & Deterministic Code Evaluators
    st.subheader("Step 5 — Langfuse Trace & Deterministic Code Evaluators (Zero LLM-Judge)")
    st.markdown(
        f"**Trace ID:** `{res.langfuse_trace_id}` · "
        f"[Open in Langfuse]({res.langfuse_url}) · "
        f"**HITL Status:** `{st.session_state.get('hitl_status', 'PENDING')}`"
    )
    st.dataframe(pd.DataFrame(list(res.scores)), use_container_width=True)

    _render_official_4cp_and_misses()


def _render_official_4cp_and_misses() -> None:
    st.subheader("Official ERCOT 4CP Ground Truth (2018–2021) & Documented Honest Misses")
    peaks = load_official_4cp_peaks()
    st.dataframe(
        pd.DataFrame(
            [
                {
                    "year": p.year,
                    "month": p.month,
                    "interval_end_ct": p.interval_end_ct.strftime("%Y-%m-%d %H:%M"),
                    "official_mw": p.official_mw,
                    "source_doc": p.source_doc,
                }
                for p in peaks
            ]
        ),
        use_container_width=True,
    )
    st.warning(
        "**Honest Misses & Limitations:** "
        "(1) **Sept 1, 2020** official 4CP ended at **14:30 CT** (PUCT Revised Report p. 11) — naive 16:00–19:00 rules miss it completely. "
        "(2) **Feb 2021 Winter Storm Uri** recorded load is censored by forced load shedding. "
        "(3) `ercot` dataset is hourly vs official 15-min ERCOT settlement intervals."
    )


if __name__ == "__main__":
    main()
