"""Leakage-safe improvement study for the S2 Timestral forecasting & decision layer.

Pre-registered protocol (written before any test-year number was inspected):
* Tuning summers: 2015-2018. Test summers: 2019-2020 (official 4CP). 2021: never read.
* Peak labels for tuning: official 4CP for 2018; for 2016-2017 the hour of the monthly hourly
  maximum (proxy; it matched the official hour in 9/12 months of 2018-2020).
* Context length: chosen by the lowest CRPS on afternoon labels 13:00-20:00 of 2015-2018.
* Recalibration (per-level, per hour-group, per lead-bucket additive shifts): fitted with an
  expanding window of PRIOR summers only (first fit summer 2015). Kept only if it lowers the
  afternoon CRPS on 2016-2018.
* Decision rule: risk threshold theta and quantile level k chosen by maximum simulated net value
  on the 12 tuning months 2016-2018, separately for the $250/MWh and $1,500/MWh cost regimes.
* Every variant is then scored once on 2019-2020 and reported, better or worse.

Usage: .venv/Scripts/python -m src.run_forecast_improve
"""

from __future__ import annotations

import json
import sys
import time
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.contracts import EconomicConfig
from src.forecast_eval import (
    actual_matrix,
    brier_and_logloss,
    build_decision_table,
    build_origins,
    equal_spend_curve,
    expanding_year_recalibration,
    forecast_metrics,
    hourly_max_proxy_labels,
    load_system_series_from_parquet,
    official_peak_labels,
    online_policy,
    seasonal_j7_matrix,
)

CACHE = ROOT / "data" / "cache"
OUT = ROOT / "outputs" / "forecasting"
ALL_YEARS = (2015, 2016, 2017, 2018, 2019, 2020)
TUNE_FC = (2015, 2016, 2017, 2018)
TUNE_DEC = (2016, 2017, 2018)
TEST = (2019, 2020)
CONTEXTS = (720, 1440, 2880)
COVARIATE_VARIANTS = ("calendar", "zones", "zones_calendar")
THETAS = (0.05, 0.10, 0.15, 0.20, 0.25, 0.30, 0.35, 0.40, 0.50, 0.60)
QLEVELS = ("q50", "q60", "q70", "q75", "q80", "q85", "q90", "q95")
COSTS = (250.0, 1500.0)


def _afternoon_mask(origins: list[pd.Timestamp], horizon: int) -> np.ndarray:
    h = np.array([[(o + pd.Timedelta(hours=s)).hour for s in range(1, horizon + 1)] for o in origins])
    return (h >= 13) & (h <= 20)


def _metrics_subset(q: np.ndarray, act: np.ndarray, j7: np.ndarray, rows: np.ndarray, mask: np.ndarray | None) -> dict:
    qs, a, j = q[rows], act[rows], j7[rows]
    if mask is not None:
        m = mask[rows]
        qs, a, j = qs[m][:, None, :], a[m][:, None], j[m][:, None]
    full = forecast_metrics(qs, a, j)
    keep = ("matched_hours", "timestral_q50_mae_mw", "timestral_q50_rmse_mw", "mae_skill_vs_j7",
            "crps_approx_mw", "coverage_q10_q90_nominal_0.80", "coverage_q05_q95_nominal_0.90",
            "coverage_q01_q99_nominal_0.98")
    out = {k: full[k] for k in keep}
    rel = full["reliability_P(actual<=q_tau)"]
    out["P(y>q90)"] = round(1 - rel["0.90"], 4)
    out["P(y>q95)"] = round(1 - rel["0.95"], 4)
    out["P(y<q10)"] = rel["0.10"]
    out["reliability"] = rel
    return out


def _policy_grid(dt: Any, peaks: dict, lead: str, cfg: EconomicConfig, years: tuple[int, ...]) -> list[dict]:
    res = []
    for th in THETAS:
        r = online_policy(dt, peaks, lead, "timestral_risk", cfg, th, 2, years)
        res.append({"rule": "risk", "param": th, "net": r["simulated_net_usd"], "hits": r["official_4cp_hits"],
                    "months": r["months"], "hours": r["curtailed_hours"]})
    for ql in QLEVELS:
        r = online_policy(dt, peaks, lead, f"timestral_{ql}", cfg, 0.0, 2, years)
        res.append({"rule": "quantile", "param": ql, "net": r["simulated_net_usd"], "hits": r["official_4cp_hits"],
                    "months": r["months"], "hours": r["curtailed_hours"]})
    return res


def _score(dt: Any, peaks: dict, lead: str, cfg: EconomicConfig, rule: str, param: Any, years: tuple[int, ...]) -> dict:
    if rule == "risk":
        r = online_policy(dt, peaks, lead, "timestral_risk", cfg, float(param), 2, years)
    elif rule == "quantile":
        r = online_policy(dt, peaks, lead, f"timestral_{param}", cfg, 0.0, 2, years)
    else:
        r = online_policy(dt, peaks, lead, "seasonal_j7", cfg, 0.0, 2, years)
    return {k: r[k] for k in ("official_4cp_hits", "months", "curtailed_hours", "false_alert_hours",
                              "simulated_net_usd", "threshold_event_recall", "threshold_event_precision")}


def main() -> int:
    t0 = time.perf_counter()
    series, quality = load_system_series_from_parquet(CACHE / "ercot_chronos.parquet")
    series = series[series.index < pd.Timestamp("2021-01-01")]
    origins = build_origins(series, ALL_YEARS)
    oy = np.array([o.year for o in origins])
    act = actual_matrix(series, origins, 48)
    j7 = seasonal_j7_matrix(series, origins, 48)
    aft = _afternoon_mask(origins, 48)
    tune_rows = np.isin(oy, TUNE_FC)
    test_rows = np.isin(oy, TEST)

    # 1. Context length --------------------------------------------------------------------
    qs: dict[str, np.ndarray] = {}
    ctx_table = []
    candidates = {f"c{c}": CACHE / f"timestral_q_2015-2020_c{c}_h48.npz" for c in CONTEXTS}
    candidates.update({f"{v}_c720": CACHE / f"ablation_{v}_c720.npz" for v in COVARIATE_VARIANTS})
    for name, path in candidates.items():
        if not path.exists():
            print(f"[variant] {name} missing, skipped")
            continue
        z = np.load(path, allow_pickle=True)
        qs[name] = z["q"]
        meta = json.loads(str(z["meta"]))
        ctx_table.append({
            "variant": name,
            "inference_seconds": meta.get("inference_seconds", meta.get("seconds")),
            "tune_afternoon": _metrics_subset(qs[name], act, j7, tune_rows, aft),
            "tune_all": _metrics_subset(qs[name], act, j7, tune_rows, None),
            "test_afternoon_reported_only": _metrics_subset(qs[name], act, j7, test_rows, aft),
            "test_all_reported_only": _metrics_subset(qs[name], act, j7, test_rows, None),
        })
    best_ctx = min(ctx_table, key=lambda r: r["tune_afternoon"]["crps_approx_mw"])["variant"]
    print(f"[variant] selected {best_ctx} on tuning CRPS")

    # 2. Recalibration ---------------------------------------------------------------------
    q_ref = qs["c720"]
    q_raw = qs[best_ctx]
    q_cal, shifts = expanding_year_recalibration(q_raw, act, origins, first_fit_year=2015)
    tune_cal_rows = np.isin(oy, TUNE_DEC)  # 2015 has no prior summer to fit on
    cal_tune = {
        "raw": _metrics_subset(q_raw, act, j7, tune_cal_rows, aft),
        "recalibrated": _metrics_subset(q_cal, act, j7, tune_cal_rows, aft),
    }
    keep_cal = cal_tune["recalibrated"]["crps_approx_mw"] < cal_tune["raw"]["crps_approx_mw"]
    q_new = q_cal if keep_cal else q_raw
    print(f"[calibration] keep={keep_cal}")
    cal_test = {
        "reference_c720_raw": {"afternoon": _metrics_subset(q_ref, act, j7, test_rows, aft),
                               "all": _metrics_subset(q_ref, act, j7, test_rows, None)},
        f"{best_ctx}_raw": {"afternoon": _metrics_subset(q_raw, act, j7, test_rows, aft),
                             "all": _metrics_subset(q_raw, act, j7, test_rows, None)},
        f"{best_ctx}_recalibrated": {"afternoon": _metrics_subset(q_cal, act, j7, test_rows, aft),
                                      "all": _metrics_subset(q_cal, act, j7, test_rows, None)},
    }

    # 3. Decision tables -------------------------------------------------------------------
    dec_years = TUNE_DEC + TEST
    peaks_df = pd.read_csv(ROOT / "data" / "ercot_official_4cp.csv", parse_dates=["interval_end_ct"])
    peaks = official_peak_labels(peaks_df, (2018,) + TEST)
    peaks.update(hourly_max_proxy_labels(series, (2016, 2017)))
    variants = {"reference_c720_raw": q_ref, "new": q_new}
    tables = {name: build_decision_table(series, origins, q, dec_years) for name, q in variants.items()}

    # Proper score of p_exceed on test hours (event = realized load above the decision threshold)
    brier = {}
    for name, dt in tables.items():
        brier[name] = {}
        for lead in ("intraday", "day_ahead"):
            f = dt.frame[(dt.frame["lead"] == lead) & dt.frame["year"].isin(TEST)]
            ev = (f["actual_mw"] > f["threshold_mw"]).to_numpy(dtype=float)
            ev[~np.isfinite(f["actual_mw"].to_numpy())] = np.nan
            brier[name][lead] = brier_and_logloss(f["p_exceed"].to_numpy(), ev)

    # 4. Decision rule selection on tuning months, then test --------------------------------
    decisions = []
    for cost in COSTS:
        cfg = replace(EconomicConfig(), curtailment_cost_usd_per_mwh=cost)
        for lead in ("intraday", "day_ahead"):
            for name, dt in tables.items():
                grid = _policy_grid(dt, peaks, lead, cfg, TUNE_DEC)
                best = max(grid, key=lambda r: (r["net"], -r["hours"]))
                decisions.append({
                    "cost_usd_per_mwh": cost, "lead": lead, "forecast": name,
                    "selected_rule": best["rule"], "selected_param": best["param"],
                    "tuning_net_usd": best["net"], "tuning_hits": f"{best['hits']}/{best['months']}",
                    "test": _score(dt, peaks, lead, cfg, best["rule"], best["param"], TEST),
                    "tuning_grid": grid,
                })
            # fixed references on the reference forecast
            ref = tables["reference_c720_raw"]
            for label, rule, param in (("ref_risk_0.30", "risk", 0.30), ("ref_q90", "quantile", "q90"),
                                       ("ref_q50", "quantile", "q50"), ("ref_j7", "j7", None)):
                decisions.append({"cost_usd_per_mwh": cost, "lead": lead, "forecast": "reference_c720_raw",
                                  "selected_rule": label, "selected_param": param,
                                  "test": _score(ref, peaks, lead, cfg, rule, param, TEST)})

    # 5. Equal-spend ranking on test months, reference vs new --------------------------------
    spend = []
    test_peaks = {k: v for k, v in peaks.items() if k[0] in TEST}
    for name, dt in tables.items():
        sub = type(dt)(dt.frame[dt.frame["year"].isin(TEST)])
        for row in equal_spend_curve(sub, test_peaks, "intraday") + equal_spend_curve(sub, test_peaks, "day_ahead"):
            row["forecast"] = name
            spend.append(row)

    summary = {
        "protocol": __doc__,
        "data_quality": quality,
        "context_selection": {"selected_variant": best_ctx, "table": ctx_table},
        "recalibration": {"kept": bool(keep_cal), "tuning_afternoon": cal_tune, "test": cal_test,
                          "shifts_by_year_group_level_mw": shifts,
                          "groups": ["steps1-24 non-afternoon", "steps1-24 afternoon 13-20",
                                     "steps25-48 non-afternoon", "steps25-48 afternoon 13-20"]},
        "p_exceed_proper_scores_test": brier,
        "decision_rules": [{k: v for k, v in d.items() if k != "tuning_grid"} for d in decisions],
        "runtime_seconds": round(time.perf_counter() - t0, 1),
    }
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "improvement_study.json").write_text(json.dumps(summary, indent=2, default=str), encoding="utf-8")
    pd.DataFrame([{**{k: v for k, v in d.items() if k not in ("test", "tuning_grid")},
                   **{f"test_{k}": v for k, v in d["test"].items()}} for d in decisions]).to_csv(
        OUT / "improvement_decisions.csv", index=False)
    pd.DataFrame(spend).to_csv(OUT / "improvement_equal_spend_test.csv", index=False)
    pd.DataFrame([g | {"cost": d["cost_usd_per_mwh"], "lead": d["lead"], "forecast": d["forecast"]}
                  for d in decisions if "tuning_grid" in d for g in d["tuning_grid"]]).to_csv(
        OUT / "improvement_tuning_grid.csv", index=False)
    np.savez_compressed(CACHE / "q_new_2015-2020.npz", q=q_new)
    _figures(ctx_table, cal_test, best_ctx, spend)
    print(json.dumps({k: summary[k] for k in ("context_selection",)}, default=str)[:300])
    return 0


def _figures(ctx_table: list, cal_test: dict, best_ctx: int, spend: list) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    d = OUT / "figures"
    d.mkdir(parents=True, exist_ok=True)
    fig, ax = plt.subplots(figsize=(8, 4))
    xs = [str(r["variant"]) for r in ctx_table]
    ax.bar(xs, [r["tune_afternoon"]["crps_approx_mw"] for r in ctx_table], color="#2a6fdb")
    ax.set_xlabel("Variant (context hours / native covariates)")
    ax.tick_params(axis="x", labelsize=7)
    ax.set_ylabel("CRPS, afternoon labels 13-20 (MW)")
    ax.set_title("Variant selection on tuning summers 2015-2018")
    ymin = min(r["tune_afternoon"]["crps_approx_mw"] for r in ctx_table)
    ax.set_ylim(ymin * 0.9, None)
    fig.tight_layout()
    fig.savefig(d / "context_selection.png", dpi=130)
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(5, 5))
    ax.plot([0, 1], [0, 1], ls="--", color="#999", lw=1, label="Perfect")
    for name, color in (("reference_c720_raw", "#999999"), (f"{best_ctx}_raw", "#2a6fdb"),
                        (f"{best_ctx}_recalibrated", "#d9480f")):
        rel = cal_test[name]["afternoon"]["reliability"]
        ax.plot([float(k) for k in rel], list(rel.values()), marker="o", ms=3, color=color, label=name)
    ax.set_xlabel("Nominal level tau")
    ax.set_ylabel("Observed P(actual <= q_tau)")
    ax.set_title("Afternoon reliability, test 2019-2020")
    ax.legend(frameon=False, fontsize=8)
    fig.tight_layout()
    fig.savefig(d / "reliability_test_before_after.png", dpi=130)
    plt.close(fig)

    sp = pd.DataFrame(spend)
    sp = sp[(sp["lead"] == "intraday") & sp["policy"].isin(["timestral_risk", "timestral_q90", "seasonal_j7"])]
    fig, ax = plt.subplots(figsize=(6, 4))
    for (fc, pol), g in sp.groupby(["forecast", "policy"]):
        if fc == "new" and pol == "seasonal_j7":
            continue
        ax.plot(g["k_hours_per_month"], g["hits"] / g["months"], marker="o",
                ls="-" if fc == "new" else "--", label=f"{pol} ({fc})")
    ax.set_xlabel("Curtailed hours per month (k)")
    ax.set_ylabel("Share of official 4CP covered")
    ax.set_title("Equal-spend comparison, test 2019-2020, intraday")
    ax.legend(frameon=False, fontsize=7)
    fig.tight_layout()
    fig.savefig(d / "equal_spend_test_ref_vs_new.png", dpi=130)
    plt.close(fig)


if __name__ == "__main__":
    raise SystemExit(main())
