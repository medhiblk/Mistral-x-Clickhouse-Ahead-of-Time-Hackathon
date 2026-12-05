"""Held-out rolling backtest & equal-budget 4CP policy evaluator (Slice 2).

Compares four policies at EQUAL monthly curtailment-hour budget:
1. `seasonal_j7`      — baseline using same-hour load 7 days prior
2. `timestral_q50`    — median rule (illustrates Slide 13: 200 OK yet misses tail peaks)
3. `timestral_q90`    — upper-decile tail coverage rule
4. `timestral_c_star` — cost-optimal rule P(load > running_max) > C_curtail / C_peak
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime

from src.clickhouse_client import Official4CPPeak
from src.contracts import (
    EconomicConfig,
    ForecastPoint,
    exceedance_probability_from_quantiles,
)


@dataclass(frozen=True)
class PolicyBacktestSummary:
    """Aggregated held-out metrics for one decision policy."""

    policy_name: str
    months_evaluated: int
    official_4cp_hits: int
    total_curtailed_hours: int
    false_alert_hours: int
    gross_saved_usd: float
    curtail_cost_usd: float
    net_value_usd: float
    mean_pinball_q50: float
    mean_pinball_q90: float
    empirical_coverage_q10_q90: float


def pinball_loss(actual: float, predicted: float, quantile: float) -> float:
    """Standard asymmetric quantile pinball loss."""
    diff = actual - predicted
    return max(quantile * diff, (quantile - 1.0) * diff)


def evaluate_forecast_calibration(
    forecasts: Iterable[ForecastPoint],
    actuals_by_ts: dict[datetime, float],
) -> dict[str, float]:
    """Compute held-out forecast calibration metrics against realized ERCOT load."""
    p50_losses: list[float] = []
    p90_losses: list[float] = []
    abs_errors: list[float] = []
    inside_80: int = 0
    matched: int = 0

    for fp in forecasts:
        actual = actuals_by_ts.get(fp.target_timestamp)
        if actual is None:
            continue
        matched += 1
        p50_losses.append(pinball_loss(actual, fp.q50, 0.50))
        p90_losses.append(pinball_loss(actual, fp.q90, 0.90))
        abs_errors.append(abs(actual - fp.q50))
        if fp.q10 <= actual <= fp.q90:
            inside_80 += 1

    if matched == 0:
        return {
            "matched_points": 0.0,
            "mae_q50_mw": 0.0,
            "pinball_q50": 0.0,
            "pinball_q90": 0.0,
            "coverage_q10_q90": 0.0,
        }

    return {
        "matched_points": float(matched),
        "mae_q50_mw": round(sum(abs_errors) / matched, 2),
        "pinball_q50": round(sum(p50_losses) / matched, 2),
        "pinball_q90": round(sum(p90_losses) / matched, 2),
        "coverage_q10_q90": round(inside_80 / matched, 4),
    }


def _covers_official_4cp(curtailed_hours: set[datetime], peak: Official4CPPeak) -> bool:
    """A 1-hour curtailment block [H:00, H+1:00) covers an interval ending at peak.interval_end_ct.

    Note: ERCOT 4CP intervals are 15-minute intervals (e.g. 16:45 ends inside the 16:00 hour;
    17:00 ends at the top of the 16:00-17:00 hour). We map interval_end_ct to its containing
    hour-beginning timestamp cleanly and document this hourly-vs-15-min proxy transparently.
    """
    end_ts = peak.interval_end_ct
    if end_ts.minute == 0:
        hour_start = end_ts.replace(minute=0, second=0, microsecond=0)
        # Cover either hour-ending label (17:00) or hour-beginning label (16:00)
        prev_hour = hour_start.replace(hour=max(0, hour_start.hour - 1))
        return hour_start in curtailed_hours or prev_hour in curtailed_hours
    hour_start = end_ts.replace(minute=0, second=0, microsecond=0)
    return hour_start in curtailed_hours


def compare_policies_equal_budget(
    forecasts: list[ForecastPoint],
    running_max_by_origin: dict[datetime, float],
    seasonal_j7_by_ts: dict[datetime, float],
    official_peaks: tuple[Official4CPPeak, ...],
    actuals_by_ts: dict[datetime, float],
    config: EconomicConfig | None = None,
) -> list[PolicyBacktestSummary]:
    """Compare all 4 policies under the exact same monthly curtailment-hour cap."""
    cfg = config or EconomicConfig()
    cal = evaluate_forecast_calibration(forecasts, actuals_by_ts)

    # Group forecasts by (year, month) for equal-budget monthly selection
    by_month: dict[tuple[int, int], list[ForecastPoint]] = {}
    for fp in forecasts:
        key = (fp.target_timestamp.year, fp.target_timestamp.month)
        by_month.setdefault(key, []).append(fp)

    peak_by_month = {(p.year, p.month): p for p in official_peaks}
    months = sorted(k for k in by_month if k in peak_by_month)
    c_star_1h = cfg.critical_probability_threshold(window_hours=1.0)

    def _run_policy(policy_name: str) -> PolicyBacktestSummary:
        hits = 0
        total_hours = 0
        false_hours = 0
        gross_saved = 0.0
        curtail_cost = 0.0

        for ym in months:
            peak = peak_by_month[ym]
            # Deduplicate by target timestamp keeping latest causal forecast origin
            latest_by_ts: dict[datetime, ForecastPoint] = {}
            for fp in by_month[ym]:
                prev = latest_by_ts.get(fp.target_timestamp)
                if prev is None or fp.forecast_origin > prev.forecast_origin:
                    latest_by_ts[fp.target_timestamp] = fp

            scored: list[tuple[float, datetime]] = []
            for ts, fp in latest_by_ts.items():
                rm = running_max_by_origin.get(fp.forecast_origin, 0.0)
                if policy_name == "seasonal_j7":
                    j7_val = seasonal_j7_by_ts.get(ts, 0.0)
                    if j7_val > rm:
                        scored.append((j7_val - rm, ts))
                elif policy_name == "timestral_q50":
                    if fp.q50 > rm:
                        scored.append((fp.q50 - rm, ts))
                elif policy_name == "timestral_q90":
                    if fp.q90 > rm:
                        scored.append((fp.q90 - rm, ts))
                elif policy_name == "timestral_c_star":
                    prob = exceedance_probability_from_quantiles(fp.quantiles_21, rm)
                    if prob > c_star_1h:
                        scored.append((prob, ts))

            # Enforce identical monthly curtailment-hour budget across every policy
            scored.sort(key=lambda item: item[0], reverse=True)
            chosen = {ts for _, ts in scored[: cfg.monthly_curtailment_hour_budget]}

            hit = _covers_official_4cp(chosen, peak)
            if hit:
                hits += 1
                gross_saved += cfg.peak_value_usd(cfg.flexible_mw)

            total_hours += len(chosen)
            false_hours += max(0, len(chosen) - (1 if hit else 0))
            curtail_cost += cfg.curtailment_window_cost_usd(cfg.flexible_mw, float(len(chosen)))

        return PolicyBacktestSummary(
            policy_name=policy_name,
            months_evaluated=len(months),
            official_4cp_hits=hits,
            total_curtailed_hours=total_hours,
            false_alert_hours=false_hours,
            gross_saved_usd=round(gross_saved, 2),
            curtail_cost_usd=round(curtail_cost, 2),
            net_value_usd=round(gross_saved - curtail_cost, 2),
            mean_pinball_q50=cal["pinball_q50"],
            mean_pinball_q90=cal["pinball_q90"],
            empirical_coverage_q10_q90=cal["coverage_q10_q90"],
        )

    return [
        _run_policy("seasonal_j7"),
        _run_policy("timestral_q50"),
        _run_policy("timestral_q90"),
        _run_policy("timestral_c_star"),
    ]
