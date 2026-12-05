"""Timestral-209M forecasting & quantile-calibrated anomaly scoring engine.

Rule 1 compliance:
- Every forecast and anomaly score comes strictly from Timestral-209M (21 quantiles).
- Never uses TimesFM (9q) or hand-rolled SQL z-scores.
"""

from __future__ import annotations

import os
import time
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import lru_cache
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import numpy as np

from src.contracts import TIMESTRAL_QUANTILE_LEVELS, ForecastPoint

DEFAULT_REPO_ID = "mistralai/Timestral-209M"


@dataclass(frozen=True)
class ForecastRunResult:
    points: list[ForecastPoint]
    latency_ms: float
    backend: str  # "local_timestral_209m" | "clickhouse_sql_udf"
    device: str
    context_length: int


def _resolve_device() -> str:
    env_dev = os.environ.get("TIMESTRAL_DEVICE", "").strip()
    if env_dev:
        return env_dev
    import torch

    if torch.cuda.is_available():
        return "cuda"
    # CPU is the hackathon-documented baseline for Timestral-209M and avoids MPS float64 edge cases
    return "cpu"


@lru_cache(maxsize=2)
def load_timestral_forecaster(
    repo_id: str = DEFAULT_REPO_ID,
    device: str | None = None,
    local_files_only: bool = False,
):
    """Load and cache Timestral-209M once per process."""
    from timestral import TimestralForecaster

    resolved_device = device or _resolve_device()
    return TimestralForecaster.from_pretrained(
        repo_id,
        device=resolved_device,
        local_files_only=local_files_only,
    )


def forecast_hourly_series(
    history_values: Sequence[float] | np.ndarray,
    forecast_origin: datetime,
    horizon: int = 48,
    *,
    run_id: str,
    langfuse_trace_id: str,
    series_id: str = "ERCOT_SYSTEM",
    step_hours: int = 1,
    repo_id: str = DEFAULT_REPO_ID,
    device: str | None = None,
    local_files_only: bool = False,
    anomaly_score: float | None = None,
) -> ForecastRunResult:
    """Run zero-shot Timestral-209M forecast and emit ClickHouse-ready ForecastPoints."""
    import numpy as np

    arr = np.asarray(history_values, dtype=np.float32)
    if arr.ndim != 1 or arr.size < 24:
        raise ValueError(f"Expected 1D hourly context with >= 24 points, got shape={arr.shape}")

    resolved_device = device or _resolve_device()
    forecaster = load_timestral_forecaster(
        repo_id=repo_id,
        device=resolved_device,
        local_files_only=local_files_only,
    )

    t0 = time.perf_counter()
    fc = forecaster.forecast(arr, prediction_length=horizon)
    latency_ms = (time.perf_counter() - t0) * 1000.0

    # Verify exact 21-quantile grid from Timestral-209M
    q_levels = tuple(round(float(x), 4) for x in fc.quantile_levels)
    expected = tuple(round(float(x), 4) for x in TIMESTRAL_QUANTILE_LEVELS)
    if q_levels != expected:
        raise ValueError(
            f"Timestral quantile grid mismatch: got {len(q_levels)} levels {q_levels[:5]}..."
        )

    quantiles_np = np.asarray(fc.quantiles, dtype=np.float64)
    # Normalize shape to (horizon, 21)
    if quantiles_np.ndim == 4:
        quantiles_np = quantiles_np[0, 0]
    elif quantiles_np.ndim == 3:
        quantiles_np = quantiles_np[0]
    if quantiles_np.shape != (horizon, 21):
        raise ValueError(f"Unexpected Timestral quantile tensor shape: {quantiles_np.shape}")

    points: list[ForecastPoint] = []
    for step_idx in range(horizon):
        step_num = step_idx + 1
        target_ts = forecast_origin + timedelta(hours=step_num * step_hours)
        q21 = tuple(float(v) for v in quantiles_np[step_idx])
        points.append(
            ForecastPoint(
                run_id=run_id,
                langfuse_trace_id=langfuse_trace_id,
                forecast_origin=forecast_origin,
                target_timestamp=target_ts,
                horizon_step=step_num,
                series_id=series_id,
                quantiles_21=q21,
                model_name="timestral",
                model_size="209m",
                anomaly_score=anomaly_score,
            )
        )

    return ForecastRunResult(
        points=points,
        latency_ms=round(latency_ms, 2),
        backend="local_timestral_209m",
        device=resolved_device,
        context_length=int(arr.size),
    )


def forecast_multivariate_zones(
    zone_series_map: dict[str, Sequence[float]],
    forecast_origin: datetime,
    horizon: int = 48,
    *,
    run_id: str,
    langfuse_trace_id: str,
    repo_id: str = DEFAULT_REPO_ID,
    device: str | None = None,
    local_files_only: bool = True,
) -> tuple[dict[str, list[ForecastPoint]], float]:
    """Run Timestral-209M joint multivariate `(1, V, T)` forecast across all 8 ERCOT weather zones.

    Forecasts all zones together in ONE single forward pass (Track 3 brief: 'forecast grid zones together').
    NOTE: Used purely for regional stress telemetry / Texas choropleth — the 4CP curtailment decision
    remains strictly univariate on `ERCOT_SYSTEM` (never summing zonal q90 quantiles).
    """
    import numpy as np

    zone_ids = sorted(zone_series_map.keys())
    if not zone_ids:
        return {}, 0.0
    min_len = min(len(zone_series_map[z]) for z in zone_ids)
    if min_len < 24:
        raise ValueError(f"Expected >= 24 hourly steps per zone for multivariate pass, got {min_len}")

    # Shape: (B=1, V=len(zone_ids), T=min_len)
    mat = np.stack(
        [np.asarray(zone_series_map[z][-min_len:], dtype=np.float32) for z in zone_ids],
        axis=0,
    )[None, :, :]

    resolved_device = device or _resolve_device()
    forecaster = load_timestral_forecaster(
        repo_id=repo_id,
        device=resolved_device,
        local_files_only=local_files_only,
    )
    t0 = time.perf_counter()
    fc = forecaster.forecast(mat, prediction_length=horizon)
    latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)

    q_arr = fc.quantiles.detach().cpu().numpy() if hasattr(fc.quantiles, "detach") else np.asarray(fc.quantiles)
    # Expected shape: (1, V, H, 21)
    if q_arr.ndim == 4:
        q_arr = q_arr[0]
    if q_arr.shape[-1] != len(TIMESTRAL_QUANTILE_LEVELS):
        raise RuntimeError(f"Expected 21 Timestral quantiles in multivariate pass, got shape={q_arr.shape}")

    out: dict[str, list[ForecastPoint]] = {}
    for v_idx, z_id in enumerate(zone_ids):
        pts: list[ForecastPoint] = []
        for step_idx in range(horizon):
            raw_q = [float(x) for x in q_arr[v_idx, step_idx, :]]
            for j in range(1, len(raw_q)):
                raw_q[j] = max(raw_q[j], raw_q[j - 1])
            pts.append(
                ForecastPoint(
                    run_id=run_id,
                    langfuse_trace_id=langfuse_trace_id,
                    forecast_origin=forecast_origin,
                    target_timestamp=forecast_origin + timedelta(hours=step_idx + 1),
                    horizon_step=step_idx + 1,
                    series_id=z_id,
                    quantiles_21=tuple(raw_q),
                    model_name="timestral",
                    model_size="209m",
                )
            )
        out[z_id] = pts
    return out, latency_ms


def compute_timestral_anomaly_score(
    realized_values: Sequence[float],
    predicted_points: Sequence[ForecastPoint],
) -> tuple[float, bool]:
    """Quantile-calibrated anomaly score derived strictly from Timestral's q01..q99 envelope.

    Measures fraction & severity of realized observations falling outside Timestral's
    [q01, q99] predictive band (no hand-rolled SQL z-score). Returns (score, anomaly_flag).
    """
    n = min(len(realized_values), len(predicted_points))
    if n == 0:
        return 0.0, False

    max_rel_excursion = 0.0
    breach_count = 0
    for obs, pt in zip(realized_values[:n], predicted_points[:n]):
        band = max(1.0, pt.q99 - pt.q01)
        if obs > pt.q99:
            breach_count += 1
            max_rel_excursion = max(max_rel_excursion, (obs - pt.q99) / band)
        elif obs < pt.q01:
            breach_count += 1
            max_rel_excursion = max(max_rel_excursion, (pt.q01 - obs) / band)

    breach_rate = breach_count / n
    score = round(min(1.0, breach_rate + 0.5 * max_rel_excursion), 4)
    # Flag abnormal regime (e.g. Winter Storm Uri forced load shedding) if >=25% tail breaches
    # or a single extreme excursion outside [q01, q99].
    anomaly_flag = breach_rate >= 0.25 or max_rel_excursion >= 0.5
    return score, anomaly_flag
