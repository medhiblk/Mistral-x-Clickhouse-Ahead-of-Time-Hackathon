"""Rigorous held-out evaluation of Timestral-209M on the ERCOT system aggregate (Slice S2).

Complements `src/run_backtest_real.py` (which produced the first 2018-2020 scoreboard) with:
* forecast accuracy vs the seasonal J-7 baseline on the SAME target hours (MAE, RMSE, skill),
* full 21-quantile scoring (mean quantile loss, CRPS approximation, per-level reliability,
  80/90/98 % interval coverage), split by lead time,
* decision policies compared at two fixed decision leads (intraday ~9-12 h, day-ahead ~33-36 h),
* an equal-SPEND ranking comparison (top-k hours per month), in addition to the equal-CAP
  causal online policy,
* an out-of-sample protocol for the only tuned parameter (risk threshold calibrated on 2018,
  scored on 2019-2020),
* warning lead time for every caught official 4CP interval,
* the hourly-proxy vs official 15-minute 4CP alignment table.

Time convention: the `ercot` dataset labels are naive Central-time HOUR-ENDING stamps
(label 17:00 = average load 16:00-17:00 CT). The checks in `hourly_proxy_alignment` and the
EIA cross-check in the report document this. An official 4CP interval ending at 16:45 or 17:00
belongs to label 17:00; 14:30 belongs to label 15:00.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from src.contracts import TIMESTRAL_QUANTILE_LEVELS, EconomicConfig

LEVELS = np.asarray(TIMESTRAL_QUANTILE_LEVELS, dtype=np.float64)
IDX = {round(float(t), 2): i for i, t in enumerate(LEVELS)}
ZONES = ("COAST", "EAST", "FAR_WEST", "NORTH", "NORTH_C", "SOUTHERN", "SOUTH_C", "WEST")


# --------------------------------------------------------------------------------------
# Data access (parquet cache today, ClickHouse `ercot_system_hourly` when credentials exist)
# --------------------------------------------------------------------------------------
def load_system_series_from_parquet(path: Path) -> tuple[pd.Series, dict[str, Any]]:
    """Read the Chronos `ercot` parquet and return SUM over the 8 zones (complete hours only)."""
    raw = pd.read_parquet(path)
    frames = []
    for _, row in raw.iterrows():
        frames.append(
            pd.DataFrame(
                {"zone": row["id"], "ts": pd.to_datetime(row["timestamp"]), "mw": row["target"]}
            )
        )
    long = pd.concat(frames, ignore_index=True)
    return _aggregate_zones(long)


def load_system_series_from_clickhouse(client: Any) -> tuple[pd.Series, dict[str, Any]]:
    """Read the same aggregate from ClickHouse (Person 1's `ercot` table)."""
    rows = client.query(
        "SELECT id, timestamp, target FROM ercot WHERE timestamp < toDateTime('2021-01-01 00:00:00')"
    ).result_rows
    long = pd.DataFrame(rows, columns=["zone", "ts", "mw"])
    long["ts"] = pd.to_datetime(long["ts"]).dt.tz_localize(None)
    return _aggregate_zones(long)


def _aggregate_zones(long: pd.DataFrame) -> tuple[pd.Series, dict[str, Any]]:
    long = long.dropna(subset=["ts"])
    dup = int(long.duplicated(subset=["zone", "ts"]).sum())
    long = long.drop_duplicates(subset=["zone", "ts"], keep="first")
    grp = long.groupby("ts")
    total = grp["mw"].sum(min_count=1)
    n_zones = grp["mw"].count()
    complete = total[n_zones == 8]
    full_index = pd.date_range(complete.index.min(), complete.index.max(), freq="h")
    series = complete.reindex(full_index).astype("float64")
    series.name = "ERCOT_SYSTEM"
    quality = {
        "zones": sorted(long["zone"].unique().tolist()),
        "zone_rows": len(long),
        "duplicate_zone_hours_dropped": dup,
        "complete_8_zone_hours": len(complete),
        "incomplete_hours_excluded": int((n_zones < 8).sum()),
        "missing_hours_in_grid": int(series.isna().sum()),
        "first_label": str(series.index.min()),
        "last_label": str(series.index.max()),
    }
    return series, quality


# --------------------------------------------------------------------------------------
# Rolling-origin Timestral inference (batched, strictly causal context)
# --------------------------------------------------------------------------------------
def build_origins(series: pd.Series, years: tuple[int, ...], hour: int = 6) -> list[pd.Timestamp]:
    """Daily origins at `hour`:00 from May 31 (day-ahead for June 1) to Sep 30 of each year."""
    origins = []
    for y in years:
        cur = pd.Timestamp(datetime(y, 5, 31, hour))
        end = pd.Timestamp(datetime(y, 9, 30, hour))
        while cur <= end:
            if cur in series.index:
                origins.append(cur)
            cur += pd.Timedelta(days=1)
    return origins


def run_timestral_rolling(
    series: pd.Series,
    origins: list[pd.Timestamp],
    context_hours: int,
    horizon: int,
    batch_size: int = 64,
    local_files_only: bool = False,
) -> tuple[np.ndarray, dict[str, Any]]:
    """Return Q[n_origin, horizon, 21] from real Timestral-209M; context ends AT the origin label."""
    import time

    from src.timestral_engine import load_timestral_forecaster

    forecaster = load_timestral_forecaster(local_files_only=local_files_only)
    pos = series.index.get_indexer(origins)
    if (pos < context_hours - 1).any():
        raise ValueError("Not enough history before the first origin")
    values = series.to_numpy(dtype=np.float32)
    out = np.empty((len(origins), horizon, len(LEVELS)), dtype=np.float64)
    t0 = time.perf_counter()
    levels_seen: tuple[float, ...] | None = None
    for start in range(0, len(origins), batch_size):
        chunk = pos[start : start + batch_size]
        ctx = np.stack([values[p - context_hours + 1 : p + 1] for p in chunk])  # NaN = missing
        fc = forecaster.forecast(ctx, prediction_length=horizon)
        q = np.asarray(fc.quantiles, dtype=np.float64)
        if q.ndim == 4:
            q = q[:, 0]
        if q.shape != (len(chunk), horizon, len(LEVELS)):
            raise RuntimeError(f"Unexpected Timestral output shape {q.shape}")
        levels_seen = tuple(round(float(x), 4) for x in fc.quantile_levels)
        out[start : start + len(chunk)] = q
    if levels_seen != tuple(round(float(x), 4) for x in LEVELS):
        raise RuntimeError(f"Timestral quantile grid mismatch: {levels_seen}")
    if not np.isfinite(out).all():
        raise RuntimeError("Timestral returned non-finite quantiles")
    out = np.maximum.accumulate(out, axis=2)  # remove any quantile crossing
    meta = {
        "model": "mistralai/Timestral-209M",
        "quantile_levels": list(levels_seen or ()),
        "origins": len(origins),
        "context_hours": context_hours,
        "horizon": horizon,
        "inference_seconds": round(time.perf_counter() - t0, 2),
    }
    return out, meta


# --------------------------------------------------------------------------------------
# Forecast accuracy and calibration
# --------------------------------------------------------------------------------------
def pinball(actual: np.ndarray, pred: np.ndarray, tau: float) -> np.ndarray:
    diff = actual - pred
    return np.maximum(tau * diff, (tau - 1.0) * diff)


def forecast_metrics(q: np.ndarray, actual: np.ndarray, j7: np.ndarray) -> dict[str, Any]:
    """q: (N, H, 21); actual, j7: (N, H). NaN actuals are excluded."""
    mask = np.isfinite(actual) & np.isfinite(j7)
    a = actual[mask]
    qq = q[mask]  # (M, 21)
    j = j7[mask]
    q50 = qq[:, IDX[0.5]]
    err_t = a - q50
    err_j = a - j
    losses = np.stack([pinball(a, qq[:, i], float(t)) for i, t in enumerate(LEVELS)], axis=1)
    # CRPS = 2 * integral_0^1 pinball_tau dtau, trapezoid over the 21-level grid
    crps = 2.0 * np.trapezoid(losses, LEVELS, axis=1)
    reliability = {f"{t:.2f}": round(float(np.mean(a <= qq[:, i])), 4) for i, t in enumerate(LEVELS)}
    mae_t = float(np.mean(np.abs(err_t)))
    mae_j = float(np.mean(np.abs(err_j)))
    return {
        "matched_hours": int(mask.sum()),
        "timestral_q50_mae_mw": round(mae_t, 1),
        "timestral_q50_rmse_mw": round(float(np.sqrt(np.mean(err_t**2))), 1),
        "timestral_q50_bias_mw": round(float(np.mean(-err_t)), 1),
        "seasonal_j7_mae_mw": round(mae_j, 1),
        "seasonal_j7_rmse_mw": round(float(np.sqrt(np.mean(err_j**2))), 1),
        "mae_skill_vs_j7": round(1.0 - mae_t / mae_j, 4) if mae_j > 0 else None,
        "mape_q50_pct": round(float(np.mean(np.abs(err_t) / a)) * 100, 2),
        "mean_quantile_loss_21": round(float(losses.mean()), 1),
        "crps_approx_mw": round(float(crps.mean()), 1),
        "crps_j7_point_mw": round(mae_j, 1),  # CRPS of a point forecast equals its MAE
        "pinball_q10": round(float(losses[:, IDX[0.1]].mean()), 1),
        "pinball_q50": round(float(losses[:, IDX[0.5]].mean()), 1),
        "pinball_q90": round(float(losses[:, IDX[0.9]].mean()), 1),
        "coverage_q10_q90_nominal_0.80": _cov(a, qq, 0.1, 0.9),
        "coverage_q05_q95_nominal_0.90": _cov(a, qq, 0.05, 0.95),
        "coverage_q01_q99_nominal_0.98": _cov(a, qq, 0.01, 0.99),
        "mean_width_q10_q90_mw": round(float(np.mean(qq[:, IDX[0.9]] - qq[:, IDX[0.1]])), 1),
        "reliability_P(actual<=q_tau)": reliability,
    }


def _cov(a: np.ndarray, qq: np.ndarray, lo: float, hi: float) -> float:
    return round(float(np.mean((a >= qq[:, IDX[lo]]) & (a <= qq[:, IDX[hi]]))), 4)


# --------------------------------------------------------------------------------------
# Exceedance probability (vectorised version of src.risk.exceedance_probability)
# --------------------------------------------------------------------------------------
def exceed_prob_vec(qq: np.ndarray, thr: np.ndarray) -> np.ndarray:
    """qq (..., 21) monotone quantiles; thr broadcastable to qq[..., 0]. Linear tail extrapolation."""
    thr = np.broadcast_to(thr, qq.shape[:-1])
    cdf = np.empty(qq.shape[:-1])
    flat_q = qq.reshape(-1, len(LEVELS))
    flat_t = thr.reshape(-1)
    flat_c = cdf.reshape(-1)
    for k in range(flat_q.shape[0]):
        flat_c[k] = _cdf_scalar(flat_q[k], flat_t[k])
    return np.clip(1.0 - cdf, 0.0, 1.0)


def _cdf_scalar(qs: np.ndarray, x: float) -> float:
    if x <= qs[0]:
        w = qs[1] - qs[0]
        return 0.0 if w <= 0 else max(0.0, LEVELS[0] - (LEVELS[1] - LEVELS[0]) / w * (qs[0] - x))
    if x >= qs[-1]:
        w = qs[-1] - qs[-2]
        return 1.0 if w <= 0 else min(1.0, LEVELS[-1] + (LEVELS[-1] - LEVELS[-2]) / w * (x - qs[-1]))
    i = int(np.searchsorted(qs, x, side="right")) - 1
    i = min(max(i, 0), len(qs) - 2)
    lo, hi = qs[i], qs[i + 1]
    if hi == lo:
        return float(LEVELS[i + 1])
    return float(LEVELS[i] + (x - lo) / (hi - lo) * (LEVELS[i + 1] - LEVELS[i]))


# --------------------------------------------------------------------------------------
# Decision-level evaluation
# --------------------------------------------------------------------------------------
def billing_month(label: pd.Timestamp) -> tuple[int, int]:
    """Hour-ending label 00:00 on day 1 belongs to the previous day / month."""
    t = label - pd.Timedelta(hours=1)
    return t.year, t.month


def hour_ending_label(interval_end_ct: datetime) -> pd.Timestamp:
    """Map an official 15-min 4CP interval end to the hour-ending label containing it."""
    ts = pd.Timestamp(interval_end_ct)
    if ts.minute == 0:
        return ts
    return ts.floor("h") + pd.Timedelta(hours=1)


def prior_month_floor(series: pd.Series, year: int, month: int, lookback: int = 5) -> float:
    """Median of the same month's hourly maximum over the previous `lookback` years (causal)."""
    vals = []
    for y in range(year - lookback, year):
        sel = series[(series.index.year == y) & (series.index.month == month)]
        if sel.notna().any():
            vals.append(float(sel.max()))
    return float(np.median(vals)) if vals else float("nan")


@dataclass
class DecisionTable:
    """One row per (lead, target hour) with every policy's signal known at the decision origin."""

    frame: pd.DataFrame


def build_decision_table(
    series: pd.Series,
    origins: list[pd.Timestamp],
    q: np.ndarray,
    years: tuple[int, ...],
) -> DecisionTable:
    """Rows for two fixed leads covering IDENTICAL target hours D 07:00 .. D+1 06:00.

    * intraday : origin D 06:00, steps 1..24
    * day_ahead: origin D-1 06:00, steps 25..48
    """
    origin_pos = {o: i for i, o in enumerate(origins)}
    floors = {(y, m): prior_month_floor(series, y, m) for y in years for m in (6, 7, 8, 9)}
    rows: list[dict[str, Any]] = []
    mtd_cache: dict[tuple[pd.Timestamp, tuple[int, int]], float] = {}
    for o, i in origin_pos.items():
        for lead_name, steps in (("intraday", range(1, 25)), ("day_ahead", range(25, 49))):
            if q.shape[1] < max(steps):
                continue
            # month-to-date maximum known at origin, per target billing month
            for s in steps:
                target = o + pd.Timedelta(hours=s)
                ym = billing_month(target)
                if ym[0] not in years or ym[1] not in (6, 7, 8, 9):
                    continue
                if (o, ym) not in mtd_cache:
                    month_start_label = pd.Timestamp(datetime(ym[0], ym[1], 1, 1))
                    known = series.loc[month_start_label:o]
                    mtd_cache[(o, ym)] = float(known.max()) if known.notna().any() else float("-inf")
                mtd = mtd_cache[(o, ym)]
                floor = floors[ym]
                qs = q[i, s - 1]
                j7_label = target - pd.Timedelta(hours=168)
                rows.append(
                    {
                        "lead": lead_name,
                        "origin": o,
                        "target": target,
                        "step": s,
                        "year": ym[0],
                        "month": ym[1],
                        "mtd_max_mw": mtd,
                        "prior_floor_mw": floor,
                        "threshold_mw": max(mtd, floor),
                        "actual_mw": float(series.get(target, np.nan)),
                        "j7_mw": float(series.get(j7_label, np.nan)),
                        **{f"q{round(t * 100):02d}": float(qs[k]) for k, t in enumerate(LEVELS)},
                    }
                )
    df = pd.DataFrame(rows)
    qcols = [f"q{round(t * 100):02d}" for t in LEVELS]
    df["p_exceed"] = exceed_prob_vec(df[qcols].to_numpy(), df["threshold_mw"].to_numpy())
    df["p_exceed_mtd_only"] = exceed_prob_vec(
        df[qcols].to_numpy(), np.maximum(df["mtd_max_mw"].to_numpy(), 0.0)
    )
    return DecisionTable(df)


POLICIES = ("seasonal_j7", "timestral_q50", "timestral_q90", "timestral_risk")


def _signal(df: pd.DataFrame, policy: str, risk_threshold: float) -> tuple[pd.Series, pd.Series]:
    thr = df["threshold_mw"]
    if policy == "seasonal_j7":
        return df["j7_mw"] > thr, df["j7_mw"]
    if policy.startswith("timestral_q") and policy[len("timestral_q"):].isdigit():
        col = "q" + policy[len("timestral_q"):]
        return df[col] > thr, df[col]
    if policy == "timestral_risk":
        return df["p_exceed"] > risk_threshold, df["p_exceed"]
    raise ValueError(policy)


def online_policy(
    dt: DecisionTable,
    peaks: dict[tuple[int, int], pd.Timestamp],
    lead: str,
    policy: str,
    cfg: EconomicConfig,
    risk_threshold: float,
    max_hours_per_day: int = 2,
    years: tuple[int, ...] | None = None,
) -> dict[str, Any]:
    """Causal online policy: day by day, curtail up to `max_hours_per_day` firing hours
    (highest score first) until the common monthly cap is exhausted. Identical cap,
    identical eligible hours and identical lead for every policy."""
    df = dt.frame[dt.frame["lead"] == lead]
    if years is not None:
        df = df[df["year"].isin(years)]
    fire, score = _signal(df, policy, risk_threshold)
    df = df.assign(fire=fire.to_numpy(), score=score.to_numpy())
    cap = cfg.monthly_curtailment_hour_budget
    months = []
    for (y, m), g in df.groupby(["year", "month"], sort=True):
        if (y, m) not in peaks:
            continue
        used = 0
        chosen: list[pd.Timestamp] = []
        for _, day in g.groupby("origin", sort=True):
            if used >= cap:
                break
            cand = day[day["fire"]].sort_values("score", ascending=False)
            take = cand.head(min(max_hours_per_day, cap - used))
            chosen.extend(take["target"].tolist())
            used += len(take)
        peak_label = peaks[(y, m)]
        hit = peak_label in set(chosen)
        actual_events = g[g["actual_mw"] > g["threshold_mw"]]["target"]
        caught_events = len(set(actual_events) & set(chosen))
        months.append(
            {
                "year": y,
                "month": m,
                "official_4cp_label": str(peak_label),
                "hit": bool(hit),
                "curtailed_hours": len(chosen),
                "false_alert_hours": len(chosen) - int(hit),
                "threshold_exceed_events": len(actual_events),
                "threshold_events_caught": int(caught_events),
                "gross_usd": cfg.peak_value_usd(cfg.flexible_mw) if hit else 0.0,
                "cost_usd": cfg.curtailment_window_cost_usd(cfg.flexible_mw, float(len(chosen))),
            }
        )
    mdf = pd.DataFrame(months)
    hours = int(mdf["curtailed_hours"].sum())
    hits = int(mdf["hit"].sum())
    ev = int(mdf["threshold_exceed_events"].sum())
    caught = int(mdf["threshold_events_caught"].sum())
    gross = float(mdf["gross_usd"].sum())
    cost = float(mdf["cost_usd"].sum())
    return {
        "policy": policy,
        "lead": lead,
        "months": len(mdf),
        "official_4cp_hits": hits,
        "missed_4cp": int(len(mdf) - hits),
        "detection_rate": round(hits / max(1, len(mdf)), 4),
        "curtailed_hours": hours,
        "false_alert_hours": hours - hits,
        "precision_4cp_per_hour": round(hits / hours, 4) if hours else None,
        "threshold_event_recall": round(caught / ev, 4) if ev else None,
        "threshold_event_precision": round(caught / hours, 4) if hours else None,
        "simulated_gross_usd": round(gross, 0),
        "simulated_cost_usd": round(cost, 0),
        "simulated_net_usd": round(gross - cost, 0),
        "monthly": months,
    }


def equal_spend_curve(
    dt: DecisionTable,
    peaks: dict[tuple[int, int], pd.Timestamp],
    lead: str,
    ks: tuple[int, ...] = (1, 2, 3, 4, 6, 8, 12, 18, 24, 36),
) -> list[dict[str, Any]]:
    """Discrimination at EQUAL SPEND: each policy ranks every eligible hour of the month by its
    own score and keeps exactly k. Uses all forecasts of the month at once, so it measures
    ranking power, not a deployable schedule (that is `online_policy`)."""
    df = dt.frame[dt.frame["lead"] == lead]
    out = []
    for policy in POLICIES:
        _, score = _signal(df, policy, 0.0)
        d = df.assign(score=score.to_numpy())
        if policy == "seasonal_j7":
            d = d.assign(score=d["j7_mw"] - d["threshold_mw"])
        elif policy in ("timestral_q50", "timestral_q90"):
            col = "q50" if policy == "timestral_q50" else "q90"
            d = d.assign(score=d[col] - d["threshold_mw"])
        for k in ks:
            hits = 0
            n = 0
            for (y, m), g in d.groupby(["year", "month"]):
                if (y, m) not in peaks:
                    continue
                n += 1
                top = set(g.nlargest(k, "score")["target"])
                hits += int(peaks[(y, m)] in top)
            out.append({"policy": policy, "lead": lead, "k_hours_per_month": k, "hits": hits, "months": n})
    return out


def warning_lead_times(
    dt: DecisionTable, peaks: dict[tuple[int, int], pd.Timestamp], risk_threshold: float
) -> list[dict[str, Any]]:
    """Earliest origin whose Timestral risk flag (p_exceed > threshold) covered each 4CP hour."""
    df = dt.frame
    out = []
    for (y, m), label in sorted(peaks.items()):
        rows = df[df["target"] == label].sort_values("origin")
        if rows.empty:
            continue
        flagged = rows[rows["p_exceed"] > risk_threshold]
        first = flagged.iloc[0] if not flagged.empty else None
        out.append(
            {
                "year": y,
                "month": m,
                "official_4cp_label": str(label),
                "p_exceed_day_ahead": _first(rows, "day_ahead", "p_exceed"),
                "p_exceed_intraday": _first(rows, "intraday", "p_exceed"),
                "q50_intraday_mw": _first(rows, "intraday", "q50"),
                "q90_intraday_mw": _first(rows, "intraday", "q90"),
                "threshold_intraday_mw": _first(rows, "intraday", "threshold_mw"),
                "actual_mw": float(rows.iloc[0]["actual_mw"]),
                "first_warning_lead_hours": (
                    float((label - first["origin"]).total_seconds() / 3600) if first is not None else None
                ),
            }
        )
    return out


def _first(rows: pd.DataFrame, lead: str, col: str) -> float | None:
    r = rows[rows["lead"] == lead]
    return round(float(r.iloc[0][col]), 4) if not r.empty else None


def hourly_proxy_alignment(series: pd.Series, peaks_df: pd.DataFrame) -> list[dict[str, Any]]:
    """Does the hourly monthly maximum fall in the same hour as the official 15-min 4CP?"""
    out = []
    for _, p in peaks_df.iterrows():
        y, m = int(p["year"]), int(p["month"])
        label = hour_ending_label(p["interval_end_ct"])
        start = pd.Timestamp(datetime(y, m, 1, 0))
        end = pd.Timestamp(datetime(y + (m == 12), m % 12 + 1, 1, 0))
        month = series[(series.index > start) & (series.index <= end)]  # hour-ending labels
        if month.dropna().empty:
            continue
        max_label = month.idxmax()
        ranked = month.rank(ascending=False, method="min")
        out.append(
            {
                "year": y,
                "month": m,
                "official_interval_end_ct": str(p["interval_end_ct"]),
                "official_mw_15min": float(p["official_mw"]),
                "hour_ending_label": str(label),
                "hourly_mw_at_label": round(float(series.get(label, math.nan)), 1),
                "hourly_monthly_max_label": str(max_label),
                "hourly_monthly_max_mw": round(float(month.max()), 1),
                "same_hour_as_hourly_max": bool(max_label == label),
                "rank_of_official_hour_in_month": int(ranked.get(label, -1)),
            }
        )
    return out


def calibrate_risk_threshold(
    dt: DecisionTable,
    peaks: dict[tuple[int, int], pd.Timestamp],
    lead: str,
    cfg: EconomicConfig,
    calib_years: tuple[int, ...],
    grid: tuple[float, ...],
) -> tuple[float, list[dict[str, Any]]]:
    """Pick the risk threshold maximising simulated net value on calibration years ONLY."""
    trials = []
    for thr in grid:
        r = online_policy(dt, peaks, lead, "timestral_risk", cfg, thr, years=calib_years)
        trials.append({"threshold": thr, "net_usd": r["simulated_net_usd"], "hits": r["official_4cp_hits"],
                       "hours": r["curtailed_hours"]})
    best = max(trials, key=lambda t: (t["net_usd"], -t["threshold"]))
    return float(best["threshold"]), trials


def to_timestamp(x: Any) -> pd.Timestamp:
    return pd.Timestamp(x)


def official_peak_labels(peaks_df: pd.DataFrame, years: tuple[int, ...]) -> dict[tuple[int, int], pd.Timestamp]:
    out = {}
    for _, p in peaks_df.iterrows():
        if int(p["year"]) in years:
            out[(int(p["year"]), int(p["month"]))] = hour_ending_label(p["interval_end_ct"])
    return out


def seasonal_j7_matrix(series: pd.Series, origins: list[pd.Timestamp], horizon: int) -> np.ndarray:
    pos = series.index.get_indexer(origins)
    vals = series.to_numpy()
    out = np.empty((len(origins), horizon))
    for i, p in enumerate(pos):
        for s in range(1, horizon + 1):
            j = p + s - 168
            out[i, s - 1] = vals[j] if 0 <= j < len(vals) else np.nan
    return out


def actual_matrix(series: pd.Series, origins: list[pd.Timestamp], horizon: int) -> np.ndarray:
    pos = series.index.get_indexer(origins)
    vals = series.to_numpy()
    out = np.full((len(origins), horizon), np.nan)
    for i, p in enumerate(pos):
        seg = vals[p + 1 : p + 1 + horizon]
        out[i, : len(seg)] = seg
    return out


# --------------------------------------------------------------------------------------
# Improvement layer: per-level quantile recalibration, proper scoring of p_exceed, proxy labels
# --------------------------------------------------------------------------------------
def calibration_groups(origins: list[pd.Timestamp], horizon: int, afternoon: tuple[int, int] = (13, 20)) -> np.ndarray:
    """Group id per (origin, step): 0/1 = steps 1-24 non-afternoon/afternoon, 2/3 = steps 25-48."""
    g = np.zeros((len(origins), horizon), dtype=np.int64)
    for i, o in enumerate(origins):
        for s in range(1, horizon + 1):
            h = (o + pd.Timedelta(hours=s)).hour
            g[i, s - 1] = (2 if s > 24 else 0) + int(afternoon[0] <= h <= afternoon[1])
    return g


def fit_level_shifts(q: np.ndarray, actual: np.ndarray, groups: np.ndarray, n_groups: int = 4) -> np.ndarray:
    """Per-group, per-level additive shift s_tau = empirical tau-quantile of (y - q_tau).

    After the shift, P(y <= q_tau + s_tau) = tau on the fitting sample. Fitted ONLY on
    origins whose targets are fully realized before the period it is applied to.
    """
    shifts = np.zeros((n_groups, len(LEVELS)))
    for g in range(n_groups):
        m = (groups == g) & np.isfinite(actual)
        if m.sum() < 200:
            continue
        resid = actual[m][:, None] - q[m]
        for k, t in enumerate(LEVELS):
            shifts[g, k] = float(np.quantile(resid[:, k], t))
    return shifts


def apply_level_shifts(q: np.ndarray, groups: np.ndarray, shifts: np.ndarray) -> np.ndarray:
    out = q + shifts[groups]
    return np.maximum.accumulate(out, axis=-1)


def expanding_year_recalibration(
    q: np.ndarray, actual: np.ndarray, origins: list[pd.Timestamp], first_fit_year: int
) -> tuple[np.ndarray, dict[int, list[list[float]]]]:
    """Recalibrate each summer Y with shifts fitted on summers [first_fit_year, Y-1] only.

    Years without any prior fitting summer are left uncalibrated (returned unchanged).
    """
    groups = calibration_groups(origins, q.shape[1])
    years = np.array([o.year for o in origins])
    out = q.copy()
    used: dict[int, list[list[float]]] = {}
    for y in sorted(set(years.tolist())):
        fit = (years >= first_fit_year) & (years < y)
        if not fit.any():
            continue
        sh = fit_level_shifts(q[fit], actual[fit], groups[fit])
        sel = years == y
        out[sel] = apply_level_shifts(q[sel], groups[sel], sh)
        used[int(y)] = np.round(sh, 1).tolist()
    return out, used


def brier_and_logloss(p: np.ndarray, event: np.ndarray) -> dict[str, float]:
    """Proper scores of a probability forecast (lower is better)."""
    m = np.isfinite(p) & np.isfinite(event)
    pp = np.clip(p[m], 1e-4, 1 - 1e-4)
    e = event[m].astype(float)
    base = e.mean()
    return {
        "n": int(m.sum()),
        "event_rate": round(float(base), 4),
        "brier": round(float(np.mean((pp - e) ** 2)), 5),
        "brier_climatology": round(float(np.mean((base - e) ** 2)), 5),
        "log_loss": round(float(-np.mean(e * np.log(pp) + (1 - e) * np.log(1 - pp))), 4),
    }


def hourly_max_proxy_labels(series: pd.Series, years: tuple[int, ...]) -> dict[tuple[int, int], pd.Timestamp]:
    """Hour-ending label of each summer month's hourly maximum (proxy 4CP for tuning years only)."""
    out = {}
    for y in years:
        for m in (6, 7, 8, 9):
            start = pd.Timestamp(datetime(y, m, 1, 0))
            end = pd.Timestamp(datetime(y, m + 1, 1, 0))
            month = series[(series.index > start) & (series.index <= end)]
            if month.notna().any():
                out[(y, m)] = month.idxmax()
    return out


__all__ = [
    "DecisionTable",
    "build_decision_table",
    "build_origins",
    "equal_spend_curve",
    "forecast_metrics",
    "hourly_proxy_alignment",
    "load_system_series_from_clickhouse",
    "load_system_series_from_parquet",
    "online_policy",
    "run_timestral_rolling",
    "timedelta",
    "warning_lead_times",
]
