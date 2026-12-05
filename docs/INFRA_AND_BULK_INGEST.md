# Infrastructure, Live Connections & Bulk Data Ingestion (ClickHouse · AWS S3 · Langfuse v4)

Verified live on the venue Wi-Fi (Dec 5, 2026) so every teammate can connect in < 2 minutes without hitting firewall or deprecated-API traps.

---

## 1. Critical Venue & API Gotchas (Verified Live)

1. **ClickHouse Cloud — Use HTTPS Port `443` (NOT `8443`):**
   - Venue Wi-Fi times out on port `8443`, whereas **`https://<CLICKHOUSE_HOST>:443/`** responds immediately (`HTTP 200`, ClickHouse `26.6.1`).
   - Always set `CLICKHOUSE_PORT=443` and `CLICKHOUSE_SECURE=true` in `.env`.
   - Deployed tables & views on the team ClickHouse Cloud instance:
     - `ercot_observation_revisions` + parameterized view `ercot_hourly_as_of` (`sql/schema.sql`)
     - `ercot_official_4cp` (20 rows: 2018–2021 candidate corpus + 2024 verified PUCT Docket 55999 peaks)
     - `forecasts`, `agent_outputs`, `backtest_policy_eval` (`sql/01_schema.sql`)
   - Note: Vanilla ClickHouse Cloud exposes `aiGenerate`/`aiEmbed` but NOT `aiForecast` natively; use the shared hackathon cluster UDF if provided, or run local CPU `timestral-209m` (21 quantiles) and persist every step to ClickHouse `forecasts`.

2. **Langfuse Cloud — Use v4 OpenTelemetry (`langfuse>=3.0.0` / OTLP):**
   - Langfuse Cloud permanently shut down the v3 `POST /api/public/ingestion` endpoint (`HTTP 410`).
   - Send traces/spans via **`langfuse>=3.0.0`** (`get_client()` / `@observe()`) or direct OTLP JSON to **`POST /api/public/otel/v1/traces`**.
   - Send deterministic code evaluation scores and HITL `ANNOTATION` scores to **`POST /api/public/scores`**.
   - Always call `flush()` in a `finally:` block for CLI/MCP runs.

3. **LLM Providers (Mistral Large 4 Primary + AWS Bedrock Fallback):**
   - **Primary:** Mistral AI Direct API (`MISTRAL_API_KEY`, `mistral-large-latest` / `mistral-large-4-0`).
   - **Verified Live Fallback (`320 ms`, `HTTP 200`):** AWS Bedrock (`us-east-1`) with `mistral.mistral-large-3-675b-instruct` and `mistral.ministral-3-8b-instruct` via `bedrock-runtime.converse` while Mistral hackathon credits are activated.

---

## 2. Bulk Data Ingestion via ClickHouse `s3()` / `url()` & EIA-930

To avoid choking venue Wi-Fi when loading multi-year ERCOT / weather datasets, stream directly from **AWS S3** or public HTTPS into ClickHouse Cloud server-side:

### A. Quick reproducible EIA-930 8-zone load (2020 sample + Summer 2024)
```bash
python3 scripts/ingest_eia930_clickhouse.py --load-sample --load-summer-2024
```
- Keeps development/archive sources cleanly isolated (`EIA-930-DEV-2020`, `EIA-930-ARCHIVE-2024`) inside `ercot_observation_revisions` — **never** touches or extends the event's `ercot` table (Rule 4 holdout hygiene).

### B. Massive Dataset Staging via AWS S3 → ClickHouse Cloud `s3()`
When ingesting large multi-year CSV/Parquet archives (e.g., full 2016–2025 EIA-930 dumps, ERCOT NP6-235-CD 15-min archives, or NOAA HRRR forecasts):
1. Upload compressed Parquet/CSV partitions to a team S3 bucket (`aws s3 cp ... s3://<bucket>/ercot/`).
2. Ingest directly server-side inside ClickHouse Cloud (zero local download/upload bottleneck):
```sql
INSERT INTO ercot_observation_revisions
SELECT
    'EIA-930-S3-ARCHIVE' AS source,
    zone,
    parseDateTime64BestEffort(interval_end_utc, 3, 'UTC') AS interval_end_utc,
    parseDateTime64BestEffort(published_at_utc, 3, 'UTC') AS published_at_utc,
    toFloat64(average_mw) AS average_mw
FROM s3(
    'https://<bucket>.s3.<region>.amazonaws.com/ercot/*.parquet',
    '<AWS_ACCESS_KEY_ID>',
    '<AWS_SECRET_ACCESS_KEY>',
    'Parquet'
)
WHERE zone IN ('COAS','EAST','FWES','NCEN','NRTH','SCEN','SOUT','WEST')
  AND isFinite(average_mw) AND average_mw >= 0;
```
3. Public NOAA HRRR forecast index files (for future weather-covariate ablation with strict cycle-time causality) are readable directly from public S3 (`https://noaa-hrrr-bdp-pds.s3.amazonaws.com/`).

---

## 3. Verified Domain Research Reference

See [`docs/RESEARCH_4CP.md`](RESEARCH_4CP.md) for the 23-source verified audit (PUCT Docket 55999 2024 4CP peaks, PUCT Project 58000 / 12CP regulatory risk, Emerald AI Flex 0–3 GPU tiers, Google SRE L2 + Red Button HITL precedent, 7 terrain pitfalls, and 2 refuted claims that MUST NOT be displayed in the UI).
