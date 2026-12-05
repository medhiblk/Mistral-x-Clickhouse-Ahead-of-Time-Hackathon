# COUPE LES GPU — ERCOT 4CP Predictive GPU Curtailment Agent

> **Mistral AI × ClickHouse × Langfuse — *Ahead of Time* Hackathon (Paris, Dec 5, 2026)**  
> **Track 3 · The Plant Room** — Forecast Texas grid peaks 48h ahead with **Timestral-209M** from **ClickHouse SQL**, prescribe SLA-safe GPU load shedding with **Mistral Large 4**, enforce a **100% deterministic code Critic VETO + HITL gate**, and prove every decision in **Langfuse**.

---

## Problem & Value

In Texas (**ERCOT**), four summer 15-minute peak intervals (**4CP**, June–September) drive both grid blackout risk / peaker-plant emissions and **~$70k/MW·yr** in annual transmission charges (Oncor/CenterPoint tariffs) for AI data centers — roughly **$2.8M/yr** for **40 MW** of flexible batch GPU compute (~28,000 GPUs).

Forecasting with a single median (`q50`) looks green (`200 OK`) yet misses tail peaks costing hundreds of thousands of dollars per event. Using **Timestral-209M's 21 quantiles** directly inside **ClickHouse SQL**, our agents estimate the true probability of breaking the monthly running maximum and only recommend curtailing verified, checkpointed batch jobs when expected savings beat curtailment cost — after human approval.

---

## Architecture (5-Agent Anti-Slop Loop)

```text
Operator Trigger / Holdout Cutoff (AS_OF)
  └─► 1. Orchestrator (Mistral Large 4) — plans, selects series/horizon via traced tool calls
        ├─► 2. Data Agent (Ministral)        — read-only ClickHouse SQL (8-zone sum, running max, freshness)
        ├─► 3. Forecast Agent (Timestral SQL)— Timestral-209M 21 quantiles + anomaly score → INSERT forecasts
        ├─► 4. Critic (100% Python code)     — VETOES SLA-critical / uncheckpointed jobs & budget overruns
        └─► 5. Drafter + HITL (Sandbox)      — q10/q50/q90 + net-$ trade-off → human approval required
              │
              ▼
         ClickHouse (ercot + ercot_system_hourly + forecasts + agent_outputs)
         Langfuse   (full trace + SQL spans + code evals + HITL ANNOTATION + cost/run)
```

---

## Measured Held-Out Results (Real Timestral-209M × ClickHouse Cloud, 2018–2020)

> **Zero fake numbers · Zero future leakage · 2021 untouched for hidden holdout.**  
> **1,238,832** real ERCOT rows (8 Texas zones) ingested in ClickHouse Cloud · **26,784+** real Timestral-209M forecast rows (**562,000+ quantiles**) persisted across all **9 series** (`ERCOT_SYSTEM` + 8 Texas weather zones) · **54.6 ms** mean CPU latency per 48h × 21q forecast · Empirical coverage: **`74.3%`** (`q10–q90`) and **`85.4%`** (`q05–q95`) · MAE (`q50`): **`2,204 MW`**.

### Equal Monthly Budget Policy Scoreboard (18h/month cap · 2h windows · 40 MW flex · $70k/MW·yr Oncor 4CP · $250/MWh batch deferral)

| Policy | Official 4CP Hits (2018–2020) | Curtailed Hours | Gross 4CP Saved | Curtailment Cost | **3-Summer Net Value** |
|---|---:|---:|---:|---:|---:|
| `timestral_c_star_causal` *(21q CDF + causal prior-year floor)* | **8 / 12 (66.7%)** | **146 h** | **$5,600,000** | **$1,460,000** | **+$4,140,000** |
| `timestral_q50` *(median only — Slide 13 blind spot)* | 5 / 12 (41.7%) | 60 h | $3,500,000 | $600,000 | +$2,900,000 |
| `timestral_q90_raw_rm` *(naive q90 > raw running max)* | 6 / 12 (50.0%) | 214 h | $4,200,000 | $2,140,000 | +$2,060,000 |
| `naive_fixed_16_19` *(fixed 16:00–19:00 CT)* | 3 / 12 (25.0%) | 212 h | $2,100,000 | $2,120,000 | −$20,000 |
| `seasonal_j7` *(same hour 7 days earlier)* | 0 / 12 (0.0%) | 42 h | $0 | $420,000 | −$420,000 |

- **4 Real Slide-13 Wins (HTTP 200 Median Missed, 21q Caught):** `2018-06-27`, `2018-09-19`, `2019-06-19`, and `2020-06-08` (official 67,839 MW at 18:00 CT; `q50 = 67,375 MW` missed while `q90 = 70,806 MW`, `P = 46.2%` caught it).
- **Documented Honest Misses:** `2019-07-30` (sudden heatwave without weather forecast, `P = 1.0%`), `2019-09-06` (`P = 18.4% < 25%` budget floor), `2020-09-01` (early **14:30 CT** peak breaking fixed 16–19h rules), `2018-09-19` (15-min spike 64,693 MW edged out Sep 18 hourly peak 64,606 MW), and Feb 2021 Winter Storm Uri (censored by forced load shedding).
- **Verified Public Langfuse Cloud Trace (`2020-06-08` live run):** https://cloud.langfuse.com/project/cmxacpdoh00g0ad0eba49uq2s/traces/d25f6976f647a558c853711c794111a9

### Dataset choisi, cas difficile & audit sources
[Person 2 data handoff](DATA_DICTIONARY.md) · [Real eight-zone ERCOT sample](data/sample_ercot.csv) · [Comparatif des cinq sources](docs/ERCOT_DATASET_CHALLENGE.md)

Utiliser la table horaire `ercot` du hackathon pour la prévision, et les labels ERCOT/PUCT à 15 minutes pour évaluer la décision. Le **1er septembre 2020 à 14 h 30 CT** est le cas public à rejouer (manqué par la règle fixe 16 h–19 h et corroboré par EIA-930).

---

## Quickstart

```bash
# 1. Environment (Python 3.12 via uv)
cp .env.example .env
# Fill ClickHouse, Mistral (hackathon key), and Langfuse keys in .env (never commit .env)

# 2. Run deterministic contract, Critic VETO & E2E tests
./scripts/check

# 3. Bootstrap real ERCOT 1.24M rows + SQL analytics views into ClickHouse Cloud
.venv/bin/python scripts/load_ercot_clickhouse.py
.venv/bin/python src/run_backtest_real.py
.venv/bin/python scripts/run_zonal_forecasts_and_views.py

# 4. Run offline smoke test OR live parameterized holdout evaluation on any AS_OF date
.venv/bin/python -m src.run_holdout --as-of "2020-08-12T06:00:00" --horizon 48 --dry-run
.venv/bin/python -m src.run_holdout --as-of "2020-06-08T06:00:00" --horizon 48 --window-hours 2 --series ERCOT_SYSTEM

# 5. Launch the operational Dispatch Cockpit (Altair 21q fan chart + live VETO + HITL)
.venv/bin/streamlit run src/ui.py
```

---

### ClickHouse team handoff

Inspect the event table first with `python -m src.run_holdout --as-of "2020-08-12T06:00:00" --inspect-only`. Apply `sql/01_schema.sql` directly only if the preloaded column names are `timestamp`, `target` and `id`. Otherwise, call `inspect_ercot_table()` then `apply_schema()` on the same Python client to map the detected column names.

For historical scoring, ingest publication-timed revisions and set `ERCOT_PUBLISHED_SOURCE` in your private environment. Run the same CLI without `--dry-run` after configuring ClickHouse, the Timestral UDF, Mistral and Langfuse. Use `ERCOT_ALLOW_UNVERSIONED=1` only for exploratory runs on a snapshot without publication metadata.

[Data dictionary and local sample SQL](DATA_DICTIONARY.md) · [Parameterized SQL](sql/queries.sql) · [Backtesting and observability](BACKTESTING.md)

## Repository Structure (Parallel Multi-Agent Layout)

| Path | Purpose |
|---|---|
| [`COUPE_LES_GPU.md`](COUPE_LES_GPU.md) | Full Track 3 specification, verified economics, 3-min demo script & timeline |
| [`AGENTS.md`](AGENTS.md) | Shared engineering contract for AGY, Astra (Codex), and Claude Code (`CLAUDE.md` imports `@AGENTS.md`) |
| [`sql/01_schema.sql`](sql/01_schema.sql) | ClickHouse DDL (`ercot_system_hourly`, `ercot_official_4cp`, `forecasts`, `agent_outputs`, `backtest_policy_eval`) |
| [`src/contracts.py`](src/contracts.py) | Frozen shared data contracts & 21-quantile cost-threshold math (zero external deps) |
| [`src/critic.py`](src/critic.py) | Deterministic 100%-code Critic VETO engine (SLA, checkpoint freshness, hour budget, Timestral anomaly gate) |
| [`tests/test_critic_and_contracts.py`](tests/test_critic_and_contracts.py) | Automated unit tests for Critic VETO and quantile probability math |
| [`scripts/check`](scripts/check) | Local deterministic verification gate (tests, syntax, `AGENTS.md` size cap, secret scan) |

---

## Judging Evidence Checklist (100 pts)

- **Forecast & Prescription (25 pts):** Held-out multi-summer backtest on preloaded `ercot` vs official ERCOT 4CP timestamps, compared against `q50` and J-7 seasonal baseline at equal curtailment-hour budget + honest misses (Sept 1, 2020 14:30 CT peak; Feb 2021 Uri load-shedding censorship).
- **Multi-Agent Design (25 pts):** `mistral-large-4` decides what to forecast via tool calls; 100%-code Critic blocks SLA-protected jobs (`constraints_pass = 0`) before human sandbox approval.
- **Observability & Eval (20 pts):** Every run traced end-to-end in Langfuse with SQL spans, cost/run, deterministic code evals (`missed_4cp_green_trace`, `constraints_pass`), and HITL `ANNOTATION` scores (zero LLM-as-a-judge).
- **ClickHouse at Scale (15 pts):** 8-zone SQL aggregation, rolling-origin forecast storage (`issued_at`, `model_size`, `quantiles_21`), SQL running-max / pinball / policy replay views.
- **Decision & Impact (15 pts):** Operator-signable MW schedule with `q10/q50/q90`, false-positive cost accounting, and explicit tariff/cost assumptions.

---

## Pre-Existing Code & Data Disclosure (Rule 6)

- **Built during the event (Dec 5, 2026):** All Track 3 (`COUPE LES GPU`) code under `src/`, `sql/`, `tests/`, `scripts/`, and specification docs (`COUPE_LES_GPU.md`, updated `AGENTS.md` / `README.md`).
- **Preloaded / external data:** Shared hackathon ClickHouse `ercot` dataset (from `autogluon/chronos_datasets`) + public ERCOT/PUCT official 4CP timestamps. The GPU job queue (`DEFAULT_SANDBOX_JOBS` in `src/critic.py`) is explicitly labeled synthetic (`is_synthetic=True`) for sandbox Critic demonstration.
- **Archived ideation / pre-event files (unused by Track 3):** Early ideation notes (`THOMASIDEA.md`, `IDEES_PROJETS_MEDHI_BALOUKA.md`, `docs/`) and the archived Node.js *Orbital Sentinel* prototype (`server.js`, `backtest.js`, `public/`, `package.json`) remain untouched for history and are not part of the submitted Track 3 system.
