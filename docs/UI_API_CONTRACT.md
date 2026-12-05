# UI ↔ Backend JSON API Contract (`src/api.py`)

For the UI team building a custom frontend (React, Next.js, HTML/JS, or Streamlit): run our zero-dependency CORS-enabled backend API in one command:

```bash
.venv/bin/python -m src.api --port 8000
```

All endpoints return JSON with `Access-Control-Allow-Origin: *`.

---

## Endpoints

| Method | Route | Purpose |
|---|---|---|
| `GET` | `/api/health` | Liveness check (`{"status": "ok", "track": "Track 3 - ERCOT 4CP"}`) |
| `GET` | `/api/scenarios` | Verified scenario presets covering all 3 Critic verdicts (`VETO -> GO` on `2020-06-08`, `NO-ACTION` Calm Day on `2020-07-02`, `ABSTAIN` Winter Storm Uri anomaly on `2021-02-15`) + 15-min/1h audit, Sep 1 early peak, honest miss, untouched Summer 2021 holdout |
| `GET` | `/api/backtest` | Full measured 2018–2020 backtest (Raw + Online CQR conformal calibration + 2h/3h & 4CP/12CP sensitivity matrix + CO₂) + live ClickHouse Cloud SQL views + official 4CP table + Emerald AI Flex 0–3 sandbox GPU jobs |
| `GET` | `/api/ood2024` | Strictly separated Summer 2024 Out-Of-Distribution zero-shot stress test (`EIA-930-ARCHIVE-2024` via ClickHouse `ercot_hourly_as_of`, 85.6 GW max load, 80.3%/90.1% CQR calibration, PUCT Docket 55999 peaks) |
| `GET` | `/api/weather-ablation` | Isolated NASA POWER satellite weather (`9,720` rows in `ercot_weather_nasa`) + ClickHouse `ASOF JOIN` SQL + real 3-arm Timestral-209M ablation (`load_only` vs `past_nasa_causal` `-23.4% MAE` vs `nwp_day_ahead_proxy` `-31.3% MAE`) |
| `GET` | `/api/timestral-ablation` | Native Timestral-209M 4-arm 366-origin causal ablation (`uni_720h` vs `uni_2880h` 4-month context vs continuous calendar `known_covariates` vs joint multivariate `(B,8,336)` across all 8 ERCOT zones, with Raw & Online CQR scores) |
| `GET` | `/api/moonshot` | 4-summer `2,880h` + NASA POWER ClickHouse `ASOF LEFT JOIN` ablation (`2018–2020` 366 origins + `Summer 2024 OOD 85.6 GW`, 2021 untouched) + PUCT Docket 55999 peak autopsy |
| `POST` | `/api/run` | Triggers live **multi-turn ReAct `mistral-large-4` + `ministral-14b-latest` + univariate `ERCOT_SYSTEM` Timestral-209M (+ SQL-causal CQR) + joint multivariate `(1,8,336)` 8-zone `zone_forecasts[]` (~132 ms) + 100%-code Critic VETO + Langfuse public trace** |
| `POST` | `/api/hitl` | Records human `APPROVED \| REDUCED \| REJECTED` sandbox action into ClickHouse `agent_outputs` AND pushes a live Langfuse `ANNOTATION` score (**strictly rejects `APPROVED`/`REDUCED` with `409 Conflict` unless Critic issued `GO`**) |
| `GET/POST` | `/api/timestral-udf` | ClickHouse Cloud `url()` / ngrok HTTP UDF bridge: `GET /api/timestral-udf?series_id=ERCOT_SYSTEM&as_of=2020-06-08T06:00:00&horizon=48` streams raw `JSONEachRow` NDJSON (1 row per forecast step, 21 quantiles per row) for `SELECT * FROM url('https://<tunnel>/api/timestral-udf?...', 'JSONEachRow')`; `POST` accepts custom `{series_id, forecast_origin, horizon, history[]}` |

---

## Example `POST /api/run`

```json
{
  "as_of": "2020-06-08T06:00:00",
  "horizon": 48,
  "window_hours": 2,
  "monthly_hours_used": 4,
  "tariff_4cp_usd_per_mw_year": 70000,
  "flexible_mw": 40,
  "curtailment_cost_usd_per_mwh": 250,
  "monthly_curtailment_hour_budget": 18,
  "peaks_per_year": 4,
  "apply_cqr_conformal": true,
  "dry_run": false
}
```

Key fields returned:
- `run_id`, `langfuse_trace_id`, `langfuse_url` *(public judge-clickable trace!)*
- `orchestrator_mode` (`"live:mistral-large-4"`), `forecast_backend` (`"local_timestral_209m:cpu (83ms)"`)
- `total_cost_usd` (`~0.0015`), `elapsed_ms`
- `peak_forecast`: `{target_timestamp, q05_mw, q10_mw, q50_mw, q90_mw, q95_mw, p_exceed_monthly_max, cost_threshold_c_star}`
- `initial_critic` (`verdict: "VETO"`, `constraints_pass: false`, `blocked_job_ids`)
- `final_critic` (`verdict: "GO"`, `constraints_pass: true`, `safe_mw: 25.0`, `expected_net_value_usd`)
- `operator_prescription`, `agent_turns[]`, `zonal_stress[]`, `zone_forecasts[]` (8 Texas zones from joint multivariate `(1,8,336)` Timestral-209M with `gpu_hub_label`, `stress_ratio`, `stress_level` for the Texas Choropleth), `joint_multivariate_latency_ms`, `avoided_peaker_tco2`, `cqr_applied`, `langfuse_scores[]`, `sql`, `forecast_series[]`.

## Example `POST /api/hitl`

```json
{
  "run_id": "ercot4cp-c2ae7d8578",
  "langfuse_trace_id": "ff97b6235470d256a1baf440cde37b92",
  "decision": "APPROVED",
  "safe_mw": 25.0,
  "operator_note": "Approved 25 MW checkpointed batch shed in sandbox"
}
```
