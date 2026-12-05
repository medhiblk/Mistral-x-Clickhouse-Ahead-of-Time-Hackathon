# Ahead of Time Hackathon — Full Reference Context

**Event:** Mistral × ClickHouse — *Ahead of Time* ("Build agents that act before the problem shows up")
**Date & Location:** Saturday, December 5, 2026 · Albert School / Eugenia School, 18 Rue de Paradis, Paris

---

## 1. Schedule & Deliverables

> **Important discrepancy to verify on Discord:** Kick-off slides state **16:00 Hard stop** (and Round 1 at 17:00), whereas the Resource Pack PDF states **17:00 Hard stop** (and Round 1 at 18:00). **Plan for 16:00!**

| Time (Kick-off Slides) | Milestone |
|---|---|
| **12:30** | Lunch & **Team registration closes** (register team name & members to get your team number for judging) |
| **16:00** *(17:00 in PDF)* | **HARD STOP — Submit project** |
| **17:00** *(18:00 in PDF)* | **Round 1**: 3–5 min demos in parallel judging rooms (by team number) |
| **19:30 / 20:00** | Finalists announced & Final round |
| **20:30 / 21:00** | Awards |

### Submission Deliverables
1. **GitHub repository** (disclose any pre-existing code in `README.md`)
2. **Short demo video**
3. **Link to your Langfuse project**

### Prizes
- **Top 3 teams:** $1,000 in ClickHouse Cloud credits each
- **Winning team:** Tickets to Fulham vs Tottenham + a Fulham kit

---

## 2. Official Links & Credits

| Resource | URL |
|---|---|
| **Timestral** (837 MB weights — download early!) | https://github.com/mistralai/timestral |
| **Mistral Large 4 Docs** | https://docs.mistral.ai/models/mistral-large-4-0.md |
| **Mistral Docs** | https://docs.mistral.ai |
| **ClickHouse Docs** | https://clickhouse.com/docs |
| **ClickHouse Cloud $400 Credits** (new accounts, per hacker) | https://clickhou.se/mistral-hack-2026 |
| **Langfuse Cloud & Docs** | https://cloud.langfuse.com · https://langfuse.com/docs |
| **LibreChat (optional UI)** | https://clickhouse.com/docs/products/agentic-data-stack/components/librechat |
| **Mistral Discord** (`#hackathon-access` for API credits) | https://discord.com/invite/mistralai |
| **Event Page** | https://luma.com/clickh-mistral-hack-paris |
| **ClickPy Live Endpoint** (`user: demo`, no password) | `sql-clickhouse.clickhouse.com` (Dashboard: https://clickpy.clickhouse.com · Code: https://github.com/ClickHouse/clickpy) |
| **Chronos Datasets Source** | https://huggingface.co/datasets/autogluon/chronos_datasets |

---

## 3. Tracks & Preloaded Datasets

Everything except ClickPy is preloaded on the shared ClickHouse cluster.

### Track 1 — The Inventory Desk
- **User:** Retail buyer restocking 10 stores every week
- **Forecast (Timestral):** Daily demand for every product in every store, 4 weeks out
- **Prescribe (Mistral Large 4):** What to reorder, how much, at what service level, and how to handle stockouts
- **Data:** **M5** Walmart sales — 3,049 products (3 categories, 7 departments), 10 stores across CA/TX/WI, 30,490 daily series (Jan 29, 2011 – Jun 19, 2016, ~48M rows) + published prices and event calendar

### Track 2 — The On-Call Agent
- **User:** Engineer whose pager goes off at 3 a.m.
- **Forecast (Timestral):** Request rate, latency, and errors per service around planned deploys
- **Prescribe (Mistral Large 4):** Roll back, scale up, or leave it alone — and who needs to know
- **Data:** **ClickStack** OpenTelemetry demo store (service logs, distributed traces, metrics, session replays). Payments fail at checkout with HTTP 500s leading to a full cache in the payment service. **Live copy is broken in new ways during judging.**

### Track 3 — The Plant Room
- **User:** Grid operators and factories planning around weather & schedules
- **Forecast (Timestral):** Related sensors or grid zones together using weather and schedules
- **Prescribe (Mistral Large 4):** When to schedule maintenance, shift load, or bring extra capacity online
- **Data:**
  - `ercot` — hourly load for 8 Texas weather zones, 2004–2021 (1.2M rows)
  - `solar_1h` — 5,166 US solar plants, 2006 (45M rows)
  - `wind_farms_hourly` — 337 wind farms, Aug 2019 – Jul 2020 (2.9M rows)
  - `electricity_15min` — 370 customers every 15 min, 2011–2014 (42M rows)
  - `weatherbench_hourly` — global hourly weather (relevant regions preloaded)

### Track 4 — The Breakout Detector
- **User:** Developer Relations (DevRel) team
- **Forecast (Timestral):** Daily downloads for thousands of Python packages
- **Prescribe (Mistral Large 4):** Which packages to integrate with, write docs for, or sponsor — and which spikes to ignore
- **Data:** **ClickPy** — 3.7 trillion rows in `pypi.pypi`, plus `pypi.pypi_downloads_per_day` (1 row/package/day since Jan 22, 2016). Query live at `sql-clickhouse.clickhouse.com` (user `demo`, no password; rate-limited → aggregate in SQL before pulling).

### Track 5 — Agents Watching Agents
- **User:** Whoever pays the LLM bill
- **Forecast (Timestral):** Tokens, cost, and latency per agent and per tool
- **Prescribe (Mistral Large 4):** Switch models, cap budgets, cache more, or roll back a prompt
- **Data:** Your own Langfuse traces from this event (tokens, cost, latency, eval scores; generate synthetic load if more volume is needed).

### Open Track — Bring Your Own Idea
- **Domains:** Mobility, finance operations, hospital capacity, farming, etc.
- **Rules:** Same 4 tools, same 6 ground rules, actionable operator prescription
- **Preloaded Data:**
  - `mexico_city_bikes` — 494 bike-share stations, 2011–2022 (39M rows)
  - `taxi_1h` — 2,428 hourly series, 2015 (1.8M rows)
  - `uber_tlc_hourly` — 262 NYC locations, Jan–Jun 2015 (1.1M rows)
  - `exchange_rate` — 8 currencies, ~7,600 days each

---

## 4. Judging Rubric (100 Points)

> **"Evidence beats polish. A plain UI with a measured backtest beats a slick demo with no numbers, every time."**

| Criterion | Points | What Gets Full Marks |
|---|---:|---|
| **Forecast and prescription quality** | **25** | A held-out backtest, recommendations a domain expert would sign off on, and honesty about the misses |
| **Multi-agent design** | **25** | Clear roles and handoffs, and agents that stop and ask before anything risky |
| **Observability and evaluation** | **20** | Every run traced in Langfuse, at least one scored evaluation, and the cost per run visible |
| **Using ClickHouse at scale** | **15** | SQL doing the heavy lifting, plenty of series, forecasts stored in ClickHouse for later |
| **Decision and impact** | **15** | An action a real operator would take, with the uncertainty/quantiles right next to it |

**Explicit Judge Checks on Every Demo:**
1. Forecasts genuinely come from **Timestral**.
2. Every agent run appears in **Langfuse**.

---

## 5. Required 5-Beat Demo Script (3–5 Minutes)

1. **Trigger:** Present a real operator question or live incident injection.
2. **Orchestrator's Plan:** Show Mistral Large 4's plan and which sub-agent takes each step.
3. **SQL + Forecast Evidence:** Show the actual ClickHouse SQL and Timestral forecast call that produced the numbers, plus held-out backtest metrics (and honest misses).
4. **Decision + Uncertainty Range:** Present the prescription with explicit quantiles (e.g., *"order 420 units to cover the q90, or 310 at the median"*), gated by human approval / sandbox.
5. **Live Langfuse Trace:** Open the exact Langfuse trace for that demo run showing every span, SQL query, latency, cost, and scored evaluation.
