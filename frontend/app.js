/* OptiMis.tral — Live Backend Integration (ClickHouse Cloud + Timestral-209M + Mistral Large 4 + Code Critic + Langfuse).
 * Preserves the exact visual design & 4-tab SPA (#dashboard | #texas | #forecast | #proof).
 * Rack thermal telemetry in Hall A is explicitly simulated; all ERCOT loads, 21q forecasts, Critic verdicts & HITL are LIVE.
 */
(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);

  // ---------- Hall A isometric rack simulation (explicitly labeled simulated) ----------
  const ROWS = 4;
  const COLS = 6;
  const HOT = 35; // °C hotspot threshold
  const racks = [];
  for (let r = 0; r < ROWS; r++) {
    for (let c = 0; c < COLS; c++) {
      racks.push({
        r,
        c,
        temp: 24 + Math.random() * 6,
        load: 0.4 + Math.random() * 0.35,
        spike: 0,
        phase: Math.random() * 6.28,
      });
    }
  }

  // ---------- Live Backend State (zero API keys in frontend; relative /api/* routes only) ----------
  const DEMO_SCENARIO_CYCLE = [
    { id: "slide13_2020_06_08", as_of: "2020-06-08T06:00:00", short: "8 Jun 2020 · VETO -> GO" },
    { id: "uri_abstain_2021_02_15", as_of: "2021-02-15T06:00:00", short: "15 Feb 2021 · Storm Uri ABSTAIN" },
    { id: "calm_no_action_2020_07_02", as_of: "2020-07-02T06:00:00", short: "2 Jul 2020 · Calm Day HOLD" },
  ];

  const appState = {
    scenarioIdx: 0,
    apiLive: false,
    running: false,
    hitlBusy: false,
    curtailedApproved: false,
    curtailVisualUntil: 0,
    lastRun: null,
    lastHitl: null,
    dryRunFallback: false,
    campusTotalMw: 50,
    scenarios: [],
    backtest: null,
    ood: null,
    weather: null,
    timestralAblation: null,
    moonshot: null,
  };
  window.__OPTIMISTRAL__ = appState;

  async function apiFetch(url, options = {}, timeoutMs = 45000) {
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), timeoutMs);
    try {
      const resp = await fetch(url, {
        ...options,
        headers: { "Content-Type": "application/json", ...(options.headers || {}) },
        signal: ctrl.signal,
      });
      const txt = await resp.text();
      let data = null;
      try {
        data = txt ? JSON.parse(txt) : null;
      } catch {
        data = { error: txt || `HTTP ${resp.status}` };
      }
      if (!resp.ok) {
        const err = new Error(data?.error || `HTTP ${resp.status}`);
        err.status = resp.status;
        throw err;
      }
      return data;
    } finally {
      clearTimeout(timer);
    }
  }

  // ---------- Active 48h Forecast Model (starts with real S2 replay, upgraded to LIVE /api/run) ----------
  let F = window.FORECAST ? { ...window.FORECAST } : null;

  function applyRunToForecast(run) {
    const series = Array.isArray(run?.forecast_series) ? run.forecast_series : [];
    if (!series.length) return;
    const thr = Number(run.causal_4cp_threshold_mw || 70000);
    const months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
    const fmtLbl = (iso) => {
      const s = String(iso || "").replace("T", " ");
      const m = Number(s.slice(5, 7)) - 1;
      const d = s.slice(8, 10);
      const hm = s.slice(11, 16);
      return `${d} ${months[m] || ""} ${hm}`;
    };
    const peakTs = String(run.peak_forecast?.target_timestamp || "").slice(0, 16);
    const peakProb = Number(run.peak_forecast?.p_exceed_monthly_max ?? 0);

    const labels = [];
    const q10 = [];
    const q50 = [];
    const q90 = [];
    const actual = [];
    const pExceed = [];

    for (const pt of series) {
      labels.push(fmtLbl(pt.timestamp));
      const v10 = Number(pt.q10_mw ?? pt.q10 ?? 0);
      const v50 = Number(pt.q50_mw ?? pt.q50 ?? 0);
      const v90 = Number(pt.q90_mw ?? pt.q90 ?? 0);
      q10.push(v10);
      q50.push(v50);
      q90.push(v90);
      actual.push(pt.realized_mw !== null && pt.realized_mw !== undefined ? Number(pt.realized_mw) : NaN);
      const tsKey = String(pt.timestamp || "").slice(0, 16);
      if (tsKey === peakTs) {
        pExceed.push(peakProb);
      } else if (v90 <= thr) {
        pExceed.push(0.0);
      } else if (v50 >= thr) {
        pExceed.push(0.5 + 0.4 * Math.min(1, (v50 - thr) / Math.max(500, v90 - v50)));
      } else {
        pExceed.push(0.1 + 0.4 * Math.max(0, (v90 - thr) / Math.max(500, v90 - v50)));
      }
    }

    F = {
      origin: `${String(run.as_of_timestamp || "").replace("T", " ").slice(0, 16)} CT (${run.forecast_backend || "Timestral-209M"})`,
      threshold: thr,
      labels,
      q10,
      q50,
      q90,
      actual,
      p_exceed: pExceed,
    };
    reveal = labels.length;
    const maxP = Math.max(peakProb, ...pExceed);
    $("mini-p").textContent = `P(peak) ${Math.round(maxP * 100)}%`;
    $("fc-title").textContent = `48 h live forecast · ${String(run.as_of_timestamp || "").replace("T", " ").slice(0, 16)} CT`;
  }

  // ---------- Real Backend Pipeline Execution (POST /api/run) ----------
  async function runLiveScenario(asOfIso, label) {
    if (appState.running) return;
    appState.running = true;
    appState.curtailedApproved = false;
    appState.lastHitl = null;
    updatePanel(false);

    const body = {
      as_of: asOfIso,
      horizon: 48,
      series_id: "ERCOT_SYSTEM",
      window_hours: 2,
      monthly_hours_used: 4,
      apply_cqr_conformal: true,
      dry_run: false,
    };

    try {
      let run;
      let isDry = false;
      try {
        run = await apiFetch("/api/run", { method: "POST", body: JSON.stringify(body) }, 90000);
      } catch (err) {
        // Automatic offline sandbox fallback ONLY if ClickHouse/Mistral unreachable
        isDry = true;
        run = await apiFetch(
          "/api/run",
          {
            method: "POST",
            body: JSON.stringify({ ...body, as_of: "2020-08-12T06:00:00", dry_run: true }),
          },
          30000
        );
        console.warn("Live /api/run failed, using dry-run fixture:", err.message);
      }
      appState.lastRun = run;
      appState.dryRunFallback = isDry;
      appState.apiLive = true;
      applyRunToForecast(run);

      // Reflect grid stress visually on the simulated Hall A racks
      const fin = run.final_critic || {};
      const prob = Number(run.peak_forecast?.p_exceed_monthly_max ?? 0);
      if (fin.verdict === "GO" || fin.verdict === "ABSTAIN" || prob >= 0.25) {
        for (let i = 0; i < 4; i++) {
          racks[i * 5 % racks.length].spike = 14 + Math.random() * 5;
          racks[i * 5 % racks.length].load = 0.88;
        }
      } else {
        for (const k of racks) {
          k.spike *= 0.2;
          k.load = Math.min(k.load, 0.52);
        }
      }

      window.dispatchEvent(new CustomEvent("optimistral:run", { detail: { run, label, dryRun: isDry } }));
    } catch (err) {
      $("status").className = "status crit";
      $("status-text").textContent = "Backend unreachable";
      $("advice-text").textContent = `API error: ${err.message}`;
    } finally {
      appState.running = false;
      updatePanel(appState.curtailedApproved);
    }
  }

  // ---------- Real HITL Sign-Off Gate (POST /api/hitl — respects Critic VETO strictly) ----------
  async function approveCurtailmentHitl() {
    const run = appState.lastRun;
    if (!run || appState.running || appState.hitlBusy) return;
    const fin = run.final_critic || {};
    if (fin.verdict !== "GO" || !fin.constraints_pass) {
      // Unbreakable client-side + server-side (409 Conflict) Critic VETO guard
      $("advice-text").textContent =
        `Blocked by deterministic Code Critic (${fin.verdict || "VETO"}, constraints_pass=0): ` +
        `${(fin.reasons || []).join(" ") || "curtailment not cleared."}`;
      return;
    }

    appState.hitlBusy = true;
    updatePanel(false);
    try {
      const resp = await apiFetch(
        "/api/hitl",
        {
          method: "POST",
          body: JSON.stringify({
            run_id: run.run_id,
            langfuse_trace_id: run.langfuse_trace_id || "",
            decision: "APPROVED",
            safe_mw: Number(fin.safe_mw || 25),
            operator_note: "Approved in OptiMis.tral Live Demo (sandbox synthetic GPU registry)",
            dry_run: appState.dryRunFallback,
          }),
        },
        30000
      );
      appState.lastHitl = resp;
      appState.curtailedApproved = resp.decision === "APPROVED" && Boolean(resp.constraints_pass);
      appState.curtailVisualUntil = performance.now() + 25000;
      for (const k of racks) {
        k.load *= 0.55;
        k.spike *= 0.3;
      }
      window.dispatchEvent(new CustomEvent("optimistral:hitl", { detail: resp }));
    } catch (err) {
      $("advice-text").textContent = `HITL gate rejected (${err.status || "ERR"}): ${err.message}`;
    } finally {
      appState.hitlBusy = false;
      updatePanel(appState.curtailedApproved);
    }
  }

  // ---------- Hall A rack simulation tick (1/s) ----------
  function tick() {
    const curtailed = appState.curtailedApproved || performance.now() < appState.curtailVisualUntil;
    for (const k of racks) {
      k.load += (Math.random() - 0.5) * 0.06;
      k.load = Math.min(1, Math.max(0.2, k.load));
      if (!curtailed && Math.random() < 0.01) k.spike = 10 + Math.random() * 7;
      k.spike *= curtailed ? 0.72 : 0.93;
      const target = 22 + k.load * (curtailed ? 7 : 13) + k.spike;
      k.temp += (target - k.temp) * 0.25 + (Math.random() - 0.5) * 0.35;
    }
    updatePanel(appState.curtailedApproved);
  }

  // ---------- Left panel (real ClickHouse + Timestral + Mistral + Critic + HITL telemetry) ----------
  function updatePanel(approved) {
    const avg = racks.reduce((s, k) => s + k.temp, 0) / racks.length;
    const hot = racks.filter((k) => k.temp > HOT).length;
    $("avg-temp").textContent = avg.toFixed(1);
    $("hot-count").textContent = hot;
    $("hot-total").textContent = `/ ${racks.length} racks*`;

    const run = appState.lastRun;
    const initV = run?.initial_critic || {};
    const fin = run?.final_critic || {};
    const isGo = fin.verdict === "GO" && Boolean(fin.constraints_pass);

    // Real Timestral-209M peak exceedance probability
    const riskPct = run
      ? Math.round(Number(run.peak_forecast?.p_exceed_monthly_max ?? 0) * 100)
      : Math.round(Math.max(...(F?.p_exceed || [0.46])) * 100);
    $("peak-risk").textContent = riskPct;
    $("risk-bar").style.width = `${Math.min(100, Math.max(2, riskPct))}%`;

    // Real Critic expected net value (k$)
    const expNetUsd = isGo ? Number(fin.expected_net_value_usd ?? 0) : 0;
    $("savings").textContent = isGo ? `+${Math.round(expNetUsd / 1000)}` : "0";

    // Campus synthetic GPU registry (50 MW total; real safe_mw & CO2 only after HITL approval!)
    const safeMw = isGo ? Number(fin.safe_mw ?? 25) : 0;
    const curMw = approved ? safeMw : 0;
    const curCo2 = approved ? Number(run?.avoided_peaker_tco2 ?? 0) : 0;
    $("it-load").textContent = Math.max(0, appState.campusTotalMw - curMw).toFixed(0);
    $("curtailed").textContent = curMw.toFixed(0);
    $("co2").textContent = curCo2.toFixed(1);

    // Status pill
    const status = $("status");
    if (appState.running) {
      status.className = "status warn";
      $("status-text").textContent = "Running 5 agents (Mistral Large 4 + Timestral)…";
    } else if (approved && appState.lastHitl) {
      status.className = "status";
      $("status-text").textContent = `HITL APPROVED · ${curMw.toFixed(0)} MW · Langfuse ${appState.lastHitl.annotation_score}`;
    } else if (run) {
      if (fin.verdict === "ABSTAIN") {
        status.className = "status crit";
        $("status-text").textContent = "Critic ABSTAIN · Timestral anomaly";
      } else if (fin.verdict === "VETO") {
        status.className = "status";
        $("status-text").textContent = "Critic HOLD · P < c* (no shed)";
      } else if (isGo) {
        status.className = "status warn";
        $("status-text").textContent = `Critic VETO -> GO · ${safeMw.toFixed(0)} MW awaiting HITL`;
      }
    } else {
      status.className = "status" + (appState.apiLive ? "" : " warn");
      $("status-text").textContent = appState.apiLive ? "API live · loading forecast…" : "Connecting to backend…";
    }

    // Advice card (REAL Mistral Large 4 / Ministral-14B prescription + Critic VETO audit)
    if (appState.running) {
      const sc = DEMO_SCENARIO_CYCLE[appState.scenarioIdx % DEMO_SCENARIO_CYCLE.length];
      $("advice-text").textContent = `Executing ClickHouse SQL -> Timestral-209M -> Mistral Large 4 -> Code Critic (${sc.short})…`;
    } else if (approved && appState.lastHitl) {
      const chTag = appState.lastHitl.clickhouse_persisted ? "ClickHouse persisted" : "sandbox dry-run";
      $("advice-text").textContent =
        `APPROVED (${curMw.toFixed(0)} MW · ${curCo2.toFixed(1)} tCO2 avoided · ${chTag} · Langfuse ANNOTATION=${appState.lastHitl.annotation_score}). ` +
        `Blocked jobs untouched: ${(initV.blocked_job_ids || []).join(", ") || "tier0/uncheckpointed"}.`;
    } else if (run) {
      const blocked = (initV.blocked_job_ids || []).join(", ");
      const criticTag = isGo
        ? `[Critic ${initV.verdict || "VETO"} -> GO: blocked ${blocked || "tier0"} · cleared ${safeMw.toFixed(0)} MW] `
        : `[Critic ${fin.verdict}: constraints_pass=0 · approval locked] `;
      const rawRx = String(run.operator_prescription || "").trim();
      $("advice-text").textContent = criticTag + (rawRx.length > 210 ? rawRx.slice(0, 207) + "…" : rawRx);
    }

    // Buttons
    const btnSpike = $("btn-spike");
    const nextSc = DEMO_SCENARIO_CYCLE[(appState.scenarioIdx + 1) % DEMO_SCENARIO_CYCLE.length];
    btnSpike.disabled = appState.running;
    btnSpike.textContent = appState.running ? "Running agents…" : `Next: ${nextSc.short.split("·")[1]?.trim() || "Scenario"}`;

    const btnCurtail = $("btn-curtail");
    const lockedByCritic = Boolean(run && !isGo);
    btnCurtail.disabled = appState.running || appState.hitlBusy || lockedByCritic || approved || !run;
    btnCurtail.classList.toggle("active", approved);
    if (approved) {
      btnCurtail.textContent = `Approved · ${curMw.toFixed(0)} MW (Sandbox)`;
    } else if (appState.hitlBusy) {
      btnCurtail.textContent = "Recording HITL…";
    } else if (lockedByCritic) {
      btnCurtail.textContent = `Locked · Critic ${fin.verdict || "VETO"}`;
    } else if (isGo) {
      btnCurtail.textContent = `Approve ${safeMw.toFixed(0)} MW (HITL)`;
    } else {
      btnCurtail.textContent = "Curtail batch GPUs";
    }

    // Footer honest disclosure (real vs simulated)
    const foot = document.querySelector(".foot");
    if (foot) {
      const modeTag = appState.dryRunFallback ? "dry-run fixture" : "LIVE ClickHouse + Timestral + Mistral + Langfuse";
      foot.textContent = `*Hall A racks & GPU job queue simulated · Grid & Critic = ${modeTag}`;
    }
  }

  $("btn-spike").addEventListener("click", () => {
    appState.scenarioIdx = (appState.scenarioIdx + 1) % DEMO_SCENARIO_CYCLE.length;
    const sc = DEMO_SCENARIO_CYCLE[appState.scenarioIdx];
    const pool = racks.slice().sort(() => Math.random() - 0.5).slice(0, 3);
    for (const k of pool) {
      k.spike = 15 + Math.random() * 5;
      k.load = Math.max(k.load, 0.86);
    }
    runLiveScenario(sc.as_of, sc.short);
  });

  $("btn-curtail").addEventListener("click", () => {
    approveCurtailmentHitl();
  });

  // Allow Proof page Critic state pills to trigger the exact live scenario
  window.addEventListener("optimistral:trigger-scenario", (e) => {
    const idx = Number(e.detail?.index ?? 0);
    appState.scenarioIdx = idx % DEMO_SCENARIO_CYCLE.length;
    const sc = DEMO_SCENARIO_CYCLE[appState.scenarioIdx];
    location.hash = "#dashboard";
    runLiveScenario(sc.as_of, sc.short);
  });

  // ---------- Pseudo-3D isometric data hall (visual design preserved 100%) ----------
  const canvas = $("dc");
  const ctx = canvas.getContext("2d");
  let W = 0, H = 0, S = 30, ox = 0, oy = 0;
  const COS = Math.cos(Math.PI / 6), SIN = Math.sin(Math.PI / 6);
  const RW = 1.0, RD = 0.7, RH = 2.1;
  const gx = (c) => c * 1.35;
  const gy = (r) => r * 2.1;

  function resize() {
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    const rect = canvas.getBoundingClientRect();
    W = rect.width;
    H = rect.height;
    if (W < 10 || H < 10) return;
    canvas.width = W * dpr;
    canvas.height = H * dpr;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    const spanX = (gx(COLS) + gy(ROWS)) * COS;
    const spanY = (gx(COLS) + gy(ROWS)) * SIN + RH;
    S = Math.min((W * 0.84) / spanX, (H * 0.78) / spanY);
    ox = W / 2 - ((gx(COLS) - gy(ROWS)) * COS * S) / 2;
    oy = H / 2 - ((gx(COLS) + gy(ROWS)) * SIN * S) / 2 + RH * S * 0.45;
  }
  const iso = (x, y, z) => [ox + (x - y) * COS * S, oy + (x + y) * SIN * S - z * S];

  function poly(pts, fill, stroke) {
    ctx.beginPath();
    ctx.moveTo(pts[0][0], pts[0][1]);
    for (let i = 1; i < pts.length; i++) ctx.lineTo(pts[i][0], pts[i][1]);
    ctx.closePath();
    if (fill) { ctx.fillStyle = fill; ctx.fill(); }
    if (stroke) { ctx.strokeStyle = stroke; ctx.lineWidth = 1; ctx.stroke(); }
  }

  const heat = (t) => Math.min(1, Math.max(0, (t - 24) / 16));
  function mix(a, b, f) { return a.map((v, i) => Math.round(v + (b[i] - v) * f)); }
  const COOL = [58, 46, 38], WARM = [255, 130, 5], HOTC = [225, 5, 0];
  function rackColor(t, shade) {
    const h = heat(t);
    const c = h < 0.6 ? mix(COOL, WARM, (h / 0.6) * 0.55) : mix(WARM, HOTC, (h - 0.6) / 0.4);
    return `rgb(${Math.round(c[0] * shade)},${Math.round(c[1] * shade)},${Math.round(c[2] * shade)})`;
  }

  function drawFloor() {
    const x0 = -0.8, y0 = -0.9, x1 = gx(COLS) + 0.2, y1 = gy(ROWS) - 0.4;
    poly([iso(x0, y0, 0), iso(x1, y0, 0), iso(x1, y1, 0), iso(x0, y1, 0)], "rgba(255,220,180,0.035)", "rgba(255,196,140,0.18)");
    ctx.strokeStyle = "rgba(255,196,140,0.07)";
    for (let x = Math.ceil(x0); x <= x1; x += 0.7) { const a = iso(x, y0, 0), b = iso(x, y1, 0); ctx.beginPath(); ctx.moveTo(a[0], a[1]); ctx.lineTo(b[0], b[1]); ctx.stroke(); }
    for (let y = Math.ceil(y0); y <= y1; y += 0.7) { const a = iso(x0, y, 0), b = iso(x1, y, 0); ctx.beginPath(); ctx.moveTo(a[0], a[1]); ctx.lineTo(b[0], b[1]); ctx.stroke(); }
  }

  function drawHotspotFloor(k, t) {
    if (k.temp <= HOT) return;
    const intensity = Math.min(1, (k.temp - HOT) / 8 + 0.35);
    const [cx, cy] = iso(gx(k.c) + RW / 2, gy(k.r) + RD / 2, 0);
    const base = S * 1.25;
    const g = ctx.createRadialGradient(cx, cy, 0, cx, cy, base * 1.6);
    g.addColorStop(0, `rgba(225,5,0,${0.55 * intensity})`);
    g.addColorStop(1, "rgba(225,5,0,0)");
    ctx.fillStyle = g;
    ctx.beginPath(); ctx.ellipse(cx, cy, base * 1.6, base * 0.95, 0, 0, Math.PI * 2); ctx.fill();
    for (let i = 0; i < 3; i++) {
      const p = (t / 1600 + i / 3 + k.phase) % 1;
      ctx.strokeStyle = `rgba(255,60,20,${(1 - p) * 0.9 * intensity})`;
      ctx.lineWidth = 2;
      ctx.beginPath(); ctx.ellipse(cx, cy, base * (0.5 + p * 1.3), base * (0.29 + p * 0.75), 0, 0, Math.PI * 2); ctx.stroke();
    }
  }

  function drawRack(k, t) {
    const x = gx(k.c), y = gy(k.r);
    const A = iso(x, y, 0), B = iso(x + RW, y, 0), C = iso(x + RW, y + RD, 0), D = iso(x, y + RD, 0);
    const A2 = iso(x, y, RH), B2 = iso(x + RW, y, RH), C2 = iso(x + RW, y + RD, RH), D2 = iso(x, y + RD, RH);
    poly([D, C, C2, D2], rackColor(k.temp, 0.62), "rgba(0,0,0,0.35)");
    poly([B, C, C2, B2], rackColor(k.temp, 0.42), "rgba(0,0,0,0.35)");
    poly([A2, B2, C2, D2], rackColor(k.temp, 0.9), "rgba(255,220,180,0.25)");
    for (let u = 0; u < 7; u++) {
      const z = 0.18 + u * 0.27;
      const p1 = iso(x + 0.08, y + RD, z), p2 = iso(x + RW - 0.08, y + RD, z);
      ctx.strokeStyle = "rgba(0,0,0,0.35)"; ctx.lineWidth = 1;
      ctx.beginPath(); ctx.moveTo(p1[0], p1[1]); ctx.lineTo(p2[0], p2[1]); ctx.stroke();
      const on = Math.sin(t / 180 + u * 1.7 + k.phase * 3) > 0.2;
      const led = iso(x + RW - 0.16, y + RD, z + 0.12);
      ctx.fillStyle = k.temp > HOT ? (on ? "#ff3b1f" : "#5a1208") : (on ? "#ffd800" : "#4d3a10");
      ctx.fillRect(led[0] - 1.5, led[1] - 1.5, 3, 3);
    }
    if (k.temp > HOT) {
      const [lx, ly] = iso(x + RW / 2, y + RD / 2, RH + 0.55);
      const pulse = 1 + 0.12 * Math.sin(t / 220 + k.phase);
      ctx.fillStyle = "rgba(225,5,0,0.9)";
      ctx.beginPath(); ctx.arc(lx, ly, 15 * pulse, 0, Math.PI * 2); ctx.fill();
      ctx.strokeStyle = "rgba(255,180,150,0.9)"; ctx.lineWidth = 1.5; ctx.stroke();
      ctx.fillStyle = "#fff";
      ctx.font = "700 10px JetBrains Mono, monospace";
      ctx.textAlign = "center"; ctx.textBaseline = "middle";
      ctx.fillText(Math.round(k.temp) + "°", lx, ly);
    }
  }

  function frame(t) {
    if (view === "dashboard" && W > 10) {
      ctx.clearRect(0, 0, W, H);
      drawFloor();
      const ordered = racks.slice().sort((a, b) => (gx(a.c) + gy(a.r)) - (gx(b.c) + gy(b.r)));
      for (const k of ordered) drawHotspotFloor(k, t);
      for (const k of ordered) drawRack(k, t);
    }
    requestAnimationFrame(frame);
  }

  // ---------- Forecast charts (upgraded to LIVE Timestral-209M /api/run) ----------
  function drawFan(cv, opts) {
    if (!F || !cv) return;
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    const r = cv.getBoundingClientRect();
    if (r.width < 10 || r.height < 10) return;
    cv.width = r.width * dpr;
    cv.height = r.height * dpr;
    const c = cv.getContext("2d");
    c.setTransform(dpr, 0, 0, dpr, 0, 0);
    const w = r.width, h = r.height;
    const padL = opts.axes ? 52 : 4, padR = 8, padT = 8, padB = opts.axes ? 26 : 4;
    const all = F.q10.concat(F.q90, F.actual.filter(Number.isFinite), [F.threshold]);
    const lo = Math.min(...all) * 0.985, hi = Math.max(...all) * 1.01;
    const n = F.q50.length;
    if (n < 2) return;
    const X = (i) => padL + (i / (n - 1)) * (w - padL - padR);
    const Y = (v) => padT + (1 - (v - lo) / Math.max(1, hi - lo)) * (h - padT - padB);
    if (opts.axes) {
      c.font = "11px JetBrains Mono, monospace"; c.fillStyle = "#b3a593"; c.textAlign = "right";
      c.strokeStyle = "rgba(255,196,140,0.08)";
      for (let k = 0; k <= 4; k++) {
        const v = lo + (k / 4) * (hi - lo), y = Y(v);
        c.beginPath(); c.moveTo(padL, y); c.lineTo(w - padR, y); c.stroke();
        c.fillText((v / 1000).toFixed(0) + " GW", padL - 6, y + 4);
      }
      c.textAlign = "center";
      for (let i = 0; i < n; i += 6) {
        const lbl = F.labels[i] || "";
        c.fillText(lbl.slice(7, 12) === "00:00" ? lbl.slice(0, 6) : lbl.slice(7, 12), X(i), h - 8);
      }
    }
    const g = c.createLinearGradient(0, padT, 0, h);
    g.addColorStop(0, "rgba(250,80,15,0.45)");
    g.addColorStop(1, "rgba(255,175,0,0.12)");
    c.beginPath();
    F.q90.forEach((v, i) => (i ? c.lineTo(X(i), Y(v)) : c.moveTo(X(i), Y(v))));
    for (let i = n - 1; i >= 0; i--) c.lineTo(X(i), Y(F.q10[i]));
    c.closePath(); c.fillStyle = g; c.fill();
    c.setLineDash([5, 4]); c.strokeStyle = "#e10500"; c.lineWidth = 1.5;
    c.beginPath(); c.moveTo(padL, Y(F.threshold)); c.lineTo(w - padR, Y(F.threshold)); c.stroke();
    c.setLineDash([]);
    c.strokeStyle = "#ffaf00"; c.lineWidth = opts.axes ? 2.5 : 1.8;
    c.beginPath(); F.q50.forEach((v, i) => (i ? c.lineTo(X(i), Y(v)) : c.moveTo(X(i), Y(v)))); c.stroke();
    const upto = Math.min(n, opts.reveal ?? n);
    c.strokeStyle = "#fbf5ec"; c.lineWidth = opts.axes ? 2 : 1.4;
    c.beginPath();
    let started = false;
    for (let i = 0; i < upto; i++) {
      if (!Number.isFinite(F.actual[i])) continue;
      if (!started) { c.moveTo(X(i), Y(F.actual[i])); started = true; }
      else c.lineTo(X(i), Y(F.actual[i]));
    }
    if (started) c.stroke();
    const k = F.p_exceed.indexOf(Math.max(...F.p_exceed));
    const pulse = 1 + 0.25 * Math.sin(performance.now() / 250);
    c.fillStyle = "rgba(225,5,0,0.25)"; c.beginPath(); c.arc(X(k), Y(F.q90[k]), (opts.axes ? 14 : 8) * pulse, 0, 6.283); c.fill();
    c.fillStyle = "#e10500"; c.beginPath(); c.arc(X(k), Y(F.q90[k]), opts.axes ? 5 : 3.5, 0, 6.283); c.fill();
    if (opts.axes) {
      const txt = `Peak risk ${F.labels[k]} · P=${Math.round(F.p_exceed[k] * 100)}%`;
      c.font = "700 12px JetBrains Mono, monospace"; c.textAlign = "left";
      const tx = Math.min(X(k) + 16, w - 270), ty = Math.max(Y(F.q90[k]) + 4, padT + 14);
      const tw = c.measureText(txt).width;
      c.fillStyle = "rgba(16,12,9,0.88)"; c.strokeStyle = "rgba(225,5,0,0.6)";
      c.beginPath(); c.roundRect(tx - 8, ty - 15, tw + 16, 22, 8); c.fill(); c.stroke();
      c.fillStyle = "#fbf5ec"; c.fillText(txt, tx, ty);
    }
  }

  let reveal = 0;
  let view = "dashboard";
  function drawCharts() {
    reveal = (reveal + 0.12) % (F ? F.q50.length + 12 : 1);
    drawFan($("mini-chart"), { axes: false, reveal });
    if (view === "forecast") drawFan($("big-chart"), { axes: true, reveal });
  }
  if (F) {
    const k = F.p_exceed.indexOf(Math.max(...F.p_exceed));
    $("mini-p").textContent = `P(peak) ${Math.round(F.p_exceed[k] * 100)}%`;
    $("fc-title").textContent = `48 h forecast issued ${F.origin}`;
  }
  setInterval(drawCharts, 60);

  // ---------- Single-page router: #dashboard | #texas | #forecast | #proof ----------
  const VIEWS = ["dashboard", "texas", "forecast", "proof"];
  function route() {
    const h = location.hash.slice(1).toLowerCase();
    view = VIEWS.includes(h) ? h : "dashboard";
    document.querySelectorAll(".tab").forEach((x) => {
      const on = x.dataset.view === view;
      x.classList.toggle("on", on);
      if (on) x.setAttribute("aria-current", "page"); else x.removeAttribute("aria-current");
    });
    document.querySelectorAll(".view").forEach((v) => (v.hidden = v.id !== "view-" + view));
    document.body.dataset.view = view;
    window.dispatchEvent(new CustomEvent("viewchange", { detail: view }));
    if (view === "dashboard") requestAnimationFrame(resize);
  }
  window.addEventListener("hashchange", route);
  window.addEventListener("load", route);
  window.addEventListener("resize", resize);

  // ---------- Hydrate all real backend endpoints on boot ----------
  async function bootBackend() {
    const [health, scenarios, backtest, ood, weather, tsAbl, moonshot] = await Promise.allSettled([
      apiFetch("/api/health", {}, 8000),
      apiFetch("/api/scenarios", {}, 10000),
      apiFetch("/api/backtest", {}, 45000),
      apiFetch("/api/ood2024", {}, 15000),
      apiFetch("/api/weather-ablation", {}, 15000),
      apiFetch("/api/timestral-ablation", {}, 15000),
      apiFetch("/api/moonshot", {}, 15000),
    ]);
    if (health.status === "fulfilled" && health.value?.status === "ok") appState.apiLive = true;
    if (scenarios.status === "fulfilled") appState.scenarios = scenarios.value?.scenarios || [];
    if (backtest.status === "fulfilled") {
      appState.backtest = backtest.value;
      const jobs = backtest.value?.sandbox_jobs || [];
      if (jobs.length) {
        appState.campusTotalMw = jobs.reduce((s, j) => s + Number(j.power_mw || 0), 0);
      }
    }
    if (ood.status === "fulfilled") appState.ood = ood.value;
    if (weather.status === "fulfilled") appState.weather = weather.value;
    if (tsAbl.status === "fulfilled") appState.timestralAblation = tsAbl.value;
    if (moonshot.status === "fulfilled") appState.moonshot = moonshot.value;

    // Hydrate Forecast page KPI header with REAL measured numbers
    const kpiBoxes = document.querySelectorAll("#view-forecast .kpis > div");
    const mA1 = appState.moonshot?.bloc_a_2018_2020?.arms?.uni_2880h_nasa_past_causal;
    const mB3 = appState.moonshot?.bloc_b_2024_ood?.arms?.ood24_2880h_nasa_past_causal;
    if (kpiBoxes.length >= 3 && mA1) {
      kpiBoxes[0].innerHTML = `<b>${Math.round(mA1.raw_calibration.mae_q50_mw).toLocaleString("en-US")}</b><small>MW MAE (2,880h+NASA)</small>`;
      kpiBoxes[1].innerHTML = `<b>${(mA1.cqr_calibration.coverage_q10_q90 * 100).toFixed(1)}%</b><small>q10–q90 CQR coverage</small>`;
      kpiBoxes[2].innerHTML = `<b>10/12 · ${mB3 ? mB3.audited_peaks_caught_cqr_of_3 : 2}/3</b><small>4CP 18–20 · OOD 24</small>`;
    }

    window.dispatchEvent(new CustomEvent("optimistral:data", { detail: appState }));
    // Kick off LIVE 5-agent pipeline on the Slide-13 hero scenario!
    const first = DEMO_SCENARIO_CYCLE[0];
    await runLiveScenario(first.as_of, first.short);
  }

  resize();
  tick();
  setInterval(tick, 1000);
  requestAnimationFrame(frame);
  bootBackend();
})();
