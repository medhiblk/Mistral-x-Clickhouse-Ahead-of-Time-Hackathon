#!/usr/bin/env python3
"""Summer 2024 Out-Of-Distribution Zero-Shot Stress Test (EIA-930 + PUCT Docket 55999).

Strictly separated from the 2018-2020 held-out hackathon backtest and untouched 2021 holdout:
- Reads full 2024 8-zone ERCOT hourly data (`EIA-930-ARCHIVE-2024`, 70,259 rows) from ClickHouse
  via the publication-time point-in-time SQL view `ercot_hourly_as_of`!
- Evaluates zero-shot `mistralai/Timestral-209M` (21 quantiles + strictly causal Online CQR)
  across all 122 summer 2024 daily origins (`2024-06-01` -> `2024-09-30`) on modern 85.4 GW
  Texas AI-boom loads (+11 GW above 2020!).
- Audits the 4 verified 2024 PUCT Docket 55999 official 4CP peaks, including:
  - Sunday 2024-06-30 17:45 CT (79,749.85 MW — 33rd in real-time load, famous weekend trap!)
  - Monday 2024-07-01 17:00 CT (81,184.39 MW)
  - Tuesday 2024-08-20 17:00 CT (85,357.56 MW — all-time summer record!)
  - Friday 2024-09-20 16:00 CT (77,878.82 MW)
- Persists all 5,856 2024 forecast rows into ClickHouse Cloud `forecasts` (`series_id = 'ERCOT_SYSTEM_2024_OOD'`)
  and writes `data/stress_test_2024_ood.json`.
"""

from __future__ import annotations

import csv
import json
import sys
import time
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.backtest import pinball_loss
from src.clickhouse_io import (
    get_write_client,
    insert_forecasts,
)
from src.contracts import (
    EconomicConfig,
    ForecastPoint,
    apply_conformal_calibration,
    exceedance_probability_from_quantiles,
)
from src.timestral_engine import forecast_hourly_series

OUTPUT_JSON = ROOT / "data" / "stress_test_2024_ood.json"


def _hour_ending_for_4cp(dt: datetime) -> datetime:
    d = dt.replace(tzinfo=None)
    if d.minute == 0 and d.second == 0:
        return d
    return d.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)


def main() -> int:
    load_dotenv(ROOT / ".env", override=True)
    client = get_write_client(timeout_s=120)
    t0 = time.perf_counter()
    run_id = f"ood-2024-{uuid.uuid4().hex[:8]}"

    # Query 2024 8-zone system load strictly via publication-time SQL view `ercot_hourly_as_of`!
    # Fetch both interval_end_ct (CDT = UTC-5) AND published_at_ct so each origin strictly filters
    # `published_at_ct <= origin` (zero 1-hour publication-lag leakage!).
    rows = client.query(
        """
        SELECT
            subtractHours(interval_end_utc, 5) AS ts_ct,
            subtractHours(available_at_utc, 5) AS pub_ct,
            system_mw
        FROM ercot_hourly_as_of(
            source = 'EIA-930-ARCHIVE-2024',
            start_utc = toDateTime64('2024-01-01 00:00:00', 3, 'UTC'),
            cutoff_utc = toDateTime64('2025-01-02 00:00:00', 3, 'UTC')
        )
        ORDER BY interval_end_utc ASC
        """
    ).result_rows
    if len(rows) < 4000:
        raise RuntimeError(
            f"Expected >= 4000 hourly rows in EIA-930-ARCHIVE-2024 via ercot_hourly_as_of, got {len(rows)}"
        )

    timestamps = [r[0].replace(tzinfo=None) for r in rows]
    published_at = [r[1].replace(tzinfo=None) for r in rows]
    values = np.asarray([float(r[2]) for r in rows], dtype=np.float64)
    ts_to_idx = {ts: i for i, ts in enumerate(timestamps)}
    actuals_by_ts = {ts: float(v) for ts, v in zip(timestamps, values)}
    pub_by_ts = {ts: p for ts, p in zip(timestamps, published_at)}

    # Strictly causal 2024 monthly floors: use observed May 2024 max (known before Jun 1)
    may_vals = [v for ts, v in zip(timestamps, values) if ts.year == 2024 and ts.month == 5]
    base_floor = float(np.max(may_vals)) if may_vals else 72_000.0

    origins: list[datetime] = []
    cur = datetime(2024, 6, 1, 6, 0)
    end = datetime(2024, 9, 30, 6, 0)
    while cur <= end:
        # Strict publication-time gate: last available published hour at `cur` is `cur - 1h`
        last_pub_ts = cur - timedelta(hours=1)
        if last_pub_ts in ts_to_idx and pub_by_ts[last_pub_ts] <= cur and ts_to_idx[last_pub_ts] >= 720:
            origins.append(cur)
        cur += timedelta(days=1)

    print(
        f"Running Zero-Shot Timestral-209M OOD Stress Test on {len(origins)} Summer 2024 days "
        "(strict published_at <= origin causality)..."
    )

    all_pts: list[ForecastPoint] = []
    all_pts_cqr: list[ForecastPoint] = []
    pending_cqr: list[tuple[datetime, float, float, float, float]] = []
    e80_buf: list[float] = []
    e90_buf: list[float] = []
    origin_recs: list[dict[str, Any]] = []
    forecasts_by_origin_and_ts: dict[tuple[datetime, datetime], tuple[ForecastPoint, ForecastPoint]] = {}
    infer_ms = 0.0

    for origin in origins:
        still: list[tuple[datetime, float, float, float, float]] = []
        for t_ts, q05, q10, q90, q95 in pending_cqr:
            # Strict publication-time CQR residual update: ONLY use targets published by `origin`
            p_t = pub_by_ts.get(t_ts)
            if p_t is not None and p_t <= origin:
                y = actuals_by_ts.get(t_ts)
                if y is not None:
                    e80_buf.append(max(q10 - y, y - q90))
                    e90_buf.append(max(q05 - y, y - q95))
            else:
                still.append((t_ts, q05, q10, q90, q95))
        pending_cqr = still

        if len(e80_buf) >= 24:
            w80, w90 = e80_buf[-720:], e90_buf[-720:]
            d80 = float(np.quantile(w80, min(1.0, (0.80 * (len(w80) + 1)) / len(w80))))
            d90 = float(np.quantile(w90, min(1.0, (0.90 * (len(w90) + 1)) / len(w90))))
        else:
            d80, d90 = 0.0, 0.0

        # Context ends strictly at `last_pub_ts = origin - 1h` (so `published_at <= origin`!)
        last_pub_ts = origin - timedelta(hours=1)
        end_idx = ts_to_idx[last_pub_ts] + 1
        ctx = values[end_idx - 720 : end_idx]

        # Strictly causal monthly running max + causal prior-month floor (published_at <= origin)
        m_start = origin.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        m_idx = ts_to_idx.get(m_start, max(0, end_idx - 24))
        raw_rm = float(np.max(values[m_idx:end_idx])) if end_idx > m_idx else float(ctx[-1])
        prior_summer_vals = [
            v for ts, v in zip(timestamps[:m_idx], values[:m_idx]) if ts.month >= 5
        ]
        causal_floor = max(base_floor, float(np.quantile(prior_summer_vals, 0.995))) if prior_summer_vals else base_floor
        eff_thr = max(raw_rm, causal_floor)

        res = forecast_hourly_series(
            ctx,
            forecast_origin=last_pub_ts,
            horizon=48,
            run_id=run_id,
            langfuse_trace_id=f"ood-2024-{run_id}",
            series_id="ERCOT_SYSTEM_2024_OOD",
            local_files_only=True,
        )
        infer_ms += res.latency_ms
        all_pts.extend(res.points)

        cqr_day: list[ForecastPoint] = []
        for fp in res.points:
            pending_cqr.append((fp.target_timestamp, fp.q05, fp.q10, fp.q90, fp.q95))
            cq = apply_conformal_calibration(fp.quantiles_21, delta_80_mw=d80, delta_90_mw=d90)
            cqr_pt = ForecastPoint(
                run_id=fp.run_id,
                langfuse_trace_id=fp.langfuse_trace_id,
                forecast_origin=fp.forecast_origin,
                target_timestamp=fp.target_timestamp,
                horizon_step=fp.horizon_step,
                series_id="ERCOT_SYSTEM_2024_OOD_CQR",
                quantiles_21=cq,
            )
            all_pts_cqr.append(cqr_pt)
            forecasts_by_origin_and_ts[(origin, fp.target_timestamp)] = (fp, cqr_pt)
            if fp.horizon_step <= 24:
                cqr_day.append(cqr_pt)

        day_raw = res.points[:24]
        pk_raw = max(day_raw, key=lambda p: p.q90)
        pk_cqr = max(cqr_day, key=lambda p: p.q90)
        pk_med = max(day_raw, key=lambda p: p.q50)
        origin_recs.append(
            {
                "origin": origin,
                "month": origin.month,
                "eff_threshold_mw": round(eff_thr, 1),
                "raw_rm_mw": round(raw_rm, 1),
                "peak_ts_q90": pk_raw.target_timestamp,
                "peak_ts_q50": pk_med.target_timestamp,
                "q10_mw": round(pk_raw.q10, 1),
                "q50_mw": round(pk_raw.q50, 1),
                "q90_mw": round(pk_raw.q90, 1),
                "q90_cqr_mw": round(pk_cqr.q90, 1),
                "p_exc_raw": round(exceedance_probability_from_quantiles(pk_raw.quantiles_21, eff_thr), 4),
                "p_exc_cqr": round(exceedance_probability_from_quantiles(pk_cqr.quantiles_21, eff_thr), 4),
                "cqr_delta_80_mw": round(d80, 1),
            }
        )

    # Replace cleanly so the latest strict publication-time run_id is verified in ClickHouse Cloud
    client.command("ALTER TABLE forecasts DELETE WHERE series_id = 'ERCOT_SYSTEM_2024_OOD' SETTINGS mutations_sync=1")
    insert_forecasts(client, all_pts)
    persisted_count = int(
        client.query(
            f"SELECT count() FROM forecasts WHERE series_id = 'ERCOT_SYSTEM_2024_OOD' AND run_id = '{run_id}'"
        ).result_rows[0][0]
    )

    # Calibration metrics (Raw vs Online CQR on 2024 85.4 GW OOD regime)
    def _cal_stats(pts: list[ForecastPoint]) -> dict[str, Any]:
        p10, p50, p90, errs = [], [], [], []
        c80, c90, m = 0, 0, 0
        for fp in pts:
            y = actuals_by_ts.get(fp.target_timestamp)
            if y is None:
                continue
            m += 1
            errs.append(abs(y - fp.q50))
            p10.append(pinball_loss(y, fp.q10, 0.10))
            p50.append(pinball_loss(y, fp.q50, 0.50))
            p90.append(pinball_loss(y, fp.q90, 0.90))
            if fp.q10 <= y <= fp.q90:
                c80 += 1
            if fp.q05 <= y <= fp.q95:
                c90 += 1
        return {
            "matched_hours": m,
            "mae_q50_mw": round(float(np.mean(errs)), 1),
            "pinball_q10": round(float(np.mean(p10)), 1),
            "pinball_q50": round(float(np.mean(p50)), 1),
            "pinball_q90": round(float(np.mean(p90)), 1),
            "coverage_q10_q90": round(c80 / max(1, m), 4),
            "coverage_q05_q95": round(c90 / max(1, m), 4),
        }

    cal_raw = _cal_stats(all_pts)
    cal_cqr = _cal_stats(all_pts_cqr)

    # Audit the 4 official 2024 PUCT Docket 55999 peaks (including Sunday June 30 & 85.4 GW Aug 20!)
    cfg = EconomicConfig(monthly_curtailment_hour_budget=18)
    c_star = max(cfg.critical_probability_threshold(2.0), 0.25)
    peak_audits: list[dict[str, Any]] = []
    csv_2024 = ROOT / "data" / "ercot_official_4cp_2024_verified.csv"
    official_2024: list[tuple[int, int, datetime, float, str]] = []
    with csv_2024.open(newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            official_2024.append(
                (
                    int(row["year"]),
                    int(row["month"]),
                    datetime.fromisoformat(row["interval_end_ct"]),
                    float(row["official_mw"]),
                    str(row["source_doc"]),
                )
            )
    for yr, mo, dt_ct, off_mw, src_doc in official_2024:
        he_ts = _hour_ending_for_4cp(dt_ct)
        day_origin = he_ts.replace(hour=6, minute=0, second=0, microsecond=0)
        rec = next((r for r in origin_recs if r["origin"] == day_origin), None)
        exact_pair = forecasts_by_origin_and_ts.get((day_origin, he_ts))
        if rec is None or exact_pair is None:
            peak_audits.append(
                {
                    "month": f"{yr}-{mo:02d}",
                    "day_of_week": dt_ct.strftime("%A"),
                    "official_4cp_ct": dt_ct.strftime("%Y-%m-%d %H:%M"),
                    "official_puct_15m_mw": off_mw,
                    "status": "SKIPPED_MISSING_COMPLETE_8ZONE_HISTORY",
                    "source_doc": src_doc,
                }
            )
            continue
        fp_exact, cqr_exact = exact_pair
        eia_hourly = actuals_by_ts.get(he_ts)
        p_raw_exact = round(exceedance_probability_from_quantiles(fp_exact.quantiles_21, rec["eff_threshold_mw"]), 4)
        p_cqr_exact = round(exceedance_probability_from_quantiles(cqr_exact.quantiles_21, rec["eff_threshold_mw"]), 4)
        peak_audits.append(
            {
                "month": f"{yr}-{mo:02d}",
                "day_of_week": dt_ct.strftime("%A"),
                "official_4cp_ct": dt_ct.strftime("%Y-%m-%d %H:%M"),
                "official_he_ct": he_ts.strftime("%Y-%m-%d %H:%M"),
                "official_puct_15m_mw": off_mw,
                "eia930_hourly_mw": round(eia_hourly, 1) if eia_hourly is not None else None,
                "causal_threshold_mw": rec["eff_threshold_mw"],
                "exact_hour_q50_mw": round(fp_exact.q50, 1),
                "exact_hour_q90_mw": round(fp_exact.q90, 1),
                "exact_hour_q90_cqr_mw": round(cqr_exact.q90, 1),
                "inside_exact_hour_q10_q90_cqr": bool(
                    eia_hourly is not None and cqr_exact.q10 <= eia_hourly <= cqr_exact.q90
                ),
                "p_exceed_raw": p_raw_exact,
                "p_exceed_cqr": p_cqr_exact,
                "c_star": round(c_star, 4),
                "q50_fired": fp_exact.q50 > rec["eff_threshold_mw"],
                "raw_21q_fired": p_raw_exact >= c_star,
                "cqr_21q_fired": p_cqr_exact >= c_star,
                "status": "AUDITED",
                "source_doc": src_doc,
            }
        )

    audited_rows = [p for p in peak_audits if p.get("status") == "AUDITED"]
    out = {
        "run_id": run_id,
        "generated_utc": datetime.now(UTC).isoformat(),
        "source_table": "ercot_observation_revisions -> ercot_hourly_as_of (EIA-930-ARCHIVE-2024)",
        "publication_lag_enforced": "published_at_utc <= origin_utc (1h lag strictly respected)",
        "origins_evaluated": len(origins),
        "forecasts_stored": persisted_count,
        "max_2024_system_mw": round(float(np.max(values)), 1),
        "mean_timestral_latency_ms": round(infer_ms / max(1, len(origins)), 1),
        "calibration_raw": cal_raw,
        "calibration_cqr": cal_cqr,
        "audited_peaks_count": f"{len(audited_rows)}/{len(official_2024)}",
        "cqr_dispatch_signals_on_audited_peaks": sum(1 for p in audited_rows if p.get("cqr_21q_fired")),
        "official_2024_puct_55999_audit": peak_audits,
        "runtime_s": round(time.perf_counter() - t0, 2),
    }
    OUTPUT_JSON.write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(f"\n=== 2024 OOD ZERO-SHOT STRESS TEST COMPLETE ({out['runtime_s']}s) ===")
    print(f"Max 2024 EIA-930 Load: {out['max_2024_system_mw']:,.1f} MW | Origins: {len(origins)} | Audited peaks: {out['audited_peaks_count']}")
    print(f"Raw 2024 Calibration : {cal_raw}")
    print(f"CQR 2024 Calibration : {cal_cqr}")
    print(f"CQR dispatch signals on audited 2024 peaks: {out['cqr_dispatch_signals_on_audited_peaks']}/{len(audited_rows)} (honest OOD disclosure)")
    for pa in peak_audits:
        if pa.get("status") != "AUDITED":
            print(f"  {pa['month']} ({pa['official_4cp_ct']}): {pa['status']}")
        else:
            print(
                f"  {pa['month']} ({pa['day_of_week']:9s} {pa['official_4cp_ct']}) | "
                f"EIA_1h={pa['eia930_hourly_mw']:,.0f} | exact_q50={pa['exact_hour_q50_mw']:,.0f} | "
                f"exact_q90_cqr={pa['exact_hour_q90_cqr_mw']:,.0f} | in_cqr_80={pa['inside_exact_hour_q10_q90_cqr']} | "
                f"P_cqr={pa['p_exceed_cqr']:.1%} | cqr_fire={pa['cqr_21q_fired']}"
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
