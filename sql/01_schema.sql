-- COUPE LES GPU (Track 3: ERCOT 4CP) — ClickHouse Schema & Views
-- Rule 2 compliance: raw/derived data, every forecast (with timestamp & model size),
-- and every agent output land in ClickHouse with run_id + langfuse_trace_id.

-- 1. System-level ERCOT hourly aggregate (SUM across all 8 weather zones)
-- NOTE: Verify exact column names on the shared cluster (`timestamp`, `target`, `id`/`item_id`)
-- and adjust SELECT columns below if the preloaded `ercot` schema differs.
CREATE VIEW IF NOT EXISTS ercot_system_hourly AS
SELECT
    timestamp,
    sum(target) AS system_mw,
    count()     AS zones_present
FROM ercot
GROUP BY timestamp
HAVING zones_present = 8 AND uniqExact(id) = 8
ORDER BY timestamp;

-- 2. Official ERCOT 4CP 15-minute peak intervals (ground truth for decision backtest)
-- Populate from official ERCOT / PUCT 4CP filings (e.g., 2018-2021 summer months).
CREATE TABLE IF NOT EXISTS ercot_official_4cp (
    year            UInt16,
    month           UInt8,
    interval_end_ct DateTime,
    official_mw     Float64,
    source_doc      String
) ENGINE = MergeTree()
ORDER BY (year, month);

-- 3. Stored Timestral forecasts (21 quantiles, origin, model_size, trace link)
CREATE TABLE IF NOT EXISTS forecasts (
    run_id              String,
    langfuse_trace_id   String,
    forecast_created_at DateTime64(3) DEFAULT now64(3),
    model_name          LowCardinality(String),   -- 'timestral'
    model_size          LowCardinality(String),   -- '209m'
    series_id           LowCardinality(String),   -- 'ERCOT_SYSTEM' or zone id
    forecast_origin     DateTime,                 -- strict AS_OF cutoff (no future leakage)
    target_timestamp    DateTime,
    horizon_step        UInt16,
    q01                 Float64,
    q05                 Float64,
    q10                 Float64,
    q50                 Float64,
    q90                 Float64,
    q95                 Float64,
    q99                 Float64,
    quantiles_21        Array(Float64),
    anomaly_score       Nullable(Float64)         -- MUST come from Timestral, never SQL z-score
) ENGINE = MergeTree()
ORDER BY (series_id, forecast_origin, target_timestamp, run_id);

-- 4. Agent outputs, Critic VETO decisions, and HITL approvals (Sandbox only)
CREATE TABLE IF NOT EXISTS agent_outputs (
    run_id            String,
    langfuse_trace_id String,
    created_at        DateTime64(3) DEFAULT now64(3),
    agent_role        LowCardinality(String),     -- orchestrator|data|forecast|critic|drafter|hitl
    model_name        LowCardinality(String),
    as_of_timestamp   DateTime,
    series_id         LowCardinality(String),
    proposed_mw       Float64,
    safe_mw           Float64,
    window_start      DateTime,
    window_end        DateTime,
    p_exceed_max      Float64,
    cost_threshold    Float64,
    critic_verdict    LowCardinality(String),     -- GO | VETO | ABSTAIN
    constraints_pass  UInt8,                      -- 0 or 1 (deterministic code Critic)
    human_decision    LowCardinality(String),     -- PENDING | APPROVED | REDUCED | REJECTED
    cost_usd          Float64,
    latency_ms        Float64,
    payload_json      String
) ENGINE = MergeTree()
ORDER BY (created_at, run_id, agent_role);

-- 5. Backtest policy comparison table (equal monthly curtailment-hour budget)
CREATE TABLE IF NOT EXISTS backtest_policy_eval (
    eval_run_id        String,
    created_at         DateTime64(3) DEFAULT now64(3),
    policy_name        LowCardinality(String),    -- seasonal_j7 | timestral_q50 | timestral_q90 | timestral_c_star
    year               UInt16,
    month              UInt8,
    official_4cp_hit   UInt8,
    curtailed_hours    UInt16,
    false_alert_hours  UInt16,
    gross_saved_usd    Float64,
    curtail_cost_usd   Float64,
    net_value_usd      Float64,
    pinball_q50        Float64,
    pinball_q90        Float64,
    coverage_q10_q90   Float64
) ENGINE = MergeTree()
ORDER BY (eval_run_id, policy_name, year, month);
