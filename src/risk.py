"""Exceedance-risk math on Timestral-209M 21-quantile forecasts (Slice S2).

This module turns one 48-hour Timestral forecast into the structured risk signal that the
decision layer (Person 3: Mistral Large 4 orchestrator + deterministic Critic) consumes.

Mathematical conventions
------------------------
* Timestral returns 21 marginal quantiles q(tau) per target hour, tau in
  {0.01, 0.05, 0.10, ..., 0.95, 0.99}. Quantiles are first made monotone (running max).
* Hourly exceedance probability p_h = P(X_h > M) is obtained by inverting the piecewise
  linear CDF through the 21 (q, tau) knots. Beyond q01 / q99 the CDF is extrapolated
  linearly with the slope of the adjacent outer segment (q01-q05 / q95-q99) and clipped
  to [0, 1]. This avoids the hard floor of exactly 0.01 that a pure grid lookup returns
  for every threshold above q99.
* Timestral only provides MARGINAL quantiles per hour, not the joint distribution over the
  horizon. The probability that the threshold is exceeded at ANY hour of a window is
  therefore only partially identified. We report the sharp bracket:
      lower  = max_h p_h                      (perfect positive dependence)
      upper  = 1 - prod_h (1 - p_h)           (independence; an upper bound whenever hourly
                                              errors are positively associated, which is
                                              the case for weather-driven load errors)
      boole  = min(1, sum_h p_h)              (assumption-free union bound)
  The hourly p_h and the window bracket must never be confused in the UI or the prompts.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from src.contracts import TIMESTRAL_QUANTILE_LEVELS, EconomicConfig, ForecastPoint

LEVELS: tuple[float, ...] = TIMESTRAL_QUANTILE_LEVELS


def monotone_quantiles(quantiles_21: Sequence[float]) -> list[float]:
    """Return the quantile vector with crossings removed (running maximum)."""
    if len(quantiles_21) != len(LEVELS):
        raise ValueError(f"Expected {len(LEVELS)} quantiles, got {len(quantiles_21)}")
    out: list[float] = []
    for value in quantiles_21:
        v = float(value)
        if not math.isfinite(v):
            raise ValueError("Non-finite quantile value in Timestral output")
        out.append(v if not out else max(v, out[-1]))
    return out


def cdf_at(quantiles_21: Sequence[float], x: float) -> float:
    """Piecewise-linear CDF F(x) through the 21 Timestral knots, linear tail extrapolation."""
    qs = monotone_quantiles(quantiles_21)
    if x <= qs[0]:
        width = qs[1] - qs[0]
        if width <= 0:
            return 0.0
        slope = (LEVELS[1] - LEVELS[0]) / width
        return max(0.0, LEVELS[0] - slope * (qs[0] - x))
    if x >= qs[-1]:
        width = qs[-1] - qs[-2]
        if width <= 0:
            return 1.0
        slope = (LEVELS[-1] - LEVELS[-2]) / width
        return min(1.0, LEVELS[-1] + slope * (x - qs[-1]))
    for i in range(len(qs) - 1):
        lo, hi = qs[i], qs[i + 1]
        if lo <= x <= hi:
            if hi == lo:
                return LEVELS[i + 1]
            frac = (x - lo) / (hi - lo)
            return LEVELS[i] + frac * (LEVELS[i + 1] - LEVELS[i])
    return 1.0  # unreachable for monotone qs


def exceedance_probability(quantiles_21: Sequence[float], threshold_mw: float) -> float:
    """P(X > threshold) for one target hour."""
    return min(1.0, max(0.0, 1.0 - cdf_at(quantiles_21, threshold_mw)))


def window_exceedance_bounds(hourly_probs: Sequence[float]) -> dict[str, float]:
    """Bracket for P(at least one hour of the window exceeds the threshold)."""
    probs = [min(1.0, max(0.0, float(p))) for p in hourly_probs]
    if not probs:
        return {"lower_comonotone": 0.0, "upper_independent": 0.0, "upper_boole": 0.0}
    survival = 1.0
    for p in probs:
        survival *= 1.0 - p
    return {
        "lower_comonotone": round(max(probs), 4),
        "upper_independent": round(1.0 - survival, 4),
        "upper_boole": round(min(1.0, sum(probs)), 4),
    }


@dataclass(frozen=True)
class HourlyRisk:
    target_timestamp: str
    horizon_step: int
    q10_mw: float
    q50_mw: float
    q90_mw: float
    q99_mw: float
    p_exceed: float


@dataclass(frozen=True)
class RiskAssessment:
    """Structured hand-off object for the S3 decision layer (JSON-serialisable via to_dict)."""

    series_id: str
    run_id: str
    langfuse_trace_id: str
    forecast_origin: str
    model: str
    threshold_mw: float
    threshold_source: str
    cost_threshold_c_star_1h: float
    hourly: tuple[HourlyRisk, ...]
    window_48h: dict[str, float]
    window_next_24h: dict[str, float]
    top_risk_hours: tuple[str, ...]
    peak_hour_q90: str
    peak_hour_p_exceed: float
    hours_above_c_star: int
    data_quality: dict[str, Any]
    caveats: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["hourly"] = [asdict(h) for h in self.hourly]
        return d


CAVEATS: tuple[str, ...] = (
    (
        "Hourly average load is a proxy: official 4CP is a 15-minute settlement interval fixed "
        "only after month end; a 15-minute spike can exceed the hourly mean."
    ),
    (
        "p_exceed is a marginal per-hour probability; the window probability is only bracketed "
        "because Timestral emits marginal quantiles, not joint sample paths."
    ),
    "Tail probabilities beyond q01/q99 use linear CDF extrapolation and are low-confidence.",
)


def assess_exceedance_risk(
    points: Sequence[ForecastPoint],
    threshold_mw: float,
    *,
    threshold_source: str = "month_to_date_running_max",
    config: EconomicConfig | None = None,
    top_k: int = 6,
    data_quality: dict[str, Any] | None = None,
) -> RiskAssessment:
    """Convert a Timestral forecast into hourly and window exceedance risk for Person 3."""
    if not points:
        raise ValueError("Empty forecast: refusing to emit a risk signal")
    if not math.isfinite(threshold_mw) or threshold_mw <= 0:
        raise ValueError(f"Invalid threshold_mw={threshold_mw!r}")
    cfg = config or EconomicConfig()
    ordered = sorted(points, key=lambda p: p.target_timestamp)
    hourly: list[HourlyRisk] = []
    for p in ordered:
        hourly.append(
            HourlyRisk(
                target_timestamp=_iso(p.target_timestamp),
                horizon_step=p.horizon_step,
                q10_mw=round(p.q10, 1),
                q50_mw=round(p.q50, 1),
                q90_mw=round(p.q90, 1),
                q99_mw=round(p.q99, 1),
                p_exceed=round(exceedance_probability(p.quantiles_21, threshold_mw), 4),
            )
        )
    probs = [h.p_exceed for h in hourly]
    c_star = cfg.critical_probability_threshold(window_hours=1.0)
    ranked = sorted(hourly, key=lambda h: (-h.p_exceed, -h.q90_mw))
    peak = max(hourly, key=lambda h: h.q90_mw)
    first = ordered[0]
    return RiskAssessment(
        series_id=first.series_id,
        run_id=first.run_id,
        langfuse_trace_id=first.langfuse_trace_id,
        forecast_origin=_iso(first.forecast_origin),
        model=f"{first.model_name}-{first.model_size}",
        threshold_mw=round(float(threshold_mw), 1),
        threshold_source=threshold_source,
        cost_threshold_c_star_1h=round(c_star, 4),
        hourly=tuple(hourly),
        window_48h=window_exceedance_bounds(probs),
        window_next_24h=window_exceedance_bounds(probs[:24]),
        top_risk_hours=tuple(h.target_timestamp for h in ranked[:top_k]),
        peak_hour_q90=peak.target_timestamp,
        peak_hour_p_exceed=peak.p_exceed,
        hours_above_c_star=sum(1 for p in probs if p > c_star),
        data_quality=dict(data_quality or {}),
        caveats=CAVEATS,
    )


def _iso(ts: datetime) -> str:
    return ts.isoformat()


CALIBRATION_FILE = Path(__file__).resolve().parents[1] / "outputs" / "forecasting" / "improvement_study.json"


def load_latest_level_shifts(path: Any = None) -> list[list[float]]:
    """Per-group (4) x per-level (21) MW shifts fitted on the most recent prior summers.

    Groups: 0 = steps 1-24 non-afternoon, 1 = steps 1-24 target hour 13-20,
            2 = steps 25-48 non-afternoon, 3 = steps 25-48 target hour 13-20.
    """
    import json

    data = json.loads((path or CALIBRATION_FILE).read_text(encoding="utf-8"))
    by_year = data["recalibration"]["shifts_by_year_group_level_mw"]
    latest = max(by_year, key=int)
    return by_year[latest]


def recalibrate_points(
    points: Sequence[ForecastPoint], shifts: list[list[float]] | None = None
) -> list[ForecastPoint]:
    """Apply the validated per-level recalibration (report §11) to raw Timestral points."""
    from dataclasses import replace

    sh = shifts if shifts is not None else load_latest_level_shifts()
    out: list[ForecastPoint] = []
    for p in points:
        group = (2 if p.horizon_step > 24 else 0) + int(13 <= p.target_timestamp.hour <= 20)
        adj = [q + float(s) for q, s in zip(p.quantiles_21, sh[group], strict=True)]
        out.append(replace(p, quantiles_21=tuple(monotone_quantiles(adj))))
    return out
