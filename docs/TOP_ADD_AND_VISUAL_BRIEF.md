# Top-Add Specifications & Visual Polish Brief (COUPE LES GPU / Optimistral)

> **Ownership guard:** **Thé Phiet (`SpaceSpectreTP`)** owns all ML/backtest/ablation calculations (`src/run_backtest_real.py`, `src/forecast*.py`, `scripts/run_2024_ood_stress.py`, weather ablation compute). Parallel UI/Slide/Doc agents MUST NOT modify backend math or overwrite calculation scripts — wire only to frozen JSON/API contracts.

---

## 1. TOP ADD #1 — Joint Multivariate 8-Zones + ISA-101 Texas SVG Choropleth (+4.5 pts: Track 3 + ClickHouse Scale + UI)

- **Track 3 alignment:** Brief explicitly asks to forecast *"grid zones together"*.
- **Backend contract (Thé Phiet / S2):**
  - Run **Timestral-209M joint multivariate `(1, 8, 336)`** across all 8 ERCOT weather zones in a single forward pass (~220–250 ms CPU), while keeping **`ERCOT_SYSTEM` strictly univariate** for the 4CP curtailment decision (**never sum zonal `q90` quantiles**).
  - Persist all 9 series × 48h = 432 rows/run into ClickHouse `forecasts`.
  - Expose `zone_forecasts` in `/api/run` (each zone carrying `zone_id`, `gpu_hub_label`, `current_mw`, `peak_q50_mw`, `peak_q90_mw`, `peak_timestamp`, `hist_p95_mw`, `stress_ratio = peak_q90_mw / hist_p95_mw`, `stress_level = NORMAL | ELEVATED | CRITICAL`).
  - Canonical Texas AI/GPU Hub callouts:
    - `WEST · Abilene`
    - `NORTH_C · Dallas–Fort Worth`
    - `COAST · Houston`
    - `SOUTH_C · Austin / San Antonio`
- **UI visual target (S5 / Claude):**
  - Render an **ISA-101 Dark Control-Room SVG Choropleth Map of Texas (8 zones)** directly to the **right of the 21-quantile fan chart**.
  - Strict ISA-101 color semantics: neutral muted slate (`< 94% p95`), amber (`94–102% p95`), crimson (`>= 102% p95`), with GPU hub labels and hover tooltip showing `q90` + stress ratio.

---

## 2. TOP ADD #2 — NASA POWER Satellite Weather + ClickHouse `ASOF JOIN` + 3-Arm Ablation (Measured on 20 Summer 2020 Origins)

- **Why it closes the scientific loop:** Both the 2018–2020 honest misses (`2019-07-30`, `2020-09-01 14:30 CT`) and the 2024 OOD stress test (`0/3` load-only threshold crossings at the 3 audited official peaks; July unavailable) show that operational weather covariates are the #1 next upgrade.
- **ClickHouse DDL & SQL (`ercot_weather_nasa` + `ASOF JOIN`):**
  - Table `ercot_weather_nasa` (`station_id LowCardinality(String)`, `timestamp DateTime`, `temp_c Float64`, `solar_wm2 Float64`, `rel_humidity Float64`, `ORDER BY (station_id, timestamp)` — **`9,720`** real hourly NASA POWER MERRA-2/CERES rows across DFW, Houston, and Austin converted UTC → `America/Chicago` CT).
  - Real ClickHouse SQL **`ASOF LEFT JOIN`** joining `ercot_system_hourly` and `ercot_weather_nasa` (equi-joined on `'ERCOT_SYSTEM' AS region_key`), displayed verbatim in `GET /api/weather-ablation`.
- **Isolated 3-Arm Ablation (`src/weather_ablation.py` → `data/weather_ablation_2020.json` + `GET /api/weather-ablation`, zero impact on main 100% causal load-only replay):**

| Timestral-209M Arm | Causal Integrity | Summer 2020 (20 origins · 48h MAE & `q10–q90` cov) | Sept 1, 2020 Spotlight (14:30 CT official peak) |
|---|---|---|---|
| `load_only` (univariate) | 100% causal (main replay) | MAE **2,455.7 MW** · cov **76.8%** | 48h MAE **8,385 MW** (predicts 17:00 CT, window 16:00–18:00 CT; misses 14:30 CT) |
| `past_nasa_causal` (`past_covariates <= as_of`) | **100% causal** | MAE **1,880.7 MW (−23.4%)** · cov **88.0%** | 48h MAE **5,535 MW (−34%)** — cuts load error substantially, while predicted peak stays 17:00 CT (dispatch window `16:00–18:00` opens 90 min after the 14:30 CT settlement; 2h late vs 15:00 hourly peak) |
| `nwp_day_ahead_proxy` (`known_covariates`: observed NASA + HRRR noise `σ_T=1.2°C`, `σ_SW=75 W/m²`) | Explicitly labeled noisy day-ahead NWP proxy (uses future observed weather + noise) | MAE **1,686.8 MW (−31.3%)** · cov **99.4%** | 48h MAE **3,822 MW (−54%)** — cuts load error in half, while predicted peak stays 17:00 CT (window `16:00–18:00` still opens 90 min after 14:30 CT settlement) |

- **Defensible live demo wording:** *"Across 20 Summer 2020 origins joined via ClickHouse `ASOF LEFT JOIN`, strictly causal past NASA satellite weather reduced 48-hour MAE by **23.4%** (`2,455.7 → 1,880.7 MW`). On September 1 it cut load error by 34% (`54%` with noisy day-ahead NWP proxy) while the 16:00–18:00 CT dispatch window still opened 90 minutes after the unusual 14:30 CT settlement (predicted 17:00 vs 15:00 hourly peak)."*

- **UI visual target (S5 / Claude):**
  - Dedicated **"Satellite Weather Ablation (3 Arms)"** card in the Backtest / Evidence tab with side-by-side MAE / Peak-Timing bars, explicit causality badges (`100% CAUSAL` vs `NOISY NWP PROXY`), and expandable ClickHouse `ASOF JOIN` SQL snippet.

---

## 3. Visual & Aesthetic Upgrade Playbook ("Optimistral" — Inspired Directly by `gridshield-ahead-of-time/frontend/`)

Follow the exact **Optimistral** design language established in `gridshield-ahead-of-time/frontend/` (`index.html`, `styles.css`, `app.js`) & [`slides/ART_DIRECTION.md`](../slides/ART_DIRECTION.md):

1. **Mistral AI Light Identity × Optimus Prime Armor Easter Egg:**
   - **Canvas:** Mistral warm cream paper (`--paper: #fffaeb`, `--paper-2: #fff3d1`, `--plate: #ffffff`, `--rule: #e6dabb`) with crisp black ink (`--ink: #000000`, `--ink-2: #4a4537`, `--ink-3: #847c68`).
   - **Five-band Mistral pixel-flame stripe:** `#FFD800 → #FFAF00 → #FF8205 → #FA500F → #E10500` (sticky header rule, hero left flame decal, marching flame loader, active tab underline, and primary CTA bar).
   - **Optimus Prime Easter Egg:** The hero prescription plate is a **Prime-blue chamfered armor plate** (`linear-gradient(160deg, #2457e6 0%, #1d4ed8 38%, #0f2c8c 100%)`) with octagonal chamfered corners (`clip-path: polygon(...)`), 9×9 pixel `brand-mark`, *"by Optimistral"* subtitle, and *"Roll out · run 5 agents"* primary button.
   - **Strict semantic palette:** Blue (`#1d4ed8`) = Timestral forecast data · Flame = Action · Green (`#007a52`) = Critic GO · Red (`#d00400`) = Critic VETO / Google SRE L2 Red Button (`Pause all`).
   - **Typography:** `Archivo` (variable width/weight, stretched display headings `font-stretch: 122%`) + `JetBrains Mono` + `font-variant-numeric: tabular-nums` on every numeric value.
2. **Decision-First Above-the-Fold Hero (Beat 4 First):**
   - Sticky command bar: `Brand`, `Scenario`, `As of`, `Regime (4CP ↔ 12CP PUCT 58000)`, 4 live stack chips (`ClickHouse`, `Timestral-209M`, `Mistral`, `Langfuse`), `Roll out`, and permanent **`Pause all`** Red Button.
   - Prime-blue hero armor plate: 1-line prescription + **Peak Quantile Strip (`q05–q95`)** + **Probability Gauge (`P(exceed)` vs `c*`)** + Economic KPIs (`Expected net`, `Saved if peak hits`, `Curtailment cost`, `Avoided peaker tCO₂`) + **Online CQR toggle** + **Editable Hypotheses Drawer** + docked white **HITL Sign-Off Gate** (`Approve`, `Halve`, `Hold`) locked whenever Critic != `GO`.
3. **Hero Visual Pair (Beat 3):**
   - Left (62%): **Interactive SVG 21-Quantile Fan Chart** (`q05–q95`, `q10–q90`, `q50` Prime-blue curve, realized ERCOT load, causal monthly max dashed flame line, flame-hatched curb window, hover HUD tooltip).
   - Right (38%): **Texas 8-Zone ERCOT SVG Choropleth Map** (styled in the Optimistral cream/Prime/flame palette) displaying zonal stress & GPU hubs (`WEST · Abilene`, `NORTH_C · Dallas`, `COAST · Houston`, `SOUTH_C · Austin/SA`) + math guard (*"4CP decision stays strictly ERCOT_SYSTEM univariate"*).
4. **Before/After Critic VETO Diff Plate:**
   - Draft #1 (`VETO`, red left bar, struck-through Tier 3 SLA `prod-api-tier0` & stale checkpoint) vs Draft #2 (`GO`, emerald left bar, safe Flex 1–3 jobs only) with `Synthetic registry (is_synthetic=True)` badge.
5. **Evidence Tabs + Persistent Right Agent Trace Rail (Beats 1, 2, 5):**
   - Tabs: **Backtest & Honest Misses** (Online CQR `9/12, +$4.68M` policy bars + John's 4 S2 PNG figures + Satellite Weather Ablation 3-arm card) | **2024 OOD (`85.6 GW`)** | **ClickHouse SQL & 8 Zones** | **Langfuse Evals & Cost**.
   - Sticky right rail (`410px`): wall time, LLM cost (`$/run`), `tCO₂`, agent latency waterfall, chamfered ReAct stepper with `unfold` transform animation, and direct clickable Langfuse trace button.
