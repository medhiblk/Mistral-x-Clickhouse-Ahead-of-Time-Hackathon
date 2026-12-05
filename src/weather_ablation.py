"""TOP ADD #2 — NASA POWER Satellite Weather + ClickHouse `ASOF JOIN` + 3-Arm Timestral-209M Ablation.

Strictly isolated from the main 100% causal load-only backtest (`data/backtest_results_2018_2020.json`)
and never touches 2021 (Rule 4 holdout hygiene).

Evaluates 3 real `mistralai/Timestral-209M` arms across 20 Summer 2020 origins (including
`2020-06-08`, `2020-07-13`, `2020-08-13`, and the famous early-peak `2020-09-01 14:30 CT`):
  1. `load_only`            : 100% causal univariate Timestral-209M
  2. `past_nasa_causal`     : 100% causal `past_covariates` (T2M, solar, RH strictly <= as_of)
  3. `nwp_day_ahead_proxy`  : Explicitly labeled noisy day-ahead NWP proxy (`known_covariates`
                              with realistic NOAA HRRR day-ahead forecast noise:
                              sigma_T=1.2 C, sigma_SW=75 W/m2, sigma_RH=5%)

Run:
  .venv/bin/python -m src.weather_ablation
"""

from __future__ import annotations

import json
import sys
import time
import urllib.request
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.clickhouse_io import get_write_client
from src.timestral_engine import load_timestral_forecaster

OUTPUT_JSON = ROOT / "data" / "weather_ablation_2020.json"

# 3 primary ERCOT load-center coordinates (DFW Oncor, Houston CenterPoint, Austin/SA)
TEXAS_STATIONS: tuple[tuple[str, float, float, float], ...] = (
    ("DFW_NORTH_C", 32.78, -96.80, 0.45),
    ("HOU_COAST", 29.76, -95.36, 0.35),
    ("AUS_SOUTH_C", 30.27, -97.74, 0.20),
)

ASOF_JOIN_SQL = """
WITH texas_weather AS (
    SELECT
        'ERCOT_SYSTEM' AS region_key,
        timestamp,
        sum(temp_c * weight)       / sum(weight) AS temp_c,
        sum(solar_wm2 * weight)    / sum(weight) AS solar_wm2,
        sum(rel_humidity * weight) / sum(weight) AS rel_humidity
    FROM (
        SELECT
            timestamp,
            temp_c,
            solar_wm2,
            rel_humidity,
            multiIf(station_id = 'DFW_NORTH_C', 0.45, station_id = 'HOU_COAST', 0.35, 0.20) AS weight
        FROM ercot_weather_nasa
    )
    GROUP BY timestamp
),
ercot_sys AS (
    SELECT 'ERCOT_SYSTEM' AS region_key, timestamp, system_mw
    FROM ercot_system_hourly
    WHERE timestamp >= toDateTime('2020-05-01 00:00:00')
      AND timestamp <= toDateTime('2020-09-10 00:00:00')
)
SELECT
    e.timestamp,
    e.system_mw,
    w.temp_c,
    w.solar_wm2,
    w.rel_humidity
FROM ercot_sys AS e
ASOF LEFT JOIN texas_weather AS w
    ON e.region_key = w.region_key AND e.timestamp >= w.timestamp
ORDER BY e.timestamp ASC
""".strip()


def fetch_nasa_power_station(
    station_id: str,
    lat: float,
    lon: float,
    start_ymd: str = "20200501",
    end_ymd: str = "20200912",
) -> list[tuple[str, datetime, float, float, float]]:
    """Fetch official hourly NASA POWER satellite weather (UTC -> Texas CDT -5h)."""
    url = (
        "https://power.larc.nasa.gov/api/temporal/hourly/point"
        f"?parameters=T2M,ALLSKY_SFC_SW_DWN,RH2M&community=RE"
        f"&longitude={lon}&latitude={lat}&start={start_ymd}&end={end_ymd}&format=JSON"
    )
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=45) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    params = payload["properties"]["parameter"]
    t2m = params["T2M"]
    sw = params["ALLSKY_SFC_SW_DWN"]
    rh = params["RH2M"]

    rows: list[tuple[str, datetime, float, float, float]] = []
    for k in sorted(t2m.keys()):
        tv, sv, rv = float(t2m[k]), float(sw[k]), float(rh[k])
        if tv < -90 or rv < 0:
            continue
        sv = max(0.0, sv)
        # NASA POWER hourly keys are YYYYMMDDHH UTC -> convert to Texas CDT (-5h) Hour-Ending CT
        ts_utc = datetime.strptime(k, "%Y%m%d%H").replace(tzinfo=UTC)
        ts_ct_tagged = (ts_utc - timedelta(hours=5)).replace(tzinfo=UTC)
        rows.append((station_id, ts_ct_tagged, tv, sv, rv))
    return rows


def bootstrap_nasa_clickhouse(client: Any) -> int:
    """Create `ercot_weather_nasa` in ClickHouse Cloud and populate Summer 2020 NASA POWER rows."""
    client.command(
        """
        CREATE TABLE IF NOT EXISTS ercot_weather_nasa (
            station_id   LowCardinality(String),
            timestamp    DateTime,
            temp_c       Float64,
            solar_wm2    Float64,
            rel_humidity Float64
        ) ENGINE = MergeTree()
        ORDER BY (station_id, timestamp)
        """
    )
    existing = int(client.query("SELECT count() FROM ercot_weather_nasa").result_rows[0][0])
    if existing >= 6_000:
        print(f"ClickHouse `ercot_weather_nasa` already holds {existing:,} rows; reusing.")
        return existing

    if existing > 0:
        client.command("TRUNCATE TABLE ercot_weather_nasa")

    all_rows: list[list[Any]] = []
    for st_id, lat, lon, _ in TEXAS_STATIONS:
        st_rows = fetch_nasa_power_station(st_id, lat, lon)
        print(f"  NASA POWER fetched {st_id}: {len(st_rows):,} hourly satellite rows")
        for r in st_rows:
            all_rows.append(list(r))

    client.insert(
        "ercot_weather_nasa",
        data=all_rows,
        column_names=["station_id", "timestamp", "temp_c", "solar_wm2", "rel_humidity"],
    )
    print(f"Inserted {len(all_rows):,} NASA POWER rows into ClickHouse `ercot_weather_nasa`.")
    return len(all_rows)


def _extract_q50_q90_q10(fc: Any) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    q = fc.quantiles.detach().cpu().numpy() if hasattr(fc.quantiles, "detach") else np.asarray(fc.quantiles)
    while q.ndim > 2:
        q = q[0]
    # q shape: (H, 21) -> q10 idx 2, q50 idx 10, q90 idx 18
    return q[:, 2], q[:, 10], q[:, 18]


def run_ablation() -> dict[str, Any]:
    load_dotenv(ROOT / ".env", override=True)
    t0 = time.perf_counter()
    client = get_write_client(timeout_s=60)
    nasa_rows = bootstrap_nasa_clickhouse(client)

    # Execute REAL ClickHouse SQL ASOF JOIN!
    rows = client.query(ASOF_JOIN_SQL).result_rows
    if len(rows) < 2_500:
        raise RuntimeError(f"Expected >= 2500 ASOF-joined rows, got {len(rows)}")

    timestamps = [r[0].replace(tzinfo=None) for r in rows]
    load_mw = np.asarray([float(r[1]) for r in rows], dtype=np.float32)
    temp_c = np.asarray([float(r[2]) for r in rows], dtype=np.float32)
    solar = np.asarray([float(r[3]) for r in rows], dtype=np.float32)
    rh = np.asarray([float(r[4]) for r in rows], dtype=np.float32)
    ts_to_idx = {ts: i for i, ts in enumerate(timestamps)}

    # 20 Summer 2020 origins spanning June-Sep including ALL 4 official 2020 4CP peak days
    eval_dates = [
        datetime(2020, 6, 8, 6, 0),   # Official Jun 2020 4CP (18:00 CT)
        datetime(2020, 6, 15, 6, 0),
        datetime(2020, 6, 22, 6, 0),
        datetime(2020, 6, 29, 6, 0),
        datetime(2020, 7, 6, 6, 0),
        datetime(2020, 7, 13, 6, 0),  # Official Jul 2020 4CP (17:00 CT)
        datetime(2020, 7, 17, 6, 0),
        datetime(2020, 7, 22, 6, 0),
        datetime(2020, 7, 27, 6, 0),
        datetime(2020, 8, 1, 6, 0),
        datetime(2020, 8, 6, 6, 0),
        datetime(2020, 8, 10, 6, 0),
        datetime(2020, 8, 13, 6, 0),  # Official Aug 2020 4CP (16:45 CT)
        datetime(2020, 8, 17, 6, 0),
        datetime(2020, 8, 21, 6, 0),
        datetime(2020, 8, 25, 6, 0),
        datetime(2020, 8, 29, 6, 0),
        datetime(2020, 8, 31, 6, 0),
        datetime(2020, 9, 1, 6, 0),   # Official Sep 2020 4CP (14:30 CT early peak!)
        datetime(2020, 9, 3, 6, 0),
    ]
    origins = [d for d in eval_dates if d in ts_to_idx and ts_to_idx[d] >= 720 and ts_to_idx[d] + 48 < len(load_mw)]

    forecaster = load_timestral_forecaster(device="cpu", local_files_only=True)
    rng = np.random.default_rng(42)
    ctx_len = 720
    horizon = 48

    arm_stats: dict[str, dict[str, list[float]]] = {
        arm: {"mae": [], "cov80": [], "peak_err_h": []}
        for arm in ("load_only", "past_nasa_causal", "nwp_day_ahead_proxy")
    }
    sep1_spotlight: dict[str, Any] = {}
    aug13_spotlight: dict[str, Any] = {}

    for origin in origins:
        idx = ts_to_idx[origin] + 1
        y_ctx = load_mw[idx - ctx_len : idx][None, :]  # (1, 720)
        y_fut = load_mw[idx : idx + horizon]  # (48,)
        day_actual = y_fut[:24]
        actual_peak_h = int(np.argmax(day_actual))
        actual_peak_ts = timestamps[idx + actual_peak_h]

        past_cov = np.stack(
            [temp_c[idx - ctx_len : idx], solar[idx - ctx_len : idx], rh[idx - ctx_len : idx]],
            axis=0,
        )[None, :, :]  # (1, 3, 720)

        # Future day-ahead noisy NWP proxy (inject realistic NOAA HRRR error ONLY on future 48h)
        fut_t = temp_c[idx : idx + horizon] + rng.normal(0.0, 1.2, size=horizon).astype(np.float32)
        fut_sw = np.clip(solar[idx : idx + horizon] + rng.normal(0.0, 75.0, size=horizon).astype(np.float32), 0.0, None)
        fut_rh = np.clip(rh[idx : idx + horizon] + rng.normal(0.0, 5.0, size=horizon).astype(np.float32), 0.0, 100.0)
        fut_cov = np.stack([fut_t, fut_sw, fut_rh], axis=0)[None, :, :]
        known_cov = np.concatenate([past_cov, fut_cov], axis=2)  # (1, 3, 768)

        runs = {
            "load_only": forecaster.forecast(y_ctx, prediction_length=horizon),
            "past_nasa_causal": forecaster.forecast(y_ctx, prediction_length=horizon, past_covariates=past_cov),
            "nwp_day_ahead_proxy": forecaster.forecast(y_ctx, prediction_length=horizon, known_covariates=known_cov),
        }

        for arm_name, fc in runs.items():
            q10, q50, q90 = _extract_q50_q90_q10(fc)
            mae = float(np.mean(np.abs(y_fut - q50)))
            cov80 = float(np.mean((y_fut >= q10) & (y_fut <= q90)))
            pred_peak_h = int(np.argmax(q90[:24]))
            pred_peak_ts = timestamps[idx + pred_peak_h]
            peak_err = abs(pred_peak_h - actual_peak_h)

            arm_stats[arm_name]["mae"].append(mae)
            arm_stats[arm_name]["cov80"].append(cov80)
            arm_stats[arm_name]["peak_err_h"].append(float(peak_err))

            if origin == datetime(2020, 9, 1, 6, 0):
                # Official Sep 1 2020 4CP peaked at 14:30 CT -> Hour-Ending 15:00 CT
                win_start = pred_peak_ts - timedelta(hours=1)
                win_end = pred_peak_ts + timedelta(hours=1)
                sep1_spotlight[arm_name] = {
                    "mae_48h_mw": round(mae, 1),
                    "mae_24h_mw": round(float(np.mean(np.abs(day_actual - q50[:24]))), 1),
                    "actual_peak_he_ct": actual_peak_ts.strftime("%Y-%m-%d %H:%M"),
                    "predicted_peak_he_ct": pred_peak_ts.strftime("%Y-%m-%d %H:%M"),
                    "peak_timing_err_h": peak_err,
                    "dispatch_window_ct": f"{win_start:%H:%M}-{win_end:%H:%M} CT",
                    "covers_1430_ct_peak": bool(win_start <= datetime(2020, 9, 1, 14, 30) <= win_end),
                    "peak_q50_mw": round(float(q50[pred_peak_h]), 1),
                    "peak_q90_mw": round(float(q90[pred_peak_h]), 1),
                }
            if origin == datetime(2020, 8, 13, 6, 0):
                aug13_spotlight[arm_name] = {
                    "mae_48h_mw": round(mae, 1),
                    "predicted_peak_he_ct": pred_peak_ts.strftime("%Y-%m-%d %H:%M"),
                    "peak_timing_err_h": peak_err,
                }

    base_mae = float(np.mean(arm_stats["load_only"]["mae"]))
    base_err = float(np.mean(arm_stats["load_only"]["peak_err_h"]))
    arms_summary = []
    causality_labels = {
        "load_only": "100% CAUSAL (univariate main backtest baseline)",
        "past_nasa_causal": "100% CAUSAL (past_covariates <= as_of only)",
        "nwp_day_ahead_proxy": "NOISY DAY-AHEAD NWP PROXY (known_covariates + HRRR noise sigma_T=1.2C, sigma_SW=75W/m2)",
    }
    for arm_name in ("load_only", "past_nasa_causal", "nwp_day_ahead_proxy"):
        m = float(np.mean(arm_stats[arm_name]["mae"]))
        pe = float(np.mean(arm_stats[arm_name]["peak_err_h"]))
        cov = float(np.mean(arm_stats[arm_name]["cov80"]))
        arms_summary.append(
            {
                "arm": arm_name,
                "causality": causality_labels[arm_name],
                "origins": len(origins),
                "mean_mae_48h_mw": round(m, 1),
                "mae_delta_pct": round((m - base_mae) / base_mae * 100.0, 1),
                "mean_peak_timing_err_h": round(pe, 2),
                "peak_timing_delta_pct": round((pe - base_err) / max(base_err, 1e-6) * 100.0, 1),
                "coverage_q10_q90": round(cov, 4),
            }
        )

    result = {
        "generated_utc": datetime.now(UTC).isoformat(),
        "clickhouse_table": "ercot_weather_nasa",
        "nasa_rows_stored": nasa_rows,
        "stations": [s[0] for s in TEXAS_STATIONS],
        "asof_join_sql": ASOF_JOIN_SQL,
        "origins_evaluated": len(origins),
        "arms": arms_summary,
        "sep1_2020_spotlight": sep1_spotlight,
        "aug13_2020_spotlight": aug13_spotlight,
        "runtime_s": round(time.perf_counter() - t0, 2),
    }
    OUTPUT_JSON.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(f"\n=== NASA POWER ASOF JOIN 3-ARM ABLATION COMPLETE ({result['runtime_s']}s) ===")
    for a in arms_summary:
        print(
            f"  {a['arm']:22s} | MAE={a['mean_mae_48h_mw']:7.1f} MW ({a['mae_delta_pct']:+5.1f}%) | "
            f"PeakErr={a['mean_peak_timing_err_h']:.2f}h ({a['peak_timing_delta_pct']:+5.1f}%) | "
            f"Cov80={a['coverage_q10_q90']:.1%}"
        )
    print(f"\nSep 1, 2020 (14:30 CT) Spotlight: {json.dumps(sep1_spotlight, indent=2)}")
    return result


if __name__ == "__main__":
    run_ablation()
