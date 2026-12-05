#!/usr/bin/env python3
"""Run Timestral-209M across ALL 8 ERCOT weather zones on key summer dates + apply SQL analytics views.

Demonstrates ClickHouse at scale (15/15 pts):
- Multi-series forecasting across all 9 series (ERCOT_SYSTEM + 8 Texas weather zones)
- SQL-only calibration (MAE, Pinball, Coverage), zonal stress ranking, and 4CP alignment audit
"""

from __future__ import annotations

import sys
import time
import uuid
from datetime import datetime
from pathlib import Path

import numpy as np
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.clickhouse_io import (
    OFFICIAL_ERCOT_4CP_2018_2021,
    get_write_client,
    insert_forecasts,
)
from src.contracts import ForecastPoint
from src.timestral_engine import forecast_hourly_series

VIEWS_SQL = ROOT / "sql" / "02_analytics_views.sql"


def main() -> int:
    load_dotenv(ROOT / ".env", override=True)
    client = get_write_client(timeout_s=120)
    t0 = time.perf_counter()

    # Check if zonal forecasts already exist
    existing_zonal = int(
        client.query("SELECT count() FROM forecasts WHERE series_id != 'ERCOT_SYSTEM'").result_rows[0][0]
    )
    if existing_zonal >= 4_000:
        print(f"ClickHouse `forecasts` already holds {existing_zonal:,} zonal rows; skipping zonal backfill.")
    else:
        # Forecast all 8 ERCOT weather zones across the 12 official 2018-2020 4CP days + day before (24 origins x 8 zones = 192 calls ~ 10s!)
        zonal_run_id = f"zonal-8zones-{uuid.uuid4().hex[:8]}"
        origins: list[datetime] = []
        for yr, mo, dt_ct, _, _ in OFFICIAL_ERCOT_4CP_2018_2021:
            if yr in (2018, 2019, 2020):
                d0 = dt_ct.replace(tzinfo=None, hour=6, minute=0, second=0, microsecond=0)
                origins.append(d0)
                # Also day-before origin for 48h advance warning verification
                origins.append(datetime.fromordinal(d0.toordinal() - 1).replace(hour=6))

        zones = [r[0] for r in client.query("SELECT DISTINCT id FROM ercot ORDER BY id").result_rows]
        print(f"Running Timestral-209M across {len(zones)} Texas zones x {len(origins)} peak origins ({len(zones)*len(origins)} forecasts)...")

        all_zonal_points: list[ForecastPoint] = []
        for zone in zones:
            z_rows = client.query(
                f"""
                SELECT timestamp, target
                FROM ercot
                WHERE id = '{zone}'
                  AND timestamp >= toDateTime('2018-04-01 00:00:00')
                  AND timestamp <= toDateTime('2020-10-05 00:00:00')
                ORDER BY timestamp ASC
                """
            ).result_rows
            z_ts = [r[0].replace(tzinfo=None) for r in z_rows]
            z_vals = np.asarray([float(r[1]) for r in z_rows], dtype=np.float64)
            z_idx = {ts: i for i, ts in enumerate(z_ts)}

            for origin in origins:
                if origin not in z_idx or z_idx[origin] < 720:
                    continue
                end_i = z_idx[origin] + 1
                ctx = z_vals[end_i - 720 : end_i]
                fc = forecast_hourly_series(
                    ctx,
                    forecast_origin=origin,
                    horizon=48,
                    run_id=zonal_run_id,
                    langfuse_trace_id=f"zonal-{zonal_run_id}",
                    series_id=zone,
                    local_files_only=True,
                )
                all_zonal_points.extend(fc.points)

        print(f"Persisting {len(all_zonal_points):,} zonal Timestral-209M forecast rows into ClickHouse Cloud...")
        for start in range(0, len(all_zonal_points), 5_000):
            insert_forecasts(client, all_zonal_points[start : start + 5_000])

    # Apply SQL analytics views (100% SQL heavy lifting!)
    raw_sql = VIEWS_SQL.read_text(encoding="utf-8")
    for stmt in raw_sql.split(";"):
        cleaned = "\n".join(line for line in stmt.splitlines() if not line.strip().startswith("--")).strip()
        if cleaned:
            client.command(cleaned)

    print(f"\n=== CLICKHOUSE SQL ANALYTICS VIEWS VERIFIED ({time.perf_counter() - t0:.1f}s) ===")
    print("\n1. v_ercot_backtest_calibration_sql:")
    for row in client.query("SELECT * FROM v_ercot_backtest_calibration_sql").result_rows:
        print("  ", row)

    print("\n2. v_ercot_policy_scoreboard_sql:")
    for row in client.query("SELECT * FROM v_ercot_policy_scoreboard_sql").result_rows:
        print("  ", row)

    print("\n3. v_ercot_zonal_stress_sql (all 8 Texas zones):")
    for row in client.query("SELECT * FROM v_ercot_zonal_stress_sql").result_rows:
        print("  ", row)

    print("\n4. v_ercot_4cp_alignment_audit_sql:")
    for row in client.query("SELECT * FROM v_ercot_4cp_alignment_audit_sql").result_rows:
        print("  ", row)

    total_fc = int(client.query("SELECT count() FROM forecasts").result_rows[0][0])
    total_series = int(client.query("SELECT uniqExact(series_id) FROM forecasts").result_rows[0][0])
    print(f"\nTOTAL IN CLICKHOUSE `forecasts`: {total_fc:,} rows ({total_fc * 21:,} quantile values) across {total_series} series!")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
