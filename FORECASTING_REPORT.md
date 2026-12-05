# Forecasting & Backtesting Report — Slice S2 (Timestral-209M on ERCOT 4CP)

*COUPE LES GPU · Mistral AI × ClickHouse × Langfuse "Ahead of Time" hackathon · 5 Dec 2026*

All numbers below are produced by `python -m src.run_forecast_eval` from real `mistralai/Timestral-209M` inference on the real ERCOT hourly load. The machine-readable source of every figure is [`outputs/forecasting/forecast_eval_summary.json`](outputs/forecasting/forecast_eval_summary.json). Financial figures are **simulated** from stated assumptions; forecast metrics are **measured**.

---

## 1. Scope and status

| Responsibility | Status | Where |
|---|---|---|
| Install & run Timestral-209M (21 quantiles) | Done, verified on CPU | `src/timestral_engine.py` (team), `src/forecast_eval.py::run_timestral_rolling` |
| Verify official API | Done (see §2) | — |
| 48 h forecasts with all 21 quantiles | Done: 369 origins × 48 h = 17,712 hourly forecasts, 371,952 quantile values | `outputs/forecasting/` |
| P(exceed current monthly max), hourly and over a window | Done | `src/risk.py` |
| Rolling-origin backtest, calibration year / test years split | Done | `src/run_forecast_eval.py` |
| J-7 vs q50 vs quantile policies, equal budget | Done (equal cap **and** equal spend) | `src/forecast_eval.py` |
| MAE, RMSE, pinball, CRPS, coverage, reliability, detection, misses, false positives, lead time, net savings | Done | summary JSON, CSVs |
| Store in ClickHouse | Code ready (`--persist-clickhouse`); **not executed** — no credentials on this machine | §8 |
| Trace in Langfuse | Code ready (span + 3 scores); **not executed** — no keys on this machine | §8 |
| Structured hand-off to S3 | Done | `RiskAssessment` in `src/risk.py`, example JSON |

The first team backtest (`src/run_backtest_real.py`, `data/backtest_results_2018_2020.json`) was audited, reproduced and complemented rather than rebuilt (§7).

---

## 2. Timestral integration (verified, nothing invented)

Source: `github.com/mistralai/timestral` README and `pyproject.toml` (v1.0.0, Apache-2.0 code, weights under the model's own license).

```python
from timestral import TimestralForecaster
forecaster = TimestralForecaster.from_pretrained("mistralai/Timestral-209M")   # device="cuda" optional
fc = forecaster.forecast(context, prediction_length=48)   # context (B, T) or (B, V, T); NaN = missing
fc.quantiles          # (B, V, H, 21)
fc.quantile_levels    # 0.01, 0.05, 0.10, ..., 0.95, 0.99
```

* Install: `pip install git+https://github.com/mistralai/timestral.git` (Python ≥ 3.10, torch ≥ 2.4). Weights: 837 MB from the HF Hub. On this network the Xet transfer failed; `HF_HUB_DISABLE_XET=1` (plain HTTP) works and is set by the CLI.
* The 21 levels returned at runtime were asserted to equal `TIMESTRAL_QUANTILE_LEVELS` in `src/contracts.py` (the run aborts otherwise).
* Context limit 32,768 steps; we use 720 h (30 days), identical to the team's first backtest, fixed before looking at results.
* **The upstream repository contains no ClickHouse integration**: no `aiForecast`, no `clickhouse-timeseries-ai`, no `TIMESERIES_MODEL` variable. `docs/INFRA_AND_BULK_INGEST.md` confirms ClickHouse Cloud does not expose `aiForecast`. The working path is therefore *ClickHouse SQL aggregation → Timestral in Python → `INSERT INTO forecasts`*. See §9 for the rubric risk.
* Throughput: 369 contexts in batches of 64 → **37 s on a laptop CPU** (~0.1 s per 48 h forecast).

---

## 3. Data

| Item | Value |
|---|---|
| Source | Chronos `ercot` dataset (same rows Person 1 loaded into the team ClickHouse `ercot` table), read-only local cache |
| Zone rows | 1,238,976 (8 zones: COAST, EAST, FAR_WEST, NORTH, NORTH_C, SOUTHERN, SOUTH_C, WEST) |
| System series | `ERCOT_SYSTEM = SUM(load)` over the 8 zones, only hours with all 8 zones: 154,854 hours; 18 incomplete hours excluded (left as NaN, Timestral treats NaN as missing) |
| Span | labels 2004-01-01 01:00 → 2021-09-01 00:00 |
| Units | MW (hourly average) |
| Time convention | **Naive Central-time, hour-ending** (label 17:00 = average 16:00–17:00 CT) |
| Holdout | Nothing after 2020-12-31 is read by the evaluation; the CLI refuses `--years 2021` |

**Time-convention check.** We cross-checked against the independent EIA-930 archive (`data/sample_ercot.csv`, UTC hour-ending, 168 h, 26 Aug–2 Sep 2020) converted to CDT (UTC−5). Mean absolute difference of the system sum: **135 MW at zero shift**, versus 2,112 MW and 2,322 MW at ±1 h. The labels are therefore CT hour-ending.

**Official 4CP labels.** `data/ercot_official_4cp.csv` (2018–2021, 16 rows). `docs/RESEARCH_4CP.md` classifies the 2018–2021 rows as a *candidate corpus* that still needs reconciliation with the primary PUCT filings; two 2019 rows were edited in commit `80002dd`. Detection results depend on these labels.

**Hourly vs 15-minute 4CP.** An official interval ending at hh:15–hh:00 is mapped to the hour-ending label containing it (16:45 → 17:00, 17:00 → 17:00, 14:30 → 15:00). Measured on 2018–2020 (`hourly_vs_official_4cp.csv`):

* in **9 of 12** months the official 4CP interval falls in the hour with the highest hourly load of the month;
* in the other 3 (Sep 2018, Jun 2019, Jul 2019) it falls in the **second** highest hour;
* the hourly average at the mapped label is within 0.5 % of the official 15-minute MW.

An hourly model cannot identify the 15-minute interval; it can only identify the hour that contains it. Every "hit" in this report means "the curtailed hour contains the official interval".

---

## 4. Methodology

### 4.1 Rolling-origin protocol (no leakage)

* Origins: every day at the 06:00 CT label from 31 May to 30 Sep, years 2018, 2019, 2020 (369 origins).
* Context: the 720 hourly values ending **at** the origin label (the 06:00 label is the 05:00–06:00 average, complete at 06:00). Targets: the next 48 labels.
* Two fixed decision leads covering **identical target hours** (D 07:00 … D+1 06:00):
  * **intraday**: origin D 06:00, steps 1–24 (lead to a 17:00 peak: 11 h);
  * **day-ahead**: origin D−1 06:00, steps 25–48 (lead to a 17:00 peak: 35 h).
* Decision threshold known at the origin, for the target's billing month:
  `M = max(month-to-date hourly max up to the origin, median of the same month's hourly max over the 5 previous years)`.
  The floor avoids treating a cool 1 June night as the "monthly max"; it uses only prior years.
* The J-7 baseline uses the value 168 h before each target (≥ 120 h before the origin).
* Only tuned parameter: the probability threshold of the risk policy, selected on **2018 only** from a fixed grid; 2019–2020 are scored out of sample.
* Not modelled: publication latency (assumed ≤ 1 h) and data revisions (the Chronos archive is a revised history without vintages).

### 4.2 Exceedance probability

For one hour with quantiles q(τ_i), i = 1…21 (made monotone by running max):

* F(x) is the piecewise-linear interpolation through (q(τ_i), τ_i);
* below q01 / above q99 the CDF is extrapolated linearly with the slope of the outer segment, clipped to [0, 1];
* p_h = P(X_h > M) = 1 − F(M).

The window probability P(max_h X_h > M) is **not identified** from marginal quantiles. We report the bracket

```
max_h p_h  ≤  P(any exceedance)  ≤  1 − Π_h (1 − p_h)  ≤  min(1, Σ_h p_h)
```

The middle bound is valid when hourly forecast errors are positively associated, which holds for weather-driven load (a hot day shifts all afternoon hours together). The Boole bound needs no assumption. Hourly p_h and the window bracket are distinct fields in the hand-off.

### 4.3 Metrics

* Point: MAE, RMSE, bias and MAPE of q50; same for J-7; skill = 1 − MAE_Timestral / MAE_J7.
* Probabilistic: pinball loss ρ_τ(y, q) = max(τ(y−q), (τ−1)(y−q)) at every level; CRPS ≈ 2∫ρ_τ dτ (trapezoid over the 21 levels; a point forecast's CRPS equals its MAE, which makes J-7 comparable); 80/90/98 % central-interval coverage; reliability P(y ≤ q_τ) for every τ.
* Decision: official 4CP hits, misses, curtailed hours, false-alert hours, 4CP precision per curtailed hour, recall of threshold-exceedance hours, first-warning lead time, simulated gross / cost / net value.

### 4.4 Policies and "equal budget"

Signals at a fixed lead: `seasonal_j7` (J-7 > M), `timestral_q50` (q50 > M), `timestral_q90` (q90 > M), `timestral_risk` (p_h > θ, θ calibrated on 2018), and `timestral_risk_raw_c_star` (θ = c* = cost per MWh / (tariff / 4) = 250 / 17,500 = 0.0143).

Two complementary comparisons:

1. **Equal cap, causal online** (deployable). Same eligible hours and lead for every policy. Day by day, curtail at most 2 firing hours (highest score first) until the common cap of 18 h per month is spent. Policies may spend fewer hours than the cap.
2. **Equal spend, ranking** (diagnostic). For each k, every policy keeps exactly its k best-scored hours of the month. This uses all forecasts of the month at once, so it measures discrimination at identical spend, not a deployable schedule.

### 4.5 Economics (simulated)

`gross = hits × flexible_MW × tariff / 4` and `cost = curtailed_hours × flexible_MW × cost_per_MWh`, with 40 MW, $70,000/MW·yr (→ $700,000 per caught peak), base cost $250/MWh (current `EconomicConfig`) and a sensitivity at $1,500/MWh. `docs/RESEARCH_4CP.md` states that no TDSP tariff has been verified, and PUCT Project 58000 may replace 4CP with a 12CP regime. Treat every dollar figure as an assumption-driven simulation.

---

## 5. Measured forecast quality (2018–2020 summers)

| Metric (17,712 hourly forecasts) | Timestral-209M | Seasonal J-7 |
|---|---|---|
| MAE, steps 1–48 | **2,199 MW** (MAPE 4.36 %) | 4,084 MW |
| RMSE, steps 1–48 | **3,153 MW** | 5,193 MW |
| MAE skill vs J-7 | **+46 %** | — |
| MAE, steps 1–24 / 25–48 | 1,701 / 2,697 MW | 4,095 / 4,072 MW |
| CRPS (approx.) | **1,594 MW** | 4,084 MW (point) |
| Mean bias of q50 | +316 MW (slight over-forecast) | — |
| By year, MAE (skill) | 2018: 2,187 (48 %) · 2019: 2,018 (39 %) · 2020: 2,392 (49 %) | — |

Calibration (nominal → observed):

| | 80 % (q10–q90) | 90 % (q05–q95) | 98 % (q01–q99) |
|---|---|---|---|
| All hours | 74.4 % | 85.5 % | 96.5 % |
| Afternoon labels 15:00–19:00 | 70.0 % | 81.8 % | 95.4 % |

Reliability P(y ≤ q_τ), all hours: τ = 0.10 → 0.152, 0.50 → 0.488, 0.90 → 0.896, 0.95 → 0.951, 0.99 → 0.995 (figure `outputs/forecasting/figures/reliability.png`).

**Reading.** The intervals are too narrow overall, mostly in the **lower** tail (15 % of actuals below q10). Across all hours the **upper** tail, which drives peak risk, is well calibrated. In the afternoon hours, however, 13.1 % of actuals exceed q90 (nominal 10 %) and 7.3 % exceed q95 (nominal 5 %), so peak-hour exceedance probabilities are somewhat **under-stated**. A held-out conformal widening of the afternoon upper tail is the natural next step; it was not applied.

---

## 6. Decision results

### 6.1 Equal cap, causal online — out of sample (2019–2020, 8 official 4CP months)

Intraday lead (11–12 h to a 17:00 peak), cap 18 h/month, ≤ 2 h/day, θ = 0.30 selected on 2018:

| Policy | 4CP hits | Missed | Curtailed h | Net @ $250/MWh | Net @ $1,500/MWh |
|---|---|---|---|---|---|
| seasonal_j7 | 0/8 | 8 | 22 | −$0.22 M | −$1.32 M |
| timestral_q50 | 3/8 | 5 | 36 | +$1.74 M | −$0.06 M |
| timestral_q90 | **6/8** | 2 | 122 | **+$2.98 M** | −$3.12 M |
| timestral_risk (θ = 0.30) | 5/8 | 3 | 74 | +$2.76 M | −$0.94 M |
| timestral_risk_raw_c_star (θ = 0.0143) | 4/8 | 4 | 144 | +$1.36 M | −$5.84 M |

Day-ahead lead (33–36 h), same rules: J-7 0/8 · q50 1/8 (34 h, +$0.36 M) · q90 **4/8** (134 h, +$1.46 M) · risk 1/8 (88 h, −$0.18 M) · raw c* 1/8 (144 h, −$0.74 M).

All three years, intraday (2018 is in-sample for θ): J-7 0/12 · q50 5/12 (55 h) · q90 9/12 (188 h, +$4.42 M) · risk 9/12 (120 h, **+$5.10 M**).

### 6.2 Equal spend (ranking power, 12 months, intraday)

| k h/month | J-7 | q50 | q90 | risk |
|---|---|---|---|---|
| 2 | 0 | 1 | 1 | 3 |
| 4 | 0 | 3 | 4 | 3 |
| 6 | 0 | 5 | 6 | 5 |
| 8 | 0 | 7 | 7 | 7 |
| 12 | 0 | 9 | 7 | 8 |
| 18 | 0 | 10 | 8 | 10 |

Day-ahead: at k = 12 all three Timestral scores catch 3/12; at k = 24 they catch 6/12 (J-7: 1/12).

### 6.3 Warning lead time (risk flag p > 0.30, earliest origin)

* Flagged ~33–35 h ahead (day-ahead origin): Jul, Aug, Sep 2018; Aug, Sep 2020 (5).
* Flagged only 11–12 h ahead (intraday origin): Jun 2018; Jun, Aug 2019; Jun, Jul 2020 (5).
* Never flagged: Jul 2019 and Sep 2019 (2).

### 6.4 What the evidence supports

1. **Timestral is far better than the seasonal baseline**: −46 % MAE, CRPS 1,594 vs 4,084 MW. J-7 never caught a 4CP interval under the causal rules.
2. **Using the upper quantiles as the trigger roughly doubles out-of-sample detection** compared with the median (q90: 6/8 and risk: 5/8 vs q50: 3/8), at the price of more curtailed hours.
3. **At equal spend, q50, q90 and p_exceed rank hours almost identically.** The gain comes from *when the policy fires* (the trigger level), not from a better ranking. The theoretical cost threshold c* = 1.4 % fires on almost every hour and burns the monthly cap early; a budget-aware threshold (θ ≈ 0.30, calibrated on a prior year) is needed.
4. **The q90 vs risk-threshold ordering is not established.** On 8 test months, 6/8 vs 5/8 is within noise (Fisher exact p ≫ 0.05). The dollar ranking flips with the cost assumption: at $1,500/MWh every policy except q50 (−$0.06 M) loses money.
5. **Day-ahead detection is weak** (≤ 4/8). An honest operational claim is "about 11–12 hours of warning reliably, 33–35 hours in about half of the cases".

### 6.5 Honest misses and right-for-the-wrong-reason cases

* **1 Sep 2020, 14:30 CT** (official 64,829 MW, label 15:00). The risk policy flags it, but the forecast issued at 06:00 put q50 at **74,550 MW** against an actual 64,795 MW, a **~9.8 GW over-forecast**. The 30-day context was the August heat wave; a cooler air mass followed. The flag fired because the threshold was low (no September history yet; prior-year floor 64,606 MW), not because the forecast was accurate. See `figures/fan_chart_2020_09_01.png`.
* **30 Jul 2019, 16:00 CT.** Intraday q90 = 67,156 MW against a month-to-date max of 70,583 MW; the actual was 70,811 MW. This is a true under-forecast miss (p = 0.00), missed by **every** policy at both leads.
* **6 Sep 2019.** Intraday p = 0.18. The risk policy (θ = 0.30) and q50 miss it. q90 (q90 > M is roughly p > 0.10) and raw c* catch it at both leads, because they fire more often. This is the q90 vs risk trade-off in a single case.

---

## 7. Audit of the first team backtest (`src/run_backtest_real.py`)

| Check | Finding |
|---|---|
| Genuine Timestral? | **Yes.** An independent re-run reproduces its calibration block: MAE 2,204 vs 2,199 MW, pinball q50 1,102 vs 1,099, coverage 80 % 0.743 vs 0.744, 90 % 0.854 vs 0.855. The small gaps come from 3 extra origins (31 May). |
| Leakage | None found. The context ends at the origin, prior-month floors use prior years only, and J-7 is causal. The 15-min → hour-ending mapping matches the EIA check. |
| Tuning on the test set | **Issue.** The 0.25 probability floor and the `EconomicConfig` changes (cost $1,500 → $250/MWh, cap 12 → 18 h) were chosen without a held-out year. The headline "8/12 hits, +$4.14 M" is in-sample. Out of sample, our comparable figure is 5/8, +$2.76 M. |
| "Equal budget" | **Partial.** The cap is equal but spend ranged from 42 h to 214 h. §6.2 adds the equal-spend comparison. |
| Baseline accuracy | J-7 accuracy was not reported. Now added (Timestral −46 % MAE). |
| Langfuse | `langfuse_trace_id = "backtest-<id>"` is a label, not a Langfuse trace. |
| Naive 16–19 rule | Its trigger uses an arbitrary 0.96 factor; it is kept as illustration only. |

---

## 8. Persistence and observability

* `python -m src.run_forecast_eval --source clickhouse --persist-clickhouse` reads `ercot` from ClickHouse (Person 1's table), writes 17,712 rows into `forecasts` (all 21 quantiles, `run_id`, `model_size='209m'`, `forecast_origin`) and one row per policy@lead/month into `backtest_policy_eval`. It reuses `src/clickhouse_io.insert_forecasts`.
* With `LANGFUSE_PUBLIC_KEY/SECRET_KEY` set, the run opens a `s2_timestral_backtest` span, writes its real trace id into `forecasts.langfuse_trace_id`, and pushes the scores `crps_approx_mw`, `mae_skill_vs_j7` and `coverage_q10_q90`.
* **Neither has been executed from this machine** (no `.env`). No trace id or ClickHouse row count is claimed for this run.

---

## 9. Limitations and risks

* **"Timestral called from SQL" (rubric).** ClickHouse Cloud has no `aiForecast`. Unless the shared hackathon cluster exposes a Timestral UDF, present the pipeline as SQL extraction → Timestral → SQL storage and evaluation (views in `sql/02_analytics_views.sql`). Do not claim an in-SQL call that does not exist.
* Hourly proxy of a 15-minute, post-hoc settlement interval (§3).
* Only 12 official months (8 out of sample); detection rates have wide uncertainty.
* The 2018–2021 official 4CP rows are not yet reconciled with primary filings.
* The Chronos archive has no vintages; real-time data arrive late and get revised.
* Afternoon upper-tail under-coverage (§5) makes p_exceed somewhat optimistic about safety.
* Economics are assumptions (tariff, cost per MWh, 40 MW flexibility); 4CP may be replaced by 12CP (PUCT 58000).

---

## 10. Integration

**Person 3 (decision layer)**

```python
from src.forecast import forecast_via_local_timestral          # existing: returns ForecastBundle
from src.risk import assess_exceedance_risk

bundle = forecast_via_local_timestral(snapshot, run_id, trace_id, horizon=48)
risk = assess_exceedance_risk(bundle.points, threshold_mw=max(snapshot.monthly_running_max_mw, prior_floor_mw),
                              threshold_source="max(mtd_max, prior_5y_median)").to_dict()
```

Hand-off fields: `hourly[]` (target, step, q10/q50/q90/q99, `p_exceed`), `window_48h` and `window_next_24h` brackets, `top_risk_hours`, `peak_hour_q90`, `peak_hour_p_exceed`, `cost_threshold_c_star_1h`, `hours_above_c_star`, `data_quality`, `caveats`. Example: `outputs/forecasting/example_risk_assessment.json`. Evidence-based rule for the orchestrator: curtail an hour when `p_exceed > 0.30` (or `q90 > M`), at most 2 h per day, within the monthly cap. Never sum zonal q90s.

**Person 4 (UI / demo):** `outputs/forecasting/figures/*.png`, `policy_scoreboard.csv`, `equal_spend_curve.csv`, `warning_lead_times.csv`, `hourly_vs_official_4cp.csv`.

**Person 1 (data):** switch with `--source clickhouse`; no other code change.

**Reproduce:**

```bash
py -3.12 -m venv .venv && .venv/Scripts/python -m pip install torch --index-url https://download.pytorch.org/whl/cpu
.venv/Scripts/python -m pip install "git+https://github.com/mistralai/timestral.git" pandas pyarrow matplotlib clickhouse-connect langfuse python-dotenv pytest
mkdir -p data/cache && curl -L -o data/cache/ercot_chronos.parquet \
  "https://huggingface.co/datasets/autogluon/chronos_datasets/resolve/refs%2Fconvert%2Fparquet/ercot/train/0000.parquet"
.venv/Scripts/python -m src.run_forecast_eval --source parquet     # ~70 s on CPU (gitignored local cache, read-only)
.venv/Scripts/python -m pytest -q
```

---

## 11. Improvement study (pre-registered, leakage-safe)

Script: `python -m src.run_forecast_improve`. Results: `outputs/forecasting/improvement_study.json`, `improvement_decisions.csv`, `improvement_equal_spend_test.csv`, `improvement_tuning_grid.csv`, and figures `context_selection.png`, `reliability_test_before_after.png`, `equal_spend_test_ref_vs_new.png`. §1–§10 remain the validated reference.

### 11.1 Protocol

* **Tuning summers 2015–2018; test summers 2019–2020.** 2021 is never read.
* The decision-rule tuning months are 2016–2018. 2018 uses official 4CP labels. 2016–2017 use the hour of the monthly hourly maximum as a proxy label (it matched the official hour in 9/12 months, §3).
* Every selection criterion was fixed **before** any test number was computed:
  * **forecast variant**: lowest CRPS on afternoon labels 13:00–20:00 of 2015–2018;
  * **recalibration**: kept only if it lowers that CRPS on 2016–2018;
  * **decision rule**: highest simulated net value on 2016–2018, separately for $250 and $1,500/MWh.
* **Recalibration method.** For each forecast group (lead 1–24 or 25–48 × afternoon or not) and each of the 21 levels, add the shift `s_τ = τ-quantile of (y − q_τ)`. Shifts are fitted on **prior summers only**, with an expanding window starting in 2015 (2019 uses 2015–2018; 2020 uses 2015–2019). Quantile crossings are then removed. This corrects the asymmetric, hour-dependent errors of §5; the symmetric CQR in `run_backtest_real.py` cannot.

### 11.2 Verified native Timestral capabilities

Checked in the installed source `timestral/forecaster.py`, `forecast()` signature:

* **Multivariate targets.** `context (B, V, T)`; "the variates of a series are forecast jointly".
* **Covariates.** `past_covariates (B, C, T)`, `known_covariates (B, C, T+H)`, and categorical past/known covariates (target-encoded per series).
* **Other options.** `observation_mask`, `symmetric_averaging=True`, `clip_nonnegative=True`.
* **Context and sizes.** Context up to 32,768 steps; sizes 5M, 28M, 123M, 209M on the HF Hub.

A covariate ablation was also launched: calendar codes (hour, day-of-week) as categorical known covariates, the 8 zones as past covariates with the system total as target, and both. Its results are in §11.9 if it completed before the deadline.

### 11.3 Context length (selection on tuning, test reported once)

| Context | Tuning CRPS, afternoon | Tuning CRPS, all | **Test CRPS, all** | **Test MAE** | Test skill vs J-7 | CPU time, 738 forecasts |
|---|---|---|---|---|---|---|
| 720 h (reference) | 2,054 | 1,452 | 1,600 | 2,205 | 45.2 % | 77 s |
| 1440 h | 2,009 | 1,414 | 1,550 | 2,151 | 46.5 % | 155 s |
| **2880 h (selected)** | **1,964** | **1,374** | **1,524** | **2,115** | **47.4 %** | 500 s* |

\*Measured while another inference job was running; about 0.7 s per 48 h forecast in the worst case. The monotone gain on tuning years carries over to the test years (−4.8 % CRPS, −4.1 % MAE).

### 11.4 Upper-quantile calibration (test 2019–2020)

| Forecast | Afternoon 80 % coverage | Afternoon P(y > q90) (target 0.10) | Afternoon P(y > q95) (target 0.05) | Afternoon P(y < q10) (target 0.10) | All-hours 80 % / 90 % / 98 % | Test CRPS, all |
|---|---|---|---|---|---|---|
| 720 h raw (reference) | 70.9 % | 0.131 | 0.071 | 0.160 | 75.2 / 85.9 / 96.8 % | 1,600 |
| 2880 h raw | 72.2 % | 0.116 | 0.054 | 0.162 | 76.2 / 87.5 / 97.1 % | 1,524 |
| **2880 h + recalibration** | **79.7 %** | **0.099** | **0.055** | **0.104** | **80.6 / 90.8 / 98.0 %** | **1,516** |

On the tuning years the recalibration also lowered afternoon CRPS (2,042 → 2,030), so it was kept under the pre-registered rule.

### 11.5 Exceedance probability quality (proper scores, test hours)

Event: realized load > decision threshold M. Lower is better.

| Lead | Brier, reference | Brier, new | Climatology | Log-loss, reference | Log-loss, new |
|---|---|---|---|---|---|
| intraday | 0.01234 | **0.01140** (−7.6 %) | 0.01331 | 0.0485 | **0.0401** (−17 %) |
| day-ahead | 0.01872 | **0.01754** (−6.3 %) | 0.01913 | 0.0655 | **0.0581** (−11 %) |

### 11.6 Decisions (rule tuned on 2016–2018, scored on 2019–2020; 18 h/month cap, ≤ 2 h/day)

| Cost | Lead | Policy | Test hits | Hours | Net (simulated) |
|---|---|---|---|---|---|
| $250/MWh | intraday | reference risk θ = 0.30 (720 h, raw) | 5/8 | 74 | +$2.76 M |
| $250/MWh | intraday | reference q90 | **6/8** | 122 | **+$2.98 M** |
| $250/MWh | intraday | **new: risk θ = 0.40 (2880 h + recal.)** | 5/8 | **64** | +$2.86 M |
| $250/MWh | day-ahead | reference risk θ = 0.30 | 1/8 | 88 | −$0.18 M |
| $250/MWh | day-ahead | reference q90 | **4/8** | 134 | **+$1.46 M** |
| $250/MWh | day-ahead | new: risk θ = 0.40 | 2/8 | 53 | +$0.87 M |
| $1,500/MWh | intraday | reference q50 (best reference) | 3/8 | 36 | −$0.06 M |
| $1,500/MWh | intraday | reference risk θ = 0.30 | 5/8 | 74 | −$0.94 M |
| $1,500/MWh | intraday | **new: risk θ = 0.50** | 4/8 | **41** | **+$0.34 M** |
| $1,500/MWh | day-ahead | all policies | ≤ 4/8 | — | negative |

Re-tuning the reference forecast with the same 2016–2018 protocol picks θ = 0.25 (test: 5/8, 85 h, +$2.65 M). The new forecast therefore gains on its own, not only through a better threshold.

Equal spend on the test months (intraday, risk score, official 4CP covered out of 8; `improvement_equal_spend_test.csv`):

| k h/month | 2 | 3 | 4 | 6 | 8 | 12 | 18 |
|---|---|---|---|---|---|---|---|
| reference | 2 | 2 | 2 | 3 | 5 | 5 | 6 |
| new | 1 | 2 | 3 | 4 | 5 | **7** | **7** |

### 11.7 Conclusions

**Retained, because they are better on tuning and confirmed on test:**

* the 2880 h context;
* prior-years per-level recalibration;
* the risk threshold re-tuned per cost regime (θ = 0.40 at $250/MWh, θ = 0.50 at $1,500/MWh).

**Measured gains on test:**

* CRPS −5.2 %, MAE −4.2 %;
* afternoon 80 % coverage 70.9 % → 79.7 %;
* Brier −7.6 % (intraday);
* same 5/8 hits with 64 h instead of 74 h;
* the **only policy with positive net value at $1,500/MWh**.

**Not established:** the new risk rule does not beat plain q90 in hits or in net value at $250/MWh on 8 test months. q90 remains the most aggressive and most profitable option when curtailment is cheap.

### 11.8 Integration impact

* `src/forecast.py`, `src/contracts.py`, `src/agents.py` and `src/api.py` are unchanged, so Person 3's deployment is unaffected.
* To adopt the improvement live:
  * pass 2,880 h of context to `forecast_hourly_series`;
  * apply the latest shifts (`shifts_by_year_group_level_mw["2020"]` in `improvement_study.json`, groups listed alongside) with `src.forecast_eval.apply_level_shifts`;
  * use θ = 0.40 ($250/MWh) or θ = 0.50 ($1,500/MWh).

### 11.9 Native covariate ablation (720 h context, otherwise identical to the reference)

| Variant | Tuning CRPS, afternoon | Tuning CRPS, all | Test CRPS, all (reported once) | Test MAE | Test 80 % coverage | CPU time, 738 forecasts |
|---|---|---|---|---|---|---|
| none (reference) | 2,054 | 1,452 | 1,600 | 2,205 | 75.2 % | 77 s |
| calendar: hour-of-day and day-of-week as `categorical_known_covariates` | 2,084 | 1,478 | 1,617 | 2,228 | 74.0 % | 752 s |

The calendar covariates are **rejected**: they are worse on the tuning years and confirmed worse on test, and inference is about 10× slower. A plausible reason is that 720–2,880 h of hourly context already exposes the daily and weekly cycles to the model, so the codes add no information. The selected forecast (2880 h + recalibration) is unchanged.

**Zone covariates (8 zones as `past_covariates`, system total as target) and zones + calendar: not completed.** The zones run had not finished after more than 18 minutes of CPU time and was stopped at 15:18 to protect the submission deadline. No result is claimed for it. True multivariate forecasting of the 8 zones as joint target variates was not used: it returns per-zone marginal quantiles, and summing them would violate the "never sum zonal q90s" rule. Only the system total is forecast.

### 11.10 Person 3 hand-off for the improved forecast

```python
from src.timestral_engine import forecast_hourly_series
from src.risk import recalibrate_points, assess_exceedance_risk

fc = forecast_hourly_series(history_mw[-2880:], forecast_origin=as_of, horizon=48,
                            run_id=run_id, langfuse_trace_id=trace_id)   # needs >= 2,880 h of ERCOT_SYSTEM
points = recalibrate_points(fc.points)      # shifts read from outputs/forecasting/improvement_study.json
risk = assess_exceedance_risk(points, threshold_mw=max(mtd_max_mw, prior_5y_median_month_max_mw)).to_dict()
# Decision rule selected on 2016-2018: curtail hours with p_exceed > 0.40 ($250/MWh) or > 0.50 ($1,500/MWh),
# at most 2 h/day, within the monthly hour cap. Plain q90 > threshold catches more peaks (6/8) but costs more hours.
```

If fewer than 2,880 h of history are available, pass what exists (minimum 720 h). The validated reference is then the 720 h configuration with θ = 0.30, without `recalibrate_points` (the shifts were fitted on 2,880 h forecasts).
