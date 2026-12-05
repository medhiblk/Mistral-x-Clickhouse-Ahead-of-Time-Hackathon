"""Native Timestral-209M Super-Powers 4-Arm Causal Ablation on ERCOT (2018-2020, 366 daily origins).

Tests Timestral-209M's 3 native architectural capabilities on the exact 366 Summer 2018-2020
origins (06:00 CT, Jun-Sep, 12 official PUCT 4CP peaks, 2021 strictly untouched, zero external
data, identical 18h/month budget & shared `compute_dispatch_window`):

  Arm 1: `uni_720h_baseline`            — 720h (30d) univariate ERCOT_SYSTEM (raw + Online CQR)
  Arm 2: `uni_720h_calendar_known_cov`  — 720h + 4 deterministic continuous `known_covariates`
                                          (sin/cos hour, is_weekend, is_us_holiday over T+48)
  Arm 3: `uni_2880h_long_context`       — 2,880h (120d / 4-month) native long context (raw + Online CQR)
  Arm 4: `multi_8zones_joint_336h`      — native joint multivariate (B, 8, 336) across all 8 ERCOT zones
                                          (per-zone MAE/coverage + bottom-up sum(q50) + comonotonicity audit)

Saves full measured results to `data/timestral_superpowers_ablation.json`.
"""

from __future__ import annotations

import json
import math
import sys
import time
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.backtest import pinball_loss
from src.clickhouse_io import (
    OFFICIAL_ERCOT_4CP_2018_2021,
    get_write_client,
    query_prior_month_max_floor,
)
from src.contracts import (
    EconomicConfig,
    apply_conformal_calibration,
    compute_dispatch_window,
    exceedance_probability_from_quantiles,
)
from src.timestral_engine import load_timestral_forecaster

OUTPUT_JSON = ROOT / "data" / "timestral_superpowers_ablation.json"
ERCOT_ZONES = ("COAST", "EAST", "FAR_WEST", "NORTH", "NORTH_C", "SOUTHERN", "SOUTH_C", "WEST")

# Exact deterministic US federal summer holidays (Memorial Day, Independence Day observed, Labor Day)
US_SUMMER_HOLIDAYS: set[date] = {
    date(2017, 5, 29),
    date(2017, 7, 4),
    date(2017, 9, 4),
    date(2018, 5, 28),
    date(2018, 7, 4),
    date(2018, 9, 3),
    date(2019, 5, 27),
    date(2019, 7, 4),
    date(2019, 9, 2),
    date(2020, 5, 25),
    date(2020, 7, 3),
    date(2020, 7, 4),
    date(2020, 9, 7),
}


def _hour_ending_for_4cp(interval_end_ct: datetime) -> datetime:
    dt = interval_end_ct.replace(tzinfo=None)
    if dt.minute == 0 and dt.second == 0:
        return dt
    return dt.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)


def _calendar_features_for_timestamps(ts_list: list[datetime]) -> np.ndarray:
    """Return deterministic (4, L) float32 known_covariates: sin(h), cos(h), is_weekend, is_us_holiday."""
    L = len(ts_list)
    feats = np.zeros((4, L), dtype=np.float32)
    for i, ts in enumerate(ts_list):
        ang = 2.0 * math.pi * (ts.hour / 24.0)
        feats[0, i] = math.sin(ang)
        feats[1, i] = math.cos(ang)
        feats[2, i] = 1.0 if ts.weekday() >= 5 else 0.0
        feats[3, i] = 1.0 if ts.date() in US_SUMMER_HOLIDAYS else 0.0
    return feats


def _evaluate_univariate_arm(
    arm_id: str,
    description: str,
    q_preds: np.ndarray,  # (N_origins, 48, 21)
    origins: list[datetime],
    actuals_by_ts: dict[datetime, float],
    raw_rm_by_origin: dict[datetime, float],
    prior_floor_by_origin: dict[datetime, float],
    official_map: dict[tuple[int, int], dict[str, Any]],
    cfg: EconomicConfig,
    infer_seconds: float,
    context_hours: int,
    uses_known_covariates: bool = False,
    window_hours: int = 2,
    monthly_hour_budget: int = 18,
) -> dict[str, Any]:
    """Score both Raw 21q and Strictly Causal Online CQR under identical 18h/mo budget."""
    n_origins, horizon, _ = q_preds.shape
    raw_c_star = cfg.critical_probability_threshold(window_hours=float(window_hours))
    c_star = max(raw_c_star, 0.25)
    max_windows_per_month = monthly_hour_budget // window_hours

    # Online CQR strictly causal rolling buffer (30d = 720 realized hours)
    pending: list[tuple[datetime, float, float, float, float]] = []
    realized_e80: list[float] = []
    realized_e90: list[float] = []
    cqr_q_preds = np.empty_like(q_preds)

    # Metrics accumulators (raw & CQR)
    raw_abs, raw_p10, raw_p50, raw_p90 = [], [], [], []
    raw_in80, raw_in90, matched = 0, 0, 0
    cqr_abs, cqr_p10, cqr_p50, cqr_p90 = [], [], [], []
    cqr_in80, cqr_in90 = 0, 0

    origin_recs: list[dict[str, Any]] = []

    for idx_o, origin in enumerate(origins):
        still_pending: list[tuple[datetime, float, float, float, float]] = []
        for t_ts, q05_v, q10_v, q90_v, q95_v in pending:
            if t_ts <= origin:
                y_obs = actuals_by_ts.get(t_ts)
                if y_obs is not None:
                    realized_e80.append(max(q10_v - y_obs, y_obs - q90_v))
                    realized_e90.append(max(q05_v - y_obs, y_obs - q95_v))
            else:
                still_pending.append((t_ts, q05_v, q10_v, q90_v, q95_v))
        pending = still_pending

        if len(realized_e80) >= 24:
            win80 = realized_e80[-720:]
            win90 = realized_e90[-720:]
            n80, n90 = len(win80), len(win90)
            delta_80 = float(np.quantile(win80, min(1.0, (0.80 * (n80 + 1)) / n80)))
            delta_90 = float(np.quantile(win90, min(1.0, (0.90 * (n90 + 1)) / n90)))
        else:
            delta_80, delta_90 = 0.0, 0.0

        for h in range(horizon):
            t_ts = origin + timedelta(hours=h + 1)
            q21 = tuple(float(x) for x in q_preds[idx_o, h, :])
            pending.append((t_ts, q21[1], q21[2], q21[18], q21[19]))
            cal_q21 = apply_conformal_calibration(q21, delta_80_mw=delta_80, delta_90_mw=delta_90)
            cqr_q_preds[idx_o, h, :] = cal_q21

            act = actuals_by_ts.get(t_ts)
            if act is not None:
                matched += 1
                raw_abs.append(abs(act - q21[10]))
                raw_p10.append(pinball_loss(act, q21[2], 0.10))
                raw_p50.append(pinball_loss(act, q21[10], 0.50))
                raw_p90.append(pinball_loss(act, q21[18], 0.90))
                if q21[2] <= act <= q21[18]:
                    raw_in80 += 1
                if q21[1] <= act <= q21[19]:
                    raw_in90 += 1

                cqr_abs.append(abs(act - cal_q21[10]))
                cqr_p10.append(pinball_loss(act, cal_q21[2], 0.10))
                cqr_p50.append(pinball_loss(act, cal_q21[10], 0.50))
                cqr_p90.append(pinball_loss(act, cal_q21[18], 0.90))
                if cal_q21[2] <= act <= cal_q21[18]:
                    cqr_in80 += 1
                if cal_q21[1] <= act <= cal_q21[19]:
                    cqr_in90 += 1

        # Next 24h day-ahead peak selection (identical to src/run_backtest_real.py)
        day_raw = q_preds[idx_o, :24, :]
        day_cqr = cqr_q_preds[idx_o, :24, :]
        peak_h_raw = int(np.argmax(day_raw[:, 18]))
        peak_h_cqr = int(np.argmax(day_cqr[:, 18]))
        eff_thr = max(raw_rm_by_origin[origin], prior_floor_by_origin[origin])

        p_raw = exceedance_probability_from_quantiles(tuple(float(x) for x in day_raw[peak_h_raw]), eff_thr)
        p_cqr = exceedance_probability_from_quantiles(tuple(float(x) for x in day_cqr[peak_h_cqr]), eff_thr)
        origin_recs.append(
            {
                "origin": origin,
                "year": origin.year,
                "month": origin.month,
                "peak_ts_raw": origin + timedelta(hours=peak_h_raw + 1),
                "peak_ts_cqr": origin + timedelta(hours=peak_h_cqr + 1),
                "p_raw": round(p_raw, 4),
                "p_cqr": round(p_cqr, 4),
            }
        )

    by_month: dict[tuple[int, int], list[dict[str, Any]]] = {}
    for r in origin_recs:
        by_month.setdefault((r["year"], r["month"]), []).append(r)

    def _score_policy(mode: str) -> dict[str, Any]:
        hits = 0
        total_h = 0
        gross = 0.0
        cost = 0.0
        monthly: list[dict[str, Any]] = []
        for ym in sorted(official_map):
            off = official_map[ym]
            target_he: datetime = off["target_hour_ending"]
            windows_used = 0
            curtailed: set[datetime] = set()
            triggered_days: list[str] = []
            for r in by_month.get(ym, []):
                if windows_used >= max_windows_per_month:
                    break
                prob = r["p_cqr"] if mode == "cqr" else r["p_raw"]
                center = r["peak_ts_cqr"] if mode == "cqr" else r["peak_ts_raw"]
                if prob >= c_star:
                    windows_used += 1
                    triggered_days.append(r["origin"].strftime("%Y-%m-%d"))
                    _, _, covered_hes = compute_dispatch_window(center, window_hours)
                    curtailed.update(covered_hes)
            hit = target_he in curtailed
            nh = len(curtailed)
            mg = cfg.peak_value_usd(cfg.flexible_mw) if hit else 0.0
            mc = cfg.curtailment_window_cost_usd(cfg.flexible_mw, float(nh))
            if hit:
                hits += 1
            total_h += nh
            gross += mg
            cost += mc
            monthly.append(
                {
                    "year": ym[0],
                    "month": ym[1],
                    "official_4cp_ct": off["interval_end_ct"].isoformat(),
                    "target_hour_ending": target_he.isoformat(),
                    "hit": hit,
                    "curtailed_hours": nh,
                    "triggered_days": triggered_days,
                    "curtailed_hour_endings": sorted(h.isoformat() for h in curtailed),
                    "net_value_usd": round(mg - mc, 2),
                }
            )
        return {
            "hits_of_12": hits,
            "hit_rate": round(hits / 12.0, 4),
            "curtailed_hours": total_h,
            "gross_saved_usd": round(gross, 2),
            "curtailment_cost_usd": round(cost, 2),
            "net_value_usd": round(gross - cost, 2),
            "avoided_peaker_tco2": round(cfg.avoided_peaker_tco2(cfg.flexible_mw, float(total_h)), 1),
            "monthly_breakdown": monthly,
        }

    return {
        "arm_id": arm_id,
        "description": description,
        "causal_integrity": "100% causal (zero future load or external weather data; 2021 untouched)",
        "context_hours": context_hours,
        "uses_known_covariates": uses_known_covariates,
        "origins_evaluated": n_origins,
        "matched_hours": matched,
        "total_cpu_seconds": round(infer_seconds, 2),
        "mean_ms_per_origin": round((infer_seconds * 1000.0) / max(1, n_origins), 2),
        "raw_calibration": {
            "mae_q50_mw": round(float(np.mean(raw_abs)), 1),
            "pinball_q10": round(float(np.mean(raw_p10)), 1),
            "pinball_q50": round(float(np.mean(raw_p50)), 1),
            "pinball_q90": round(float(np.mean(raw_p90)), 1),
            "coverage_q10_q90": round(raw_in80 / max(1, matched), 4),
            "coverage_q05_q95": round(raw_in90 / max(1, matched), 4),
        },
        "cqr_calibration": {
            "mae_q50_mw": round(float(np.mean(cqr_abs)), 1),
            "pinball_q10": round(float(np.mean(cqr_p10)), 1),
            "pinball_q50": round(float(np.mean(cqr_p50)), 1),
            "pinball_q90": round(float(np.mean(cqr_p90)), 1),
            "coverage_q10_q90": round(cqr_in80 / max(1, matched), 4),
            "coverage_q05_q95": round(cqr_in90 / max(1, matched), 4),
        },
        "policy_raw_c_star": _score_policy("raw"),
        "policy_cqr_c_star": _score_policy("cqr"),
    }


def _run_batched_univariate(
    forecaster: Any,
    contexts: np.ndarray,  # (N, T)
    horizon: int = 48,
    known_covs: np.ndarray | None = None,  # (N, C, T+H)
    batch_size: int = 16,
) -> tuple[np.ndarray, float]:
    n = contexts.shape[0]
    out = np.empty((n, horizon, 21), dtype=np.float64)
    t0 = time.perf_counter()
    for start in range(0, n, batch_size):
        end = min(n, start + batch_size)
        x_b = contexts[start:end]
        if known_covs is not None:
            fc = forecaster.forecast(x_b, prediction_length=horizon, known_covariates=known_covs[start:end])
        else:
            fc = forecaster.forecast(x_b, prediction_length=horizon)
        q = fc.quantiles.detach().cpu().numpy() if hasattr(fc.quantiles, "detach") else np.asarray(fc.quantiles)
        if q.ndim == 4:
            q = q[:, 0, :, :]
        out[start:end] = q
    elapsed = time.perf_counter() - t0
    return out, elapsed


def main() -> int:
    load_dotenv(ROOT / ".env", override=False)
    t_total = time.perf_counter()
    client = get_write_client(timeout_s=120)
    cfg = EconomicConfig(monthly_curtailment_hour_budget=18)

    print("1/5 Pulling ERCOT system + 8-zone hourly history (2013-2020, 2021 untouched) from ClickHouse Cloud...")
    sys_rows = client.query(
        """
        SELECT timestamp, system_mw
        FROM ercot_system_hourly
        WHERE timestamp >= toDateTime('2013-01-01 00:00:00')
          AND timestamp <= toDateTime('2021-01-05 00:00:00')
        ORDER BY timestamp ASC
        """
    ).result_rows
    timestamps = [r[0].replace(tzinfo=None) for r in sys_rows]
    sys_vals = np.asarray([float(r[1]) for r in sys_rows], dtype=np.float64)
    ts_to_idx = {ts: i for i, ts in enumerate(timestamps)}
    actuals_by_ts = {ts: float(v) for ts, v in zip(timestamps, sys_vals)}

    zone_rows = client.query(
        """
        SELECT id, timestamp, target
        FROM ercot
        WHERE timestamp >= toDateTime('2018-04-01 00:00:00')
          AND timestamp <= toDateTime('2020-10-05 00:00:00')
        ORDER BY id ASC, timestamp ASC
        """
    ).result_rows
    zone_actuals: dict[str, dict[datetime, float]] = {z: {} for z in ERCOT_ZONES}
    for zid, ts, mw in zone_rows:
        z = str(zid)
        if z in zone_actuals:
            zone_actuals[z][ts.replace(tzinfo=None)] = float(mw)

    # Causal prior-5-year SQL median floors (identical to src/run_backtest_real.py)
    prior_floors: dict[tuple[int, int], float] = {}
    for yr in (2018, 2019, 2020):
        for mo in (6, 7, 8, 9):
            prior_floors[(yr, mo)] = query_prior_month_max_floor(
                client, year=yr, month=mo, lookback_years=5, quantile_level=0.50
            )

    official_map: dict[tuple[int, int], dict[str, Any]] = {}
    for yr, mo, dt_ct, mw, src in OFFICIAL_ERCOT_4CP_2018_2021:
        if yr in (2018, 2019, 2020):
            official_map[(yr, mo)] = {
                "year": yr,
                "month": mo,
                "interval_end_ct": dt_ct.replace(tzinfo=None),
                "target_hour_ending": _hour_ending_for_4cp(dt_ct),
                "official_mw": mw,
                "source_doc": src,
            }

    # Exact 366 daily Summer 2018-2020 origins at 06:00 CT
    origins: list[datetime] = []
    for yr in (2018, 2019, 2020):
        cur = datetime(yr, 6, 1, 6, 0)
        end = datetime(yr, 9, 30, 6, 0)
        while cur <= end:
            if cur in ts_to_idx and ts_to_idx[cur] >= 2880:
                origins.append(cur)
            cur += timedelta(days=1)
    print(f"    Loaded {len(timestamps):,} system hours & {len(origins)} Summer 2018-2020 origins.")

    raw_rm_by_origin: dict[datetime, float] = {}
    prior_floor_by_origin: dict[datetime, float] = {}
    ctx_720 = np.empty((len(origins), 720), dtype=np.float32)
    ctx_2880 = np.empty((len(origins), 2880), dtype=np.float32)
    known_cov_720 = np.empty((len(origins), 4, 720 + 48), dtype=np.float32)
    ctx_multi_336 = np.empty((len(origins), len(ERCOT_ZONES), 336), dtype=np.float32)

    for i, origin in enumerate(origins):
        end_idx = ts_to_idx[origin] + 1
        ctx_720[i] = sys_vals[end_idx - 720 : end_idx].astype(np.float32)
        ctx_2880[i] = sys_vals[end_idx - 2880 : end_idx].astype(np.float32)

        month_start = origin.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        m_start_idx = ts_to_idx.get(month_start, max(0, end_idx - 24))
        raw_rm_by_origin[origin] = (
            float(np.max(sys_vals[m_start_idx:end_idx])) if end_idx > m_start_idx else float(ctx_720[i, -1])
        )
        prior_floor_by_origin[origin] = prior_floors[(origin.year, origin.month)]

        # Deterministic calendar schedule over T=720 history + H=48 future
        full_ts = [origin - timedelta(hours=719 - k) for k in range(720)] + [
            origin + timedelta(hours=h + 1) for h in range(48)
        ]
        known_cov_720[i] = _calendar_features_for_timestamps(full_ts)

        # 8-zone strictly causal 336h window
        zone_ts = [origin - timedelta(hours=335 - k) for k in range(336)]
        for z_idx, z_id in enumerate(ERCOT_ZONES):
            z_map = zone_actuals[z_id]
            last_v = 0.0
            for k, t_z in enumerate(zone_ts):
                v = z_map.get(t_z)
                if v is not None:
                    last_v = v
                ctx_multi_336[i, z_idx, k] = last_v

    forecaster = load_timestral_forecaster(local_files_only=True)

    print("2/5 Arm 1: uni_720h_baseline (B=16)...")
    q_720, s_720 = _run_batched_univariate(forecaster, ctx_720, horizon=48, batch_size=16)
    arm1 = _evaluate_univariate_arm(
        "uni_720h_baseline",
        "Timestral-209M 720h (30-day) univariate ERCOT_SYSTEM baseline",
        q_720,
        origins,
        actuals_by_ts,
        raw_rm_by_origin,
        prior_floor_by_origin,
        official_map,
        cfg,
        s_720,
        context_hours=720,
        uses_known_covariates=False,
    )
    print(
        f"    -> {s_720:.1f}s | MAE={arm1['raw_calibration']['mae_q50_mw']} MW | "
        f"Raw={arm1['policy_raw_c_star']['hits_of_12']}/12 (${arm1['policy_raw_c_star']['net_value_usd']:,.0f}) | "
        f"CQR={arm1['policy_cqr_c_star']['hits_of_12']}/12 (${arm1['policy_cqr_c_star']['net_value_usd']:,.0f})"
    )

    print("3/5 Arm 2: uni_2880h_long_context (4 months = 2,880h, B=16)...")
    q_2880, s_2880 = _run_batched_univariate(forecaster, ctx_2880, horizon=48, batch_size=16)
    arm2 = _evaluate_univariate_arm(
        "uni_2880h_long_context",
        "Timestral-209M 2,880h (120-day / 4-month) native long-context univariate",
        q_2880,
        origins,
        actuals_by_ts,
        raw_rm_by_origin,
        prior_floor_by_origin,
        official_map,
        cfg,
        s_2880,
        context_hours=2880,
        uses_known_covariates=False,
    )
    print(
        f"    -> {s_2880:.1f}s | MAE={arm2['raw_calibration']['mae_q50_mw']} MW | "
        f"Raw={arm2['policy_raw_c_star']['hits_of_12']}/12 (${arm2['policy_raw_c_star']['net_value_usd']:,.0f}) | "
        f"CQR={arm2['policy_cqr_c_star']['hits_of_12']}/12 (${arm2['policy_cqr_c_star']['net_value_usd']:,.0f})"
    )

    print("4/5 Arm 3: uni_720h_calendar_known_cov (continuous sin/cos hour + weekend + US holiday, B=16)...")
    q_cal, s_cal = _run_batched_univariate(
        forecaster, ctx_720, horizon=48, known_covs=known_cov_720, batch_size=16
    )
    arm3 = _evaluate_univariate_arm(
        "uni_720h_calendar_known_cov",
        "Timestral-209M 720h + 4 deterministic continuous known_covariates (sin/cos hour, weekend, US holiday)",
        q_cal,
        origins,
        actuals_by_ts,
        raw_rm_by_origin,
        prior_floor_by_origin,
        official_map,
        cfg,
        s_cal,
        context_hours=720,
        uses_known_covariates=True,
    )
    print(
        f"    -> {s_cal:.1f}s | MAE={arm3['raw_calibration']['mae_q50_mw']} MW | "
        f"Raw={arm3['policy_raw_c_star']['hits_of_12']}/12 (${arm3['policy_raw_c_star']['net_value_usd']:,.0f}) | "
        f"CQR={arm3['policy_cqr_c_star']['hits_of_12']}/12 (${arm3['policy_cqr_c_star']['net_value_usd']:,.0f})"
    )

    print("5/5 Arm 4: multi_8zones_joint_336h (native joint multivariate (B, 8, 336), B=16)...")
    t_m = time.perf_counter()
    q_multi = np.empty((len(origins), len(ERCOT_ZONES), 48, 21), dtype=np.float64)
    for start in range(0, len(origins), 16):
        end = min(len(origins), start + 16)
        fc = forecaster.forecast(ctx_multi_336[start:end], prediction_length=48)
        q = fc.quantiles.detach().cpu().numpy() if hasattr(fc.quantiles, "detach") else np.asarray(fc.quantiles)
        q_multi[start:end] = q
    s_multi = time.perf_counter() - t_m

    # Evaluate per-zone metrics + bottom-up system median + naive comonotonic sum(q10..q90) audit
    per_zone_stats: dict[str, dict[str, float]] = {}
    for z_idx, z_id in enumerate(ERCOT_ZONES):
        z_abs, z_in80, z_n = [], 0, 0
        z_map = zone_actuals[z_id]
        for i, origin in enumerate(origins):
            for h in range(48):
                act = z_map.get(origin + timedelta(hours=h + 1))
                if act is None:
                    continue
                z_n += 1
                q21 = q_multi[i, z_idx, h, :]
                z_abs.append(abs(act - q21[10]))
                if q21[2] <= act <= q21[18]:
                    z_in80 += 1
        per_zone_stats[z_id] = {
            "mae_q50_mw": round(float(np.mean(z_abs)), 1),
            "coverage_q10_q90": round(z_in80 / max(1, z_n), 4),
            "matched_hours": z_n,
        }

    # Bottom-up sum of zonal quantiles across the 8 zones
    sum_q_multi = np.sum(q_multi, axis=1)  # (N, 48, 21)
    bu_abs, bu_in80, bu_widths, uni_widths, bu_n = [], 0, [], [], 0
    for i, origin in enumerate(origins):
        for h in range(48):
            act = actuals_by_ts.get(origin + timedelta(hours=h + 1))
            if act is None:
                continue
            bu_n += 1
            bu_q = sum_q_multi[i, h, :]
            bu_abs.append(abs(act - bu_q[10]))
            bu_widths.append(float(bu_q[18] - bu_q[2]))
            uni_widths.append(float(q_720[i, h, 18] - q_720[i, h, 2]))
            if bu_q[2] <= act <= bu_q[18]:
                bu_in80 += 1

    # Also score bottom-up sum(q21) under the identical 18h/mo policy to prove comonotonicity impact
    arm4_policy = _evaluate_univariate_arm(
        "multi_8zones_joint_336h",
        "Timestral-209M joint multivariate (B, 8, 336) across all 8 ERCOT weather zones",
        sum_q_multi,
        origins,
        actuals_by_ts,
        raw_rm_by_origin,
        prior_floor_by_origin,
        official_map,
        cfg,
        s_multi,
        context_hours=336,
        uses_known_covariates=False,
    )
    arm4 = {
        **arm4_policy,
        "zones_forecasted_jointly": list(ERCOT_ZONES),
        "per_zone_metrics": per_zone_stats,
        "mean_zone_mae_q50_mw": round(float(np.mean([v["mae_q50_mw"] for v in per_zone_stats.values()])), 1),
        "mean_zone_coverage_q10_q90": round(
            float(np.mean([v["coverage_q10_q90"] for v in per_zone_stats.values()])), 4
        ),
        "bottom_up_sum_q50_mae_mw": round(float(np.mean(bu_abs)), 1),
        "comonotonic_sum_q10_q90_coverage": round(bu_in80 / max(1, bu_n), 4),
        "comonotonic_mean_interval_width_mw": round(float(np.mean(bu_widths)), 1),
        "univariate_720h_mean_interval_width_mw": round(float(np.mean(uni_widths)), 1),
        "comonotonic_width_inflation_pct": round(
            (float(np.mean(bu_widths)) / max(1.0, float(np.mean(uni_widths))) - 1.0) * 100.0, 1
        ),
    }
    print(
        f"    -> {s_multi:.1f}s | Bottom-up sum(q50) MAE={arm4['bottom_up_sum_q50_mae_mw']} MW | "
        f"Comonotonic width={arm4['comonotonic_mean_interval_width_mw']} vs Uni={arm4['univariate_720h_mean_interval_width_mw']} MW "
        f"({arm4['comonotonic_width_inflation_pct']:+.1f}%) | "
        f"Raw={arm4['policy_raw_c_star']['hits_of_12']}/12 | CQR={arm4['policy_cqr_c_star']['hits_of_12']}/12"
    )

    arms = [arm1, arm2, arm3, arm4]
    # Compact comparison summary table for API / UI / Slides
    summary_table = [
        {
            "arm_id": a["arm_id"],
            "context_hours": a["context_hours"],
            "uses_known_covariates": a["uses_known_covariates"],
            "mean_ms_per_origin": a["mean_ms_per_origin"],
            "mae_q50_mw": a["raw_calibration"]["mae_q50_mw"],
            "mae_lift_vs_720h_pct": round(
                (a["raw_calibration"]["mae_q50_mw"] / arm1["raw_calibration"]["mae_q50_mw"] - 1.0) * 100.0, 2
            ),
            "raw_coverage_q10_q90": a["raw_calibration"]["coverage_q10_q90"],
            "cqr_coverage_q10_q90": a["cqr_calibration"]["coverage_q10_q90"],
            "raw_hits_of_12": a["policy_raw_c_star"]["hits_of_12"],
            "raw_net_value_usd": a["policy_raw_c_star"]["net_value_usd"],
            "cqr_hits_of_12": a["policy_cqr_c_star"]["hits_of_12"],
            "cqr_curtailed_hours": a["policy_cqr_c_star"]["curtailed_hours"],
            "cqr_net_value_usd": a["policy_cqr_c_star"]["net_value_usd"],
            "cqr_avoided_peaker_tco2": a["policy_cqr_c_star"]["avoided_peaker_tco2"],
        }
        for a in arms
    ]

    best_cqr = max(summary_table, key=lambda r: (r["cqr_net_value_usd"], r["cqr_hits_of_12"], -r["mae_q50_mw"]))
    payload = {
        "generated_at_utc": datetime.now(UTC).isoformat(),
        "model": "mistralai/Timestral-209M",
        "scope": "All 366 Summer 2018-2020 daily 06:00 CT origins (17,568 forecast hours per arm; 2021 strictly untouched)",
        "equal_budget": {"monthly_hour_budget": 18, "window_hours": 2, "c_star": 0.25},
        "total_runtime_seconds": round(time.perf_counter() - t_total, 2),
        "winning_arm_cqr": best_cqr["arm_id"],
        "summary_table": summary_table,
        "arms": {a["arm_id"]: a for a in arms},
    }
    OUTPUT_JSON.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"\nSaved {OUTPUT_JSON} ({OUTPUT_JSON.stat().st_size:,} bytes) in {payload['total_runtime_seconds']}s.")
    print(json.dumps(summary_table, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
