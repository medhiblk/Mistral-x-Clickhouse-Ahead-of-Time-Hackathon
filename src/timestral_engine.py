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
