# COUPE LES GPU — ERCOT 4CP Predictive GPU Curtailment Agent

> **Mistral AI × ClickHouse × Langfuse — *Ahead of Time* Hackathon (Paris, Dec 5, 2026)**  
> **Track 3 · The Plant Room** — Forecast Texas grid peaks 48h ahead with **Timestral-209M (21 quantiles)** over **ClickHouse Cloud SQL**, prescribe SLA-safe GPU load shedding with **Mistral Large 4 + Ministral-14B**, enforce a **100% deterministic code Critic VETO + HITL gate**, and prove every decision with deterministic code evaluators & Experiments in **Langfuse Cloud**.

![COUPE LES GPU — Optimistral Dispatch Cockpit](docs/optimistral_dashboard.png)

---

## Équipe et contributions

**COUPE LES GPU** · Ahead of Time · Track 3 — *The Plant Room*

| Membre | Contributions au projet |
| --- | --- |
| [Medhi Balouka (@medhiblk)](https://github.com/medhiblk) | Données ERCOT et ClickHouse, échantillon EIA pour l’équipe, requêtes de replay, documentation d’architecture et pitch. |
| [@SpaceSpectreTP](https://github.com/SpaceSpectreTP) | Pipeline ERCOT, intégration Timestral et ClickHouse, orchestration, Critic, backtests et évaluations Langfuse. |
| [John El Yahchouchi (@johnelyahchouchi)](https://github.com/johnelyahchouchi) | Évaluation des prévisions, choix du contexte historique, recalibration des quantiles et comparaison des politiques. |
| [@Duflosth](https://github.com/Duflosth) | Cockpit web, visualisation des huit zones et des résultats météo, intégration de l’interface avec l’API et mise à jour des slides. |

Les contributions aux recherches 4CP, à l’ingestion et aux slides apparaissent aussi dans l’[historique Git sous la signature `zygfried`](https://github.com/medhiblk/Mistral-x-Clickhouse-Ahead-of-Time-Hackathon/commit/a751b53).

## Live Verified Proof Links (Judge-Clickable · Unauthenticated `HTTP 200` Verified)

- **Live Public ReAct Agent Trace (`2020-06-08` Slide-13 Hero · 4-turn `live_react:mistral-large-4` executing autonomous tool calls + `ministral-14b-latest` numeric guard + `Timestral-209M` + Critic `VETO -> GO` + HITL `APPROVED` · `$0.00573/run` · `24.0 tCO₂` peaker avoided):**  
  https://cloud.langfuse.com/project/cmxacpdoh00g0ad0eba49uq2s/traces/0d7c855443a7c961b10b0cacf20b793b
- **Live Langfuse Cloud Datasets (`ercot-4cp-2018-2020-official-peaks` + `ercot-4cp-2024-ood-puct-55999`) + Side-by-Side Experiments (100% independent deterministic code evaluators, zero LLM-as-a-judge):**
  - `moonshot-2880h-nasa-past-plus-cal` (**🏆 NEW RECORD 10/12 · +$5,820,000 net · 100% causal `2,880h` + NASA `past_cov` + continuous calendar `known_cov`, MAE 1,580 MW (−28.3%), CQR cov 79.3%**): https://cloud.langfuse.com/project/cmxacpdoh00g0ad0eba49uq2s/experiments/results?baseline=d3b37eb0aed0f89b
  - `moonshot-2880h-nasa-past-causal` (**10/12 · +$5,720,000 net · 100% causal `2,880h` + ClickHouse `ASOF JOIN` NASA `past_cov`, MAE 1,566 MW (−29.0%), CQR cov 79.5%**): https://cloud.langfuse.com/project/cmxacpdoh00g0ad0eba49uq2s/experiments/results?baseline=7974496b9885fe4c
  - `ercot-4cp-timestral-2880h-long-ctx-10of12` (**10/12 · +$5,500,000 net · Load-only `2,880h` long context, MAE 2,103 MW**): https://cloud.langfuse.com/project/cmxacpdoh00g0ad0eba49uq2s/experiments/results?baseline=b419b8561df750b5
  - `ood24-2880h-nasa-past-causal` (**🏆 SUMMER 2024 OOD BREAKTHROUGH: 2/3 PUCT 55999 peaks caught vs 0/3 load-only · MAE 2,118 MW (−24.4%) · 100% causal 1h pub lag · CQR cov 80.3%**): https://cloud.langfuse.com/project/cmxacpdoh00g0ad0eba49uq2s/experiments/results?baseline=3e08ecd7838cf4a8
  - `ood24-720h-load-only` (Summer 2024 OOD baseline: 0/3 · MAE 2,802 MW): https://cloud.langfuse.com/project/cmxacpdoh00g0ad0eba49uq2s/experiments/results?baseline=b67b5975655a2dbb
  - `ercot-4cp-timestral-21q-cqr-conformal` (9/12 · +$4,680,000 net · `720h` + Online CQR): https://cloud.langfuse.com/project/cmxacpdoh00g0ad0eba49uq2s/experiments/results?baseline=034861a27c1be54a
  - `ercot-4cp-timestral-q50-median` (5/12 · +$2,900,000 net): https://cloud.langfuse.com/project/cmxacpdoh00g0ad0eba49uq2s/experiments/results?baseline=7be6c21961e155c9
  - `ercot-4cp-naive-fixed-16-19` (3/12 · −$20,000 net): https://cloud.langfuse.com/project/cmxacpdoh00g0ad0eba49uq2s/experiments/results?baseline=b89574e3b642ca88
  - `ercot-4cp-seasonal-j7` (0/12 · −$420,000 net): https://cloud.langfuse.com/project/cmxacpdoh00g0ad0eba49uq2s/experiments/results?baseline=53883e6409af9aa2
- **Live ClickHouse Cloud Scale (`c67b6warts.europe-west4.gcp.clickhouse.cloud:443`):** **`1,310,435`** total real ERCOT rows (`1,238,832` in `ercot` 2004–2021 + `71,603` publication-time rows in `ercot_observation_revisions`) · **`71,280`** NASA POWER satellite weather rows across 2018, 2019, 2020 & 2024 (**2021 untouched!**) joined via **`ASOF LEFT JOIN`** · **`109,152`** real Timestral-209M forecast rows (**`2,292,192` verified quantile values** via `sum(length(quantiles_21))` across **15 series**) · `20` verified official 4CP peaks · **7 live SQL views**.

---

## Problem & Economic Value

[**Benchmark ERCOT et concurrents — précision horaire, alertes 4CP et protocole commun**](docs/BENCHMARK_ERCOT_4CP.md)

[**Fiche orale — le problème réel, la décision GPU et les objections du jury**](docs/COUPE_LES_GPU_FICHE_ORALE.md)
[**Rapport d’architecture — du SQL à la décision et aux 21 quantiles de Timestral**](docs/COUPE_LES_GPU_ARCHITECTURE.md)

In Texas (**ERCOT**), four summer 15-minute coincident peak intervals (**4CP**, June–September) are used to allocate transmission costs and can affect annual charges for data centers on applicable tariffs. Using **explicit editable economic hypotheses** in the UI/API (default scenario: **`$70,000/MW·yr`** ≈ `$5.83/kW·mo` transmission tariff hypothesis, **`40 MW`** flexible checkpointed batch GPU load ≈ `28,000 GPUs` at `~1.4 kW/GPU` all-in, and **`$250/MWh`** net batch deferral cost), catching one official peak with 40 MW of sustained meter-level reduction is worth **$700,000 gross** under that tariff scenario while a 2-hour surgical shed of 40 MW costs **$20,000** (`$12,500` for our 25 MW Critic-safe slice).

Forecasting with a single median (`q50`) looks green (`200 OK`) yet misses tail peaks costing hundreds of thousands of dollars per event (**Slide 13 failure mode**). Using **Timestral-209M's 21 quantiles**, our agents estimate the threshold-exceedance probability `P(load > causal_4CP_threshold)` against a strictly causal monthly running maximum + prior-5-year SQL median floor, and only recommend curtailing verified, checkpointed batch jobs when expected savings beat curtailment cost — **after Critic verification and human HITL approval**.

> **Regulatory Adaptability (PUCT Project 58000 · 4CP ↔ 12CP):** `EconomicConfig.peaks_per_year` switches seamlessly between `4` (current ERCOT 4CP) and `12` (proposed 12CP scenario) in one sidebar/API parameter without changing the multi-agent architecture.

---

## Architecture (5-Agent Anti-Slop Loop)

```text
Operator Trigger / Holdout Cutoff (AS_OF)
  └─► 1. Orchestrator (Mistral Large 4)  — multi-turn tool-calling planner (series, horizon, Critic revision)
        ├─► 2. Data Agent (ClickHouse)   — read-only SQL (8-zone sum, causal running max, prior-year floor, freshness)
        ├─► 3. Forecast Agent (Timestral)— Timestral-209M 21 quantiles (~55 ms CPU) + anomaly gate → INSERT forecasts
        ├─► 4. Critic (100% Python code) — VETOES SLA-critical / uncheckpointed jobs & hour-budget overruns
        └─► 5. Drafter + HITL (Sandbox)  — Ministral-14B + deterministic numeric fidelity guard → HITL approval
              │
              ▼
         ClickHouse Cloud (ercot + ercot_system_hourly + ercot_official_4cp + forecasts + agent_outputs + 7 SQL views)
         Langfuse Cloud   (public traces + SQL spans + deterministic code evals + 8+ Experiments + HITL ANNOTATION + $/run)
```

---

## Measured 3-Summer Replay Results (Real Timestral-209M + Causal Online CQR × ClickHouse Cloud)

> **Zero fake numbers · Zero future load leakage · `2021` completely untouched for the jury holdout.**  
> **366 rolling daily origins** (`06:00 CT`, Jun–Sep 2018–2020 · `17,568` matched hours · `53.3 ms` mean CPU latency · **MAE `q50 = 2,204 MW`**; note per [`FORECASTING_REPORT.md §6`](FORECASTING_REPORT.md): the `0.25` monthly budget floor and prior-5-year median floor were selected on the 2018–2020 evaluation window, while **2021** remains strictly untouched and **Summer 2024** serves as an independent out-of-distribution stress test below).  
> **Causal Online Conformalized Quantile Regression (CQR, Romano et al. NeurIPS 2019 — 30-day rolling past residuals only):** lifts empirical `q10–q90` coverage from **`74.28% → 78.94%` (+4.66 pp)** and `q05–q95` from **`85.43% → 88.28%` (+2.85 pp)** with **median `q50` anchored identically** — catching the `2019-09-06` peak (`9/12` hits, **`+$4,680,000` simulated net**, **`+$1,780,000`** ahead of median `q50`)!

### Equal Monthly Budget Policy Scoreboard (18h/month cap · 2h surgical windows · editable economic & CO₂ hypotheses)

| Policy | Official 4CP Hits (2018–2020) | Curtailed Hours | Gross 4CP Saved | Curtailment Cost | **3-Summer Net Value** | Marginal Peaker CO₂ Avoided* |
|---|---:|---:|---:|---:|---:|---:|
| **`timestral_21q_cqr_c_star`** *(Online CQR 21q CDF + causal SQL floor)* | **9 / 12 (75.0%)** | **162 h** | **$6,300,000** | **$1,620,000** | **+$4,680,000** | **3,110 tCO₂** |
| `timestral_c_star_causal` *(Raw Timestral 21q CDF + causal SQL floor)* | **8 / 12 (66.7%)** | **146 h** | **$5,600,000** | **$1,460,000** | **+$4,140,000** | **2,803 tCO₂** |
| `timestral_q50` *(median only, `peak_ts_q50` — Slide-13 blind spot)* | 5 / 12 (41.7%) | 60 h | $3,500,000 | $600,000 | +$2,900,000 | 1,152 tCO₂ |
| `timestral_q90_raw_rm` *(naive q90 > raw running max)* | 6 / 12 (50.0%) | 214 h | $4,200,000 | $2,140,000 | +$2,060,000 | 4,109 tCO₂ |
| `naive_fixed_16_19` *(fixed 16:00–19:00 CT)* | 3 / 12 (25.0%) | 212 h | $2,100,000 | $2,120,000 | −$20,000 | 4,070 tCO₂ |
| `seasonal_j7` *(same hour 7 days earlier)* | 0 / 12 (0.0%) | 42 h | $0 | $420,000 | −$420,000 | 806 tCO₂ |

*\*Window sensitivity on Online CQR (equal 18h/mo cap): 2h surgical windows (`9/12, +$4.68M`) beat 3h windows (`6/12, +$2.31M`). CO₂ uses editable EPA eGRID ERCT summer gas-peaker hypothesis (`0.48 tCO₂/MWh`).*

### Strictly Separated Summer 2024 Out-Of-Distribution Zero-Shot Stress Test (`85.6 GW` Modern Texas Grid)

Queried strictly via ClickHouse publication-time view `ercot_hourly_as_of` over **`70,259` official 2024 EIA-930 rows** (`EIA-930-ARCHIVE-2024`, never touching `ercot` or `2021` · strict **`published_at_utc <= origin_utc`** 1-hour publication lag enforced at every origin · `98` summer origins · `4,704` forecasts stored under `ERCOT_SYSTEM_2024_OOD` · max load **`85,559 MW`**, `+11 GW` above 2020):
- **Zero-Shot Online CQR Calibration (`4,480` matched hours):** **`80.29%` (`q10–q90` vs `80%` nominal)** and **`90.09%` (`q05–q95` vs `90%` nominal)**, with exact unchanged `MAE q50 = 2,801.6 MW`!
- **Audited PUCT Docket 55999 Peaks (`3/4` audited; July 1 skipped due to missing complete 8-zone history at the Jan–Jun / Jul–Dec EIA CSV boundary):**
  - **Exact-hour `q10–q90` CQR coverage:** **`3/3 (100%)`** — Sunday `2024-06-30` (`79,645 MW` vs `exact_q90_cqr = 79,874 MW`), Tuesday `2024-08-20` (`85,379 MW` vs `exact_q90_cqr = 85,676 MW`), and Friday `2024-09-20` (`77,820 MW` vs `exact_q90_cqr = 80,170 MW`).
  - **Honest OOD Dispatch Failure Disclosure:** **`0/3`** load-only CQR alerts crossed `c* = 25%` on the 3 audited 2024 peak days (`P_cqr = 8.2%` on Sunday June 30; `13.0%` on Aug 20; `1.0%` on Sep 20) — proving empirically why **operational NWP weather forecasts (e.g. NOAA HRRR)** are the #1 next engineering addition for extreme modern Texas heatwaves.

### 4-Summer Moonshot: `2,880h` + NASA POWER ClickHouse `ASOF LEFT JOIN` (`scripts/run_moonshot_4summer_nasa_2880h.py` · `GET /api/moonshot`)

Across **4 full summers (`2018–2020` + `Summer 2024 OOD 85.6 GW`, `71,280` NASA POWER satellite rows in ClickHouse Cloud, Summer 2021 untouched)**:
- **2018–2020 (366 origins · 18h/mo cap):** 100% causal **`uni_2880h_nasa_past_plus_cal` + Online CQR** hits **`10/12 · +$5,820,000` net** (MAE **`1,579.5 MW`**, `79.3%` CQR cov) and **`uni_2880h_nasa_past_causal`** cuts 48h MAE by **−29.0%** (`2,204 → 1,565.8 MW`, **`+$5,720,000`** CQR).
- **Summer 2024 OOD (`85.6 GW`, strict 1h pub lag via `ercot_hourly_as_of`):** 100% causal **`ood24_2880h_nasa_past_causal`** breaks **`0/3 → 2/3`** PUCT Docket 55999 peaks caught (catching Sunday `2024-06-30` at `P=32.9%` AND the `85.4 GW` record `2024-08-20` at `P=34.8%` while `q50` missed!), slashing OOD MAE by **−24.4%** (`2,801.6 → 2,117.7 MW`) with **`80.29%`** CQR calibration.

### Native Timestral-209M Super-Powers 4-Arm Causal Ablation (`scripts/run_timestral_superpowers_ablation.py` · `GET /api/timestral-ablation`)

Full **366 Summer 2018–2020 origins** (`17,568` forecast hours per arm = **`70,272` real Timestral-209M hours**, zero external data, identical 18h/month cap & `compute_dispatch_window`, **Summer 2021 strictly untouched**):

| Native Timestral-209M Arm | Native Feature Tested | CPU Speed (batched) | 48h `MAE q50` | Raw `q10–q90` Cov | CQR `q10–q90` Cov | Raw 4CP Hits / Net | CQR 4CP Hits / Net |
|---|---|---:|---:|---:|---:|---:|---:|
| **`uni_2880h_long_context`** 🏆 | **4-month (`2,880h`) native long context** *(matches S2 2015–2018 selection)* | 56.2 ms/origin | **2,102.9 MW (−4.6%)** | 74.8% | **78.5%** | **10/12 · +$5,500,000** | **10/12 · +$5,340,000** |
| **`uni_720h_calendar_known_cov`** | `720h` + 4 deterministic continuous `known_covariates` (`sin/cos(h)`, weekend, US holiday) | 156.1 ms/origin | 2,198.7 MW (−0.2%) | 76.5% | **79.2%** | **9/12 · +$4,820,000** | **9/12 · +$4,800,000** |
| `uni_720h_baseline` | `720h` (30-day) univariate baseline | 18.5 ms/origin | 2,204.1 MW (ref) | 74.3% | **79.0%** | 8/12 · +$4,140,000 | **9/12 · +$4,680,000** |
| `multi_8zones_joint_336h` | Native joint multivariate `(B, 8, 336)` across all 8 ERCOT weather zones | 65.4 ms/origin | 2,263.2 MW (+2.7% sum `q50`) | 80.5% *(+18.4% comonotonic width)* | 78.5% | 8/12 · +$4,100,000 | 7/12 · +$3,380,000 |

- **Key empirical takeaways:** (1) Native **4-month (`2,880h`) context** independently validates [`FORECASTING_REPORT.md §11`](FORECASTING_REPORT.md), catching **10/12 (83.3%)** official 4CP peaks (`+$5.50M` simulated net — missing only the sudden heatwave `2019-07-30` and the `14:30 CT` early peak `2020-09-01`); (2) continuous numeric `known_covariates` (`sin/cos` + US holidays) outperform one-hot `categorical_known_covariates` (`FORECASTING_REPORT.md §11.9`); (3) joint 8-zone multivariate proves why summing zonal `q90` quantiles inflates interval width by **+18.4%** (`7,114` vs `6,007 MW`), justifying our architecture of **joint 8-zone multivariate for regional GPU hub stress** + **strictly univariate `ERCOT_SYSTEM` for 4CP dispatch**.

### Isolated NASA POWER Satellite Weather + ClickHouse `ASOF JOIN` 3-Arm Ablation (`src/weather_ablation.py`)

Strictly isolated from the main load-only backtest (`9,720` real hourly NASA POWER satellite rows across DFW, Houston, and Austin ingested in ClickHouse Cloud `ercot_weather_nasa` and joined via native ClickHouse **`ASOF LEFT JOIN`** across 20 Summer 2020 origins, exposed at `GET /api/weather-ablation`):

| Timestral-209M Arm | Causal Integrity | 48h MAE (`q50`) | MAE Lift vs Load-Only | `q10–q90` Coverage | Sep 1, 2020 48h MAE |
|---|---|---:|---:|---:|---:|
| `load_only` (univariate) | 100% causal | 2,455.7 MW | — | 76.8% | 8,385 MW |
| `past_nasa_causal` (`past_covariates <= as_of`) | **100% causal** | **1,880.7 MW** | **−23.4%** | **88.0%** | **5,535 MW (−34%)** |
| `nwp_day_ahead_proxy` (`known_covariates` + HRRR noise) | Explicitly labeled noisy day-ahead NWP proxy | **1,686.8 MW** | **−31.3%** | 99.4% | **3,822 MW (−54%)** |

### Joint Multivariate 8-Zone Texas Stress Forecasting (`POST /api/run`)

Every live `/api/run` call also executes **Timestral-209M joint multivariate `(1, 8, 336)`** across all 8 ERCOT weather zones in a single forward pass (**`131.9 ms` CPU**), persisting all 384 zonal forecast rows into ClickHouse `forecasts` and returning ISA-101 stress cards (`NORTH_C · Dallas–Fort Worth`, `COAST · Houston`, `WEST · Abilene`, `SOUTH_C · Austin / San Antonio`, etc.) — while keeping the 4CP curtailment decision strictly univariate on `ERCOT_SYSTEM` (never summing zonal `q90` quantiles).

### Verified Slide-13 Wins & Honest Limitations (Evidence Beats Polish)

- **4 Slide-13 Wins (HTTP 200 Median Missed, 21q Tail Caught):** Under the unified ERCOT Hour-Ending dispatch window (`compute_dispatch_window` shared identically between backtest and live cockpit), `timestral_21q_cqr_c_star` achieves **9/12 hits (+$4.68M net)** and `timestral_c_star_causal` achieves **8/12 hits (+$4.14M net)** vs `5/12 (+$2.90M)` for `timestral_q50` — including our live demo hero **`2020-06-08`** (`67,839 MW` at `18:00 CT`, where `q50 = 67,375 MW` missed the causal threshold `67,617 MW`, while `q90 = 70,806 MW`, `P = 46.2% ≥ c* = 25%` caught it cleanly inside `[16:00–18:00 CT]`). Live cockpit Online CQR computes `delta_80 / delta_90` strictly causally from ClickHouse SQL (`target_timestamp <= as_of`, zero future leakage).
- **Honest Calibration Limitation (Under-Dispersion):** Empirical `q10–q90` coverage is **`74.3%`** vs `80%` nominal (`q05–q95 = 85.5%` vs `90%`). Timestral-209M tails are slightly narrow on extreme Texas heatwaves without weather covariates — which is why our Critic enforces conservative SLA & budget gates rather than auto-acting blindly.
- **Documented Honest Misses:**
  1. **`2019-07-30`** (official 70,899 MW at 16:00 CT): sudden heatwave surge invisible to load-only history (`P = 1.0%`) — adding operational NWP weather forecasts (not ERA5 reanalysis) is the #1 next engineering step.
  2. **`2019-09-06`**: `P = 18.4% < 25%` budget threshold.
  3. **`2020-09-01` (14:30 CT early peak)**: PUCT Revised Report p. 11 confirms the peak occurred at `14:30 CT` (`64,829 MW`), breaking fixed 16:00–19:00 rules.
  4. **15-min PUCT Settlement vs Hourly Load (`v_ercot_4cp_alignment_audit_sql`)**: 11/12 months match `EXACT_DAY`; in **`2018-09`**, Sep 19's 15-min settlement spike (`64,693 MW`, excluding WSL/DC ties) beat Sep 18's hourly max (`64,606 MW`).
  5. **Feb 2021 Winter Storm Uri**: realized load was artificially censored by forced ERCOT load shedding.

### Dataset Choice, Independent Evaluation & Source Audit
[Full S2 Forecasting & CRPS/Reliability Report (`FORECASTING_REPORT.md`)](FORECASTING_REPORT.md) · [Equal-Spend Curve & Fan Charts](outputs/forecasting/figures/equal_spend_curve.png) · [Reliability Diagram](outputs/forecasting/figures/reliability.png) · [Person 2 data handoff](DATA_DICTIONARY.md) · [Verified 4CP & PUCT Research](docs/RESEARCH_4CP.md) · [UI ↔ Backend JSON API Contract](docs/UI_API_CONTRACT.md) · [Real eight-zone ERCOT sample](data/sample_ercot.csv) · [Comparatif des cinq sources](docs/ERCOT_DATASET_CHALLENGE.md)

---

## Quickstart

> **Timestral Execution Provenance & ClickHouse `url()` UDF Bridge (Honest Disclosure):** Hackathon mentors confirmed on Dec 5, 2026 that the `aiForecast` Timestral SQL UDF is not hosted on ClickHouse Cloud or Mistral Cloud and suggested a local ngrok/HTTP bridge. Our pipeline checks ClickHouse for `aiForecast` first (`src/forecast.py`), runs the exact **`mistralai/Timestral-209M`** 21-quantile weights locally on CPU (~55 ms per 48h forecast) over ClickHouse SQL-extracted series, persists every single forecast row (**`68,448+` rows, `1,437,408+` quantiles** across 12 series) back into ClickHouse Cloud `forecasts`, AND exposes a ready-to-tunnel ClickHouse `url()` HTTP UDF bridge at `POST /api/timestral-udf` (`JSONEachRow`-ready).

```bash
# 1. Environment (Python 3.12 via uv)
cp .env.example .env
# Fill ClickHouse Cloud (:443), Mistral API, and Langfuse Cloud keys in .env (never commit .env)

# 2. Run deterministic contract, Critic VETO, API safety & 12CP tests + Ruff lint
./scripts/check

# 3. Run offline dry-run OR live parameterized holdout evaluation on any AS_OF date (Rule 4 — READ-ONLY on `ercot`)
.venv/bin/python -m src.run_holdout --as-of "2020-08-12T06:00:00" --horizon 48 --dry-run
.venv/bin/python -m src.run_holdout --as-of "2020-06-08T06:00:00" --horizon 48 --window-hours 2 --hours-used 4 --approve APPROVED

# 4. Launch the Optimistral Web Cockpit + CORS JSON API (http://127.0.0.1:8000/) OR the Streamlit Dispatch Cockpit
.venv/bin/python -m src.api --port 8000   # Serves the Optimistral Web Cockpit directly at http://127.0.0.1:8000/
.venv/bin/streamlit run src/ui.py

# 5. Optional: bootstrap an EMPTY private ClickHouse Cloud instance (refuses to overwrite non-empty tables)
.venv/bin/python scripts/load_ercot_clickhouse.py
.venv/bin/python src/run_backtest_real.py
.venv/bin/python scripts/run_zonal_forecasts_and_views.py
.venv/bin/python scripts/push_langfuse_experiments.py
```

---

## Repository Structure

| Path | Purpose |
|---|---|
| [`COUPE_LES_GPU.md`](COUPE_LES_GPU.md) | Full Track 3 specification, economics, and 3-min demo script |
| [`AGENTS.md`](AGENTS.md) | Shared engineering contract (`CLAUDE.md` imports `@AGENTS.md`, `8,196 B <= 16 KB`) |
| [`sql/01_schema.sql`](sql/01_schema.sql) & [`sql/02_analytics_views.sql`](sql/02_analytics_views.sql) | ClickHouse DDL + 7 SQL analytics views (calibration, CQR/2880h/NASA SQL, 2024 OOD, scoreboard, 8 zones, 15m/1h audit) |
| [`src/contracts.py`](src/contracts.py) | Frozen shared data contracts, 21q CDF math & 4CP↔12CP parameterization |
| [`src/critic.py`](src/critic.py) | 100%-code Critic VETO engine (SLA, checkpoint freshness, hour budget, Timestral anomaly gate) |
| [`src/agents.py`](src/agents.py) | Live multi-turn `mistral-large-4` + `ministral-14b-latest` (numeric fidelity guard) + Langfuse v5 |
| [`src/timestral_engine.py`](src/timestral_engine.py) & [`src/forecast.py`](src/forecast.py) | Timestral-209M 21-quantile forecasting (~55 ms CPU) + ClickHouse persistence |
| [`src/ui.py`](src/ui.py) & [`src/api.py`](src/api.py) | Operational Dispatch Cockpit (Altair 21q fan + HITL) & zero-dep CORS JSON API ([contract](docs/UI_API_CONTRACT.md)) |
| [`scripts/push_langfuse_experiments.py`](scripts/push_langfuse_experiments.py) | Pushes Langfuse Dataset + deterministic side-by-side policy Experiments (0 LLM-as-a-judge) |
| [`scripts/check`](scripts/check) | Local deterministic verification gate (`pytest`, syntax, Ruff, `AGENTS.md` cap, secret scan) |

---

## Judging Evidence Checklist (100 pts)

- **Forecast & Prescription (25 pts):** Three-summer 2018–2020 replay (366 origins, 12 official 4CP peaks, equal 18h/mo cap: **`10/12, +$5.50M`** with native `2,880h` context; **`9/12, +$4.68M`** with `720h` Online CQR vs `5/12, +$2.90M` `q50`) + independent pre-registered **2015–2018 → 2019–2020 holdout** ([`FORECASTING_REPORT.md`](FORECASTING_REPORT.md), `6/8` vs `3/8` `q50` vs `0/8` J−7) + **Summer 2024 OOD stress test** (`80.3%/90.1%` zero-shot CQR calibration, `0/3` load-only threshold crossings at the 3 audited peaks; July unavailable) + **Summer 2021 strictly untouched**.
- **Multi-Agent Design (25 pts):** Live multi-turn ReAct `mistral-large-4` tool-calling orchestrator (5 autonomous tool calls) + 100%-code Critic enforcing all 3 verdicts (`VETO -> GO`, `NO-ACTION`, `ABSTAIN`, duplicate-job & `flexible_mw` cap protection) + `ministral-14b-latest` Drafter with deterministic numeric fidelity guard + mandatory HITL sandbox gate (`409 Conflict` if Critic != `GO`).
- **Observability & Eval (20 pts):** Public unauthenticated `HTTP 200` Langfuse Cloud traces, SQL spans, `$0.00573/run` cost tracking, **8+ side-by-side Langfuse Dataset Experiments** with 100% independent Hour-Ending deterministic code evaluators (`official_4cp_hit`, `no_slide13_green_trace_miss`, `net_value_usd`, `constraints_pass`, `hitl_operator_approval`) — zero LLM-as-a-judge.
- **ClickHouse at Scale (15 pts):** **`1.31M`** real ERCOT rows (`1.24M` in `ercot` + `71.6k` publication-time rows in `ercot_observation_revisions` via server-side `url()`), `9,720` NASA POWER weather rows joined via native **`ASOF LEFT JOIN`**, **`68,448+`** stored Timestral-209M forecasts (**`1.43M+` quantiles** across **12 series**, incl. `ERCOT_SYSTEM_2880H` proven 100% in SQL), **7 live ClickHouse SQL views**, plus a `POST /api/timestral-udf` ClickHouse `url()` HTTP bridge.
- **Decision & Impact (15 pts):** Optimistral Web UI (`frontend/`, served at `http://127.0.0.1:8000/`) + backup Streamlit cockpit (`src/ui.py`) exposing operator-signable MW schedule, `q10/q50/q90`, Texas 8-zone GPU hub stress, false-alert cost accounting, explicit editable economic hypotheses, Google SRE L2 Red Button halt, and 4CP↔12CP regulatory toggle.

---

## Pre-Existing Code & Data Disclosure (Rule 6)

- **Built during the event (Dec 5, 2026):** All Track 3 (`COUPE LES GPU`) code under `src/`, `sql/`, `tests/`, `scripts/`, and docs (`COUPE_LES_GPU.md`, `README.md`, `AGENTS.md`, `docs/RESEARCH_4CP.md`, `docs/INFRA_AND_BULK_INGEST.md`, `docs/UI_API_CONTRACT.md`, `docs/ERCOT_DATASET_CHALLENGE.md`).
- **Preloaded / external data:** Hackathon ClickHouse `ercot` dataset (`autogluon/chronos_datasets`) + public ERCOT/PUCT official 4CP filings (2018–2021 & PUCT Docket 55999 2024). The GPU job queue (`DEFAULT_SANDBOX_JOBS` in `src/critic.py`) is explicitly labeled synthetic (`is_synthetic=True`) for sandbox Critic demonstration.
- **Archived ideation / pre-event files (unused by Track 3):** Early ideation notes (`THOMASIDEA.md`, `IDEES_PROJETS_MEDHI_BALOUKA.md`) and the archived Node.js *Orbital Sentinel* prototype (`server.js`, `backtest.js`, `public/`, `package.json`) remain untouched for history and are not part of the submitted Track 3 system.
