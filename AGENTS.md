# AGENTS.md — COUPE LES GPU (ERCOT 4CP · Track 3)

> **Event:** Mistral AI × ClickHouse × Langfuse — *Ahead of Time* Hackathon (Paris, Dec 5, 2026)  
> **Hard Stop:** **16:00 Paris** (Slides live p. 4 & 29; Resource Pack says 17:00 → **target submit 15:45**).  
> **Demo:** **3 min** exact in 5 steps (Slides p. 28) — fits inside 5-min judging slots.  
> **Full project brief:** [`COUPE_LES_GPU.md`](COUPE_LES_GPU.md)

---

## 1. Locked Active Project Config

- **Track:** **Track 3 · The plant room** *(ERCOT 4CP Predictive GPU Curtailment)*
- **Primary preloaded table:** `ercot` (8 Texas weather zones, hourly, 2004–2021, 1.2M rows — **0 min ETL**)
- **Optional Track 3 covariate:** `weatherbench_hourly` (Texas grid cells ≤ 2018 only, as past covariate or explicit ablation)
- **Target series:** `ERCOT_SYSTEM` = `SUM(target)` across all 8 zones computed in ClickHouse SQL
- **Shared frozen contracts:** [`src/contracts.py`](src/contracts.py) (zero third-party deps; **ALL agents import from here**)
- **ClickHouse DDL:** [`sql/01_schema.sql`](sql/01_schema.sql)
- **Deterministic check gate:** `./scripts/check` (run before every commit/push)

---

## 2. Parallel Multi-Agent Ownership Map (AGY / Astra / Claude)

To avoid merge conflicts when running Antigravity, Codex (Astra), and Claude Code concurrently, **each agent/teammate owns ONE slice** and never edits another slice's files without coordinating:

| Slice | Owned Files | Responsibility | Rubric Pts |
|---|---|---|---|
| **S1 · ClickHouse & 4CP** | `sql/*.sql`, `src/clickhouse_client.py`, `data/ercot_official_4cp.csv` | Aggregate 8 zones → `ercot_system_hourly`, load official 4CP 15-min timestamps, persist `forecasts` & `agent_outputs`, SQL running-max / pinball / policy views | **15 pts** |
| **S2 · Timestral & Backtest** | `src/forecast.py`, `src/backtest.py`, `src/run_holdout.py` | Call `timestral-209m` (21 quantiles) from ClickHouse SQL, rolling multi-summer backtest vs `q50` vs J-7 baseline under equal hour budget, CLI `run_holdout --as-of` | **25 pts** |
| **S3 · 5 Agents & Critic** | `src/agents.py`, `src/critic.py` | `mistral-large-4` orchestrator (chooses series/horizon via traced tool call), `ministral` Data/Drafter sub-agents, **100% code Critic VETO** (`constraints_pass=0` on SLA/uncheckpointed jobs) + HITL gate | **25 pts** |
| **S4 · Langfuse & Evals** | `src/observability.py`, `src/evals.py` | End-to-end tracing (`langfuse_trace_id` written into ClickHouse), 3 deterministic code evals (`missed_4cp_green_trace`, `constraints_pass`, `cost_usd_per_run`), HITL `ANNOTATION` score | **20 pts** |
| **S5 · UI, Demo & Submit** | `src/ui.py`, `README.md` | Plain operational cockpit (q10–q90 chart, editable tariff/cost sliders, live VETO display, HITL button, honest misses table), 3-min video, Rule 6 disclosure | **15 pts** |

### Git Protocol for Parallel Agents
- Pull latest `main` before starting (`git pull --rebase`), work on a slice branch (`feat/s1-clickhouse`, `feat/s2-backtest`, etc.) or disjoint files only.
- **Push frequently:** after EVERY verified slice/milestone (every 15–25 min max), run `./scripts/check`, `git pull --rebase origin main`, commit cleanly, and `git push` so teammates and parallel agents stay synced with zero big-bang merge conflicts.
- **Never** edit `src/contracts.py` without broadcasting to the team.
- Run `./scripts/check` before every commit. Conventional commits (`feat:`, `fix:`, `docs:`, `test:`, `sql:`). **Zero attribution trailers.** Never commit `.env` or secrets.
- **Live Infra & Verified Research:** See [`docs/INFRA_AND_BULK_INGEST.md`](docs/INFRA_AND_BULK_INGEST.md) (ClickHouse Cloud HTTPS `:443`, Langfuse v4 OTel, AWS S3 `s3()` bulk ingest, AWS Bedrock fallback) and [`docs/RESEARCH_4CP.md`](docs/RESEARCH_4CP.md) (verified 2024 PUCT 55999 peaks, PUCT 58000 / 12CP risk, Flex 0–3 tiers, Google SRE L2 Red Button, and banned refuted claims).
- **Top-Add Roadmap & Visual Polish Brief (DO NOT duplicate Thé Phiet's ML calculations):** See [`docs/TOP_ADD_AND_VISUAL_BRIEF.md`](docs/TOP_ADD_AND_VISUAL_BRIEF.md) & [`slides/ART_DIRECTION.md`](slides/ART_DIRECTION.md) — specifies **#1 Joint Multivariate 8-Zone `(1,8,336)` + ISA-101 Texas SVG Choropleth**, **#2 NASA POWER Satellite (`ercot_weather_nasa`) + ClickHouse `ASOF JOIN` + 3-Arm Ablation resolving Sept 1, 2020 (14:30 CT)**, and the **Optimistral × ISA-101 × Fissure** UI visual upgrade playbook. **Thé Phiet (`SpaceSpectreTP`)** owns all backend ML/backtest/ablation computations; UI/Doc/Slide agents wire strictly to frozen JSON/API contracts.

---

## 3. Non-Negotiable Hackathon Guardrails (Instant Disqualification Checks)

1. **Timestral does ALL forecasting AND anomaly scoring (Rule 1, Pack p. 2, Slides p. 22):**
   - Starter kit `clickhouse-timeseries-ai` defaults to **TimesFM (9q)** → **ALWAYS enforce `TIMESERIES_MODEL=timestral-209m` (21 quantiles)**.
   - Call Timestral **from ClickHouse SQL** (`aiForecast`). Never use a homegrown SQL z-score as an anomaly detector — use Timestral quantile exceedance / anomaly scoring.
   - Other models allowed **only** as baselines to beat (seasonal naive J-7 / hour-of-day).
2. **Forecast the ERCOT system aggregate directly — NEVER sum 8 zonal `q90`s:**
   - Summing 8 zonal `q90` values mathematically overestimates Texas system `q90`. Compute `SUM(load)` in SQL first, then forecast `ERCOT_SYSTEM` directly with Timestral.
3. **Mistral Large 4 must decide WHAT to forecast and WHAT to do (Rule 1, Slides p. 26):**
   - Large 4 invokes `query_ercot_state` and `run_timestral_forecast` via traced tool calls — never hardcode forecasting outside the orchestrator loop.
4. **Everything lands in ClickHouse (Rule 2):**
   - Persist raw/derived views, **every forecast** (`run_id`, `langfuse_trace_id`, `forecast_created_at`, `model_name='timestral'`, `model_size='209m'`, `forecast_origin`, `quantiles_21`), and **every agent output** (`agent_outputs`).
5. **Everything shows up in Langfuse — ZERO LLM-as-a-judge (Rule 3, Slides p. 13 & 17):**
   - Slide 13: flag `200 OK` runs where the median (`q50`) missed a real 4CP peak (`missed_4cp_green_trace`).
   - Slide 17: anti-*Hallucination-as-a-Service* — Critic and evals MUST be **deterministic code**, and human approval MUST push a Langfuse `ANNOTATION` score.
   - Verify the Langfuse project link is accessible to judges before 15:45.
6. **Zero Data Leakage & Hidden Holdout Hygiene (Rule 4):**
   - **NEVER download extra `ercot` rows from HuggingFace** to extend the shared cluster table (the truncated tail may be the jury's hidden holdout).
   - **NEVER join incompatible Track 3 tables:** `solar_1h` (2006), `wind_farms_hourly` (2019–2020), or `electricity_15min` (Portugal 2011–2014).
   - Keep `run_holdout.py` parameterized (`--as-of`, `--horizon`, `--series`) and < 3 min runtime.
7. **Physics & Economics Honesty (Mistral Infra Jury Proof):**
   - **NEVER claim "4,000 GPUs = 100 MW = $8M saved"** (15× power error).
   - Verified defaults in `src/contracts.py`: Oncor 4CP tariff `~$70,000/MW·yr` (`~$6.26/kW·mo`); `40 MW` flexible batch ≈ `28,000 GPUs` ≈ `$2.8M/yr` exposure (`~$700k/peak`); `100 MW` campus ≈ `70,000 GPUs` (`~$7.0M/yr` gross ceiling). Always report **net savings** after subtracting ALL curtailment opportunity costs.
   - Explicitly label synthetic GPU job queues (`is_synthetic=True`) and disclose hourly vs 15-min official 4CP interval approximation.
   - Show real honest misses (e.g., official Sept 1, 2020 4CP peak ended at **14:30 CT**, missing naive 16:00–19:00 rules; Feb 2021 Winter Storm Uri load-shedding censorship).
8. **Human-in-the-Loop / Sandbox Only (Rule 5) & Pre-Existing Code Disclosure (Rule 6):**
   - No unsupervised external actions. Document what was built during the hackathon in `README.md`.

---

## 4. Legacy / Archived Files (DO NOT MODIFY OR IMPORT)

- `server.js`, `backtest.js`, `public/`, `package.json` belong to an **archived pre-event prototype (Orbital Sentinel)**. Leave them untouched and do **not** reference them in Track 3 code.
- `THOMASIDEA.md`, `IDEES_PROJETS_MEDHI_BALOUKA.md`, and `docs/demo-us-france.md` are archived ideation notes.
