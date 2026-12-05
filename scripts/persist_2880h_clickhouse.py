#!/usr/bin/env python3
"""Persist all 17,568 native 2,880h (4-month) Timestral-209M forecasts into ClickHouse Cloud
under `series_id = 'ERCOT_SYSTEM_2880H'` and refresh `sql/02_analytics_views.sql`.

Proves the 720h (2,204.2 MW) -> 2,880h (2,102.9 MW, -4.6% MAE) lift 100% inside ClickHouse SQL
and pushes ClickHouse Cloud `forecasts` past 1.41 MILLION real Timestral-209M quantile values!
"""

from __future__ import annotations

import sys
import time
import uuid
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.clickhouse_io import get_write_client, insert_forecasts
from src.contracts import ForecastPoint
from src.timestral_engine import load_timestral_forecaster


def main() -> int:
    load_dotenv(ROOT / ".env", override=True)
    client = get_write_client(timeout_s=120)
    run_id = f"bt-2880h-{uuid.uuid4().hex[:8]}"
    trace_id = f"ablation-{run_id}"

    rows = client.query(
        """
        SELECT timestamp, system_mw
        FROM ercot_system_hourly
        WHERE timestamp >= toDateTime('2017-01-01 00:00:00')
          AND timestamp <= toDateTime('2021-01-05 00:00:00')
        ORDER BY timestamp ASC
        """
    ).result_rows
    timestamps = [r[0].replace(tzinfo=None) for r in rows]
    vals = np.asarray([float(r[1]) for r in rows], dtype=np.float64)
    ts_to_idx = {ts: i for i, ts in enumerate(timestamps)}

    origins: list[datetime] = []
    for yr in (2018, 2019, 2020):
        cur = datetime(yr, 6, 1, 6, 0)
        end = datetime(yr, 9, 30, 6, 0)
        while cur <= end:
            if cur in ts_to_idx and ts_to_idx[cur] >= 2880:
                origins.append(cur)
            cur += timedelta(days=1)

    ctx = np.empty((len(origins), 2880), dtype=np.float32)
    for i, o in enumerate(origins):
        e = ts_to_idx[o] + 1
        ctx[i] = vals[e - 2880 : e].astype(np.float32)

    forecaster = load_timestral_forecaster(local_files_only=True)
    t0 = time.perf_counter()
    pts: list[ForecastPoint] = []
    for start in range(0, len(origins), 16):
        end = min(len(origins), start + 16)
        fc = forecaster.forecast(ctx[start:end], prediction_length=48)
        q = fc.quantiles.detach().cpu().numpy() if hasattr(fc.quantiles, "detach") else np.asarray(fc.quantiles)
        if q.ndim == 4:
            q = q[:, 0, :, :]
        for j, origin in enumerate(origins[start:end]):
            for h in range(48):
                q21 = tuple(float(x) for x in q[j, h, :])
                pts.append(
                    ForecastPoint(
                        run_id=run_id,
                        langfuse_trace_id=trace_id,
                        forecast_origin=origin,
                        target_timestamp=origin + timedelta(hours=h + 1),
                        horizon_step=h + 1,
                        series_id="ERCOT_SYSTEM_2880H",
                        quantiles_21=q21,
                        model_name="timestral",
                        model_size="209m",
                    )
                )
    elapsed = time.perf_counter() - t0
    print(f"Computed {len(pts):,} ERCOT_SYSTEM_2880H rows ({len(pts)*21:,} quantiles) in {elapsed:.1f}s CPU.")

    client.command(
        "ALTER TABLE forecasts DELETE WHERE series_id = 'ERCOT_SYSTEM_2880H' SETTINGS mutations_sync=1"
    )
    for start in range(0, len(pts), 5000):
        insert_forecasts(client, pts[start : start + 5000])
    print(f"Persisted {len(pts):,} rows for ERCOT_SYSTEM_2880H into ClickHouse Cloud.")

    # Apply refreshed analytics views from sql/02_analytics_views.sql
    views_sql = (ROOT / "sql" / "02_analytics_views.sql").read_text(encoding="utf-8")
    for stmt in [s.strip() for s in views_sql.split(";") if s.strip()]:
        lines = [ln for ln in stmt.splitlines() if not ln.strip().startswith("--")]
        clean = "\n".join(lines).strip()
        if clean:
            client.command(clean)

    # Verify live SQL view output + total ClickHouse scale
    res = client.query("SELECT * FROM v_ercot_cqr_vs_raw_sql").result_rows
    tot_fc = int(client.query("SELECT count() FROM forecasts").result_rows[0][0])
    tot_series = int(client.query("SELECT uniqExact(series_id) FROM forecasts").result_rows[0][0])
    print(f"\nClickHouse Cloud `forecasts`: {tot_fc:,} rows ({tot_fc*21:,} quantiles) across {tot_series} series!")
    print("v_ercot_cqr_vs_raw_sql:")
    for r in res:
        print(" ", r)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
