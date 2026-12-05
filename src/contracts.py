"""Frozen shared contracts and verified 4CP math for all agent slices.

Zero third-party dependencies so every slice (ClickHouse, Timestral, Mistral Agents,
Langfuse, Streamlit UI) imports identical field names and economic invariants immediately.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

# Native 21 quantile grid emitted by Timestral-209M
TIMESTRAL_QUANTILE_LEVELS: tuple[float, ...] = (
    0.01,
    0.05,
    0.10,
    0.15,
    0.20,
    0.25,
    0.30,
    0.35,
    0.40,
    0.45,
    0.50,
    0.55,
    0.60,
    0.65,
    0.70,
    0.75,
    0.80,
    0.85,
    0.90,
    0.95,
    0.99,
)

AgentRole = Literal["orchestrator", "data", "forecast", "critic", "drafter", "hitl"]
CriticDecision = Literal["GO", "VETO", "ABSTAIN"]
HitlDecision = Literal["PENDING", "APPROVED", "REDUCED", "REJECTED"]
SlaTier = Literal["batch_checkpointed", "flexible_training", "strict_realtime"]


@dataclass(frozen=True)
class EconomicConfig:
    """Editable ERCOT 4CP/12CP tariff and GPU campus hypothesis parameters.

    All financial inputs are explicit editable UI parameters (per RESEARCH_4CP.md §7.1):
    - Default tariff hypothesis: $70,000/MW-yr (~$5.83/kW-mo; adjustable to e.g. $75k/MW-yr)
    - Campus order of magnitude (~1.4 kW/GPU all-in): 100 MW ~= 70k GPUs; 40 MW flex ~= 28k GPUs
    - Batch deferral hypothesis: $250/MWh (editable $100-$2,000/MWh in UI)
    - Regime parameter: `peaks_per_year=4` (current ERCOT 4CP) or `12` (proposed PUCT Project 58000 12CP)
    """

    tariff_4cp_usd_per_mw_year: float = 70_000.0
    campus_total_mw: float = 100.0
    flexible_mw: float = 40.0
    flexible_gpu_count: int = 28_000
    # Net deferral cost for checkpointed batch GPUs: ~$350/MWh GPU amortization
    # minus ~$100/MWh avoided summer-afternoon ERCOT wholesale electricity = ~$250/MWh
    curtailment_cost_usd_per_mwh: float = 250.0
    monthly_curtailment_hour_budget: int = 18
    peaks_per_year: int = 4
    # Editable EPA eGRID ERCT summer marginal gas-peaker emission factor hypothesis (tCO2/MWh)
    marginal_peaker_tco2_per_mwh: float = 0.48

    @property
    def exposure_per_peak_usd(self) -> float:
        """Gross annual transmission charge at stake per single 4CP summer peak."""
        return (self.tariff_4cp_usd_per_mw_year / self.peaks_per_year) * self.flexible_mw

    def curtailment_window_cost_usd(self, mw: float, hours: float) -> float:
        """Opportunity + operational cost of shedding `mw` for `hours`."""
        return max(0.0, mw) * max(0.0, hours) * self.curtailment_cost_usd_per_mwh

    def peak_value_usd(self, mw: float) -> float:
        """Gross annual 4CP charge saved if `mw` is curtailed during 1 of the 4 peaks."""
        return max(0.0, mw) * (self.tariff_4cp_usd_per_mw_year / self.peaks_per_year)

    def critical_probability_threshold(self, window_hours: float) -> float:
        """Minimum P(peak) where E[gross savings] > curtailment cost: c* = C_curtail / C_peak.

        Independent of MW scale when both cost and 4CP charge scale linearly with MW.
        """
        per_mw_peak_value = self.tariff_4cp_usd_per_mw_year / self.peaks_per_year
        if per_mw_peak_value <= 0:
            return 1.0
        per_mw_window_cost = max(0.0, window_hours) * self.curtailment_cost_usd_per_mwh
        return min(1.0, max(0.0, per_mw_window_cost / per_mw_peak_value))

    def avoided_peaker_tco2(self, mw: float, hours: float) -> float:
        """Estimated marginal gas-peaker CO2 avoided (metric tons) by shedding `mw` for `hours`."""
        return round(max(0.0, mw) * max(0.0, hours) * max(0.0, self.marginal_peaker_tco2_per_mwh), 2)


def apply_conformal_calibration(
    quantiles_21: list[float] | tuple[float, ...],
    delta_80_mw: float,
    delta_90_mw: float | None = None,
    levels: tuple[float, ...] = TIMESTRAL_QUANTILE_LEVELS,
) -> tuple[float, ...]:
    """Strictly causal Online Conformalized Quantile Regression (CQR, Romano et al. NeurIPS 2019).

    Given non-conformity quantile margins computed strictly on past realized residuals (t' <= as_of):
      E_t = max(q_lo(t) - y_t, y_t - q_hi(t))
    adjusts the 21-quantile envelope while preserving q50 and enforcing monotonicity.
    """
    if len(quantiles_21) != len(levels):
        raise ValueError(f"Expected {len(levels)} quantiles, got {len(quantiles_21)}")
    d80 = float(delta_80_mw)
    d90 = float(delta_90_mw if delta_90_mw is not None else d80 * 1.25)

    adjusted: list[float] = []
    for q_val, p in zip(quantiles_21, levels, strict=True):
        dist = p - 0.50
        if abs(dist) < 1e-9:
            shift = 0.0
        elif abs(dist) <= 0.40 + 1e-9:
            # Smoothly scales from 0 at q50 to +/-d80 at q10/q90
            shift = d80 * (dist / 0.40)
        elif abs(dist) <= 0.45 + 1e-9:
            # Interpolate smoothly from d80 at q10/q90 to d90 at q05/q95
            frac = (abs(dist) - 0.40) / 0.05
            mag = d80 + frac * (d90 - d80)
            shift = mag if dist > 0 else -mag
        else:
            # Outer tail q01/q99
            mag = max(d90 * 1.15, d80 * 1.35)
            shift = mag if dist > 0 else -mag
        adjusted.append(max(0.0, float(q_val) + shift))

    # Guarantee monotonic non-decreasing quantiles anchored strictly at q50 (index 10)
    # so even negative conformal shifts NEVER alter the median q50!
    mid = 10
    for i in range(mid - 1, -1, -1):
        adjusted[i] = min(adjusted[i], adjusted[i + 1])
    for i in range(mid + 1, len(adjusted)):
        adjusted[i] = max(adjusted[i], adjusted[i - 1])
    return tuple(adjusted)


def compute_dispatch_window(
    peak_hour_ending: datetime,
    window_hours: int,
) -> tuple[datetime, datetime, tuple[datetime, ...]]:
    """Single authoritative ERCOT Hour-Ending dispatch window used by BOTH backtest and live cockpit.

    ERCOT timestamps are Hour-Ending (HE): HE 17:00 represents wall-clock [16:00, 17:00).
    - `window_hours == 2`: wall-clock [peak_he - 1h, peak_he + 1h) -> covers HE {peak_he, peak_he + 1h}.
    - `window_hours >= 3`: centered on `peak_he` -> covers HE {peak_he - floor((w-1)/2) .. peak_he + ceil((w-1)/2)}.
    Always satisfies: `len(hour_endings) == window_hours`, `win_end == hour_endings[-1]`, and
    `(win_end - win_start) == timedelta(hours=window_hours)`.
    """
    w = max(1, int(window_hours))
    if w in (1, 2):
        win_start = peak_hour_ending - timedelta(hours=1)
    else:
        before = (w - 1) // 2
        win_start = peak_hour_ending - timedelta(hours=before + 1)
    win_end = win_start + timedelta(hours=w)
    covered_hour_endings = tuple(win_start + timedelta(hours=k) for k in range(1, w + 1))
    return win_start, win_end, covered_hour_endings


def exceedance_probability_from_quantiles(
    quantiles_21: list[float] | tuple[float, ...],
    threshold_mw: float,
    levels: tuple[float, ...] = TIMESTRAL_QUANTILE_LEVELS,
) -> float:
    """Estimate P(X > threshold_mw) by linear interpolation on Timestral's 21-quantile CDF."""
    if len(quantiles_21) != len(levels):
        raise ValueError(f"Expected {len(levels)} quantiles, got {len(quantiles_21)}")

    # Enforce monotonic non-decreasing quantile envelope before inverting CDF
    qs = list(quantiles_21)
    for i in range(1, len(qs)):
        qs[i] = max(qs[i], qs[i - 1])

    if threshold_mw <= qs[0]:
        return 1.0 - levels[0]
    if threshold_mw >= qs[-1]:
        return 1.0 - levels[-1]

    for i in range(len(qs) - 1):
        low_v, high_v = qs[i], qs[i + 1]
        if low_v <= threshold_mw <= high_v:
            if high_v == low_v:
                cdf = levels[i + 1]
            else:
                frac = (threshold_mw - low_v) / (high_v - low_v)
                cdf = levels[i] + frac * (levels[i + 1] - levels[i])
            return max(0.0, min(1.0, 1.0 - cdf))

    return 0.0


@dataclass(frozen=True)
class ForecastPoint:
    """Single hourly Timestral-209M forecast row matching ClickHouse `forecasts` table."""

    run_id: str
    langfuse_trace_id: str
    forecast_origin: datetime
    target_timestamp: datetime
    horizon_step: int
    series_id: str
    quantiles_21: tuple[float, ...]
    model_name: str = "timestral"
    model_size: str = "209m"
    anomaly_score: float | None = None

    def __post_init__(self) -> None:
        if len(self.quantiles_21) != len(TIMESTRAL_QUANTILE_LEVELS):
            raise ValueError(
                f"ForecastPoint requires 21 Timestral quantiles, got {len(self.quantiles_21)}"
            )

    @property
    def q01(self) -> float:
        return self.quantiles_21[0]

    @property
    def q05(self) -> float:
        return self.quantiles_21[1]

    @property
    def q10(self) -> float:
        return self.quantiles_21[2]

    @property
    def q50(self) -> float:
        return self.quantiles_21[10]

    @property
    def q90(self) -> float:
        return self.quantiles_21[18]

    @property
    def q95(self) -> float:
        return self.quantiles_21[19]

    @property
    def q99(self) -> float:
        return self.quantiles_21[20]

    def to_clickhouse_row(self) -> dict[str, Any]:
        # Tag naive CT wall-clock timestamps as UTC so clickhouse-connect never applies
        # local laptop timezone offsets (e.g. Paris CEST -2h) against `ercot.timestamp`.
        origin_utc = (
            self.forecast_origin.replace(tzinfo=UTC)
            if self.forecast_origin.tzinfo is None
            else self.forecast_origin
        )
        target_utc = (
            self.target_timestamp.replace(tzinfo=UTC)
            if self.target_timestamp.tzinfo is None
            else self.target_timestamp
        )
        return {
            "run_id": self.run_id,
            "langfuse_trace_id": self.langfuse_trace_id,
            "model_name": self.model_name,
            "model_size": self.model_size,
            "series_id": self.series_id,
            "forecast_origin": origin_utc,
            "target_timestamp": target_utc,
            "horizon_step": self.horizon_step,
            "q01": self.q01,
            "q05": self.q05,
            "q10": self.q10,
            "q50": self.q50,
            "q90": self.q90,
            "q95": self.q95,
            "q99": self.q99,
            "quantiles_21": list(self.quantiles_21),
            "anomaly_score": self.anomaly_score,
        }


@dataclass(frozen=True)
class GpuJob:
    """Explicitly synthetic GPU workload metadata (Emerald AI Flex 0-3 tiers, arXiv:2507.00909v1)."""

    job_id: str
    cluster_name: str
    power_mw: float
    gpu_count: int
    sla_tier: SlaTier
    checkpoint_age_min: float | None
    max_checkpoint_age_min: float = 20.0
    flex_tier: int = 2  # 0=never shed, 1=10% cap, 2=25-50% cap, 3=pauseable checkpointed batch
    is_synthetic: bool = True


@dataclass(frozen=True)
class CurtailmentPlan:
    """Candidate curtailment plan proposed by Mistral Large 4 before Critic VETO."""

    run_id: str
    langfuse_trace_id: str
    as_of_timestamp: datetime
    window_start: datetime
    window_end: datetime
    target_job_ids: tuple[str, ...]
    p_exceed_monthly_max: float
    cost_threshold: float
    monthly_hours_already_used: float
    data_freshness_lag_hours: float
    zones_present: int = 8
    timestral_anomaly_flag: bool = False
    rationale: str = ""

    @property
    def window_hours(self) -> float:
        delta = (self.window_end - self.window_start).total_seconds() / 3600.0
        return max(0.0, delta)


@dataclass(frozen=True)
class CriticVerdict:
    """Output of the 100% deterministic code Critic (never LLM-judging-LLM)."""

    verdict: CriticDecision
    constraints_pass: bool
    proposed_mw: float
    safe_mw: float
    safe_job_ids: tuple[str, ...]
    blocked_job_ids: tuple[str, ...]
    reasons: tuple[str, ...]
    expected_net_value_usd: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class AgentOutputRecord:
    """Row schema for ClickHouse `agent_outputs` table."""

    run_id: str
    langfuse_trace_id: str
    agent_role: AgentRole
    model_name: str
    as_of_timestamp: datetime
    series_id: str
    proposed_mw: float
    safe_mw: float
    window_start: datetime
    window_end: datetime
    p_exceed_max: float
    cost_threshold: float
    critic_verdict: CriticDecision
    constraints_pass: bool
    human_decision: HitlDecision = "PENDING"
    cost_usd: float = 0.0
    latency_ms: float = 0.0
    payload: dict[str, Any] = field(default_factory=dict)
