# AGENTS.md — Mistral × ClickHouse: Ahead of Time Hackathon

> **One rule:** Forecast what's coming with **Timestral**, then prescribe what to do about it with **Mistral Large 4**.
>
> *"A forecast says '4,200 units, q90 of 4,800'. A prescription says 'order 4,800 for the stores near the stadium because there's a game on Saturday, and 4,200 everywhere else'. That second sentence is what our agents must write."*

For full tracks, preloaded datasets, schedule, demo script, and links, see [`docs/HACKATHON_CONTEXT.md`](docs/HACKATHON_CONTEXT.md).

---

## 1. Non-Negotiable Rules (Judged Explicitly)

1. **Timestral does ALL forecasting.** Mistral Large 4 decides *what* to forecast and *what to prescribe*, but every forecast number and anomaly score MUST come from **Timestral** (called from ClickHouse SQL, zero-shot, with quantile ranges). Other models are allowed only as a baseline to beat.
2. **Everything lands in ClickHouse.** Persist raw data, every forecast (including `forecast_created_at`, `model_name`, `model_size`, `horizon`, quantiles `q10`/`q50`/`q90`, and `run_id` / `langfuse_trace_id`), and every agent output in ClickHouse. Push aggregations and forecasting into SQL.
3. **Everything shows up in Langfuse.** Trace every agent run, prompt, tool call, and SQL query in Langfuse. Include **at least one scored evaluation** and track **cost + latency per run**.
4. **Show at least one held-out backtest.** Forecast an unseen window and report accuracy honestly (including misses). Judges also evaluate on a hidden holdout at judging time.
5. **Human-in-the-loop (HITL) / Sandbox only.** Nothing touches the real world unsupervised — orders, tickets, rollbacks, and messages must go to a sandbox or pause for explicit human approval.
6. **Disclose pre-existing code.** Any external/pre-built code must be clearly documented in `README.md`.

---

## 2. Mandatory Stack

- **Timestral** (`github.com/mistralai/timestral`): Zero-shot time-series foundation model (837 MB weights, runs on CPU, called from SQL, outputs quantile ranges).
- **Mistral Large 4** (`docs.mistral.ai/models/mistral-large-4-0.md`): 1M-token context orchestrator (plans, delegates, prescribes). Smaller Mistral models are fine for sub-agents.
- **ClickHouse** (`clickhouse.com/docs`): Real-time analytics DB for history, SQL-side forecasting, stored forecasts, and agent outputs.
- **Langfuse** (`langfuse.com/docs`): Tracing, scored evaluations, latency & cost tracking.
- **LibreChat** *(optional)*: Pre-wired chat UI for ClickHouse + Langfuse.

---

## 3. Multi-Agent Architecture & Engineering Principles

Canonical pattern (adapt to chosen track):

```text
Trigger / Question / Incident
  └─► Mistral Large 4 (Orchestrator: plans, delegates, prescribes with uncertainty)
        ├─► Data Agent      — pulls history & context via ClickHouse SQL
        ├─► Forecast Agent  — calls Timestral from ClickHouse SQL & persists quantiles
        ├─► Critic Agent    — validates uncertainty ranges, backtest calibration & risks
        └─► Drafter Agent   — drafts action/order/ticket for Human Approval / Sandbox
              │
              ▼
         ClickHouse (raw data + stored forecasts + agent outputs)
         Langfuse   (every LLM call, tool call, SQL query, eval score, cost & latency)
```

### Engineering Guardrails
- **Avoid "green infra, wrong decision"**: 200 OK + low latency can still prescribe the wrong action if context/events are missed. Build domain-aware evals that catch missed signals.
- **No blind agent rubber-stamping**: Ground Critic checks in SQL cross-checks, backtest errors, and HITL gates — never pure self-approval.
- **Evidence beats polish**: Prioritize measured backtests, real ClickHouse SQL scale, honest misses, and concrete uncertainty-aware prescriptions over UI polish.

---

## 4. Judging Priority Weights (100 pts)

- **25 pts** — Forecast & prescription quality (held-out backtest, domain-expert call, honest misses)
- **25 pts** — Multi-agent design (clear roles/handoffs, stops & asks before risky actions)
- **20 pts** — Observability & evaluation (every run traced in Langfuse, >=1 scored eval, cost/run)
- **15 pts** — ClickHouse at scale (SQL heavy lifting, many series, forecasts stored for later)
- **15 pts** — Decision & impact (actionable operator prescription with uncertainty right next to it)

---

## 5. Workspace & Team Conventions

- **Never commit secrets** (`.env`, API keys, DB passwords, venue Wi-Fi, personal contact info). Keep `.env.example` updated with placeholder keys only.
- **Cross-reference traces & DB**: Pass `langfuse_trace_id` / `run_id` into ClickHouse forecast and agent-output rows.
- **Keep `AGENTS.md` lean**: Update the section below as soon as the track and stack entrypoint are locked.

### Active Project Config *(update once track is locked)*
- **Chosen Track**: TBD
- **Entrypoint / Run commands**: TBD
- **ClickHouse DB / Tables**: TBD
- **Langfuse Project**: TBD

## Archived Orbital Sentinel prototype

`public/replay.js` owns observation availability, the persistence baseline, and scenario rules for the archived replay. The dashboard and CLI backtest share this module. Run `npm run backtest` when changing the replay and confirm that the cursor excludes future observations.
