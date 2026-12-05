# Forecasting, Explained Simply

*A beginner-friendly companion to [FORECASTING_REPORT.md](FORECASTING_REPORT.md). The numbers are the same; this page explains what they mean.*

---

## 1. The problem in one paragraph

Texas' grid operator (ERCOT) bills large electricity users for transmission based on **four moments per year**: the single busiest 15-minute interval of June, July, August and September. This is called **4CP** (four coincident peaks). If an AI data center draws less power during those four intervals, its transmission bill for the whole following year drops. The difficulty is that nobody knows in advance which interval will be the peak; it is only fixed after the month ends. Our job (Slice S2) is to **forecast the grid load 48 hours ahead with uncertainty** and to turn that forecast into a **probability that a given hour will become the month's peak**. The decision agents (Person 3) then decide whether to pause flexible GPU jobs.

---

## 2. What Timestral does

**Timestral-209M** is Mistral's time-series foundation model (209 million parameters). It has learned general patterns of time series (daily cycles, weekly cycles, trends), so it can forecast a series it has never seen. This is called **zero-shot**: no training on our data.

We give it the last **720 hours** (30 days) of total Texas load. It returns, for each of the next **48 hours**, a full range of possible values instead of a single number. It runs on a normal laptop CPU: 369 forecasts took 37 seconds.

How we call it (the official API, verified in Mistral's GitHub repository):

```python
forecaster = TimestralForecaster.from_pretrained("mistralai/Timestral-209M")
fc = forecaster.forecast(context, prediction_length=48)
fc.quantiles   # shape (..., 48 hours, 21 quantiles)
```

We forecast the **Texas total** directly: the sum of the 8 weather zones, computed first. We never add up 8 separate zone forecasts. The 90th percentile of a sum is not the sum of the 90th percentiles, and doing that would overstate the risk.

---

## 3. What the 21 quantiles mean

A **quantile** q(τ) is a value that the real load will stay below with probability τ.

* **q50 (median):** 50 % chance of being below, 50 % above. It is the "middle" forecast.
* **q90:** 90 % chance below, 10 % above. It is a pessimistic, "hot afternoon" scenario.
* **q10:** the optimistic, low scenario.
* **q01 … q99:** the extreme ends.

Timestral gives 21 of them: 1 %, 5 %, 10 %, 15 %, …, 90 %, 95 %, 99 %. Together they describe a **probability distribution** for each hour, drawn as a fan of shaded bands in our charts (`outputs/forecasting/figures/fan_chart_*.png`).

**Why it matters.** A median-only system reports "tomorrow ≈ 73 GW, below the monthly record, all green". If q90 is 75 GW, there is a real chance (about 15–30 %) of setting a new record, which is exactly the hour that matters for 4CP. Relying on the median alone is the "200 OK but wrong" failure from the hackathon slides.

---

## 4. What ERCOT 4CP means, and the hourly vs 15-minute issue

* **4CP** = the 4 intervals of highest total ERCOT load, one per summer month.
* The official intervals last **15 minutes** (for example, the one ending 14:30 on 1 Sep 2020).
* Our data is **hourly** (average load over each hour). So we can only say "the peak is in the 14:00–15:00 hour", not which quarter-hour.
* We checked how good the hourly proxy is. In 9 of 12 months (2018–2020) the official interval sits in the hour with the highest hourly load. In the other 3 it sits in the second-highest hour.
* We also checked the clock convention of the data: labels are **Texas local time, hour-ending** (label 17:00 = 16:00–17:00). An independent EIA dataset matches within 135 MW at that convention, and is off by more than 2,000 MW if shifted by one hour.

---

## 5. How exceedance risk is calculated

**Goal:** P(load at hour h > M), where M is the highest load already seen this month (with a safety floor, see below).

1. Take the 21 quantile values for hour h. Example: q80 = 72,000 MW and q90 = 73,000 MW.
2. Draw straight lines between them. This gives the cumulative probability F(x) for any load x. If M = 72,500 MW, it sits halfway between q80 and q90, so F(M) = 0.85.
3. The exceedance probability is 1 − F(M) = **0.15** (15 %).
4. Beyond q99 or below q01, we extend the last line segment and cap the result between 0 and 1.

**The threshold M.** On 1 June at 6 am, the "monthly max so far" is just a cool night, so every hour would look like a record. To avoid this we use M = max(record so far this month, typical maximum of this month over the previous 5 years). Both values are known at decision time, so no future information is used.

**One hour vs "at some point in the next 48 hours".** These are different questions:

* The **hourly** probability p_h answers "will *this* hour break the record?"
* The **window** probability answers "will *any* hour of the next 48 break it?" It is always at least the largest p_h.

Timestral gives each hour's distribution separately, not how hours move together, so we report a **range** for the window probability:

* **lower bound** = the largest hourly p_h (if all hours move perfectly together);
* **upper bound** = 1 − (1 − p_1)(1 − p_2)…, which is valid because a hot day pushes all afternoon hours up together;
* a looser, assumption-free bound = sum of the p_h, capped at 1.

---

## 6. How backtesting works

**Backtesting** = pretending we are in the past and checking what our system would have done, using only data available at that moment.

* We replay **every summer day of 2018, 2019 and 2020** (369 days). Each day at 6:00 Texas time, we give Timestral only the 30 days before, and ask for the next 48 hours.
* We then compare with what really happened.
* **No peeking into the future (no data leakage):** the context ends exactly at 6:00. The monthly threshold only uses data up to 6:00 and earlier years. The J-7 baseline uses data at least 5 days old.
* **2021 is never used.** It is kept aside, because the judges may hold out recent data.
* **Fair tuning:** our risk rule has one adjustable knob (the probability level that triggers a curtailment). We set it on **2018 only**, then test on **2019–2020**, which the knob never saw. Results on 2019–2020 are "out of sample", i.e. honest.
* We test two warning times: **intraday** (decide at 6 am for the same afternoon, about 11 h ahead) and **day-ahead** (decide the day before, about 35 h ahead).

---

## 7. What each metric means

| Metric | Plain meaning | Our result (2018–2020) |
|---|---|---|
| **MAE** | Average size of the error of the median, in MW | 2,199 MW (about 4.4 % of load) vs 4,084 MW for J-7 |
| **RMSE** | Like MAE but punishes big misses more | 3,153 MW vs 5,193 MW |
| **Skill vs J-7** | How much smaller our error is than the simple baseline | **46 % better** (58 % on the next 24 h, 34 % on hours 25–48) |
| **Pinball loss** | Error score for one quantile: missing on the "wrong side" costs more | q50: 1,099 · q90: 422 |
| **CRPS** | One number that scores the whole fan of quantiles; lower is better | 1,594 MW vs 4,084 MW for J-7 |
| **Coverage** | How often the real value lands inside a band | 80 % band: 74.4 % (a bit too narrow) |
| **Calibration / reliability** | Does "90 %" really mean 90 %? | Upper tail good overall (q90 → 89.6 %), but at afternoon hours reality exceeds q90 13 % of the time instead of 10 % |
| **Peak detection rate** | Share of official 4CP intervals our curtailment covered | Out of sample: q90 6/8, risk rule 5/8, median 3/8, J-7 0/8 |
| **Missed peaks** | Official peaks we did not cover | Risk rule: 3 of 8 |
| **False positives** | Curtailed hours that were not the peak | Risk rule: 74 hours curtailed for 5 hits → 69 false-alarm hours |
| **Warning lead time** | How long before the peak we first raised the flag | 5 of 12 peaks ~33–35 h ahead, 5 of 12 only ~11 h ahead, 2 never |

**The J-7 baseline** = "tomorrow at 5 pm will look like last week at 5 pm". It is the simple rule any analyst would try first. Beating it clearly shows the model adds value.

**"Equal budget"** means every rule gets the same allowance: at most 18 curtailment hours per month, at most 2 per day, decided in time order without seeing the future. We also run an "equal spend" check, where every rule spends exactly the same number of hours. In that check the median, q90 and probability scores rank hours almost identically. **The advantage of using uncertainty comes from deciding *when* to act, not from ranking hours better.**

---

## 8. How potential financial savings are calculated (simulated)

* Each covered peak saves: 40 MW of flexible GPUs × ($70,000 per MW per year ÷ 4 peaks) = **$700,000**.
* Each curtailed hour costs: 40 MW × cost per MWh. We use **$250/MWh** (team default) and also test **$1,500/MWh**.
* **Net = savings − costs.**

Out of sample (2019–2020), intraday, at $250/MWh: risk rule **+$2.76 M**, q90 +$2.98 M, median +$1.74 M, J-7 −$0.22 M. At $1,500/MWh, every rule loses money except the median (about −$0.06 M), because there are too many false-alarm hours.

These are **simulations**. The tariff and the cost per MWh are assumptions, not verified utility rates, and Texas may move from 4CP to a 12CP rule (PUCT Project 58000). The measured part is the forecast quality and which peaks were covered; the dollars depend on the assumptions.

---

## 9. How my component talks to the team

```
Person 1 (ClickHouse) --ercot table--> S2: sum 8 zones -> Timestral 48h x 21 quantiles
                                           -> risk.py: p_exceed per hour + window range
                                           -> forecasts table (ClickHouse) + Langfuse span/scores
Person 3 (Mistral Large 4 + Critic) <-- RiskAssessment JSON (top risk hours, p_exceed, q10/q50/q90, caveats)
Person 4 (UI) <-- outputs/forecasting/*.csv and figures/*.png
```

* **Person 3** calls `assess_exceedance_risk(points, threshold)` and receives a JSON. Example: `outputs/forecasting/example_risk_assessment.json`. Suggested rule from the backtest: act when `p_exceed > 0.30`, at most 2 h per day, within the monthly cap.
* **Person 4** displays the fan chart, the scoreboard, the equal-spend curve and the honest misses.
* **Person 1** only has to provide ClickHouse credentials; the switch is `--source clickhouse`.

---

## 10. Likely judge questions and suggested answers

**"Do the forecasts really come from Timestral?"**
Yes: `mistralai/Timestral-209M`, official `TimestralForecaster` API, 21 quantiles checked at runtime. The run is reproducible with one command, and two independent runs by two teammates give the same accuracy (MAE 2,199 vs 2,204 MW).

**"Is Timestral called from SQL?"**
Be honest. ClickHouse Cloud has no native Timestral function. ClickHouse does the aggregation and the evaluation in SQL, Timestral runs in Python, and every forecast is written back to ClickHouse. *(Update this answer if the shared cluster exposes a Timestral UDF.)*

**"How do you know you didn't cheat with future data?"**
Each forecast only sees the 30 days before 6 am. The threshold uses only past data. 2021 is never touched. Our single tuned knob was set on 2018 and tested on 2019–2020.

**"Why not just use the median?"**
Out of sample, the median covered 3 of 8 peaks, against 6 of 8 for q90 and 5 of 8 for the probability rule. Peaks live in the upper tail.

**"Is your probability rule better than simply using q90?"**
Not proven. With only 8 test months, 6/8 vs 5/8 is noise. Both clearly beat the median and J-7. The probability rule spends fewer hours (74 vs 122), so it is cheaper when curtailment is expensive.

**"Can you predict the exact 15-minute interval?"**
No. Our data is hourly, so we identify the hour that contains the interval. In 9 of 12 months that hour is the month's hourly maximum; in the other 3 it is the second highest.

**"Show me a failure."**
1 Sep 2020: Timestral over-forecast by about 10 GW (it still "remembered" the August heat wave). The flag fired, but for the wrong reason. 30 Jul 2019: a real miss; the forecast stayed below the month's record.

**"Are the savings real?"**
They are simulated with stated assumptions ($70k/MW·yr, 40 MW, $250/MWh). At $1,500/MWh the result turns negative. We present the formula and the sensitivity, not a promise.

**"How confident are the probabilities?"**
They are reasonably calibrated overall. At afternoon peak hours they are a bit optimistic: reality exceeds q90 13 % of the time instead of 10 %. The next step would be a calibration correction fitted on past years.

**"Why 48 hours?"**
To give operators time to checkpoint GPU jobs. Measured honestly, the strong warning comes about 11 h ahead; the 33–35 h warning works for about half the peaks.

---

## 11. What we improved after the first version (and how we stayed honest)

**Rule of the game.** We tuned everything on the summers **2015–2018** and then looked **once** at 2019–2020. We never chose a setting because it looked good on 2019–2020. 2021 was never touched.

1. **Longer memory.** Giving Timestral 120 days of history instead of 30 lowered the error on every test year. MAE fell from 2,205 to 2,115 MW, and the overall score (CRPS) by about 5 %.
2. **Honest ranges.** The 80 % band used to contain reality only 71 % of the time in the afternoon. We measured, on *past* summers only, how far reality usually lands from each quantile, at each time of day, and shifted the quantiles by that amount. Afternoon coverage on the test years is now 79.7 % (target 80 %). Reality now exceeds q90 9.9 % of the time (target 10 %).
3. **Better probabilities.** The Brier score, a standard way to grade probability forecasts, improved by about 8 % on test hours.
4. **Smarter trigger.** With the new forecast, the rule "curtail when the probability > 40 %" covered the same 5 of 8 peaks with 64 hours instead of 74. If curtailment is expensive ($1,500/MWh), the rule "probability > 50 %" is the **only one that still makes money** (+$0.34 M simulated).
5. **What did not improve.** The simple "q90 above the record" rule still covers the most peaks (6/8) and makes the most money when curtailment is cheap. We say so.

**Timestral options we checked in its source code:** several variables forecast together, extra input signals known in the past or in the future (for example hour of day), longer memory (up to 32,768 hours) and four model sizes. We also launched a test of calendar signals and of the 8 zones as extra inputs (report §11.9).

**New judge question — "Did you tune on the test set?"**
No. All choices were made on 2015–2018 with rules written before testing; 2019–2020 was scored once, and we report the cases where we did not win.
