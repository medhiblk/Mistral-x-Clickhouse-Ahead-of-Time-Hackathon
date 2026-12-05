/* ==========================================================================
   COUPE LES GPU · by Optimistral — ERCOT 4CP GPU-Flex Prescriptive Dispatch Cockpit
   Zero-dependency vanilla JS wired to src/api.py:
     GET  /api/health · /api/scenarios · /api/backtest · /api/ood2024 · /api/weather-ablation
     POST /api/run    · /api/hitl
   Background animator hook (optimus_bg.js) listens for:
     optimus:rollout · optimus:veto · optimus:go
   ========================================================================== */

(() => {
  "use strict";

  const DEFAULT_SCENARIO = "slide13_2020_06_08";
  const DEFAULT_HYP = {
    tariff_4cp_usd_per_mw_year: 70000,
    curtailment_cost_usd_per_mwh: 250,
    monthly_curtailment_hour_budget: 18,
    peaks_per_year: 4,
    flexible_mw: 40,
    window_hours: 2,
    monthly_hours_used: 4,
  };
  const C_STAR_FLOOR = 0.25; // mirrors src/agents.py: c* = max(C_curtail / C_peak, 0.25)
  const PEAKER_TCO2_PER_MWH = 0.48; // EconomicConfig.marginal_peaker_tco2_per_mwh default
  const GPUS_PER_MW = 700; // EconomicConfig: 40 MW flex ~= 28,000 GPUs
  // InMemoryERCOTStore dry-run fixture only covers 2020-08-01 .. 2020-08-16 (synthetic summer curve)
  const FIXTURE_START = "2020-08-02T00:00:00";
  const FIXTURE_END = "2020-08-16T23:00:00";
  const FIXTURE_AS_OF = "2020-08-12T06:00:00";
  const LIVE_TIMEOUT_MS = 180000;

  // Real Langfuse Experiment URLs (README.md "Live Verified Proof Links" — 8 side-by-side runs)
  const LANGFUSE_EXPERIMENTS = [
    { name: "ercot-4cp-timestral-2880h-long-ctx-10of12", label: "Timestral 2,880h (4-mo ctx)", hits: "10/12 hits", net: 5500000, url: "https://cloud.langfuse.com/project/cmxacpdoh00g0ad0eba49uq2s/experiments/results?baseline=b419b8561df750b5", best: true },
    { name: "ercot-4cp-timestral-2880h-cqr-10of12", label: "Timestral 2,880h + CQR", hits: "10/12 hits", net: 5340000, url: "https://cloud.langfuse.com/project/cmxacpdoh00g0ad0eba49uq2s/experiments/results?baseline=238d26fbf4a2b58e" },
    { name: "ercot-4cp-timestral-720h-calendar-cov-9of12", label: "Timestral 720h + calendar cov", hits: "9/12 hits", net: 4820000, url: "https://cloud.langfuse.com/project/cmxacpdoh00g0ad0eba49uq2s/experiments/results?baseline=d9f1b8e5e9626ee9" },
    { name: "ercot-4cp-timestral-21q-cqr-conformal", label: "Timestral 720h + Online CQR", policy: "timestral_21q_cqr_c_star", url: "https://cloud.langfuse.com/project/cmxacpdoh00g0ad0eba49uq2s/experiments/results?baseline=034861a27c1be54a" },
    { name: "ercot-4cp-timestral-21q-c-star", label: "Timestral 720h · raw c*", policy: "timestral_c_star_causal", url: "https://cloud.langfuse.com/project/cmxacpdoh00g0ad0eba49uq2s/experiments/results?baseline=e669a415c2856372" },
    { name: "ercot-4cp-timestral-q50-median", label: "Timestral q50 median", policy: "timestral_q50", url: "https://cloud.langfuse.com/project/cmxacpdoh00g0ad0eba49uq2s/experiments/results?baseline=7be6c21961e155c9" },
    { name: "ercot-4cp-naive-fixed-16-19", label: "Naive fixed 16–19h", policy: "naive_fixed_16_19", url: "https://cloud.langfuse.com/project/cmxacpdoh00g0ad0eba49uq2s/experiments/results?baseline=b89574e3b642ca88" },
    { name: "ercot-4cp-seasonal-j7", label: "Seasonal J-7", policy: "seasonal_j7", url: "https://cloud.langfuse.com/project/cmxacpdoh00g0ad0eba49uq2s/experiments/results?baseline=53883e6409af9aa2" },
  ];
  const REFERENCE_TRACE_URL = "https://cloud.langfuse.com/project/cmxacpdoh00g0ad0eba49uq2s/traces/0d7c855443a7c961b10b0cacf20b793b";

  const POLICY_LABELS = {
    timestral_21q_cqr_c_star: ["Timestral 21q + Online CQR", "P(exceed) > c* · ours"],
    timestral_c_star_causal: ["Timestral 21q · raw c*", "Causal running max"],
    timestral_q90_raw_rm: ["Timestral q90 > max", "Upper-tail threshold"],
    timestral_q50: ["Timestral q50", "Median-only baseline"],
    naive_fixed_16_19: ["Naive fixed 16–19h", "Static afternoon rule"],
    seasonal_j7: ["Seasonal J-7", "Same hour last week"],
  };

  const state = {
    scenarios: [],
    backtest: null,
    ood: null,
    wx: null,
    tsAblation: null,
    run: null,
    runDry: false,
    runScenario: null,
    hypActive: { ...DEFAULT_HYP },
    mode: "live",
    running: false,
    pendingRun: false,
    paused: false,
    hitl: null,
    hitlBusy: false,
    runTimer: null,
    selZone: null,
  };

  // ------------------------------------------------------------------------
  // Utilities & formatters
  // ------------------------------------------------------------------------
  const $ = (id) => document.getElementById(id);
  const isNum = (v) => v !== null && v !== undefined && v !== "" && Number.isFinite(Number(v));

  function esc(v) {
    return String(v ?? "")
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  }
  const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
  function fmtN(v, d = 0) {
    if (!isNum(v)) return "—";
    return Number(v).toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d });
  }
  const fmtGw = (v, d = 1) => (isNum(v) ? `${(Number(v) / 1000).toFixed(d)} GW` : "—");
  const fmtPct = (p, d = 1) => (isNum(p) ? `${(Number(p) * 100).toFixed(d)}%` : "—");
  function fmtUsd(v, signed = false) {
    if (!isNum(v)) return "—";
    const n = Number(v);
    const s = Math.abs(n).toLocaleString("en-US", { maximumFractionDigits: 0 });
    if (n < 0) return `−$${s}`;
    return signed && n > 0 ? `+$${s}` : `$${s}`;
  }
  function fmtUsdM(v) {
    if (!isNum(v)) return "—";
    const n = Number(v);
    const a = Math.abs(n);
    const body = a >= 1e6 ? `$${(a / 1e6).toFixed(2)}M` : a >= 1e3 ? `$${(a / 1e3).toFixed(0)}k` : `$${a.toFixed(0)}`;
    return n < 0 ? `−${body}` : n > 0 ? `+${body}` : body;
  }
  function fmtCost(v) {
    if (!isNum(v)) return "—";
    const n = Number(v);
    return n > 0 && n < 0.001 ? `$${n.toFixed(5)}` : `$${n.toFixed(4)}`;
  }
  function fmtMs(ms) {
    if (!isNum(ms)) return "—";
    const n = Number(ms);
    return n >= 1000 ? `${(n / 1000).toFixed(2)} s` : `${n.toFixed(n < 10 ? 1 : 0)} ms`;
  }
  const fmtTs = (s) => (s ? String(s).replace("T", " ").slice(0, 16) : "—");
  const hhmm = (s) => (s ? String(s).replace("T", " ").slice(11, 16) : "—");
  function parseTs(s) {
    if (!s) return NaN;
    const clean = String(s).trim().replace(" ", "T").slice(0, 19);
    return Date.parse(clean.length === 16 ? `${clean}:00Z` : `${clean}Z`);
  }
  function svgEl(tag, attrs = {}, text = null) {
    const el = document.createElementNS("http://www.w3.org/2000/svg", tag);
    for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, String(v));
    if (text !== null) el.textContent = text;
    return el;
  }
  function emit(name) {
    try { window.dispatchEvent(new CustomEvent(name)); } catch { /* old browsers */ }
  }

  async function apiFetch(url, options = {}, timeoutMs = 0) {
    const ctrl = timeoutMs ? new AbortController() : null;
    const timer = ctrl ? setTimeout(() => ctrl.abort(), timeoutMs) : null;
    try {
      const resp = await fetch(url, {
        ...options,
        headers: { "Content-Type": "application/json", ...(options.headers || {}) },
        signal: ctrl ? ctrl.signal : undefined,
      });
      const text = await resp.text();
      let data = null;
      try { data = text ? JSON.parse(text) : null; } catch { data = { error: text || `HTTP ${resp.status}` }; }
      if (!resp.ok) {
        const err = new Error(data?.error || data?.detail || `HTTP ${resp.status}`);
        err.status = resp.status;
        throw err;
      }
      return data;
    } catch (e) {
      if (e?.name === "AbortError") throw new Error(`timed out after ${Math.round(timeoutMs / 1000)} s`);
      throw e;
    } finally {
      if (timer) clearTimeout(timer);
    }
  }

  function showBanner(html, kind = "warn") {
    const el = $("global-banner");
    if (!el) return;
    el.className = `banner${kind === "danger" ? " is-danger" : kind === "info" ? " is-info" : ""}`;
    el.innerHTML = html;
    el.hidden = false;
  }
  function hideBanner() {
    const el = $("global-banner");
    if (el) el.hidden = true;
  }
  function setChip(id, chipState, label) {
    const el = $(id);
    if (!el) return;
    el.dataset.state = chipState;
    const span = el.querySelector("span");
    if (span && label) span.textContent = label;
    el.title = label || "";
  }

  // ------------------------------------------------------------------------
  // 9x9 pixel brand mark (Prime helmet × Mistral flame crest)
  // ------------------------------------------------------------------------
  function renderBrandMark() {
    const svg = $("brand-mark");
    if (!svg) return;
    const pal = { B: "#1d4ed8", D: "#0f2c8c", N: "#0b1b4d", S: "#e2e8f0", C: "#38bdf8", 1: "#ffd800", 2: "#ffaf00", 3: "#ff8205", 4: "#fa500f", 5: "#e10500" };
    const grid = [
      "..BB1BB..",
      ".B12221B.",
      "B233S332B",
      "B34SNS43B",
      "B44N.N44B",
      "DB55C55BD",
      ".DBNNNBD.",
      "..DBNBD..",
      "...DDD...",
    ];
    svg.innerHTML = "";
    grid.forEach((row, y) => {
      for (let x = 0; x < row.length; x++) {
        const fill = pal[row[x]];
        if (fill) svg.appendChild(svgEl("rect", { x, y, width: 1, height: 1, fill }));
      }
    });
  }

  // ------------------------------------------------------------------------
  // Hypotheses & economics (mirrors src/contracts.py EconomicConfig)
  // ------------------------------------------------------------------------
  function readHyp() {
    const num = (id, def, lo, hi) => {
      const v = parseFloat($(id)?.value);
      return clamp(Number.isFinite(v) ? v : def, lo, hi);
    };
    return {
      tariff_4cp_usd_per_mw_year: num("h-tariff", DEFAULT_HYP.tariff_4cp_usd_per_mw_year, 1000, 500000),
      curtailment_cost_usd_per_mwh: num("h-cost", DEFAULT_HYP.curtailment_cost_usd_per_mwh, 1, 20000),
      monthly_curtailment_hour_budget: Math.round(num("h-budget", DEFAULT_HYP.monthly_curtailment_hour_budget, 1, 200)),
      peaks_per_year: Number($("h-peaks")?.value) === 12 ? 12 : 4,
      flexible_mw: num("h-flex", DEFAULT_HYP.flexible_mw, 1, 500),
      window_hours: Math.round(num("h-window", DEFAULT_HYP.window_hours, 1, 4)),
      monthly_hours_used: num("h-used", DEFAULT_HYP.monthly_hours_used, 0, 200),
    };
  }
  function writeHyp(h) {
    $("h-tariff").value = h.tariff_4cp_usd_per_mw_year;
    $("h-cost").value = h.curtailment_cost_usd_per_mwh;
    $("h-budget").value = h.monthly_curtailment_hour_budget;
    $("h-peaks").value = String(h.peaks_per_year);
    $("h-flex").value = h.flexible_mw;
    $("h-window").value = String(h.window_hours);
    $("h-used").value = h.monthly_hours_used;
  }
  const sameHyp = (a, b) => Object.keys(DEFAULT_HYP).every((k) => Number(a[k]) === Number(b[k]));
  function cStarOf(h, hours) {
    const perMwPeak = h.tariff_4cp_usd_per_mw_year / h.peaks_per_year;
    const raw = perMwPeak > 0 ? Math.min(1, (hours * h.curtailment_cost_usd_per_mwh) / perMwPeak) : 1;
    return { raw, cStar: Math.max(raw, C_STAR_FLOOR) };
  }

  function computeEcon() {
    const run = state.run;
    const form = readHyp();
    const preview = Boolean(run) && !sameHyp(form, state.hypActive);
    const h = run && !preview ? state.hypActive : form;
    const fin = run?.final_critic;
    const isGo = fin?.verdict === "GO" && Boolean(fin?.constraints_pass);
    const hours = preview || !run ? h.window_hours : Number(run.window?.hours ?? h.window_hours);
    let safeMw = isGo ? Number(fin.safe_mw || 0) : 0;
    if (preview) safeMw = Math.min(safeMw, h.flexible_mw);
    const p = Number(run?.peak_forecast?.p_exceed_monthly_max ?? 0);
    const perMwPeak = h.tariff_4cp_usd_per_mw_year / h.peaks_per_year;
    const { raw, cStar: cFormula } = cStarOf(h, hours);
    const cStar = run && !preview && isNum(run.peak_forecast?.cost_threshold_c_star)
      ? Number(run.peak_forecast.cost_threshold_c_star) : cFormula;
    const gross = safeMw * perMwPeak;
    const cost = safeMw * hours * h.curtailment_cost_usd_per_mwh;
    const net = p * gross - cost;
    const tco2 = run && !preview && isNum(run.avoided_peaker_tco2)
      ? Number(run.avoided_peaker_tco2) : safeMw * hours * PEAKER_TCO2_PER_MWH;
    return { h, preview, isGo, hours, safeMw, p, perMwPeak, cRaw: raw, cStar, gross, cost, net, tco2 };
  }

  function renderHypSummary() {
    const f = readHyp();
    const { raw, cStar } = cStarOf(f, f.window_hours);
    $("hyp-kwmo").textContent = `≈ $${(f.tariff_4cp_usd_per_mw_year / 12000).toFixed(2)}/kW·mo`;
    $("hyp-gpus").textContent = `≈ ${fmtN(f.flexible_mw * GPUS_PER_MW)} GPUs`;
    $("hyp-cstar").textContent = `${fmtPct(cStar)} (raw ${fmtPct(raw)} → 25% floor)`;
    $("hyp-exposure").textContent = fmtUsd((f.tariff_4cp_usd_per_mw_year / f.peaks_per_year) * f.flexible_mw);
    const a = state.run ? state.hypActive : f;
    $("hyp-summary").textContent =
      `$${fmtN(a.tariff_4cp_usd_per_mw_year)}/MW·yr · ${a.peaks_per_year}CP · $${fmtN(a.curtailment_cost_usd_per_mwh)}/MWh · ` +
      `${fmtN(a.flexible_mw)} MW flex · ${a.window_hours} h window · ${fmtN(a.monthly_hours_used, 1)}/${a.monthly_curtailment_hour_budget} h used`;
    $("hyp-preview").hidden = !(state.run && !sameHyp(f, state.hypActive));
  }

  function renderGaugeAndKpis() {
    const e = computeEcon();
    renderHypSummary();
    const run = state.run;
    $("gauge-p").textContent = run ? fmtPct(e.p) : "—";
    $("gauge-fill").style.width = `${run ? clamp(e.p * 100, 0.5, 100) : 0}%`;
    $("gauge-cstar").style.left = `${clamp(e.cStar * 100, 1, 99)}%`;
    $("gauge-cstar-label").textContent = `c* ${fmtPct(e.cStar)}`;
    const gv = $("gauge-verdict");
    if (run) {
      const over = e.p > e.cStar;
      gv.textContent = over ? "ACT · P > c*" : "HOLD · P ≤ c*";
      gv.className = `tag tag-on-dark ${over ? "is-go" : "is-hold"}`;
      $("gauge-note").innerHTML =
        `Margin <b>${e.p >= e.cStar ? "+" : "−"}${(Math.abs(e.p - e.cStar) * 100).toFixed(1)} pp</b> · ` +
        `c* = max(${e.hours} h × $${fmtN(e.h.curtailment_cost_usd_per_mwh)} ÷ $${fmtN(e.perMwPeak)}, 25% floor) = max(${fmtPct(e.cRaw)}, 25%)`;
    } else {
      gv.textContent = "—";
      gv.className = "tag tag-on-dark";
    }
    const net = $("kpi-net");
    net.textContent = run ? fmtUsd(e.net, true) : "—";
    net.className = `num ${e.net > 0 ? "is-pos" : e.net < 0 ? "is-neg" : ""}`;
    $("kpi-gross").textContent = run ? fmtUsd(e.gross) : "—";
    $("kpi-gross-sub").textContent = `${fmtN(e.safeMw, 1)} MW × $${fmtN(e.perMwPeak)}/MW·peak`;
    $("kpi-cost").textContent = run ? (e.cost > 0 ? `−${fmtUsd(e.cost)}` : "$0") : "—";
    $("kpi-cost-sub").textContent = `${fmtN(e.safeMw, 1)} MW × ${e.hours} h × $${fmtN(e.h.curtailment_cost_usd_per_mwh)}`;
    $("kpi-co2").textContent = run ? `${fmtN(e.tco2, 1)} tCO₂` : "—";
  }

  // ------------------------------------------------------------------------
  // Health, scenarios, backtest, OOD
  // ------------------------------------------------------------------------
  async function loadHealth() {
    const pill = $("health-pill");
    try {
      const h = await apiFetch("/api/health", {}, 8000);
      const ok = String(h?.status || "").toLowerCase() === "ok";
      pill.dataset.state = ok ? "ok" : "fault";
      $("health-label").textContent = ok ? `API live · ${String(h.track || "Track 3").replace(" - ", " · ")}` : "API degraded";
    } catch {
      pill.dataset.state = "fault";
      $("health-label").textContent = "API offline";
    }
  }

  async function loadScenarios() {
    const sel = $("scenario-select");
    try {
      const data = await apiFetch("/api/scenarios", {}, 10000);
      state.scenarios = Array.isArray(data?.scenarios) ? data.scenarios : [];
    } catch (err) {
      state.scenarios = [];
      showBanner(`Could not load scenarios: ${esc(err.message)}`, "danger");
    }
    sel.innerHTML = state.scenarios.map((s) => `<option value="${esc(s.id)}">${esc(s.label)}</option>`).join("");
    const def = state.scenarios.find((s) => s.id === DEFAULT_SCENARIO) || state.scenarios[0];
    if (def) sel.value = def.id;
    updateAsOfReadout();
  }
  const currentScenario = () => state.scenarios.find((s) => s.id === $("scenario-select")?.value) || null;
  function updateAsOfReadout() {
    const s = currentScenario();
    $("as-of-readout").textContent = s ? fmtTs(s.as_of) : "—";
  }

  async function loadBacktest() {
    try {
      state.backtest = await apiFetch("/api/backtest", {}, 45000);
      renderBacktest();
      renderSqlStatic();
      renderExperiments();
      const v = state.backtest?.clickhouse_sql_views || {};
      setChip("chip-ch", v.connected ? "ok" : "warn", v.connected ? "ClickHouse Cloud :443" : "ClickHouse cached");
      if (state.run) { renderTexasMap(); renderCriticDiff(); }
    } catch (err) {
      $("bt-lede").textContent = `Backtest unavailable: ${err.message}`;
      setChip("chip-ch", "fault", "ClickHouse error");
    }
  }

  async function loadOod() {
    try {
      state.ood = await apiFetch("/api/ood2024", {}, 15000);
      renderOod();
    } catch (err) {
      $("ood-body").innerHTML = `<p class="empty">2024 OOD stress test unavailable: ${esc(err.message)}</p>`;
    }
  }

  async function loadWeatherAblation() {
    try {
      state.wx = await apiFetch("/api/weather-ablation", {}, 15000);
    } catch (err) {
      state.wx = { available: false, note: err.status === 404 ? "Endpoint /api/weather-ablation not deployed on this server." : err.message };
    }
    renderWeatherAblation();
  }

  async function loadTimestralAblation() {
    try {
      state.tsAblation = await apiFetch("/api/timestral-ablation", {}, 15000);
    } catch (err) {
      state.tsAblation = { available: false, note: err.message };
    }
    renderTimestralAblation();
  }

  // ------------------------------------------------------------------------
  // Pipeline run (live → automatic single dry-run retry fallback)
  // ------------------------------------------------------------------------
  const inFixture = (iso) => {
    const t = parseTs(iso);
    return t >= parseTs(FIXTURE_START) && t <= parseTs(FIXTURE_END);
  };

  function buildRunBody(asOf, h, dry) {
    return {
      as_of: asOf,
      horizon: 48,
      series_id: "ERCOT_SYSTEM",
      window_hours: h.window_hours,
      monthly_hours_used: h.monthly_hours_used,
      tariff_4cp_usd_per_mw_year: h.tariff_4cp_usd_per_mw_year,
      flexible_mw: h.flexible_mw,
      curtailment_cost_usd_per_mwh: h.curtailment_cost_usd_per_mwh,
      monthly_curtailment_hour_budget: h.monthly_curtailment_hour_budget,
      peaks_per_year: h.peaks_per_year,
      apply_cqr_conformal: Boolean($("cqr-toggle")?.checked),
      dry_run: dry,
    };
  }

  function setRunningUi(on) {
    const btn = $("run-btn");
    btn.disabled = on;
    btn.classList.toggle("is-running", on);
    $("run-btn-label").textContent = on ? "Rolling out…" : "Roll out · run 5 agents";
    $("fan-loading").hidden = !on;
    if (on) $("fan-loading-text").textContent = state.mode === "live"
      ? "Mistral Large 4 → ClickHouse → Timestral-209M → Critic…"
      : "Dry-run sandbox fixture…";
  }

  function renderRunningTrace(label, asOf) {
    const stages = [
      ["trigger", "Trigger", `${label} · cutoff ${fmtTs(asOf)} CT`],
      ["orchestrator", "Orchestrator · mistral-large-4", "Choosing series + horizon via traced tool calls…"],
      ["data", "Data Agent · ClickHouse Cloud", "SUM(load) over 8 Texas zones up to AS_OF…"],
      ["forecast", "Forecast Agent · Timestral-209M", "48 h × 21 native quantiles (+ online CQR)…"],
      ["critic", "Code Critic · deterministic", "SLA, checkpoint age, budget, c* checks…"],
      ["drafter", "Drafter · ministral + HITL gate", "Preparing operator prescription…"],
    ];
    let active = 1;
    const draw = () => {
      $("stepper").innerHTML = stages.map(([role, title, sub], i) => {
        const cls = i < active ? "" : i === active ? "is-active" : "is-queued";
        const tag = i < active ? "Done" : i === active ? "Active" : "Queued";
        return `<li class="node r-${role} ${cls}"><div class="node-icon">${iconSvg(role)}</div>` +
          `<div class="node-card"><div class="node-top"><span class="node-title">${esc(title)}</span><span class="tag ${i === active ? "is-cyan" : ""}">${tag}</span></div>` +
          `<p class="node-sum">${esc(sub)}</p></div></li>`;
      }).join("");
    };
    draw();
    clearInterval(state.runTimer);
    state.runTimer = setInterval(() => { active = Math.min(stages.length - 1, active + 1); draw(); }, 1400);
  }

  async function runPipeline() {
    if (state.running) {
      state.pendingRun = true;
      return;
    }
    state.pendingRun = false;
    const scenario = currentScenario();
    if (!scenario) { showBanner("No scenario available — is <code>/api/scenarios</code> reachable?", "danger"); return; }
    state.running = true;
    emit("optimus:rollout");
    const hyp = readHyp();
    const wantDry = state.mode === "dry";
    setRunningUi(true);
    syncHitl();
    if (!state.paused) hideBanner();
    renderRunningTrace(scenario.label, scenario.as_of);

    let result = null;
    let usedDry = wantDry;
    let notice = null;
    const body = buildRunBody(scenario.as_of, hyp, wantDry);
    if (wantDry && !inFixture(body.as_of)) {
      body.as_of = FIXTURE_AS_OF;
      notice = ["info", `Dry-run mode uses the offline synthetic sandbox curve (Aug 1–16 2020 fixture) — as_of moved to <b>${fmtTs(FIXTURE_AS_OF)}</b>. No LLM, no ClickHouse writes. Switch to <b>Live</b> for the real scenario.`];
    }
    try {
      result = await apiFetch("/api/run", { method: "POST", body: JSON.stringify(body) }, wantDry ? 60000 : LIVE_TIMEOUT_MS);
    } catch (err) {
      if (!wantDry) {
        showBanner(`Live <code>/api/run</code> failed (${esc(err.message)}). Retrying once in dry-run sandbox…`);
        const fb = { ...body, dry_run: true, as_of: inFixture(body.as_of) ? body.as_of : FIXTURE_AS_OF };
        try {
          result = await apiFetch("/api/run", { method: "POST", body: JSON.stringify(fb) }, 60000);
          usedDry = true;
          notice = ["warn",
            `<b>Live pipeline unavailable</b> (${esc(err.message)}). Showing the offline <b>dry-run sandbox fixture</b> ` +
            `(synthetic Aug 2020 curve, as_of ${esc(fmtTs(fb.as_of))} CT — deterministic agents, no LLM, no ClickHouse writes). ` +
            `Press <b>Roll out</b> to retry live.`];
        } catch (err2) {
          notice = ["danger", `Pipeline failed live (${esc(err.message)}) and in dry-run fallback (${esc(err2.message)}).`];
        }
      } else {
        notice = ["danger", `Dry-run pipeline error: ${esc(err.message)}`];
      }
    }

    clearInterval(state.runTimer);
    state.running = false;
    setRunningUi(false);
    if (result) {
      state.run = result;
      state.runDry = usedDry;
      state.runScenario = scenario;
      state.hypActive = hyp;
      state.hitl = null;
      renderRun();
      if (result.initial_critic?.verdict === "VETO") emit("optimus:veto");
      if (result.final_critic?.verdict === "GO") setTimeout(() => emit("optimus:go"), 1100);
    } else if (!state.run) {
      $("rx-headline").textContent = "No run available";
      $("stepper").innerHTML = '<li class="empty">Pipeline did not return a run.</li>';
    } else {
      renderRail();
    }
    if (notice) showBanner(notice[1], notice[0]);
    else if (state.paused) showRedBanner();
    syncHitl();
    if (state.pendingRun) {
      state.pendingRun = false;
      updateAsOfReadout();
      return runPipeline();
    }
  }

  function renderRun() {
    const run = state.run;
    $("as-of-readout").textContent = fmtTs(run.as_of_timestamp);
    const fb = String(run.forecast_backend || "");
    const mode = String(run.orchestrator_mode || "");
    setChip("chip-ts", /timestral/i.test(fb) && !state.runDry ? "ok" : "warn", /timestral/i.test(fb) && !state.runDry ? "Timestral-209M" : "Timestral fixture");
    setChip("chip-llm", /live/i.test(mode) ? "ok" : "warn", /live/i.test(mode) ? "Mistral Large 4" : "Mistral dry-run");
    setChip("chip-lf", run.langfuse_url && !state.runDry ? "ok" : "warn", run.langfuse_url && !state.runDry ? "Langfuse Cloud" : "Langfuse local");
    renderHero();
    renderGaugeAndKpis();
    renderFanChart();
    renderTexasMap();
    renderCriticDiff();
    renderSqlRun();
    renderLangfuse();
    renderRail();
  }

  // ------------------------------------------------------------------------
  // Beat 4 · Hero
  // ------------------------------------------------------------------------
  function renderHero() {
    const run = state.run;
    const fin = run.final_critic || {};
    const isGo = fin.verdict === "GO" && Boolean(fin.constraints_pass);
    document.querySelector(".armor")?.classList.toggle("is-hold", !isGo);
    const date = String(run.window?.start || "").slice(0, 10);
    $("rx-headline").textContent = isGo
      ? `Curb ${fmtN(fin.safe_mw, 0)} MW of flex GPUs · ${hhmm(run.window?.start)}–${hhmm(run.window?.end)} CT ${date}`
      : `Hold steady — Critic cleared no safe curtailment`;
    $("rx-prescription").textContent = run.operator_prescription || "—";

    const hv = $("hero-verdict");
    hv.textContent = `Critic ${fin.verdict || "—"}`;
    hv.className = `tag tag-on-dark ${fin.verdict === "GO" ? "is-go" : fin.verdict === "VETO" ? "is-veto" : "is-hold"}`;
    const hc = $("hero-cqr");
    hc.textContent = run.cqr_applied ? "Online CQR on" : "Raw 21q";
    hc.className = `tag tag-on-dark ${run.cqr_applied ? "is-cyan" : ""}`;
    const hm = $("hero-mode");
    hm.textContent = state.runDry ? "Dry-run fixture" : String(run.orchestrator_mode || "live");
    hm.className = `tag tag-on-dark ${state.runDry ? "is-hold" : "is-cyan"}`;

    renderQStrip();

    const gb = $("gate-badge");
    gb.textContent = `Critic ${fin.verdict || "—"} · pass=${fin.constraints_pass ? 1 : 0}`;
    gb.className = `tag ${fin.verdict === "GO" ? "is-go" : fin.verdict === "VETO" ? "is-veto" : "is-hold"}`;
    $("gate-mw").textContent = isGo ? fmtN(fin.safe_mw, 0) : "0";
    $("gate-window").textContent = `${date} · ${hhmm(run.window?.start)}–${hhmm(run.window?.end)} CT · ${fmtN(run.window?.hours, 0)} h · ${fmtN(Number(fin.safe_mw || 0) * GPUS_PER_MW)} GPUs`;
    $("btn-approve-mw").textContent = fmtN(fin.safe_mw, 0);
    $("btn-halve-mw").textContent = fmtN(Number(fin.safe_mw || 0) / 2, 1);
    $("hitl-receipt").hidden = true;
  }

  function renderQStrip() {
    const svg = $("qstrip-svg");
    const run = state.run;
    const pf = run?.peak_forecast;
    if (!svg || !pf) return;
    const q = { q05: +pf.q05_mw, q10: +pf.q10_mw, q50: +pf.q50_mw, q90: +pf.q90_mw, q95: +pf.q95_mw };
    const thr = Number(run.causal_4cp_threshold_mw);
    $("qstrip-ts").textContent = `${fmtTs(pf.target_timestamp)} CT`;
    $("qstrip-legend").textContent = `q05 ${fmtN(q.q05)} · q95 ${fmtN(q.q95)} MW`;
    const W = 560, H = 74, pl = 8, pr = 8;
    svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
    svg.innerHTML = "";
    const lo = Math.min(q.q05, thr) - 900, hi = Math.max(q.q95, thr) + 900;
    const x = (v) => pl + ((v - lo) / Math.max(500, hi - lo)) * (W - pl - pr);
    svg.appendChild(svgEl("rect", { x: pl, y: 30, width: W - pl - pr, height: 12, fill: "rgba(255,255,255,0.10)" }));
    svg.appendChild(svgEl("rect", { x: x(q.q05), y: 30, width: Math.max(2, x(q.q95) - x(q.q05)), height: 12, fill: "rgba(191,219,254,0.35)" }));
    svg.appendChild(svgEl("rect", { x: x(q.q10), y: 27, width: Math.max(3, x(q.q90) - x(q.q10)), height: 18, fill: "#bfdbfe" }));
    svg.appendChild(svgEl("rect", { x: x(q.q50) - 2, y: 22, width: 4, height: 28, fill: "#ffffff" }));
    const xt = x(thr);
    svg.appendChild(svgEl("line", { x1: xt, y1: 14, x2: xt, y2: 56, stroke: "#ffd800", "stroke-width": 2.5, "stroke-dasharray": "4 2" }));
    svg.appendChild(svgEl("text", { x: x(q.q10), y: 66, "text-anchor": "middle" }, `q10 ${fmtGw(q.q10, 2)}`));
    svg.appendChild(svgEl("text", { x: x(q.q90), y: 66, "text-anchor": "middle" }, `q90 ${fmtGw(q.q90, 2)}`));
    const close = Math.abs(xt - x(q.q50)) < 120;
    svg.appendChild(svgEl("text", { x: clamp(x(q.q50), 60, W - 60), y: 15, "text-anchor": "middle", class: "u-strong" }, `q50 ${fmtGw(q.q50, 2)}`));
    svg.appendChild(svgEl("text", {
      x: clamp(xt, 80, W - 80), y: close ? 74 : 12, "text-anchor": "middle", class: "u-flame",
    }, `4CP threshold ${fmtGw(thr, 2)}`));
  }

  // ------------------------------------------------------------------------
  // Beat 3 · Fan chart
  // ------------------------------------------------------------------------
  function renderFanChart() {
    const run = state.run;
    const svg = $("fan-svg");
    const stage = $("fan-stage");
    const pts = (run?.forecast_series || [])
      .map((p) => ({ ...p, t: parseTs(p.timestamp) }))
      .filter((p) => Number.isFinite(p.t))
      .sort((a, b) => a.t - b.t);
    if (!svg || !pts.length) return;
    const fin = run.final_critic || {};
    const isGo = fin.verdict === "GO" && Boolean(fin.constraints_pass);
    $("fan-sub").textContent =
      `as_of ${fmtTs(run.as_of_timestamp)} CT → +${pts.length} h · peak ${fmtTs(run.peak_forecast?.target_timestamp)} CT · ${run.forecast_backend || ""}`;

    const rect = stage.getBoundingClientRect();
    const W = Math.max(560, Math.floor(rect.width || 860));
    const H = Math.max(320, Math.floor(rect.height || 390));
    const pad = { l: 58, r: 16, t: 30, b: 30 };
    const pw = W - pad.l - pad.r, ph = H - pad.t - pad.b;
    svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
    svg.innerHTML = "";

    const thr = Number(run.causal_4cp_threshold_mw);
    const asOfT = parseTs(run.as_of_timestamp);
    const tMin = Number.isFinite(asOfT) ? Math.min(asOfT, pts[0].t) : pts[0].t;
    const tMax = pts[pts.length - 1].t;
    const tSpan = Math.max(3600e3, tMax - tMin);
    const vals = [thr];
    pts.forEach((p) => { vals.push(+p.q05, +p.q95); if (isNum(p.realized_mw)) vals.push(+p.realized_mw); });
    const finite = vals.filter(Number.isFinite);
    const yMin = Math.floor((Math.min(...finite) - 1500) / 2500) * 2500;
    const yMax = Math.ceil((Math.max(...finite) + 1500) / 2500) * 2500;
    const ySpan = Math.max(5000, yMax - yMin);
    const xOf = (t) => pad.l + ((t - tMin) / tSpan) * pw;
    const yOf = (v) => pad.t + ph - ((v - yMin) / ySpan) * ph;

    const defs = svgEl("defs");
    const pat = svgEl("pattern", { id: "flame-hatch", width: 8, height: 8, patternUnits: "userSpaceOnUse", patternTransform: "rotate(35)" });
    pat.appendChild(svgEl("rect", { width: 8, height: 8, fill: "rgba(255,216,0,0.16)" }));
    pat.appendChild(svgEl("line", { x1: 0, y1: 0, x2: 0, y2: 8, stroke: "#fa500f", "stroke-width": 2.2, "stroke-opacity": 0.42 }));
    defs.appendChild(pat);
    svg.appendChild(defs);

    // grid + axes
    for (let i = 0; i <= 5; i++) {
      const v = yMin + (i / 5) * ySpan;
      const y = yOf(v);
      svg.appendChild(svgEl("line", { x1: pad.l, y1: y, x2: W - pad.r, y2: y, class: "c-grid" }));
      svg.appendChild(svgEl("text", { x: pad.l - 7, y: y + 3.5, "text-anchor": "end" }, fmtGw(v)));
    }
    const step = 6 * 3600e3;
    for (let tk = Math.ceil(tMin / step) * step; tk <= tMax; tk += step) {
      const x = xOf(tk);
      const d = new Date(tk);
      const hh = String(d.getUTCHours()).padStart(2, "0");
      svg.appendChild(svgEl("line", { x1: x, y1: pad.t, x2: x, y2: pad.t + ph, class: "c-grid" }));
      const lbl = hh === "00" ? `${String(d.getUTCMonth() + 1).padStart(2, "0")}-${String(d.getUTCDate()).padStart(2, "0")}` : `${hh}h`;
      svg.appendChild(svgEl("text", { x, y: H - 10, "text-anchor": "middle", "font-weight": hh === "00" ? 700 : 400 }, lbl));
    }

    // curb window
    const ws = parseTs(run.window?.start), we = parseTs(run.window?.end);
    if (Number.isFinite(ws) && Number.isFinite(we) && we > ws) {
      const x1 = clamp(xOf(ws), pad.l, W - pad.r), x2 = clamp(xOf(we), pad.l, W - pad.r);
      svg.appendChild(svgEl("rect", { x: x1, y: pad.t, width: Math.max(4, x2 - x1), height: ph, class: "c-win" }));
      ["#ffd800", "#ffaf00", "#ff8205", "#fa500f", "#e10500"].forEach((c, i) => {
        svg.appendChild(svgEl("rect", { x: x1, y: pad.t + i * 1.2, width: Math.max(4, x2 - x1), height: 1.2, fill: isGo ? c : "#94a3b8" }));
      });
      svg.appendChild(svgEl("text", { x: (x1 + x2) / 2, y: pad.t - 8, "text-anchor": "middle", class: isGo ? "lbl-flame" : "lbl-strong" },
        isGo ? `Curb ${fmtN(fin.safe_mw, 0)} MW · ${hhmm(run.window.start)}–${hhmm(run.window.end)}` : "Window held"));
    }

    // bands
    const band = (lo, hi) => {
      const up = pts.map((p, i) => `${i ? "L" : "M"}${xOf(p.t).toFixed(1)},${yOf(+p[hi]).toFixed(1)}`).join(" ");
      const dn = [...pts].reverse().map((p) => `L${xOf(p.t).toFixed(1)},${yOf(+p[lo]).toFixed(1)}`).join(" ");
      return `${up} ${dn} Z`;
    };
    const line = (key) => pts.map((p, i) => `${i ? "L" : "M"}${xOf(p.t).toFixed(1)},${yOf(+p[key]).toFixed(1)}`).join(" ");
    svg.appendChild(svgEl("path", { d: band("q05", "q95"), class: "c-band2" }));
    svg.appendChild(svgEl("path", { d: band("q10", "q90"), class: "c-band1" }));
    svg.appendChild(svgEl("path", { d: line("q90"), class: "c-q-edge" }));
    svg.appendChild(svgEl("path", { d: line("q10"), class: "c-q-edge" }));
    svg.appendChild(svgEl("path", { d: line("q50"), class: "c-q50" }));

    // realized overlay (break on nulls)
    let d = "", pen = false;
    pts.forEach((p) => {
      if (isNum(p.realized_mw)) { d += `${pen ? "L" : "M"}${xOf(p.t).toFixed(1)},${yOf(+p.realized_mw).toFixed(1)} `; pen = true; }
      else pen = false;
    });
    if (d) svg.appendChild(svgEl("path", { d: d.trim(), class: "c-real" }));

    // threshold
    if (Number.isFinite(thr)) {
      const yt = yOf(thr);
      svg.appendChild(svgEl("line", { x1: pad.l, y1: yt, x2: W - pad.r, y2: yt, class: "c-thr" }));
      svg.appendChild(svgEl("text", { x: W - pad.r - 4, y: yt - 6, "text-anchor": "end", class: "lbl-flame" }, `Causal 4CP threshold · ${fmtN(thr)} MW`));
    }
    // as-of marker
    if (Number.isFinite(asOfT)) {
      const xa = xOf(asOfT);
      svg.appendChild(svgEl("line", { x1: xa, y1: pad.t, x2: xa, y2: pad.t + ph, stroke: "#0b1220", "stroke-width": 1, "stroke-dasharray": "2 3" }));
      svg.appendChild(svgEl("text", { x: xa + 4, y: pad.t + ph - 8, class: "lbl-strong" }, `AS_OF ${hhmm(run.as_of_timestamp)} CT`));
    }
    // peak marker
    const pk = pts.find((p) => p.timestamp === run.peak_forecast?.target_timestamp);
    if (pk) {
      svg.appendChild(svgEl("circle", { cx: xOf(pk.t), cy: yOf(+pk.q50), r: 5, class: "c-peak" }));
      const px = xOf(pk.t);
      svg.appendChild(svgEl("text", {
        x: px + 10, y: Math.max(pad.t + 14, yOf(+pk.q50) - 10), "text-anchor": px > W * 0.7 ? "end" : "start", class: "lbl-prime",
        dx: px > W * 0.7 ? -20 : 0,
      }, `peak q50 ${fmtGw(pk.q50, 2)} · q90 ${fmtGw(pk.q90, 2)}`));
    }

    // hover
    const hoverG = svgEl("g", { visibility: "hidden" });
    const cross = svgEl("line", { x1: 0, y1: pad.t, x2: 0, y2: pad.t + ph, class: "c-cross" });
    const dot = svgEl("circle", { cx: 0, cy: 0, r: 4.5, class: "c-dot" });
    hoverG.append(cross, dot);
    svg.appendChild(hoverG);
    const hud = $("fan-hud");
    const hit = svgEl("rect", { x: pad.l, y: pad.t, width: pw, height: ph, fill: "transparent", style: "cursor:crosshair" });
    hit.addEventListener("mousemove", (ev) => {
      const box = svg.getBoundingClientRect();
      const mx = ((ev.clientX - box.left) / box.width) * W;
      const tt = tMin + ((mx - pad.l) / pw) * tSpan;
      let best = pts[0];
      for (const p of pts) if (Math.abs(p.t - tt) < Math.abs(best.t - tt)) best = p;
      const bx = xOf(best.t);
      cross.setAttribute("x1", bx); cross.setAttribute("x2", bx);
      dot.setAttribute("cx", bx); dot.setAttribute("cy", yOf(+best.q50));
      hoverG.setAttribute("visibility", "visible");
      const real = isNum(best.realized_mw) ? `${fmtN(best.realized_mw)} MW` : "— (not in window)";
      hud.innerHTML =
        `<b>${esc(fmtTs(best.timestamp))} CT · H+${esc(best.horizon_step)}</b>` +
        `<div><span>q95</span><span>${fmtN(best.q95)} MW</span></div>` +
        `<div><span>q90</span><span>${fmtN(best.q90)} MW</span></div>` +
        `<div class="hud-q50"><span>q50 median</span><span>${fmtN(best.q50)} MW</span></div>` +
        `<div><span>q10</span><span>${fmtN(best.q10)} MW</span></div>` +
        `<div><span>q05</span><span>${fmtN(best.q05)} MW</span></div>` +
        `<div class="hud-real"><span>realized</span><span>${real}</span></div>`;
      const left = bx / W * box.width;
      hud.style.left = `${left > box.width * 0.6 ? Math.max(8, left - 230) : left + 16}px`;
      hud.hidden = false;
    });
    hit.addEventListener("mouseleave", () => { hoverG.setAttribute("visibility", "hidden"); hud.hidden = true; });
    svg.appendChild(hit);
  }

  // ------------------------------------------------------------------------
  // Beat 3 · Texas 8-zone ERCOT choropleth (schematic lon/lat geometry)
  // ------------------------------------------------------------------------
  const proj = ([lon, lat]) => [14 + (lon + 106.7) * 0.857 * 37.2, 12 + (36.55 - lat) * 37.2];
  const RED_RIVER = [[-99.2, 34.4], [-98.5, 34.1], [-97.9, 33.9]];
  const PT = {
    B: [-104.9, 32.0], A: [-104.9, 30.57], NM1: [-103.06, 32.0], NM2: [-103.06, 33.4],
    C: [-101.4, 33.4], F: [-100.0, 33.4], G: [-98.6, 33.4], K: [-97.4, 33.4], RR0: [-100.0, 34.56],
    J: [-97.4, 33.86], L: [-95.6, 33.9], D: [-101.4, 30.2], E: [-101.4, 29.77],
    H: [-99.5, 30.2], I: [-98.6, 30.2], P: [-98.6, 31.0], N: [-95.6, 31.0], R: [-95.6, 30.6],
    S: [-96.3, 30.0], T: [-96.4, 28.3], U: [-98.0, 28.9], V: [-99.5, 29.2], Q: [-93.6, 30.6],
  };
  const TX_ZONES = {
    FAR_WEST: [PT.B, PT.NM1, PT.NM2, PT.C, PT.D, PT.E, [-102.4, 29.8], [-102.7, 29.6], [-103.1, 28.97], [-103.8, 29.3], [-104.5, 29.7], [-104.7, 30.3], PT.A],
    WEST: [PT.C, PT.F, PT.G, PT.P, PT.I, PT.H, PT.D],
    NORTH: [PT.F, PT.RR0, ...RED_RIVER, PT.J, PT.K, PT.G],
    NORTH_C: [PT.G, PT.K, PT.J, [-96.5, 33.8], PT.L, PT.N, PT.P],
    EAST: [PT.L, [-95.2, 33.95], [-94.5, 33.65], [-94.04, 33.55], [-94.04, 33.0], [-94.04, 31.99], [-93.8, 31.6], [-93.55, 31.1], PT.Q, PT.R, PT.N],
    COAST: [PT.Q, [-93.7, 30.3], [-93.84, 29.7], [-94.5, 29.5], [-95.0, 29.2], [-95.5, 28.8], PT.T, PT.S, PT.R],
    SOUTH_C: [PT.P, PT.N, PT.R, PT.S, PT.T, PT.U, PT.V, PT.H, PT.I],
    SOUTHERN: [PT.D, PT.H, PT.V, PT.U, PT.T, [-97.0, 27.9], [-97.3, 27.4], [-97.4, 26.8], [-97.2, 26.0], [-97.4, 25.84], [-98.2, 26.05], [-99.1, 26.5], [-99.5, 27.5], [-100.3, 28.3], [-100.9, 29.4], PT.E],
  };
  const TX_OFFGRID = [
    { label: ["Non-ERCOT", "(SPP)"], at: [-101.55, 35.1], poly: [PT.NM2, [-103.04, 36.5], [-100.0, 36.5], PT.RR0, PT.F, PT.C] },
    { label: ["WECC"], at: [-105.75, 31.62], poly: [PT.B, [-106.62, 32.0], [-106.62, 31.95], [-106.2, 31.5], [-105.6, 31.1], [-105.0, 30.7], PT.A] },
  ];
  const TX_LABEL_AT = {
    FAR_WEST: [-102.85, 31.05], WEST: [-100.25, 31.35], NORTH: [-98.8, 33.85], NORTH_C: [-97.6, 32.15],
    EAST: [-94.85, 32.35], COAST: [-94.55, 30.1], SOUTH_C: [-96.95, 30.55], SOUTHERN: [-98.7, 27.35],
  };
  const TX_HUBS = [
    { zone: "WEST", label: "WEST · Abilene", at: [-99.73, 32.45], dx: 7, dy: -9 },
    { zone: "NORTH_C", label: "NORTH_C · Dallas", at: [-96.8, 32.78], dx: 7, dy: -9 },
    { zone: "COAST", label: "COAST · Houston", at: [-95.37, 29.76], dx: -6, dy: 18, anchor: "end" },
    { zone: "SOUTH_C", label: "SOUTH_C · Austin/SA", at: [-98.1, 29.8], dx: -8, dy: 20, anchor: "end" },
  ];
  const ZONE_ALIASES = {
    NCENT: "NORTH_C", NORTH_CENTRAL: "NORTH_C", NORTHC: "NORTH_C", NORTH_C: "NORTH_C",
    SCENT: "SOUTH_C", SOUTH_CENTRAL: "SOUTH_C", SOUTHC: "SOUTH_C", SOUTH_C: "SOUTH_C",
    FWEST: "FAR_WEST", FARWEST: "FAR_WEST", FAR_WEST: "FAR_WEST",
    SOUTH: "SOUTHERN", SOUTHERN: "SOUTHERN", COAST: "COAST", EAST: "EAST", WEST: "WEST", NORTH: "NORTH",
  };
  function normZone(id) {
    const k = String(id || "").toUpperCase().trim().replace(/[\s-]+/g, "_");
    return ZONE_ALIASES[k] || ZONE_ALIASES[k.replace(/_/g, "")] || k;
  }
  const HEAT = [
    { min: 35, fill: "#e10500", light: true, label: "≥35%" },
    { min: 25, fill: "#fa500f", light: true, label: "25–35%" },
    { min: 15, fill: "#ff8205", light: false, label: "15–25%" },
    { min: 8, fill: "#ffd800", light: false, label: "8–15%" },
    { min: 3, fill: "#bfdbfe", light: false, label: "3–8%" },
    { min: 0, fill: "#e2e8f0", light: false, label: "<3%" },
  ];
  const heatOf = (share) => (isNum(share) ? HEAT.find((h) => Number(share) >= h.min) : null);

  // ISA-101 stress palette for joint multivariate zone_forecasts (peak 24h q90 ÷ causal Jun–Sep p95).
  // Thresholds mirror src/api.py: CRITICAL ≥ 1.02 · ELEVATED ≥ 0.94 · else NORMAL.
  const STRESS = [
    { key: "CRITICAL", fill: "#e10500", light: true, label: "CRITICAL ≥1.02×" },
    { key: "ELEVATED", fill: "#ff8205", light: false, label: "ELEVATED 0.94–1.02×" },
    { key: "NORMAL_HI", fill: "#bfdbfe", light: false, label: "NORMAL 0.85–0.94×" },
    { key: "NORMAL", fill: "#e2e8f0", light: false, label: "NORMAL <0.85×" },
  ];
  function stressLevelOf(z) {
    const lvl = String(z.stressLevel || "").toUpperCase();
    if (lvl === "CRITICAL" || lvl === "ELEVATED" || lvl === "NORMAL") return lvl;
    if (!isNum(z.stressRatio)) return null;
    const r = Number(z.stressRatio);
    return r >= 1.02 ? "CRITICAL" : r >= 0.94 ? "ELEVATED" : "NORMAL";
  }
  function stressTierOf(z) {
    const lvl = stressLevelOf(z);
    if (!lvl) return null;
    if (lvl === "NORMAL" && isNum(z.stressRatio) && Number(z.stressRatio) >= 0.85) return STRESS[2];
    return STRESS.find((s) => s.key === lvl) || null;
  }
  const STRESS_TAG = { CRITICAL: "is-veto", ELEVATED: "is-hold", NORMAL: "is-go" };
  const zoneForecasts = () => (Array.isArray(state.run?.zone_forecasts) ? state.run.zone_forecasts : []);
  const stressMode = () => zoneForecasts().some((r) => isNum(r?.stress_ratio) || r?.stress_level);
  const fmtRatio = (v) => (isNum(v) ? `${Number(v).toFixed(2)}×` : "—");
  const fmtMw = (v) => (isNum(v) ? `${fmtN(v)} MW` : "—");

  function zoneData() {
    const out = {};
    Object.keys(TX_ZONES).forEach((z) => { out[z] = { id: z }; });
    zoneForecasts().forEach((r) => {
      const z = normZone(r?.zone_id ?? r?.zone);
      if (!out[z]) return;
      Object.assign(out[z], {
        fc: true,
        hubLabel: r.gpu_hub_label || null,
        curMw: isNum(r.current_mw) ? +r.current_mw : null,
        pkQ50: isNum(r.peak_q50_mw) ? +r.peak_q50_mw : null,
        pkQ90: isNum(r.peak_q90_mw) ? +r.peak_q90_mw : null,
        pkTs: r.peak_timestamp || null,
        p95: isNum(r.hist_p95_mw) ? +r.hist_p95_mw : null,
        stressRatio: isNum(r.stress_ratio) ? +r.stress_ratio : null,
        stressLevel: r.stress_level || null,
      });
    });
    (state.run?.zonal_stress || []).forEach((r) => {
      const z = normZone(r.zone ?? r.zone_id);
      if (!out[z]) return;
      Object.assign(out[z], {
        runMw: isNum(r.latest_mw) ? +r.latest_mw : isNum(r.peak_24h_mw) ? +r.peak_24h_mw : null,
        runMwKind: isNum(r.latest_mw) ? "latest" : "24h peak",
        avg24: isNum(r.avg_24h_mw) ? +r.avg_24h_mw : null,
        runShare: isNum(r.pct_of_system) ? +r.pct_of_system : null,
        hub: r.tdsp_hub || null,
      });
    });
    const sqlZones = state.backtest?.clickhouse_sql_views?.zonal_sql || [];
    const q90Total = sqlZones.reduce((a, r) => a + (isNum(r.max_q90_mw) ? +r.max_q90_mw : 0), 0);
    sqlZones.forEach((r) => {
      const z = normZone(r.zone_id);
      if (!out[z]) return;
      Object.assign(out[z], {
        mae: r.zone_mae_mw, maxQ90: r.max_q90_mw, cov80: r.coverage_80, origins: r.origins, fRows: r.forecast_rows,
        q90Share: q90Total > 0 && isNum(r.max_q90_mw) ? (+r.max_q90_mw / q90Total) * 100 : null,
      });
    });
    Object.values(out).forEach((z) => {
      if (isNum(z.runShare)) { z.share = z.runShare; z.shareSrc = "run zonal_stress"; }
      else if (isNum(z.q90Share)) { z.share = z.q90Share; z.shareSrc = "backtest max q90 share"; }
      else { z.share = null; z.shareSrc = "no data"; }
      z.ratio = isNum(z.runMw) && isNum(z.avg24) && z.avg24 > 0 && z.runMwKind === "24h peak" ? z.runMw / z.avg24 : null;
    });
    return out;
  }

  function zoneReadoutHtml(z) {
    const cell = (k, v) => `<div><dt>${esc(k)}</dt><dd>${v}</dd></div>`;
    if (z.fc) {
      const lvl = stressLevelOf(z);
      return `<h4>${esc(z.hubLabel || z.id)}${lvl ? ` <span class="tag ${STRESS_TAG[lvl]}">${esc(lvl)}</span>` : ""}</h4><dl>` +
        cell("Stress q90 ÷ p95", fmtRatio(z.stressRatio)) +
        cell("Current load", fmtMw(z.curMw)) +
        cell("Peak 24h q50", fmtMw(z.pkQ50)) +
        cell("Peak 24h q90", fmtMw(z.pkQ90)) +
        cell("Hist p95 (Jun–Sep)", fmtMw(z.p95)) +
        cell("Peak at (CT)", z.pkTs ? esc(fmtTs(z.pkTs)) : "—") +
        cell("Load share", isNum(z.share) ? `${Number(z.share).toFixed(1)}%` : "—") +
        cell("Backtest MAE", isNum(z.mae) ? `${fmtN(z.mae)} MW` : "—") +
        cell("Coverage q10–q90", isNum(z.cov80) ? fmtPct(z.cov80) : "—") +
        `</dl><p class="sub-note">Source: joint (1,8,336) Timestral-209M run zone_forecasts${state.runDry ? " (dry-run fixture)" : ""}` +
        `${isNum(z.origins) ? ` · ${z.origins} backtest origins in ClickHouse` : ""}</p>`;
    }
    return `<h4>${esc(z.id)}${z.hub ? ` · <span class="sub-note">${esc(z.hub)}</span>` : ""}</h4><dl>` +
      cell("Load share", isNum(z.share) ? `${Number(z.share).toFixed(1)}%` : "—") +
      cell(z.runMwKind ? `Run ${z.runMwKind}` : "Run load", isNum(z.runMw) ? `${fmtN(z.runMw)} MW` : "—") +
      cell("Peak/avg 24h", isNum(z.ratio) ? `${z.ratio.toFixed(2)}×` : "—") +
      cell("Backtest MAE", isNum(z.mae) ? `${fmtN(z.mae)} MW` : "—") +
      cell("Max q90", isNum(z.maxQ90) ? `${fmtN(z.maxQ90)} MW` : "—") +
      cell("Coverage q10–q90", isNum(z.cov80) ? fmtPct(z.cov80) : "—") +
      `</dl><p class="sub-note">Share source: ${esc(z.shareSrc)}${isNum(z.origins) ? ` · ${z.origins} origins in ClickHouse` : ""}</p>`;
  }

  function renderTexasMap() {
    const svg = $("tx-svg");
    if (!svg) return;
    const zones = zoneData();
    const stress = stressMode();
    const tierOf = (z) => (stress ? (z.fc ? stressTierOf(z) : null) : heatOf(z.share));
    svg.innerHTML = "";
    const defs = svgEl("defs");
    const pat = svgEl("pattern", { id: "offgrid-hatch", width: 6, height: 6, patternUnits: "userSpaceOnUse", patternTransform: "rotate(45)" });
    pat.appendChild(svgEl("rect", { width: 6, height: 6, fill: "#f8fafc" }));
    pat.appendChild(svgEl("line", { x1: 0, y1: 0, x2: 0, y2: 6, stroke: "#cbd5e1", "stroke-width": 2 }));
    defs.appendChild(pat);
    svg.appendChild(defs);
    const pts = (poly) => poly.map((p) => proj(p).map((v) => v.toFixed(1)).join(",")).join(" ");

    TX_OFFGRID.forEach((o) => {
      svg.appendChild(svgEl("polygon", { points: pts(o.poly), class: "tx-off" }));
      const [x, y] = proj(o.at);
      o.label.forEach((l, i) => svg.appendChild(svgEl("text", { x, y: y + i * 11, class: "tx-off-lbl" }, l)));
    });

    const hud = $("tx-hud");
    const wrap = svg.parentElement;
    Object.entries(TX_ZONES).forEach(([id, poly]) => {
      const z = zones[id];
      const heat = tierOf(z);
      const el = svgEl("polygon", {
        points: pts(poly),
        class: `tx-zone${state.selZone === id ? " is-sel" : ""}`,
        fill: heat ? heat.fill : "url(#offgrid-hatch)",
        tabindex: 0, role: "button", "aria-label": `${id} zone`,
      });
      const show = (ev) => {
        hud.innerHTML = z.fc
          ? `<b>${esc(z.hubLabel || id)}</b>` +
            `<div><span>Stress q90 ÷ p95</span><span>${fmtRatio(z.stressRatio)}${stressLevelOf(z) ? ` · ${esc(stressLevelOf(z))}` : ""}</span></div>` +
            `<div><span>Current load</span><span>${fmtMw(z.curMw)}</span></div>` +
            `<div><span>Peak 24h q50</span><span>${fmtMw(z.pkQ50)}</span></div>` +
            `<div><span>Peak 24h q90</span><span>${fmtMw(z.pkQ90)}</span></div>` +
            `<div><span>Hist p95 (Jun–Sep)</span><span>${fmtMw(z.p95)}</span></div>`
          : `<b>${esc(id)}</b>` +
          `<div><span>Load share</span><span>${isNum(z.share) ? Number(z.share).toFixed(1) + "%" : "—"}</span></div>` +
          `<div><span>Max q90 (backtest)</span><span>${isNum(z.maxQ90) ? fmtN(z.maxQ90) + " MW" : "—"}</span></div>` +
          `<div><span>MAE</span><span>${isNum(z.mae) ? fmtN(z.mae) + " MW" : "—"}</span></div>` +
          `<div><span>Coverage q10–q90</span><span>${isNum(z.cov80) ? fmtPct(z.cov80) : "—"}</span></div>`;
        const b = wrap.getBoundingClientRect();
        const mx = ev && ev.clientX ? ev.clientX - b.left : b.width / 2;
        const my = ev && ev.clientY ? ev.clientY - b.top : 20;
        hud.style.left = `${mx > b.width / 2 ? Math.max(6, mx - 230) : mx + 14}px`;
        hud.style.top = `${clamp(my + 10, 6, b.height - 120)}px`;
        hud.hidden = false;
        if (!state.selZone) $("tx-readout").innerHTML = zoneReadoutHtml(z);
      };
      el.addEventListener("mousemove", show);
      el.addEventListener("focus", () => show(null));
      el.addEventListener("mouseleave", () => { hud.hidden = true; });
      el.addEventListener("blur", () => { hud.hidden = true; });
      const select = () => {
        state.selZone = state.selZone === id ? null : id;
        svg.querySelectorAll(".tx-zone").forEach((p) => p.classList.toggle("is-sel", p === el && state.selZone === id));
        $("tx-readout").innerHTML = zoneReadoutHtml(z);
      };
      el.addEventListener("click", select);
      el.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); select(); } });
      svg.appendChild(el);
    });

    Object.entries(TX_LABEL_AT).forEach(([id, at]) => {
      const z = zones[id];
      const light = Boolean(tierOf(z)?.light);
      const [x, y] = proj(at);
      const val = stress
        ? (isNum(z.stressRatio) ? fmtRatio(z.stressRatio) : "n/a")
        : (isNum(z.share) ? `${Number(z.share).toFixed(1)}%` : "n/a");
      svg.appendChild(svgEl("text", { x, y, class: `tx-lbl${light ? " is-light" : ""}` }, id));
      svg.appendChild(svgEl("text", { x, y: y + 10.5, class: `tx-lbl-v${light ? " is-light" : ""}` }, val));
    });

    TX_HUBS.forEach((h) => {
      const [x, y] = proj(h.at);
      svg.appendChild(svgEl("rect", { x: x - 4, y: y - 4, width: 8, height: 8, fill: "#38bdf8", stroke: "#0b1b4d", "stroke-width": 1.5, transform: `rotate(45 ${x} ${y})` }));
      const w = h.label.length * 5.6 + 10;
      const lx = h.anchor === "end" ? x + h.dx - w : x + h.dx;
      const ly = y + h.dy - 10;
      svg.appendChild(svgEl("line", { x1: x, y1: y, x2: h.anchor === "end" ? lx + w : lx, y2: ly + 7, stroke: "#0b1b4d", "stroke-width": 1 }));
      svg.appendChild(svgEl("rect", { x: lx, y: ly, width: w, height: 14, fill: "#0b1b4d" }));
      svg.appendChild(svgEl("rect", { x: lx, y: ly, width: 3, height: 14, fill: "#ff8205" }));
      svg.appendChild(svgEl("text", { x: lx + 7, y: ly + 10.3, class: "tx-pin-lbl" }, h.label));
    });

    const noData = `<span><i class="tx-sw" style="background:repeating-linear-gradient(45deg,#f8fafc 0 2px,#cbd5e1 2px 4px)"></i>Non-ERCOT / no data</span>`;
    $("tx-legend").innerHTML = stress
      ? `<span class="sub-note">Peak 24h q90 ÷ causal Jun–Sep p95:</span>` +
        [...STRESS].reverse().map((h) => `<span><i class="tx-sw" style="background:${h.fill}"></i>${esc(h.label)}</span>`).join("") + noData
      : `<span class="sub-note">Load share of ERCOT system:</span>` +
        [...HEAT].reverse().map((h) => `<span><i class="tx-sw" style="background:${h.fill}"></i>${esc(h.label)}</span>`).join("") + noData;

    const nRun = (state.run?.zonal_stress || []).length;
    const nSql = (state.backtest?.clickhouse_sql_views?.zonal_sql || []).length;
    const dryNote = state.runDry ? " (dry-run fixture)" : "";
    const fcZones = Object.values(zones).filter((z) => z.fc);
    if (stress) {
      const count = (lvl) => fcZones.filter((z) => stressLevelOf(z) === lvl).length;
      $("tx-sub").textContent =
        `Joint (1,8,336) Timestral-209M: ${fcZones.length}/8 zones${dryNote} · ${count("CRITICAL")} critical · ${count("ELEVATED")} elevated · ` +
        `fallback views: zonal_stress ${nRun} · ClickHouse zonal SQL ${nSql} · schematic geometry.`;
    } else {
      $("tx-sub").textContent =
        `Run zonal_stress: ${nRun} zone${nRun === 1 ? "" : "s"}${dryNote} · ClickHouse v_ercot_zonal_stress_sql: ${nSql} zones · schematic geometry.`;
    }

    const badge = $("tx-badge");
    if (badge) {
      const lat = state.run?.joint_multivariate_latency_ms;
      if (stress && isNum(lat) && Number(lat) > 0) {
        badge.className = "tag is-cyan tx-badge";
        badge.textContent = `Joint 8-zone Timestral · ${fmtN(lat, Number(lat) < 10 ? 1 : 0)} ms`;
        badge.hidden = false;
      } else if (stress && state.runDry) {
        badge.className = "tag is-hold tx-badge";
        badge.textContent = "Joint 8-zone · dry-run fixture";
        badge.hidden = false;
      } else {
        badge.hidden = true;
      }
    }

    if (state.selZone && zones[state.selZone]) {
      $("tx-readout").innerHTML = zoneReadoutHtml(zones[state.selZone]);
    } else if (stress && fcZones.length) {
      const top = fcZones.reduce((a, z) => (Number(z.stressRatio ?? -Infinity) > Number(a.stressRatio ?? -Infinity) ? z : a));
      const lvl = stressLevelOf(top);
      $("tx-readout").innerHTML = `<p class="empty">Hover or click a zone · highest stress: <b>${esc(top.hubLabel || top.id)}</b> ${fmtRatio(top.stressRatio)}` +
        `${lvl ? ` <span class="tag ${STRESS_TAG[lvl]}">${esc(lvl)}</span>` : ""}</p>`;
    } else {
      $("tx-readout").innerHTML = '<p class="empty">Hover or click a zone.</p>';
    }
  }

  // ------------------------------------------------------------------------
  // Critic VETO → GO diff plate
  // ------------------------------------------------------------------------
  const FLEX_DESC = { 0: "Flex 0 · hard floor", 1: "Flex 1 · TDP cap", 2: "Flex 2 · pausable", 3: "Flex 3 · deferrable" };

  function renderCriticDiff() {
    const host = $("critic-diff");
    const run = state.run;
    if (!host || !run) return;
    const ini = run.initial_critic || {};
    const fin = run.final_critic || {};
    const registry = state.backtest?.sandbox_jobs || [];
    const ids = new Set([...(ini.safe_job_ids || []), ...(ini.blocked_job_ids || []), ...(fin.safe_job_ids || []), ...(fin.blocked_job_ids || [])]);
    registry.forEach((j) => ids.add(j.job_id));
    const byId = new Map(registry.map((j) => [j.job_id, j]));
    const jobs = [...ids].map((id) => byId.get(id) || { job_id: id });
    const reasonFor = (id) => (ini.reasons || []).find((r) => String(r).includes(`'${id}'`)) || "";
    const finCls = fin.verdict === "GO" ? "is-go" : fin.verdict === "VETO" ? "is-veto" : "is-hold";
    const iniCls = ini.verdict === "VETO" ? "is-veto" : ini.verdict === "GO" ? "is-go" : "is-hold";

    const draft = (title, v, cls, sub, list) =>
      `<div class="draft ${cls}"><div class="draft-top"><span class="draft-name">${esc(title)}</span>` +
      `<span class="tag ${cls}">Critic ${esc(v.verdict || "—")} · constraints_pass=${v.constraints_pass ? 1 : 0}</span></div>` +
      `<div class="draft-mw num">${fmtN(v.proposed_mw, 1)} → ${fmtN(v.safe_mw, 1)} <small>${esc(sub)}</small></div>` +
      `<ul>${(list || []).map((r) => `<li>${esc(r)}</li>`).join("")}</ul></div>`;

    const summary = `<div class="diff-summary">` +
      draft("Draft #1 · naive proposal", ini, iniCls, `MW proposed → safe · ${(ini.blocked_job_ids || []).length} blocked`, ini.reasons) +
      draft("Draft #2 · Critic-revised plan", fin, finCls, `MW · E[net] ${fmtUsd(fin.expected_net_value_usd, true)}`, fin.reasons) +
      `</div>`;

    const maxMw = Math.max(1, ...jobs.map((j) => Number(j.power_mw || 0)));
    const stateOf = (v, id) => {
      if ((v.blocked_job_ids || []).includes(id)) return ["s-blocked", "VETOED"];
      if ((v.safe_job_ids || []).includes(id)) return v.verdict === "GO" ? ["s-cut", "Curb · safe"] : ["s-prop", "Proposed"];
      return ["s-keep", "Not targeted"];
    };
    const rows = jobs.map((j) => {
      const blocked = (ini.blocked_job_ids || []).includes(j.job_id);
      const cut = fin.verdict === "GO" && (fin.safe_job_ids || []).includes(j.job_id);
      const [c1, l1] = stateOf(ini, j.job_id);
      const [c2, l2] = stateOf(fin, j.job_id);
      const why = blocked ? reasonFor(j.job_id) : "";
      const ft = isNum(j.flex_tier) ? Number(j.flex_tier) : null;
      return `<tr class="${blocked ? "is-blocked" : ""}">` +
        `<td><span class="job-id">${esc(j.job_id)}</span><span class="job-cl">${esc(j.cluster_name || "—")}</span>${why ? `<span class="why">✕ ${esc(why)}</span>` : ""}</td>` +
        `<td>${esc(j.sla_tier || "—")}</td>` +
        `<td>${ft === null ? "—" : `<span class="flex-pill f${ft}">${esc(FLEX_DESC[ft] || `Flex ${ft}`)}</span>`}</td>` +
        `<td class="r">${isNum(j.checkpoint_age_min) ? `${fmtN(j.checkpoint_age_min)} min` : byId.has(j.job_id) ? "none" : "—"}</td>` +
        `<td class="r">${fmtN(j.gpu_count)}</td>` +
        `<td><div class="mwbar ${cut ? "is-cut" : ""}"><span style="width:${Math.round((Number(j.power_mw || 0) / maxMw) * 70)}px"></span>${isNum(j.power_mw) ? fmtN(j.power_mw, 1) + " MW" : "—"}</div></td>` +
        `<td><span class="state ${c1}">${l1}</span></td>` +
        `<td><span class="state ${c2}">${l2}</span></td></tr>`;
    }).join("");

    host.innerHTML = summary +
      `<div class="tbl-wrap"><table class="jobs"><thead><tr>` +
      `<th>Job · cluster</th><th>SLA tier</th><th>Emerald AI flex</th><th class="r">Ckpt age</th><th class="r">GPUs</th><th>Power</th>` +
      `<th>Draft #1 (${esc(ini.verdict || "—")})</th><th>Draft #2 (${esc(fin.verdict || "—")})</th></tr></thead><tbody>${rows}</tbody></table></div>` +
      (registry.length ? "" : `<p class="caveat">Sandbox registry details load with <code>/api/backtest</code>.</p>`);
  }

  // ------------------------------------------------------------------------
  // Tab 1 · Backtest & misses
  // ------------------------------------------------------------------------
  function renderBacktest() {
    const b = state.backtest?.backtest_2018_2020 || {};
    const cfg = b.economic_config || {};
    const cal = b.calibration || {};
    const cqr = b.calibration_cqr || {};
    const yrs = Array.isArray(b.years) && b.years.length ? `${b.years[0]}–${b.years[b.years.length - 1]}` : "—";
    $("bt-lede").innerHTML =
      `Run <code>${esc(b.eval_run_id || "—")}</code> · ${esc(yrs)} · ${fmtN(cal.origins_evaluated)} strictly causal origins · ` +
      `${fmtN(cal.quantile_values_stored)} quantile values stored · holdout: ${esc(b.holdout_reserved || "—")} · ` +
      `config $${fmtN(cfg.tariff_4cp_usd_per_mw_year)}/MW·yr · ${fmtN(cfg.flexible_mw)} MW · $${fmtN(cfg.curtailment_cost_usd_per_mwh)}/MWh · ` +
      `${fmtN(cfg.monthly_hour_budget)} h/mo · ${fmtN(cfg.window_hours)} h window · c* ${fmtPct(cfg.c_star_threshold, 0)}.`;

    const sb = Array.isArray(b.scoreboard) ? [...b.scoreboard] : [];
    const maxAbs = Math.max(1, ...sb.map((r) => Math.abs(Number(r.net_value_usd || 0))));
    const best = Math.max(...sb.map((r) => Number(r.net_value_usd ?? -Infinity)));
    $("bt-policies").innerHTML = sb.length ? sb
      .sort((a, c) => Number(c.net_value_usd) - Number(a.net_value_usd))
      .map((r) => {
        const [title, sub] = POLICY_LABELS[r.policy] || [r.policy, ""];
        const net = Number(r.net_value_usd || 0);
        const half = clamp((Math.abs(net) / maxAbs) * 50, 0.6, 50);
        const hitPct = clamp(Number(r.hit_rate || 0) * 100, 0, 100);
        return `<div class="policy ${net === best ? "is-best" : ""}">` +
          `<div class="policy-name">${esc(title)}<small>${esc(sub)}</small></div>` +
          `<div class="policy-bars">` +
          `<div class="pbar"><span>4CP hits</span><div class="pbar-track"><div class="pbar-fill is-hits" style="left:0;width:${hitPct}%"></div></div><span class="pbar-v">${fmtN(r.official_4cp_hits)}/${fmtN(r.months)} · ${fmtPct(r.hit_rate, 0)}</span></div>` +
          `<div class="pbar"><span>Net value</span><div class="pbar-track"><div class="mid"></div><div class="pbar-fill ${net >= 0 ? "is-pos" : "is-neg"}" style="left:${net >= 0 ? 50 : 50 - half}%;width:${half}%"></div></div><span class="pbar-v">${fmtUsdM(net)}</span></div>` +
          `</div><div class="policy-meta">Curtailed ${fmtN(r.total_curtailed_hours)} h · false alerts ${fmtN(r.false_alert_hours)} h · gross ${fmtUsdM(r.gross_saved_usd)} · cost ${fmtUsdM(-Number(r.curtail_cost_usd || 0))} · ${fmtN(r.avoided_peaker_tco2, 0)} tCO₂</div></div>`;
      }).join("") : '<p class="empty">No scoreboard in backtest JSON.</p>';

    const covStat = (label, raw, q, lift) =>
      `<div class="stat is-cqr"><span>${esc(label)}</span><b>${fmtPct(raw, 1)} → ${fmtPct(q, 1)}</b>${isNum(lift) ? `<em>+${Number(lift).toFixed(2)} pp with CQR</em>` : ""}</div>`;
    $("bt-calib").innerHTML = `<div class="calib">` +
      covStat("Coverage q10–q90 (target 80%)", cal.coverage_q10_q90, cqr.coverage_q10_q90, cqr.coverage_80_lift_pp) +
      covStat("Coverage q05–q95 (target 90%)", cal.coverage_q05_q95, cqr.coverage_q05_q95, cqr.coverage_90_lift_pp) +
      `<div class="stat"><span>MAE q50</span><b>${fmtN(cal.mae_q50_mw)} MW</b></div>` +
      `<div class="stat is-flame"><span>Timestral latency (CPU)</span><b>${fmtN(cal.mean_timestral_latency_ms, 1)} ms</b></div>` +
      `</div><p class="caveat">${esc(cqr.method || "")}</p>`;

    const ws = Array.isArray(b.window_sensitivity) ? b.window_sensitivity : [];
    $("bt-window").innerHTML = ws.length ? `<table class="tbl"><thead><tr><th>Window</th><th class="r">Max events/mo</th><th class="r">Hits</th><th class="r">Curtailed h</th><th class="r">Net</th><th class="r">tCO₂</th></tr></thead><tbody>` +
      ws.map((w) => `<tr class="${Number(w.window_hours) === Number(cfg.window_hours) ? "is-hl" : ""}"><td>${fmtN(w.window_hours)} h</td><td class="r">${fmtN(w.max_events_per_month)}</td><td class="r">${fmtN(w.official_4cp_hits)}</td><td class="r">${fmtN(w.total_curtailed_hours)}</td><td class="r ${Number(w.net_value_usd) >= 0 ? "pos" : "neg"}">${fmtUsdM(w.net_value_usd)}</td><td class="r">${fmtN(w.avoided_peaker_tco2, 0)}</td></tr>`).join("") +
      `</tbody></table>` : '<p class="empty">—</p>';

    const evCard = (e, miss) =>
      `<article class="ev-card ${miss ? "is-miss" : ""}"><div class="ev-date">${esc(e.month)} · official ${esc(e.official_4cp_ct)} CT</div>` +
      `<h4>${fmtN(e.official_mw)} MW official 4CP</h4><dl>` +
      `<dt>Causal threshold</dt><dd>${fmtN(e.eff_threshold_mw)}</dd>` +
      `<dt>q50</dt><dd>${fmtN(e.q50_mw)}</dd><dt>q90</dt><dd>${fmtN(e.q90_mw)}</dd>` +
      `<dt>P(exceed) vs c*</dt><dd>${fmtPct(e.p_exc_eff)} / ${fmtPct(e.c_star, 0)}</dd></dl>` +
      `<span class="tag ${e.c_star_caught ? "is-go" : "is-veto"}">${e.q50_missed ? "q50 missed" : "q50 caught"} · ${e.c_star_caught ? "21q caught" : "21q missed"}</span></article>`;
    const wins = Array.isArray(b.slide13_real_examples) ? b.slide13_real_examples : [];
    const misses = Array.isArray(b.honest_misses) ? b.honest_misses : [];
    $("bt-wins").innerHTML = wins.map((e) => evCard(e, false)).join("") || '<p class="empty">—</p>';
    $("bt-misses").innerHTML = misses.map((e) => evCard(e, true)).join("") +
      `<article class="ev-card is-miss"><div class="ev-date">2020-09 · official 2020-09-01 14:30 CT</div><h4>Early-peak stress</h4>` +
      `<p>Sept 1, 2020 4CP settled at <b>14:30 CT</b>, ahead of the static 16–19h rule. Hourly data approximates the 15-min interval — see the 2020-09-01 fan chart below.</p></article>` +
      `<article class="ev-card is-miss"><div class="ev-date">2021-02 · Winter Storm Uri</div><h4>Censored load</h4>` +
      `<p>Feb 2021 load-shedding censors true demand: metered load understates what customers would have drawn. Out of the 4CP summer window and excluded from scoring.</p></article>`;

    const sm = Array.isArray(b.sensitivity_matrix) ? b.sensitivity_matrix : [];
    $("bt-sens").innerHTML = sm.length ? `<table class="tbl"><thead><tr><th>Regime</th><th class="r">Peaks/yr</th><th class="r">Tariff $/MW·yr</th><th class="r">Deferral $/MWh</th><th class="r">c* (2 h)</th><th class="r">21q c* net</th><th class="r">q50 net</th><th class="r">Edge vs q50</th></tr></thead><tbody>` +
      sm.map((r) => `<tr><td>${esc(r.regime)}</td><td class="r">${fmtN(r.peaks_per_year)}</td><td class="r">${fmtN(r.tariff_usd_mw_yr)}</td><td class="r">${fmtN(r.deferral_usd_mwh)}</td><td class="r">${fmtPct(r.c_star_2h)}</td><td class="r">${fmtUsdM(r.timestral_c_star_net_usd)}</td><td class="r">${fmtUsdM(r.timestral_q50_net_usd)}</td><td class="r ${Number(r.edge_over_q50_usd) >= 0 ? "pos" : "neg"}">${fmtUsdM(r.edge_over_q50_usd)}</td></tr>`).join("") +
      `</tbody></table>` : '<p class="empty">—</p>';
  }

  // ------------------------------------------------------------------------
  // Tab 2 · 2024 OOD
  // ------------------------------------------------------------------------
  function renderOod() {
    const o = state.ood || {};
    if (o.available === false) {
      $("ood-body").innerHTML = `<p class="empty">${esc(o.note || "2024 OOD stress test not generated.")}</p>`;
      return;
    }
    const raw = o.calibration_raw || {}, cqr = o.calibration_cqr || {};
    const audit = Array.isArray(o.official_2024_puct_55999_audit) ? o.official_2024_puct_55999_audit : [];
    const audited = audit.filter((a) => a.status === "AUDITED");
    const inside = audited.filter((a) => a.inside_exact_hour_q10_q90_cqr === true).length;
    const dispatch = isNum(o.cqr_dispatch_signals_on_audited_peaks) ? Number(o.cqr_dispatch_signals_on_audited_peaks) : audited.filter((a) => a.cqr_21q_fired).length;
    const maxP = audited.reduce((m, a) => Math.max(m, Number(a.p_exceed_cqr || 0)), 0);
    const cStar = audited[0]?.c_star;
    const stat = (label, val, cls = "") => `<div class="stat ${cls}"><span>${esc(label)}</span><b>${val}</b></div>`;
    $("ood-body").innerHTML =
      `<div class="ood-head"><span class="tag is-prime">Zero-shot · out of distribution</span><span class="tag">${esc(o.source_table || "—")}</span><span class="tag is-cyan">${esc(o.publication_lag_enforced || "—")}</span></div>` +
      `<div class="ood-grid">` +
      stat("Max 2024 ERCOT system load", `${fmtGw(o.max_2024_system_mw)} <small class="sub-note">(${fmtN(o.max_2024_system_mw)} MW)</small>`, "is-flame") +
      stat("CQR coverage q10–q90 · q05–q95", `${fmtPct(cqr.coverage_q10_q90, 2)} / ${fmtPct(cqr.coverage_q05_q95, 2)}`, "is-cqr") +
      stat("PUCT 55999 peaks inside CQR q10–q90", `${inside}/${audited.length}`, "is-cqr") +
      stat("Origins · forecasts stored", `${fmtN(o.origins_evaluated)} · ${fmtN(o.forecasts_stored)}`) +
      `</div>` +
      `<p class="pane-lede">Raw Timestral coverage ${fmtPct(raw.coverage_q10_q90, 2)} / ${fmtPct(raw.coverage_q05_q95, 2)} → online CQR ${fmtPct(cqr.coverage_q10_q90, 2)} / ${fmtPct(cqr.coverage_q05_q95, 2)} over ${fmtN(cqr.matched_hours)} matched hours · MAE q50 ${fmtN(cqr.mae_q50_mw)} MW · mean latency ${fmtN(o.mean_timestral_latency_ms, 1)} ms · audited peaks ${esc(o.audited_peaks_count || "—")}.</p>` +
      `<div class="tbl-wrap"><table class="tbl"><thead><tr><th>Month</th><th>Day</th><th>Official 4CP (CT)</th><th class="r">PUCT 15-min MW</th><th class="r">EIA-930 hourly</th><th class="r">Causal thr.</th><th class="r">q50</th><th class="r">q90 CQR</th><th>In CQR band</th><th class="r">P(exceed) CQR</th><th>Fired</th><th>Status</th></tr></thead><tbody>` +
      audit.map((a) => {
        const ok = a.status === "AUDITED";
        return `<tr class="${ok ? "" : "is-hl"}"><td>${esc(a.month)}</td><td>${esc(a.day_of_week || "—")}</td><td>${esc(a.official_4cp_ct || "—")}</td>` +
          `<td class="r">${fmtN(a.official_puct_15m_mw, 0)}</td><td class="r">${fmtN(a.eia930_hourly_mw)}</td><td class="r">${fmtN(a.causal_threshold_mw)}</td>` +
          `<td class="r">${fmtN(a.exact_hour_q50_mw)}</td><td class="r">${fmtN(a.exact_hour_q90_cqr_mw)}</td>` +
          `<td>${ok ? (a.inside_exact_hour_q10_q90_cqr ? '<span class="state s-cut">inside</span>' : '<span class="state s-blocked">outside</span>') : "—"}</td>` +
          `<td class="r">${ok ? fmtPct(a.p_exceed_cqr) : "—"}</td><td>${ok ? (a.cqr_21q_fired ? "yes" : "no") : "—"}</td>` +
          `<td class="wrap">${esc(String(a.status || "").replace(/_/g, " ").toLowerCase())}</td></tr>`;
      }).join("") + `</tbody></table></div>` +
      `<p class="honest"><b>Honest disclosure · ${dispatch}/${audited.length} dispatch.</b> The bands were calibrated (every audited peak landed inside the CQR q10–q90 band), but load-only P(exceed) peaked at ${fmtPct(maxP)} — below c* = ${fmtPct(cStar, 0)} — so the policy fired on none of the audited 2024 peaks. ` +
      oodCauses(audited) + ` Weather covariates are the next upgrade.</p>`;
  }

  // ------------------------------------------------------------------------
  // Tab 1 · NASA POWER satellite weather ablation (ClickHouse ASOF JOIN, 3 arms)
  // ------------------------------------------------------------------------
  const WX_ARMS = {
    load_only: ["Load only", "Univariate ERCOT_SYSTEM baseline"],
    past_nasa_causal: ["Past NASA POWER", "Past covariates ≤ as_of"],
    nwp_day_ahead_proxy: ["NWP day-ahead proxy", "Known covariates + HRRR-like noise"],
  };
  const wxArmLabel = (k) => (WX_ARMS[k] || [String(k || "—").replace(/_/g, " "), ""]);
  const wxIsCausal = (a) => /^\s*100%\s*CAUSAL/i.test(String(a?.causality || ""));
  function fmtDeltaPct(v) {
    if (!isNum(v)) return "—";
    const n = Number(v);
    if (n === 0) return "±0.0%";
    return `${n < 0 ? "−" : "+"}${Math.abs(n).toFixed(1)}%`;
  }

  function wxSpotCard(title, sub, spot, arms, isMiss) {
    const keys = arms.map((a) => a.arm).filter((k) => spot && spot[k]);
    if (!keys.length) return "";
    const maxMae = Math.max(1, ...keys.map((k) => Number(spot[k].mae_48h_mw) || 0));
    const actual = keys.map((k) => spot[k].actual_peak_he_ct).find(Boolean);
    const rows = keys.map((k) => {
      const r = spot[k];
      const w = isNum(r.mae_48h_mw) ? clamp((Number(r.mae_48h_mw) / maxMae) * 100, 2, 100) : 0;
      const err = isNum(r.peak_timing_err_h) ? Number(r.peak_timing_err_h) : null;
      return `<div class="wx-spot-row">` +
        `<span class="wx-spot-arm">${esc(wxArmLabel(k)[0])}</span>` +
        `<span class="wx-spot-track"><i class="${k === "load_only" ? "is-base" : ""}" style="width:${w.toFixed(1)}%"></i></span>` +
        `<span class="wx-spot-v">${fmtN(r.mae_48h_mw)} MW</span>` +
        `<span class="wx-spot-pk">HE ${esc(hhmm(r.predicted_peak_he_ct))}${err !== null ? ` · <b class="${err === 0 ? "pos" : "neg"}">${err} h</b>` : ""}</span>` +
        `</div>`;
    }).join("");
    const base = spot.load_only, bestK = keys.reduce((a, k) => (Number(spot[k].mae_48h_mw) < Number(spot[a].mae_48h_mw) ? k : a), keys[0]);
    const best = spot[bestK];
    const cut = base && isNum(base.mae_48h_mw) && isNum(best?.mae_48h_mw) && Number(base.mae_48h_mw) > 0
      ? (1 - Number(best.mae_48h_mw) / Number(base.mae_48h_mw)) * 100 : null;
    const errs = keys.map((k) => spot[k].peak_timing_err_h).filter(isNum).map(Number);
    const exact = errs.filter((e) => e === 0).length;
    let foot = "";
    if (isMiss) {
      const cov = keys.filter((k) => typeof spot[k].covers_1430_ct_peak === "boolean");
      const nCov = cov.filter((k) => spot[k].covers_1430_ct_peak).length;
      const win = keys.map((k) => spot[k].dispatch_window_ct).find(Boolean);
      foot = `${isNum(cut) ? `Weather cuts 48h MAE by ${cut.toFixed(0)}% (${esc(wxArmLabel(bestK)[0])}), ` : ""}` +
        `but ${exact}/${errs.length} arms hit the peak hour` +
        `${cov.length ? ` and ${nCov}/${cov.length} dispatch windows${win ? ` (${esc(win)})` : ""} cover the 14:30 CT interval` : ""}. ` +
        `${nCov === 0 && cov.length ? "Timing stays an honest miss." : ""}`;
    } else {
      foot = `${exact}/${errs.length} arms hit the peak hour${isNum(cut) ? ` · ${cut.toFixed(0)}% lower 48h MAE with ${esc(wxArmLabel(bestK)[0])}` : ""}.`;
    }
    return `<article class="wx-spot ${isMiss ? "is-miss" : ""}">` +
      `<div class="ev-date">${esc(title)}</div><h4>${esc(sub)}${actual ? ` <span class="sub-note">· actual hourly peak HE ${esc(hhmm(actual))}</span>` : ""}</h4>` +
      `<div class="wx-spot-head"><span>Arm</span><span>48h MAE</span><span></span><span>Pred. peak · err</span></div>` +
      rows + `<p class="wx-spot-foot">${foot}</p></article>`;
  }

  function renderTimestralAblation() {
    const host = $("ts-ablation-body");
    if (!host) return;
    const d = state.tsAblation || {};
    const rows = Array.isArray(d.summary_table) ? d.summary_table : [];
    if (d.available === false || !rows.length) {
      host.innerHTML = `<p class="empty">Native Timestral-209M ablation unavailable${d.note ? `: ${esc(d.note)}` : "."}</p>`;
      return;
    }
    const labels = {
      uni_2880h_long_context: ["2,880h Native Long Context 🏆", "4 months (120d) · matches S2 2015–2018 selection"],
      uni_720h_calendar_known_cov: ["720h + Continuous Calendar Covariates", "4 deterministic known_covariates (sin/cos h, weekend, US holiday)"],
      uni_720h_baseline: ["720h Univariate Baseline", "30-day ERCOT_SYSTEM baseline"],
      multi_8zones_joint_336h: ["Joint Multivariate 8 Zones (B,8,336)", "Comonotonic sum(q90) inflates interval width +18.4%"],
    };
    const sorted = [...rows].sort((a, b) => Number(b.raw_net_value_usd) - Number(a.raw_net_value_usd));
    const best = sorted[0];
    const multiArm = d.arms?.multi_8zones_joint_336h;
    const kpis = `<div class="wx-kpis">` +
      `<div class="stat wx-kpi is-cqr"><span>Champion · 2,880h Long Context</span><b>${fmtN(best.raw_hits_of_12)}/12 · ${fmtUsdM(best.raw_net_value_usd)}</b><em>MAE ${fmtN(best.mae_q50_mw, 1)} MW (${fmtDeltaPct(best.mae_lift_vs_720h_pct)}) · 0 external data</em></div>` +
      `<div class="stat wx-kpi is-flame"><span>Continuous known_covariates (720h)</span><b>9/12 · +$4.82M</b><em>Beats categorical codes (FORECASTING_REPORT §11.9)</em></div>` +
      `<div class="stat wx-kpi"><span>8-Zone Comonotonicity Proof</span><b>${isNum(multiArm?.comonotonic_width_inflation_pct) ? `+${Number(multiArm.comonotonic_width_inflation_pct).toFixed(1)}%` : "+18.4%"} width</b><small>Proves why 4CP gate stays ERCOT_SYSTEM univariate</small></div>` +
      `</div>`;
    const table = `<div class="tbl-wrap"><table class="tbl wx-tbl"><thead><tr><th>Native Arm</th><th class="r">CPU/orig</th><th class="r">MAE q50</th><th class="r">Δ MAE</th><th class="r">Raw Cov</th><th class="r">CQR Cov</th><th class="r">Raw 4CP / Net</th><th class="r">CQR 4CP / Net</th></tr></thead><tbody>` +
      sorted.map((r) => {
        const [title, sub] = labels[r.arm_id] || [r.arm_id, ""];
        const isChamp = r.arm_id === "uni_2880h_long_context";
        return `<tr class="${isChamp ? "is-gain" : ""}">` +
          `<td><b>${esc(title)}</b><small class="wx-sub">${esc(sub)}</small></td>` +
          `<td class="r">${fmtN(r.mean_ms_per_origin, 1)} ms</td>` +
          `<td class="r">${fmtN(r.mae_q50_mw, 1)}</td>` +
          `<td class="r">${r.arm_id === "uni_720h_baseline" ? '<span class="sub-note">base</span>' : `<span class="wx-delta ${Number(r.mae_lift_vs_720h_pct) < 0 ? "is-gain" : "is-loss"}">${fmtDeltaPct(r.mae_lift_vs_720h_pct)}</span>`}</td>` +
          `<td class="r">${fmtPct(r.raw_coverage_q10_q90)}</td>` +
          `<td class="r">${fmtPct(r.cqr_coverage_q10_q90)}</td>` +
          `<td class="r"><b>${fmtN(r.raw_hits_of_12)}/12</b> · <span class="pos">${fmtUsdM(r.raw_net_value_usd)}</span></td>` +
          `<td class="r">${fmtN(r.cqr_hits_of_12)}/12 · ${fmtUsdM(r.cqr_net_value_usd)}</td></tr>`;
      }).join("") + `</tbody></table></div>`;
    host.innerHTML = `<div class="wx-head"><span class="tag is-prime">70,272 Timestral-209M hours</span><span class="tag is-cyan">366 origins × 4 native arms</span><span class="tag">18 h/mo equal cap · 2021 untouched</span></div>` +
      kpis + table +
      `<p class="caveat">Zero external weather data, zero future leakage. All 17,568 forecasts of <code>ERCOT_SYSTEM_2880H</code> are persisted in ClickHouse Cloud and verified in SQL view <code>v_ercot_cqr_vs_raw_sql</code>.</p>`;
  }

  function renderWeatherAblation() {
    const host = $("wx-body");
    if (!host) return;
    const w = state.wx || {};
    const arms = Array.isArray(w.arms) ? w.arms.filter((a) => a && a.arm) : [];
    if (w.available === false || !arms.length) {
      host.innerHTML = `<p class="empty">NASA POWER weather ablation unavailable${w.note ? `: ${esc(w.note)}` : "."}</p>`;
      return;
    }
    const base = arms.find((a) => a.arm === "load_only") || arms[0];
    const stations = Array.isArray(w.stations) ? w.stations : [];
    const maxMae = Math.max(1, ...arms.map((a) => Number(a.mean_mae_48h_mw) || 0));

    const head = `<div class="wx-head">` +
      (isNum(w.nasa_rows_stored) ? `<span class="tag is-prime">${fmtN(w.nasa_rows_stored)} NASA rows${w.clickhouse_table ? ` · <code>${esc(w.clickhouse_table)}</code>` : ""}</span>` : "") +
      stations.map((st) => `<span class="tag is-cyan">${esc(st)}</span>`).join("") +
      (isNum(w.origins_evaluated) ? `<span class="tag">${fmtN(w.origins_evaluated)} origins</span>` : "") +
      (isNum(w.runtime_s) ? `<span class="tag">${Number(w.runtime_s).toFixed(1)} s runtime</span>` : "") +
      `</div>`;

    const kpis = `<div class="wx-kpis">` + arms.map((a) => {
      const [label, sub] = wxArmLabel(a.arm);
      const isBase = a === base;
      const gain = isNum(a.mae_delta_pct) && Number(a.mae_delta_pct) < 0;
      const cls = isBase ? "" : wxIsCausal(a) ? "is-cqr" : "is-flame";
      return `<div class="stat wx-kpi ${cls}"><span>${esc(label)} · ${esc(wxIsCausal(a) ? "causal" : "proxy")}</span>` +
        `<b>${isBase ? `${fmtN(a.mean_mae_48h_mw)} MW` : `${fmtDeltaPct(a.mae_delta_pct)} MAE`}</b>` +
        (isBase ? `<small>${esc(sub)} · 48h MAE</small>` : `<em class="${gain ? "" : "is-bad"}">${fmtN(base.mean_mae_48h_mw)} → ${fmtN(a.mean_mae_48h_mw)} MW</em>`) +
        `</div>`;
    }).join("") + `</div>`;

    const table = `<div class="tbl-wrap"><table class="tbl wx-tbl"><thead><tr><th>Arm</th><th>Causality</th><th>Mean 48h MAE</th><th class="r">Δ MAE vs load-only</th><th class="r">Peak timing err</th><th class="r">Coverage q10–q90</th></tr></thead><tbody>` +
      arms.map((a) => {
        const [label, sub] = wxArmLabel(a.arm);
        const d = Number(a.mae_delta_pct);
        const w2 = isNum(a.mean_mae_48h_mw) ? clamp((Number(a.mean_mae_48h_mw) / maxMae) * 100, 2, 100) : 0;
        return `<tr class="${a === base ? "" : isNum(a.mae_delta_pct) && d < 0 ? "is-gain" : ""}">` +
          `<td><b>${esc(label)}</b><small class="wx-sub">${esc(sub)}</small></td>` +
          `<td class="wrap wx-causality"><span class="tag ${wxIsCausal(a) ? "is-go" : "is-hold"}">${wxIsCausal(a) ? "causal" : "proxy"}</span> ${esc(String(a.causality || "—").replace(/^\s*100%\s*CAUSAL\s*/i, "").replace(/^\((.*)\)$/, "$1"))}</td>` +
          `<td><div class="wx-mae"><i class="${a === base ? "is-base" : ""}" style="width:${w2.toFixed(1)}%"></i><span>${fmtN(a.mean_mae_48h_mw)} MW</span></div></td>` +
          `<td class="r">${a === base ? '<span class="sub-note">baseline</span>' : `<span class="wx-delta ${d < 0 ? "is-gain" : "is-loss"}">${fmtDeltaPct(a.mae_delta_pct)}</span>`}</td>` +
          `<td class="r">${isNum(a.mean_peak_timing_err_h) ? `${Number(a.mean_peak_timing_err_h).toFixed(2)} h` : "—"}${isNum(a.peak_timing_delta_pct) && Number(a.peak_timing_delta_pct) !== 0 ? ` <small class="pos">${fmtDeltaPct(a.peak_timing_delta_pct)}</small>` : ""}</td>` +
          `<td class="r">${fmtPct(a.coverage_q10_q90)}</td></tr>`;
      }).join("") + `</tbody></table></div>`;

    const spots = [
      wxSpotCard("2020-09 · official 4CP 2020-09-01 14:30 CT", "Sep 1, 2020 · early-peak stress", w.sep1_2020_spotlight, arms, true),
      wxSpotCard("2020-08 · official 4CP 2020-08-13 16:45 CT", "Aug 13, 2020 · control day", w.aug13_2020_spotlight, arms, false),
    ].filter(Boolean).join("");

    const sql = typeof w.asof_join_sql === "string" && w.asof_join_sql.trim() ? w.asof_join_sql : "";
    const sqlHtml = sql
      ? `<details class="details wx-sql"><summary>ClickHouse ASOF JOIN SQL · ${esc(w.clickhouse_table || "weather")} ⋈ ercot_system_hourly</summary>` +
        sqlBlock("ASOF LEFT JOIN · station-weighted NASA POWER → ERCOT_SYSTEM", sql, `${stations.length} station${stations.length === 1 ? "" : "s"}`) + `</details>`
      : "";

    host.innerHTML = head + kpis + table +
      (spots ? `<h3 class="sub">Spotlight · same origins, three arms</h3><div class="wx-spots">${spots}</div>` : "") +
      sqlHtml +
      `<p class="caveat">Isolated ablation on ERCOT_SYSTEM (Timestral-209M, ${fmtN(w.origins_evaluated)} origins). Only the past-covariate arm is strictly causal; ` +
      `the NWP arm perturbs realized NASA weather with synthetic noise to mimic a day-ahead forecast, so read its gain as an upper bound.</p>`;
  }

  function oodCauses(audited) {
    const notes = [];
    audited.forEach((a) => {
      if (/^(saturday|sunday)$/i.test(String(a.day_of_week || ""))) notes.push(`${a.month} peak fell on a ${a.day_of_week}`);
      const gap = Number(a.causal_threshold_mw) - Number(a.official_puct_15m_mw);
      if (isNum(gap) && gap > 2000) notes.push(`${a.month} official interval sat ${fmtN(gap)} MW below the causal running max`);
    });
    return notes.length ? `Context: ${esc(notes.join("; "))}.` : "";
  }

  // ------------------------------------------------------------------------
  // Tab 3 · ClickHouse SQL & 8 zones
  // ------------------------------------------------------------------------
  function highlightSql(sql) {
    return esc(sql)
      .replace(/('[^']*')/g, '<span class="str">$1</span>')
      .replace(/\b(SELECT|FROM|WHERE|GROUP BY|ORDER BY|LIMIT|AS|AND|OR|WITH|LEFT|JOIN|ASOF|ON|INSERT INTO|DESC|ASC|BY)\b/g, '<span class="kw">$1</span>')
      .replace(/\b(aiForecast|sum|max|avg|count|round|toDateTime|toUInt32|groupArray|uniqExact|multiIf|quantileExact)\b/g, '<span class="fn">$1</span>');
  }
  function sqlBlock(title, sql, meta = "") {
    return `<div class="sql-item"><header><b>${esc(title)}</b><span>${esc(meta)} <button type="button" class="copy-btn" data-copy="${esc(sql)}">Copy</button></span></header>` +
      `<pre><code>${highlightSql(sql)}</code></pre></div>`;
  }

  function renderSqlStatic() {
    const v = state.backtest?.clickhouse_sql_views || {};
    const stat = (k, val, cls = "") => `<div class="stat ${cls}"><span>${esc(k)}</span><b>${val}</b></div>`;
    $("ch-scale").innerHTML = v.connected
      ? stat("ercot rows (ClickHouse Cloud)", fmtN(v.total_ercot_rows), "is-flame") +
        stat("forecasts rows", fmtN(v.total_forecast_rows), "is-cqr") +
        stat("distinct series", fmtN(v.total_series)) +
        stat("official 4CP peaks", fmtN((state.backtest.official_4cp_peaks || []).length)) +
        (state.run ? stat("zones present at as_of", `${fmtN(state.run.zones_present)}/8`) : "")
      : `<p class="empty">ClickHouse SQL views offline${v.error ? `: ${esc(v.error)}` : ""} — showing cached backtest JSON.</p>`;

    const zs = Array.isArray(v.zonal_sql) ? v.zonal_sql : [];
    $("zonal-tbl").innerHTML = zs.length ? `<table class="tbl"><thead><tr><th>Zone</th><th class="r">Origins</th><th class="r">Forecast rows</th><th class="r">MAE MW</th><th class="r">Max q90 MW</th><th class="r">Cov q10–q90</th></tr></thead><tbody>` +
      zs.map((r) => `<tr><td><b>${esc(normZone(r.zone_id))}</b></td><td class="r">${fmtN(r.origins)}</td><td class="r">${fmtN(r.forecast_rows)}</td><td class="r">${fmtN(r.zone_mae_mw, 1)}</td><td class="r">${fmtN(r.max_q90_mw)}</td><td class="r">${fmtPct(r.coverage_80)}</td></tr>`).join("") +
      `</tbody></table>` : '<p class="empty">No zonal SQL view rows.</p>';

    const al = Array.isArray(v.alignment_sql) ? v.alignment_sql : [];
    $("align-tbl").innerHTML = al.length ? `<table class="tbl"><thead><tr><th>Month</th><th>Official 15-min (CT)</th><th class="r">Official MW</th><th>CH hourly peak (CT)</th><th class="r">CH max MW</th><th class="r">Δ MW</th><th>Status</th></tr></thead><tbody>` +
      al.map((r) => `<tr><td>${esc(r.year)}-${String(r.month).padStart(2, "0")}</td><td>${esc(fmtTs(r.official_4cp_15m_ct))}</td><td class="r">${fmtN(r.official_mw)}</td><td>${esc(fmtTs(r.ch_hourly_peak_ct))}</td><td class="r">${fmtN(r.ch_hourly_max_mw, 1)}</td><td class="r">${fmtN(r.delta_mw, 1)}</td><td><span class="tag ${r.status === "EXACT_DAY" ? "is-go" : "is-hold"}">${esc(r.status)}</span></td></tr>`).join("") +
      `</tbody></table>` : '<p class="empty">No alignment audit rows.</p>';
  }

  function renderSqlRun() {
    renderSqlStatic();
    const sql = state.run?.sql || {};
    const blocks = [];
    if (sql.data_sql) blocks.push(sqlBlock("Data Agent · query_ercot_state", sql.data_sql, `${fmtN(state.run.zones_present)} zones · latest ${fmtN(state.run.latest_system_mw)} MW`));
    if (sql.forecast_sql) blocks.push(sqlBlock("Forecast Agent · run_timestral_forecast", sql.forecast_sql, String(state.run.forecast_backend || "")));
    $("sql-list").innerHTML = blocks.join("") || '<p class="empty">No SQL reported by this run.</p>';
  }

  // ------------------------------------------------------------------------
  // Tab 4 · Langfuse evals & cost
  // ------------------------------------------------------------------------
  const EVAL_META = {
    constraints_pass_initial_draft: { expect: 0, expected: true, desc: "Expected 0: Critic caught the unsafe naive draft (VETO)" },
    constraints_pass_revised_plan: { expect: 1, desc: "Revised plan passed the 100% code Critic (0 on NO-ACTION / ABSTAIN)" },
    missed_4cp_green_trace: { expect: 0, expected: true, desc: "Slide 13: 0 = median q50 missed tail risk caught by 21q · 1 = median/tail aligned" },
    run_cost_usd: { info: true, fmt: fmtCost, desc: "Total Mistral + tool cost traced (Timestral CPU = $0)" },
    expected_net_value_usd: { info: true, fmt: (v) => fmtUsd(v, true), desc: "E[4CP savings] − curtailment cost" },
  };

  function renderLangfuse() {
    const run = state.run;
    $("lf-run").textContent = run.run_id || "—";
    $("lf-trace").textContent = run.langfuse_trace_id || "—";
    $("lf-link").href = run.langfuse_url || REFERENCE_TRACE_URL;
    const scores = Array.isArray(run.langfuse_scores) ? run.langfuse_scores : [];
    $("lf-evals").innerHTML = scores.length ? scores.map((s) => {
      const m = EVAL_META[s.name] || {};
      const v = Number(s.value);
      let cls = "", mark = "✓";
      if (m.info || (!("expect" in m) && s.data_type !== "BOOLEAN")) { cls = "is-info"; mark = "i"; }
      else if ("expect" in m) {
        const ok = v === m.expect;
        cls = ok ? (m.expected ? "is-expected" : "") : "is-fail";
        mark = ok ? "✓" : "✕";
      } else { cls = v >= 1 ? "" : "is-fail"; mark = v >= 1 ? "✓" : "✕"; }
      const shown = m.fmt ? m.fmt(s.value) : fmtN(s.value, Number.isInteger(v) ? 0 : 2);
      return `<div class="eval ${cls}" title="${esc(s.comment || "")}"><div class="eval-mark">${mark}</div>` +
        `<code>${esc(s.name)}</code><span class="eval-v">${esc(shown)} <small class="sub-note">${esc(s.data_type || "")}</small></span>` +
        `<span>${esc(m.desc || String(s.comment || "").slice(0, 120))}</span></div>`;
    }).join("") : '<p class="empty">No Langfuse scores returned.</p>';

    const turns = Array.isArray(run.agent_turns) ? run.agent_turns : [];
    $("lf-turns").innerHTML = turns.length ? `<table class="tbl"><thead><tr><th class="r">#</th><th>Step</th><th>Model</th><th>Output</th></tr></thead><tbody>` +
      turns.map((t, i) => `<tr><td class="r">${i + 1}</td><td>${esc(t.step)}</td><td><code>${esc(t.model)}</code></td><td class="wrap">${esc(t.output)}</td></tr>`).join("") +
      `</tbody></table>` : '<p class="empty">No agent turns.</p>';
  }

  function renderExperiments() {
    const sb = state.backtest?.backtest_2018_2020?.scoreboard || [];
    const byPolicy = new Map(sb.map((r) => [r.policy, r]));
    $("lf-experiments").innerHTML = LANGFUSE_EXPERIMENTS.map((e) => {
      const r = e.policy ? byPolicy.get(e.policy) : null;
      const net = r ? Number(r.net_value_usd) : (isNum(e.net) ? Number(e.net) : null);
      const hitsTxt = r ? `${fmtN(r.official_4cp_hits)}/${fmtN(r.months)} hits` : (e.hits || "");
      return `<a class="exp ${e.best ? "is-best" : ""}" href="${esc(e.url)}" target="_blank" rel="noopener noreferrer">` +
        `<b>${esc(e.label)}${e.best ? " 🏆" : ""}</b><code>${esc(e.name)}</code>` +
        (hitsTxt && net !== null ? `<span>${esc(hitsTxt)}</span><span class="${net >= 0 ? "pos" : "neg"}">${fmtUsdM(net)} net</span>` : "<span>Open experiment ↗</span>") +
        `</a>`;
    }).join("");
  }

  // ------------------------------------------------------------------------
  // Sticky right rail · agent trace
  // ------------------------------------------------------------------------
  function iconSvg(role) {
    const i = {
      trigger: '<svg viewBox="0 0 18 18" fill="none" stroke="currentColor" stroke-width="2"><polygon points="9,2 16,9 9,16 2,9"/></svg>',
      orchestrator: '<svg viewBox="0 0 18 18" fill="none" stroke="currentColor" stroke-width="2"><path d="M2 14V4l7 5 7-5v10"/></svg>',
      data: '<svg viewBox="0 0 18 18" fill="none" stroke="currentColor" stroke-width="2"><ellipse cx="9" cy="4.5" rx="6" ry="2.5"/><path d="M3 4.5v9c0 1.4 2.7 2.5 6 2.5s6-1.1 6-2.5v-9"/></svg>',
      forecast: '<svg viewBox="0 0 18 18" fill="none" stroke="currentColor" stroke-width="2"><polyline points="2,14 6,9 10,11 16,4"/><circle cx="16" cy="4" r="1.5" fill="currentColor"/></svg>',
      critic: '<svg viewBox="0 0 18 18" fill="none" stroke="currentColor" stroke-width="2"><path d="M9 2l6 2.5v4.5c0 3.8-2.6 6.2-6 7-3.4-.8-6-3.2-6-7V4.5L9 2z"/><polyline points="6.5,9.2 8.4,11 12,7.2"/></svg>',
      drafter: '<svg viewBox="0 0 18 18" fill="none" stroke="currentColor" stroke-width="2"><rect x="3" y="2.5" width="12" height="13"/><line x1="6" y1="6.5" x2="12" y2="6.5"/><line x1="6" y1="9.5" x2="12" y2="9.5"/><line x1="6" y1="12.5" x2="9.5" y2="12.5"/></svg>',
      hitl: '<svg viewBox="0 0 18 18" fill="none" stroke="currentColor" stroke-width="2"><circle cx="9" cy="6" r="3"/><path d="M3.5 15.5c1-2.8 3-4 5.5-4s4.5 1.2 5.5 4"/></svg>',
    };
    return i[role] || i.trigger;
  }
  function roleOf(step) {
    const s = String(step || "");
    if (/critic/i.test(s)) return "critic";
    if (/drafter|hitl/i.test(s)) return "drafter";
    if (/forecast/i.test(s)) return "forecast";
    if (/data agent/i.test(s)) return "data";
    if (/orchestrator/i.test(s)) return "orchestrator";
    return "orchestrator";
  }

  function renderRail(animate = true) {
    const run = state.run;
    if (!run) return;
    $("rail-run").textContent = run.run_id || "—";
    $("t-wall").textContent = fmtMs(run.elapsed_ms);
    $("t-cost").textContent = fmtCost(run.total_cost_usd);
    $("t-co2").textContent = isNum(run.avoided_peaker_tco2) ? fmtN(run.avoided_peaker_tco2, 1) : "—";
    $("t-mode").textContent = run.orchestrator_mode || "—";
    $("t-mode").title = run.orchestrator_mode || "";
    $("t-backend").textContent = run.forecast_backend || "—";
    $("t-backend").title = run.forecast_backend || "";
    $("rail-link").href = run.langfuse_url || REFERENCE_TRACE_URL;
    $("rail-trace").textContent = run.langfuse_trace_id ? `trace ${run.langfuse_trace_id}` : "reference trace";

    const nodes = [];
    let delay = 0;
    const push = (role, cls, title, model, sum, tag, tagCls) => {
      nodes.push(`<li class="node r-${role} ${cls}${animate ? " unfold" : ""}">` +
        `<div class="node-icon" style="animation-delay:${delay}ms">${iconSvg(role)}</div>` +
        `<div class="node-card" style="animation-delay:${delay}ms"><div class="node-top"><span class="node-title">${esc(title)}</span>${tag ? `<span class="tag ${tagCls || ""}">${esc(tag)}</span>` : ""}</div>` +
        `${model ? `<span class="node-model">${esc(model)}</span>` : ""}<p class="node-sum">${esc(sum)}</p></div></li>`);
      delay += 110;
    };
    const sc = state.runScenario;
    const moved = sc && String(sc.as_of).slice(0, 16) !== String(run.as_of_timestamp).slice(0, 16);
    push("trigger", "", moved ? "Trigger · dry-run sandbox fixture" : `Trigger · ${sc?.id || "as_of"}`, null,
      `Cutoff ${fmtTs(run.as_of_timestamp)} CT · 48 h horizon${moved ? ` (requested ${sc.id})` : state.runDry ? " · dry-run" : ""}`, "AS_OF", "");
    (run.agent_turns || []).forEach((t) => {
      const role = roleOf(t.step);
      let cls = "", tag = "", tagCls = "";
      if (role === "critic") {
        const v = String(t.output || "").split(/\s/)[0].toUpperCase();
        cls = v === "VETO" ? "s-veto" : v === "GO" ? "s-go" : "";
        tag = v; tagCls = v === "VETO" ? "is-veto" : v === "GO" ? "is-go" : "is-hold";
      }
      push(role, cls, t.step, t.model, t.output, tag, tagCls);
    });
    const fin = run.final_critic || {};
    const dec = state.hitl?.decision || run.human_decision || "PENDING";
    const pending = dec === "PENDING";
    const lockedOut = fin.verdict !== "GO" || !fin.constraints_pass;
    push("hitl", pending ? `s-pending${lockedOut ? "" : " is-active"}` : dec === "REJECTED" ? "" : "s-go",
      "L2 human sign-off gate", "human-operator",
      pending ? (lockedOut ? "Critic did not clear a plan — only Hold is allowed." : "Waiting for operator Approve / Halve / Hold in sandbox.")
        : `Operator recorded ${dec} → Langfuse ANNOTATION ${isNum(state.hitl?.annotation_score) ? `(${state.hitl.annotation_score})` : ""} · ClickHouse ${state.hitl?.clickhouse_persisted ? "persisted" : "not persisted"}.`,
      dec, pending ? "is-cyan" : dec === "REJECTED" ? "is-hold" : "is-go");
    $("stepper").innerHTML = nodes.join("");
  }

  // ------------------------------------------------------------------------
  // HITL sign-off & Red Button
  // ------------------------------------------------------------------------
  function lockReasons() {
    const run = state.run;
    const r = [];
    if (!run) r.push("No verified run yet");
    if (state.running) r.push("Agents running");
    if (state.paused) r.push("Red Button engaged · Pause all");
    if (run) {
      const fin = run.final_critic || {};
      if (fin.verdict !== "GO") r.push(`Critic verdict = ${fin.verdict || "—"}`);
      if (!fin.constraints_pass) r.push("constraints_pass = false");
    }
    if (state.hitl) r.push(`Decision recorded · ${state.hitl.decision}`);
    return r;
  }
  function syncHitl() {
    const reasons = lockReasons();
    const lockApprove = reasons.length > 0 || state.hitlBusy;
    $("btn-approve").disabled = lockApprove;
    $("btn-halve").disabled = lockApprove;
    $("btn-hold").disabled = !state.run || state.running || state.hitlBusy || Boolean(state.hitl);
    const lock = $("gate-lock");
    if (reasons.length && state.run) {
      lock.textContent = `Approve/Halve locked: ${reasons.join(" · ")}`;
      lock.hidden = false;
    } else if (reasons.length) {
      lock.textContent = reasons.join(" · ");
      lock.hidden = false;
    } else lock.hidden = true;
  }

  async function submitHitl(decision) {
    const run = state.run;
    if (!run || state.hitlBusy) return;
    if (decision !== "REJECTED" && lockReasons().length) { syncHitl(); return; }
    state.hitlBusy = true;
    syncHitl();
    const note = ($("hitl-note")?.value || "").trim();
    const safe = Number(run.final_critic?.safe_mw || 0);
    const effMw = decision === "APPROVED" ? safe : decision === "REDUCED" ? safe / 2 : 0;
    const receipt = $("hitl-receipt");
    try {
      const resp = await apiFetch("/api/hitl", {
        method: "POST",
        body: JSON.stringify({
          run_id: run.run_id,
          langfuse_trace_id: run.langfuse_trace_id || "",
          decision,
          operator_note: note || `Operator ${decision} via COUPE LES GPU cockpit (${fmtN(effMw, 1)} MW)`,
          dry_run: state.runDry,
        }),
      }, 30000);
      state.hitl = resp;
      receipt.className = `receipt${decision === "REJECTED" ? " is-reject" : ""}`;
      receipt.innerHTML =
        `<p><b>${esc(resp.decision)}</b> · ${fmtN(effMw, 1)} MW · Critic ${esc(resp.critic_verdict)} (pass=${resp.constraints_pass ? 1 : 0})</p>` +
        `<p>Langfuse ANNOTATION score <b class="num">${esc(resp.annotation_score)}</b> · ClickHouse <b>${resp.clickhouse_persisted ? "persisted" : state.runDry ? "skipped (dry-run)" : "not persisted"}</b> · ` +
        `<a href="${esc(run.langfuse_url || REFERENCE_TRACE_URL)}" target="_blank" rel="noopener noreferrer">trace ↗</a></p>`;
      receipt.hidden = false;
      renderRail(false);
    } catch (err) {
      receipt.className = "receipt is-error";
      receipt.innerHTML = `<p><b>HITL rejected${err.status ? ` (${err.status})` : ""}:</b> ${esc(err.message)}</p>`;
      receipt.hidden = false;
    } finally {
      state.hitlBusy = false;
      syncHitl();
    }
  }

  function showRedBanner() {
    showBanner("<b>RED BUTTON ENGAGED</b> (Google SRE L2): every sandbox Approve/Halve is locked until the operator resumes. Hold remains available.", "danger");
  }
  function toggleRed() {
    state.paused = !state.paused;
    const btn = $("red-btn");
    btn.setAttribute("aria-pressed", String(state.paused));
    $("red-label").textContent = state.paused ? "Resume" : "Pause all";
    if (state.paused) showRedBanner(); else hideBanner();
    syncHitl();
  }

  // ------------------------------------------------------------------------
  // Tabs, lightbox, copy, events
  // ------------------------------------------------------------------------
  function switchTab(name) {
    document.querySelectorAll(".tab").forEach((b) => {
      const on = b.dataset.tab === name;
      b.classList.toggle("is-active", on);
      b.setAttribute("aria-selected", String(on));
    });
    document.querySelectorAll(".pane").forEach((p) => { p.hidden = p.id !== `tab-${name}`; });
  }
  function openLightbox(src, cap) {
    $("lightbox-img").src = src;
    $("lightbox-img").alt = cap;
    $("lightbox-cap").textContent = cap;
    $("lightbox").hidden = false;
    $("lightbox-close").focus();
  }
  const closeLightbox = () => { $("lightbox").hidden = true; };

  async function copyText(text, btn) {
    try {
      if (navigator.clipboard?.writeText) await navigator.clipboard.writeText(text);
      else {
        const ta = document.createElement("textarea");
        ta.value = text; document.body.appendChild(ta); ta.select(); document.execCommand("copy"); ta.remove();
      }
      btn.textContent = "Copied ✓"; btn.classList.add("is-done");
    } catch { btn.textContent = "Copy failed"; }
    setTimeout(() => { btn.textContent = "Copy"; btn.classList.remove("is-done"); }, 1400);
  }

  function setMode(mode) {
    state.mode = mode;
    document.querySelectorAll(".seg-btn").forEach((b) => {
      const on = b.dataset.mode === mode;
      b.classList.toggle("is-on", on);
      b.setAttribute("aria-checked", String(on));
    });
  }

  function wireEvents() {
    $("run-btn").addEventListener("click", runPipeline);
    $("red-btn").addEventListener("click", toggleRed);
    $("scenario-select").addEventListener("change", () => { updateAsOfReadout(); runPipeline(); });
    $("cqr-toggle").addEventListener("change", () => { $("cqr-txt").textContent = $("cqr-toggle").checked ? "On" : "Off"; });
    document.querySelectorAll(".seg-btn").forEach((b) => b.addEventListener("click", () => setMode(b.dataset.mode)));

    $("hyp-toggle").addEventListener("click", () => {
      const d = $("hyp-drawer");
      d.hidden = !d.hidden;
      $("hyp-toggle").setAttribute("aria-expanded", String(!d.hidden));
      $("hyp-toggle").textContent = d.hidden ? "Edit hypotheses" : "Close hypotheses";
    });
    ["h-tariff", "h-cost", "h-budget", "h-peaks", "h-flex", "h-window", "h-used"].forEach((id) => {
      $(id).addEventListener("input", renderGaugeAndKpis);
      $(id).addEventListener("change", renderGaugeAndKpis);
    });
    $("hyp-reset").addEventListener("click", () => { writeHyp(DEFAULT_HYP); renderGaugeAndKpis(); });
    $("hyp-apply").addEventListener("click", () => {
      $("hyp-drawer").hidden = true;
      $("hyp-toggle").setAttribute("aria-expanded", "false");
      $("hyp-toggle").textContent = "Edit hypotheses";
      runPipeline();
    });

    $("btn-approve").addEventListener("click", () => submitHitl("APPROVED"));
    $("btn-halve").addEventListener("click", () => submitHitl("REDUCED"));
    $("btn-hold").addEventListener("click", () => submitHitl("REJECTED"));

    document.querySelectorAll(".tab").forEach((b) => b.addEventListener("click", () => switchTab(b.dataset.tab)));
    document.querySelectorAll(".fig").forEach((f) => f.addEventListener("click", () => openLightbox(f.dataset.src, f.querySelector("figcaption")?.textContent || "")));
    $("lightbox-close").addEventListener("click", closeLightbox);
    $("lightbox").addEventListener("click", (e) => { if (e.target === $("lightbox")) closeLightbox(); });
    document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !$("lightbox").hidden) closeLightbox(); });
    document.addEventListener("click", (e) => {
      const btn = e.target.closest?.(".copy-btn");
      if (btn) copyText(btn.dataset.copy || "", btn);
    });

    let rt = null;
    window.addEventListener("resize", () => {
      clearTimeout(rt);
      rt = setTimeout(() => { syncCmdHeight(); if (state.run) renderFanChart(); }, 120);
    });
  }

  function syncCmdHeight() {
    const h = document.querySelector(".cmd")?.offsetHeight;
    if (h) document.documentElement.style.setProperty("--cmd-h", `${h}px`);
  }

  async function boot() {
    renderBrandMark();
    syncCmdHeight();
    wireEvents();
    setMode("live");
    writeHyp(DEFAULT_HYP);
    renderGaugeAndKpis();
    renderTexasMap();
    renderExperiments();
    syncHitl();
    await Promise.allSettled([loadHealth(), loadScenarios()]);
    syncCmdHeight();
    loadBacktest();
    loadOod();
    loadTimestralAblation();
    loadWeatherAblation();
    await runPipeline();
  }

  document.addEventListener("DOMContentLoaded", boot);
})();
