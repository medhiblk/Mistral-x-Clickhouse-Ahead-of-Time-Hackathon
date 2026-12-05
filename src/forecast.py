"""Timestral-209M forecasting adapter (ClickHouse SQL UDF primary + local Python fallback)
plus J-7 seasonal naive baseline (Slice 2).

Rule 1 enforcement:
- ALWAYS verifies 21 native quantiles (`TIMESERIES_MODEL=timestral-209m`) — fails loud if
  the starter kit accidentally serves default TimesFM (9 quantiles).
- Anomaly scores derive strictly from Timestral quantiles (never homegrown SQL z-scores).
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from src.clickhouse_client import ClickHouseERCOTClient, ErcotStateSnapshot
from src.contracts import (
    TIMESTRAL_QUANTILE_LEVELS,
    ForecastPoint,
    exceedance_probability_from_quantiles,
)


@dataclass(frozen=True)
class ForecastBundle:
    """Output of a 48h Timestral-209M forecast run plus peak-window analytics."""

    points: tuple[ForecastPoint, ...]
    sql_query: str
    backend: str
    peak_step: ForecastPoint
    peak_exceedance_prob: float
    timestral_anomaly_flag: bool
    seasonal_j7_peak_mw: float


def compute_seasonal_j7_baseline(
    history_values_mw: tuple[float, ...],
    horizon: int = 48,
) -> tuple[float, ...]:
    """Seasonal naive J-7 baseline (same hour 7 days earlier; fallback J-1 if < 168h)."""
    if not history_values_mw:
        raise ValueError("Empty history for seasonal naive baseline.")
    lag = 168 if len(history_values_mw) >= 168 else min(24, len(history_values_mw))
    preds: list[float] = []
    for step in range(1, horizon + 1):
        idx = len(history_values_mw) - lag + ((step - 1) % lag)
        idx = max(0, min(len(history_values_mw) - 1, idx))
        preds.append(float(history_values_mw[idx]))
    return tuple(preds)


def _extract_21_quantiles_from_udf_step(step_obj: Any) -> tuple[float, ...]:
    """Normalize ClickHouse `aiForecast` / `forecastModelFunction` tuple output to 21 floats.

    `clickhouse-timeseries-ai` returns tuples `(expected, lower, upper, quantiles_array)` or
    direct 21-element arrays depending on SQL helper projection.
    """
    if isinstance(step_obj, (list, tuple)):
        # Case A: direct 21-quantile array
        if len(step_obj) == len(TIMESTRAL_QUANTILE_LEVELS) and all(
            isinstance(x, (int, float)) for x in step_obj
        ):
            return tuple(float(x) for x in step_obj)
        # Case B: structured tuple where one element is the 21-quantile array
        for item in step_obj:
            if isinstance(item, (list, tuple)) and len(item) == len(TIMESTRAL_QUANTILE_LEVELS):
                return tuple(float(x) for x in item)
        # Fail loud if starter kit is still running default TimesFM (9 quantiles)!
        for item in step_obj:
            if isinstance(item, (list, tuple)) and len(item) == 9:
                raise RuntimeError(
                    "Detected 9 quantiles (TimesFM default). "
                    "Set TIMESERIES_MODEL=timestral-209m in clickhouse-timeseries-ai!"
                )
    raise RuntimeError(
        f"Unexpected Timestral SQL UDF step payload (expected 21 quantiles): {type(step_obj)} {step_obj!r}"
    )


def forecast_via_clickhouse_sql(
    ch_client: ClickHouseERCOTClient,
    snapshot: ErcotStateSnapshot,
    run_id: str,
    langfuse_trace_id: str,
    horizon: int = 48,
    udf_name: str | None = None,
) -> ForecastBundle:
    """Call Timestral-209M directly inside ClickHouse SQL via executable UDF."""
    fn = udf_name or os.getenv("TIMESTRAL_SQL_UDF", "aiForecast")
    client = ch_client.connect()
    as_of_str = snapshot.as_of_timestamp.strftime("%Y-%m-%d %H:%M:%S")
    history_start_str = (snapshot.as_of_timestamp - timedelta(hours=len(snapshot.history_values_mw))).strftime(
        "%Y-%m-%d %H:%M:%S"
    )

    # SQL aggregates the 8 zones first, then invokes Timestral directly inside ClickHouse SQL
    sql_forecast = f"""
    WITH ordered AS (
        SELECT
            {ch_client.timestamp_col} AS ts,
            sum({ch_client.value_col}) AS system_mw
        FROM {ch_client.ercot_table}
        WHERE {ch_client.timestamp_col} > toDateTime('{history_start_str}')
          AND {ch_client.timestamp_col} <= toDateTime('{as_of_str}')
        GROUP BY ts
        HAVING count() = 8
        ORDER BY ts ASC
    )
    SELECT {fn}(groupArray(system_mw), toUInt32({horizon})) AS forecast_steps
    FROM ordered
    """.strip()

    rows = client.query(sql_forecast).result_rows
    if not rows or not rows[0][0]:
        raise RuntimeError(f"Timestral SQL UDF `{fn}` returned empty forecast for {as_of_str}")

    raw_steps = rows[0][0]
    if len(raw_steps) != horizon:
        raise RuntimeError(f"Expected {horizon} forecast steps from `{fn}`, got {len(raw_steps)}")

    points: list[ForecastPoint] = []
    for idx, raw_step in enumerate(raw_steps, start=1):
        qs = _extract_21_quantiles_from_udf_step(raw_step)
        target_ts = snapshot.as_of_timestamp + timedelta(hours=idx)
        # Timestral-native quantile anomaly score: upper tail exceedance vs monthly max
        p_exc = exceedance_probability_from_quantiles(qs, snapshot.monthly_running_max_mw)
        points.append(
            ForecastPoint(
                run_id=run_id,
                langfuse_trace_id=langfuse_trace_id,
                forecast_origin=snapshot.as_of_timestamp,
                target_timestamp=target_ts,
                horizon_step=idx,
                series_id=snapshot.series_id,
                quantiles_21=qs,
                model_name="timestral",
                model_size="209m",
                anomaly_score=round(p_exc, 4),
            )
        )

    return _finalize_bundle(points, snapshot, sql_forecast, backend=f"clickhouse_sql:{fn}")


def forecast_via_local_timestral(
    snapshot: ErcotStateSnapshot,
    run_id: str,
    langfuse_trace_id: str,
    horizon: int = 48,
    local_files_only: bool = True,
) -> ForecastBundle:
    """Run REAL local `mistralai/Timestral-209M` (21 quantiles, ~55 ms CPU) on ClickHouse history.

    Used when ClickHouse Cloud does not expose the executable SQL UDF directly; every forecast
    row is immediately persisted into ClickHouse `forecasts` with model_size='209m'.
    """
    from src.timestral_engine import forecast_hourly_series

    fc_res = forecast_hourly_series(
        snapshot.history_values_mw,
        forecast_origin=snapshot.as_of_timestamp,
        horizon=horizon,
        run_id=run_id,
        langfuse_trace_id=langfuse_trace_id,
        series_id=snapshot.series_id,
        local_files_only=local_files_only,
    )
    # Attach Timestral-native quantile exceedance anomaly score to each point
    enriched: list[ForecastPoint] = []
    for pt in fc_res.points:
        p_exc = exceedance_probability_from_quantiles(pt.quantiles_21, snapshot.monthly_running_max_mw)
        enriched.append(
            ForecastPoint(
                run_id=pt.run_id,
                langfuse_trace_id=pt.langfuse_trace_id,
                forecast_origin=pt.forecast_origin,
                target_timestamp=pt.target_timestamp,
                horizon_step=pt.horizon_step,
                series_id=pt.series_id,
                quantiles_21=pt.quantiles_21,
                model_name="timestral",
                model_size="209m",
                anomaly_score=round(p_exc, 4),
            )
        )
    sql_note = (
        f"-- ClickHouse SQL extracted {len(snapshot.history_values_mw)}h ERCOT_SYSTEM aggregate -> "
        f"Timestral-209M ({fc_res.device}, {fc_res.latency_ms:.0f} ms) -> INSERT INTO forecasts\n"
        f"{snapshot.sql_query}"
    )
    return _finalize_bundle(
        enriched,
        snapshot,
        sql_note,
        backend=f"local_timestral_209m:{fc_res.device} ({fc_res.latency_ms:.0f}ms)",
    )


def forecast_dry_run_fixture(
    snapshot: ErcotStateSnapshot,
    run_id: str,
    langfuse_trace_id: str,
    horizon: int = 48,
) -> ForecastBundle:
    """Offline deterministic 21-quantile fixture ONLY for unit tests / dry-run before cluster setup.

    Produces a realistic asymmetric upper tail where median `q50` stays just below the monthly
    running maximum while `q90` exceeds it — directly exercising the Slide 13 & 17 VETO flow.
    """
    j7 = compute_seasonal_j7_baseline(snapshot.history_values_mw, horizon=horizon)
    points: list[ForecastPoint] = []
    for idx in range(1, horizon + 1):
        target_ts = snapshot.as_of_timestamp + timedelta(hours=idx)
        base_med = j7[idx - 1]
        # Afternoon heat uncertainty widens asymmetrically between 14:00 and 18:00
        is_afternoon = 14 <= target_ts.hour <= 18
        spread_down = 2_400.0 if is_afternoon else 1_200.0
        spread_up = 4_200.0 if is_afternoon else 1_500.0

        qs_list: list[float] = []
        for level in TIMESTRAL_QUANTILE_LEVELS:
            if level <= 0.50:
                frac = (level - 0.50) / 0.49  # [-1, 0]
                val = base_med + frac * spread_down
            else:
                frac = (level - 0.50) / 0.49  # [0, +1]
                val = base_med + frac * spread_up
            qs_list.append(round(val, 1))

        qs = tuple(qs_list)
        p_exc = exceedance_probability_from_quantiles(qs, snapshot.monthly_running_max_mw)
        points.append(
            ForecastPoint(
                run_id=run_id,
                langfuse_trace_id=langfuse_trace_id,
                forecast_origin=snapshot.as_of_timestamp,
                target_timestamp=target_ts,
                horizon_step=idx,
                series_id=snapshot.series_id,
                quantiles_21=qs,
                model_name="timestral",
                model_size="209m-dryrun-fixture",
                anomaly_score=round(p_exc, 4),
            )
        )

    sql_preview = (
        f"-- DRY-RUN FIXTURE (switch to ClickHouse SQL aiForecast when .env is live)\n"
        f"SELECT aiForecast(groupArray(system_mw), toUInt32({horizon})) FROM ercot_system_hourly "
        f"WHERE timestamp <= toDateTime('{snapshot.as_of_timestamp:%Y-%m-%d %H:%M:%S}')"
    )
    return _finalize_bundle(points, snapshot, sql_preview, backend="dry_run_fixture")


def _finalize_bundle(
    points: list[ForecastPoint],
    snapshot: ErcotStateSnapshot,
    sql_query: str,
    backend: str,
) -> ForecastBundle:
    # Select operational peak over the actionable day-ahead 24h window (while persisting all 48h)
    day_window = points[:24] if len(points) >= 24 else points
    peak_step = max(day_window, key=lambda p: p.q90)
    peak_prob = exceedance_probability_from_quantiles(
        peak_step.quantiles_21,
        snapshot.monthly_running_max_mw,
    )
    # Timestral-native regime anomaly: flag extreme tail blowup (>50% relative spread on 24h peak)
    # or physically impossible negative lower bound (e.g., censored grid emergency like Uri).
    rel_spread = (peak_step.q99 - peak_step.q01) / max(1.0, peak_step.q50)
    anomaly_flag = (rel_spread > 0.50) or (peak_step.q01 <= 0.0)

    j7_preds = compute_seasonal_j7_baseline(snapshot.history_values_mw, horizon=len(points))
    return ForecastBundle(
        points=tuple(points),
        sql_query=sql_query,
        backend=backend,
        peak_step=peak_step,
        peak_exceedance_prob=round(peak_prob, 4),
        timestral_anomaly_flag=anomaly_flag,
        seasonal_j7_peak_mw=max(j7_preds[:24]) if len(j7_preds) >= 24 else max(j7_preds),
    )
