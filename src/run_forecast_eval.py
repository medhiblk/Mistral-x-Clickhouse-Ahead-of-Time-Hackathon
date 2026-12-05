"""One-command, reproducible Timestral-209M evaluation on ERCOT_SYSTEM (Slice S2).

Usage (offline, Chronos `ercot` parquet cached locally, read-only):
  .venv/Scripts/python -m src.run_forecast_eval --source parquet

Usage (Person 1's ClickHouse `ercot` table, requires .env):
  python -m src.run_forecast_eval --source clickhouse --persist-clickhouse

Protocol (fixed before looking at results):
* evaluation summers 2018-2020; 2021 is never read for scoring (reserved holdout);
* daily origins at 06:00 CT label, 720 h context ending AT the origin, 48 h horizon;
* the risk threshold of the quantile policy is calibrated on 2018 only, scored on 2019-2020;
* all policies share the same eligible hours, the same lead and the same monthly hour cap.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.contracts import EconomicConfig, ForecastPoint
from src.forecast_eval import (
    LEVELS,
    actual_matrix,
    build_decision_table,
    build_origins,
    calibrate_risk_threshold,
    equal_spend_curve,
    forecast_metrics,
    hourly_proxy_alignment,
    load_system_series_from_clickhouse,
    load_system_series_from_parquet,
    official_peak_labels,
    online_policy,
    run_timestral_rolling,
    seasonal_j7_matrix,
    warning_lead_times,
)
from src.risk import assess_exceedance_risk

OUT_DIR = ROOT / "outputs" / "forecasting"
CACHE = ROOT / "data" / "cache"
RISK_GRID = (0.0143, 0.05, 0.10, 0.15, 0.20, 0.25, 0.30, 0.40, 0.50)


def _tracer(enabled: bool) -> Any:
    """Langfuse client if keys exist, else None. Never fabricates a trace id."""
    if not enabled:
        return None
    try:
        from src.langfuse_obs import get_langfuse_client

        return get_langfuse_client()
    except Exception as exc:  # noqa: BLE001
        print(f"[langfuse] disabled: {type(exc).__name__}")
        return None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--source", choices=["parquet", "clickhouse"], default="parquet")
    ap.add_argument("--parquet", default=str(CACHE / "ercot_chronos.parquet"))
    ap.add_argument("--years", type=int, nargs="+", default=[2018, 2019, 2020])
    ap.add_argument("--calib-years", type=int, nargs="+", default=[2018])
    ap.add_argument("--context", type=int, default=720)
    ap.add_argument("--horizon", type=int, default=48)
    ap.add_argument("--max-hours-per-day", type=int, default=2)
    ap.add_argument("--persist-clickhouse", action="store_true")
    ap.add_argument("--no-langfuse", action="store_true")
    ap.add_argument("--reuse-cache", action="store_true", help="Reuse cached Timestral quantiles")
    args = ap.parse_args(argv)

    try:
        from dotenv import load_dotenv

        load_dotenv(ROOT / ".env", override=False)
    except ImportError:
        pass

    years = tuple(args.years)
    if any(y >= 2021 for y in years):
        raise SystemExit("Refusing to score 2021: reserved hidden-holdout period (AGENTS.md rule 4)")
    calib = tuple(args.calib_years)
    test_years = tuple(y for y in years if y not in calib)
    cfg = EconomicConfig()
    run_id = f"s2-eval-{uuid.uuid4().hex[:8]}"
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    t0 = time.perf_counter()

    lf = _tracer(not args.no_langfuse)
    span_cm = None
    trace_id = ""
    if lf is not None:
        try:
            span_cm = lf.start_as_current_observation(as_type="span", name="s2_timestral_backtest")
            span_cm.__enter__()
            trace_id = lf.get_current_trace_id() or ""
        except Exception as exc:  # noqa: BLE001
            print(f"[langfuse] span failed: {type(exc).__name__}: {exc}")
            span_cm = None

    # 1. Data --------------------------------------------------------------------------
    ch = None
    if args.source == "clickhouse" or args.persist_clickhouse:
        from src.clickhouse_io import get_write_client

        ch = get_write_client(timeout_s=120)
    if args.source == "clickhouse":
        series, quality = load_system_series_from_clickhouse(ch)
    else:
        series, quality = load_system_series_from_parquet(Path(args.parquet))
    series = series[series.index < pd.Timestamp("2021-01-01")]  # holdout hygiene
    print(f"[data] {quality}")

    peaks_df = pd.read_csv(ROOT / "data" / "ercot_official_4cp.csv", parse_dates=["interval_end_ct"])
    peaks = official_peak_labels(peaks_df, years)

    # 2. Real Timestral-209M rolling-origin inference ------------------------------------
    origins = build_origins(series, years)
    cache_file = CACHE / f"timestral_q_{'-'.join(map(str, years))}_c{args.context}_h{args.horizon}.npz"
    if args.reuse_cache and cache_file.exists():
        z = np.load(cache_file, allow_pickle=True)
        q = z["q"]
        infer_meta = json.loads(str(z["meta"]))
        infer_meta["reused_cache"] = True
    else:
        q, infer_meta = run_timestral_rolling(series, origins, args.context, args.horizon)
        CACHE.mkdir(parents=True, exist_ok=True)
        np.savez_compressed(cache_file, q=q, meta=json.dumps(infer_meta))
    print(f"[timestral] {infer_meta}")

    # 3. Forecast accuracy & calibration -------------------------------------------------
    act = actual_matrix(series, origins, args.horizon)
    j7 = seasonal_j7_matrix(series, origins, args.horizon)
    metrics = {
        "all_steps_1_48": forecast_metrics(q, act, j7),
        "steps_1_24": forecast_metrics(q[:, :24], act[:, :24], j7[:, :24]),
        "steps_25_48": forecast_metrics(q[:, 24:], act[:, 24:], j7[:, 24:]),
    }
    oy = np.array([o.year for o in origins])
    metrics["by_year_all_steps"] = {
        str(y): {k: v for k, v in forecast_metrics(q[oy == y], act[oy == y], j7[oy == y]).items()
                 if not k.startswith("reliability")}
        for y in years
    }
    # Peak hours only (16:00-19:00 labels): where the decision actually happens
    hours = np.array([[(o + pd.Timedelta(hours=s)).hour for s in range(1, args.horizon + 1)] for o in origins])
    peak_mask = (hours >= 15) & (hours <= 19)
    metrics["afternoon_labels_15_19"] = forecast_metrics(
        q[peak_mask][:, None, :].reshape(-1, 1, len(LEVELS)),
        act[peak_mask].reshape(-1, 1), j7[peak_mask].reshape(-1, 1),
    )

    # 4. Decision evaluation -------------------------------------------------------------
    dt = build_decision_table(series, origins, q, years)
    alignment = hourly_proxy_alignment(series, peaks_df[peaks_df["year"].isin(years)])
    calib_result = {}
    policy_rows: list[dict[str, Any]] = []
    for lead in ("intraday", "day_ahead"):
        thr, trials = calibrate_risk_threshold(dt, peaks, lead, cfg, calib, RISK_GRID)
        calib_result[lead] = {"selected_threshold": thr, "calibration_years": list(calib), "trials": trials}
        for scope, yrs in (("out_of_sample", test_years), ("all_years", years)):
            for pol in ("seasonal_j7", "timestral_q50", "timestral_q90", "timestral_risk"):
                r = online_policy(dt, peaks, lead, pol, cfg, thr, args.max_hours_per_day, yrs)
                r["scope"] = scope
                r["risk_threshold"] = thr if pol == "timestral_risk" else None
                policy_rows.append(r)
            # economic c* without budget-aware calibration, for transparency
            c_star = cfg.critical_probability_threshold(1.0)
            r = online_policy(dt, peaks, lead, "timestral_risk", cfg, c_star, args.max_hours_per_day, yrs)
            r.update(scope=scope, policy="timestral_risk_raw_c_star", risk_threshold=c_star)
            policy_rows.append(r)

    # Cost sensitivity: same decisions, other curtailment cost assumption ($1,500/MWh)
    hi_cost = EconomicConfig(curtailment_cost_usd_per_mwh=1500.0)
    for r in policy_rows:
        h = r["curtailed_hours"]
        r["simulated_net_usd_at_1500_per_mwh"] = round(
            r["simulated_gross_usd"] - hi_cost.curtailment_window_cost_usd(cfg.flexible_mw, float(h)), 0
        )

    spend = equal_spend_curve(dt, peaks, "intraday") + equal_spend_curve(dt, peaks, "day_ahead")
    leads = warning_lead_times(dt, peaks, calib_result["intraday"]["selected_threshold"])

    # 5. Example hand-off object for Person 3 (Sept 1, 2020 06:00 CT origin) --------------
    example = None
    ex_origin = pd.Timestamp("2020-09-01 06:00")
    if ex_origin in origins:
        i = origins.index(ex_origin)
        pts = [
            ForecastPoint(
                run_id=run_id, langfuse_trace_id=trace_id, forecast_origin=ex_origin.to_pydatetime(),
                target_timestamp=(ex_origin + pd.Timedelta(hours=s)).to_pydatetime(), horizon_step=s,
                series_id="ERCOT_SYSTEM", quantiles_21=tuple(float(v) for v in q[i, s - 1]),
            )
            for s in range(1, args.horizon + 1)
        ]
        row = dt.frame[(dt.frame["origin"] == ex_origin) & (dt.frame["lead"] == "intraday")].iloc[0]
        example = assess_exceedance_risk(
            pts, float(row["threshold_mw"]), threshold_source="max(month_to_date_max, prior_5y_median_month_max)",
            config=cfg, data_quality={"zones_present": 8, "context_hours": args.context},
        ).to_dict()

    # 6. Persist -------------------------------------------------------------------------
    scoreboard = pd.DataFrame([{k: v for k, v in r.items() if k != "monthly"} for r in policy_rows])
    scoreboard.to_csv(OUT_DIR / "policy_scoreboard.csv", index=False)
    monthly = pd.DataFrame(
        [dict(m, policy=r["policy"], lead=r["lead"], scope=r["scope"]) for r in policy_rows for m in r["monthly"]]
    )
    monthly.to_csv(OUT_DIR / "policy_monthly.csv", index=False)
    pd.DataFrame(spend).to_csv(OUT_DIR / "equal_spend_curve.csv", index=False)
    pd.DataFrame(alignment).to_csv(OUT_DIR / "hourly_vs_official_4cp.csv", index=False)
    pd.DataFrame(leads).to_csv(OUT_DIR / "warning_lead_times.csv", index=False)
    dt.frame.to_parquet(OUT_DIR / "decision_table.parquet")
    summary = {
        "run_id": run_id,
        "langfuse_trace_id": trace_id or None,
        "generated_utc": datetime.now(UTC).isoformat(),
        "data_source": args.source,
        "data_quality": quality,
        "protocol": {
            "years": list(years), "calibration_years": list(calib), "test_years": list(test_years),
            "holdout_untouched": "2021", "origin_label": "06:00 CT hour-ending, daily",
            "context_hours": args.context, "horizon_hours": args.horizon,
            "leads": {"intraday": "origin D 06:00, steps 1-24", "day_ahead": "origin D-1 06:00, steps 25-48"},
            "monthly_hour_cap": cfg.monthly_curtailment_hour_budget,
            "max_hours_per_day": args.max_hours_per_day,
            "threshold": "max(month-to-date hourly max known at origin, median of same-month max over prior 5 years)",
        },
        "economics_assumptions": {
            "tariff_4cp_usd_per_mw_year": cfg.tariff_4cp_usd_per_mw_year,
            "flexible_mw": cfg.flexible_mw,
            "value_per_caught_peak_usd": cfg.peak_value_usd(cfg.flexible_mw),
            "curtailment_cost_usd_per_mwh_base": cfg.curtailment_cost_usd_per_mwh,
            "curtailment_cost_usd_per_mwh_sensitivity": 1500.0,
            "status": "SIMULATED - tariff and cost are assumptions, not verified TDSP rates",
        },
        "timestral_inference": infer_meta,
        "forecast_metrics": metrics,
        "risk_threshold_calibration": calib_result,
        "policy_scoreboard": scoreboard.to_dict(orient="records"),
        "warning_lead_times": leads,
        "hourly_vs_official_4cp": alignment,
        "example_risk_assessment_2020_09_01": example,
        "runtime_seconds": round(time.perf_counter() - t0, 1),
    }
    (OUT_DIR / "forecast_eval_summary.json").write_text(json.dumps(summary, indent=2, default=str), encoding="utf-8")
    if example:
        (OUT_DIR / "example_risk_assessment.json").write_text(json.dumps(example, indent=2), encoding="utf-8")

    if args.persist_clickhouse and ch is not None:
        _persist_clickhouse(ch, run_id, trace_id, origins, q, policy_rows, metrics)

    if lf is not None and span_cm is not None:
        try:
            m = metrics["all_steps_1_48"]
            for name, val in (("crps_approx_mw", m["crps_approx_mw"]), ("mae_skill_vs_j7", m["mae_skill_vs_j7"]),
                              ("coverage_q10_q90", m["coverage_q10_q90_nominal_0.80"])):
                lf.create_score(name=name, value=float(val), trace_id=trace_id)
            span_cm.__exit__(None, None, None)
            lf.flush()
            print(f"[langfuse] trace {trace_id}")
        except Exception as exc:  # noqa: BLE001
            print(f"[langfuse] score/flush failed: {type(exc).__name__}: {exc}")

    _make_figures(dt, q, act, origins, spend, metrics)
    print(json.dumps({"run_id": run_id, "metrics": {k: {kk: vv for kk, vv in v.items() if "reliab" not in kk}
                                                   for k, v in metrics.items() if k != "by_year_all_steps"}},
                     indent=1, default=str))
    print(scoreboard[["policy", "lead", "scope", "official_4cp_hits", "months", "curtailed_hours",
                      "simulated_net_usd", "simulated_net_usd_at_1500_per_mwh"]].to_string(index=False))
    return 0


def _persist_clickhouse(ch: Any, run_id: str, trace_id: str, origins: list, q: np.ndarray,
                        policy_rows: list[dict[str, Any]], metrics: dict[str, Any]) -> None:
    from src.clickhouse_io import insert_forecasts

    pts = [
        ForecastPoint(run_id=run_id, langfuse_trace_id=trace_id, forecast_origin=o.to_pydatetime(),
                      target_timestamp=(o + pd.Timedelta(hours=s)).to_pydatetime(), horizon_step=s,
                      series_id="ERCOT_SYSTEM", quantiles_21=tuple(float(v) for v in q[i, s - 1]))
        for i, o in enumerate(origins) for s in range(1, q.shape[1] + 1)
    ]
    for start in range(0, len(pts), 5000):
        insert_forecasts(ch, pts[start : start + 5000])
    m = metrics["all_steps_1_48"]
    rows = []
    for r in policy_rows:
        if r["scope"] != "all_years":
            continue
        for mm in r["monthly"]:
            rows.append([run_id, f"{r['policy']}@{r['lead']}", mm["year"], mm["month"], int(mm["hit"]),
                         mm["curtailed_hours"], mm["false_alert_hours"], mm["gross_usd"], mm["cost_usd"],
                         mm["gross_usd"] - mm["cost_usd"], m["pinball_q50"], m["pinball_q90"],
                         m["coverage_q10_q90_nominal_0.80"]])
    ch.insert("backtest_policy_eval", data=rows, column_names=[
        "eval_run_id", "policy_name", "year", "month", "official_4cp_hit", "curtailed_hours",
        "false_alert_hours", "gross_saved_usd", "curtail_cost_usd", "net_value_usd", "pinball_q50",
        "pinball_q90", "coverage_q10_q90"])
    print(f"[clickhouse] persisted {len(pts)} forecast rows and {len(rows)} policy rows under {run_id}")


def _make_figures(dt: Any, q: np.ndarray, act: np.ndarray, origins: list, spend: list, metrics: dict) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig_dir = OUT_DIR / "figures"
    fig_dir.mkdir(parents=True, exist_ok=True)

    # Reliability diagram
    rel = metrics["all_steps_1_48"]["reliability_P(actual<=q_tau)"]
    taus = [float(k) for k in rel]
    obs = list(rel.values())
    fig, ax = plt.subplots(figsize=(5, 5))
    ax.plot([0, 1], [0, 1], color="#999", lw=1, ls="--", label="Perfect calibration")
    ax.plot(taus, obs, marker="o", color="#2a6fdb", label="Timestral-209M (2018-2020 summers)")
    ax.set_xlabel("Nominal quantile level tau")
    ax.set_ylabel("Observed frequency P(actual <= q_tau)")
    ax.set_title("Quantile reliability, ERCOT system load, 48 h")
    ax.legend(loc="upper left", frameon=False)
    fig.tight_layout()
    fig.savefig(fig_dir / "reliability.png", dpi=130)
    plt.close(fig)

    # Equal-spend curve
    sp = pd.DataFrame(spend)
    fig, axes = plt.subplots(1, 2, figsize=(10, 4), sharey=True)
    for ax, lead in zip(axes, ("intraday", "day_ahead")):
        for pol, g in sp[sp["lead"] == lead].groupby("policy"):
            ax.plot(g["k_hours_per_month"], g["hits"] / g["months"], marker="o", label=pol)
        ax.set_title(f"Equal-spend 4CP hit rate ({lead})")
        ax.set_xlabel("Curtailed hours per month (k)")
    axes[0].set_ylabel("Share of official 4CP intervals covered")
    axes[0].legend(frameon=False, fontsize=8)
    fig.tight_layout()
    fig.savefig(fig_dir / "equal_spend_curve.png", dpi=130)
    plt.close(fig)

    # Fan charts for the two honest-case days
    for tag, o in (("2020_09_01", "2020-09-01 06:00"), ("2020_08_13", "2020-08-13 06:00")):
        ts = pd.Timestamp(o)
        if ts not in origins:
            continue
        i = origins.index(ts)
        x = [ts + pd.Timedelta(hours=s) for s in range(1, q.shape[1] + 1)]
        fig, ax = plt.subplots(figsize=(9, 4))
        ax.fill_between(x, q[i, :, 0], q[i, :, 20], color="#2a6fdb", alpha=0.12, label="q01-q99")
        ax.fill_between(x, q[i, :, 2], q[i, :, 18], color="#2a6fdb", alpha=0.25, label="q10-q90")
        ax.plot(x, q[i, :, 10], color="#2a6fdb", lw=1.5, label="q50 (median)")
        ax.plot(x, act[i], color="#111", lw=1.2, label="Actual (hour-ending)")
        thr = dt.frame[(dt.frame["origin"] == ts) & (dt.frame["lead"] == "intraday")]["threshold_mw"].iloc[0]
        ax.axhline(thr, color="#d9480f", ls="--", lw=1, label=f"Decision threshold {thr:,.0f} MW")
        ax.set_title(f"Timestral-209M 48 h forecast issued {o} CT")
        ax.set_ylabel("ERCOT system load (MW)")
        ax.legend(frameon=False, fontsize=8, ncol=3)
        fig.autofmt_xdate()
        fig.tight_layout()
        fig.savefig(fig_dir / f"fan_chart_{tag}.png", dpi=130)
        plt.close(fig)


if __name__ == "__main__":
    os.environ.setdefault("HF_HUB_DISABLE_XET", "1")
    raise SystemExit(main())
