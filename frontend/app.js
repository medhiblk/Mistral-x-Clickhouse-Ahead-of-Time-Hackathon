/* OptiMis.tral — live demo dashboard (simulated feed, zero dependencies). */
(() => {
  "use strict";

  const ROWS = 4;
  const COLS = 6;
  const HOT = 35; // °C threshold for a hotspot
  const racks = [];
  for (let r = 0; r < ROWS; r++) {
    for (let c = 0; c < COLS; c++) {
      racks.push({ r, c, temp: 24 + Math.random() * 6, load: 0.4 + Math.random() * 0.35, spike: 0, phase: Math.random() * 6.28 });
    }
  }

  let curtailUntil = 0;
  let savings = 0;
  let co2 = 0;

  // ---------- Simulation (1 tick / second) ----------
  function tick() {
    const now = performance.now();
    const curtailed = now < curtailUntil;
    for (const k of racks) {
      k.load += (Math.random() - 0.5) * 0.08;
      k.load = Math.min(1, Math.max(0.2, k.load));
      if (Math.random() < 0.012) k.spike = 10 + Math.random() * 8; // spontaneous heat event
      k.spike *= curtailed ? 0.75 : 0.93;
      const target = 22 + k.load * (curtailed ? 7 : 13) + k.spike;
      k.temp += (target - k.temp) * 0.25 + (Math.random() - 0.5) * 0.4;
    }
    if (curtailed) savings += 0.9 + Math.random() * 0.4;
    updatePanel(curtailed);
  }

  // ---------- Left panel ----------
  const $ = (id) => document.getElementById(id);
  function updatePanel(curtailed) {
    const avg = racks.reduce((s, k) => s + k.temp, 0) / racks.length;
    const hot = racks.filter((k) => k.temp > HOT).length;
    const risk = Math.min(97, Math.max(8, Math.round(avg * 2.4 - 38 + hot * 6)));
    $("avg-temp").textContent = avg.toFixed(1);
    $("hot-count").textContent = hot;
    $("hot-total").textContent = `/ ${racks.length} racks`;
    $("peak-risk").textContent = risk;
    $("risk-bar").style.width = risk + "%";
    $("savings").textContent = (12 + savings).toFixed(0);
    const itLoad = racks.reduce((sum, k) => sum + k.load, 0) / racks.length * 100;
    const shed = curtailed ? 40 * 0.6 : 0;
    co2 += (shed / 3600) * 0.48 * 60; // demo time runs 60x: 1 s = 1 min, 0.48 tCO2/MWh hypothesis
    $("it-load").textContent = itLoad.toFixed(0);
    $("curtailed").textContent = shed.toFixed(0);
    $("co2").textContent = co2.toFixed(1);

    const status = $("status");
    status.className = "status" + (hot >= 3 ? " crit" : hot >= 1 ? " warn" : "");
    $("status-text").textContent = hot >= 3 ? "Critical heat" : hot >= 1 ? "Watch" : "All systems nominal";

    let advice = "Keep all workloads running.";
    if (curtailed) advice = "Batch GPUs curtailed. Critical inference untouched.";
    else if (hot >= 3 || risk > 70) advice = `Curtail batch GPUs in ${hot} hot racks for 2 h.`;
    else if (hot >= 1) advice = "Monitor hot racks. No action yet.";
    $("advice-text").textContent = advice;
    $("btn-curtail").classList.toggle("active", curtailed);
    $("btn-curtail").textContent = curtailed ? "Curtailing…" : "Curtail batch GPUs";
  }

  $("btn-spike").addEventListener("click", () => {
    const pool = racks.slice().sort(() => Math.random() - 0.5).slice(0, 3);
    for (const k of pool) { k.spike = 16 + Math.random() * 6; k.load = Math.max(k.load, 0.85); }
    tick();
  });
  $("btn-curtail").addEventListener("click", () => {
    curtailUntil = performance.now() + 20000;
    for (const k of racks) k.load *= 0.6;
    tick();
  });

  // ---------- Pseudo-3D isometric data hall ----------
  const canvas = $("dc");
  const ctx = canvas.getContext("2d");
  let W = 0, H = 0, S = 30, ox = 0, oy = 0;
  const COS = Math.cos(Math.PI / 6), SIN = Math.sin(Math.PI / 6);
  const RW = 1.0, RD = 0.7, RH = 2.1; // rack footprint & height (world units)
  const gx = (c) => c * 1.35;
  const gy = (r) => r * 2.1;

  function resize() {
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    const rect = canvas.getBoundingClientRect();
    W = rect.width; H = rect.height;
    canvas.width = W * dpr; canvas.height = H * dpr;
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

  const heat = (t) => Math.min(1, Math.max(0, (t - 24) / 16)); // 0 cool → 1 very hot
  function mix(a, b, f) { return a.map((v, i) => Math.round(v + (b[i] - v) * f)); }
  const COOL = [58, 46, 38], WARM = [255, 130, 5], HOTC = [225, 5, 0];
  function rackColor(t, shade) {
    const h = heat(t);
    const c = h < 0.6 ? mix(COOL, WARM, h / 0.6 * 0.55) : mix(WARM, HOTC, (h - 0.6) / 0.4);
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
    // soft glow
    const g = ctx.createRadialGradient(cx, cy, 0, cx, cy, base * 1.6);
    g.addColorStop(0, `rgba(225,5,0,${0.55 * intensity})`);
    g.addColorStop(1, "rgba(225,5,0,0)");
    ctx.fillStyle = g;
    ctx.beginPath(); ctx.ellipse(cx, cy, base * 1.6, base * 0.95, 0, 0, Math.PI * 2); ctx.fill();
    // expanding rings
    for (let i = 0; i < 3; i++) {
      const p = ((t / 1600 + i / 3 + k.phase) % 1);
      ctx.strokeStyle = `rgba(255,60,20,${(1 - p) * 0.9 * intensity})`;
      ctx.lineWidth = 2;
      ctx.beginPath(); ctx.ellipse(cx, cy, base * (0.5 + p * 1.3), base * (0.29 + p * 0.75), 0, 0, Math.PI * 2); ctx.stroke();
    }
  }

  function drawRack(k, t) {
    const x = gx(k.c), y = gy(k.r);
    const A = iso(x, y, 0), B = iso(x + RW, y, 0), C = iso(x + RW, y + RD, 0), D = iso(x, y + RD, 0);
    const A2 = iso(x, y, RH), B2 = iso(x + RW, y, RH), C2 = iso(x + RW, y + RD, RH), D2 = iso(x, y + RD, RH);
    poly([D, C, C2, D2], rackColor(k.temp, 0.62), "rgba(0,0,0,0.35)"); // front
    poly([B, C, C2, B2], rackColor(k.temp, 0.42), "rgba(0,0,0,0.35)"); // side
    poly([A2, B2, C2, D2], rackColor(k.temp, 0.9), "rgba(255,220,180,0.25)"); // top
    // server blades + blinking LEDs on the front face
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
    ctx.clearRect(0, 0, W, H);
    drawFloor();
    const ordered = racks.slice().sort((a, b) => (gx(a.c) + gy(a.r)) - (gx(b.c) + gy(b.r)));
    for (const k of ordered) drawHotspotFloor(k, t);
    for (const k of ordered) drawRack(k, t);
    requestAnimationFrame(frame);
  }


  // ---------- Forecast charts (REAL Timestral-209M replay, window.FORECAST) ----------
  const F = window.FORECAST;
  function drawFan(cv, opts) {
    if (!F || !cv) return;
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    const r = cv.getBoundingClientRect();
    if (r.width < 10 || r.height < 10) return;
    cv.width = r.width * dpr; cv.height = r.height * dpr;
    const c = cv.getContext("2d");
    c.setTransform(dpr, 0, 0, dpr, 0, 0);
    const w = r.width, h = r.height;
    const padL = opts.axes ? 52 : 4, padR = 8, padT = 8, padB = opts.axes ? 26 : 4;
    const all = F.q10.concat(F.q90, F.actual.filter(Number.isFinite), [F.threshold]);
    const lo = Math.min(...all) * 0.985, hi = Math.max(...all) * 1.01;
    const n = F.q50.length;
    const X = (i) => padL + (i / (n - 1)) * (w - padL - padR);
    const Y = (v) => padT + (1 - (v - lo) / (hi - lo)) * (h - padT - padB);
    if (opts.axes) {
      c.font = "11px JetBrains Mono, monospace"; c.fillStyle = "#b3a593"; c.textAlign = "right";
      c.strokeStyle = "rgba(255,196,140,0.08)";
      for (let k = 0; k <= 4; k++) {
        const v = lo + (k / 4) * (hi - lo), y = Y(v);
        c.beginPath(); c.moveTo(padL, y); c.lineTo(w - padR, y); c.stroke();
        c.fillText((v / 1000).toFixed(0) + " GW", padL - 6, y + 4);
      }
      c.textAlign = "center";
      for (let i = 0; i < n; i += 6) c.fillText(F.labels[i].slice(7, 12) === "00:00" ? F.labels[i].slice(0, 6) : F.labels[i].slice(7, 12), X(i), h - 8);
    }
    // band
    const g = c.createLinearGradient(0, padT, 0, h);
    g.addColorStop(0, "rgba(250,80,15,0.45)"); g.addColorStop(1, "rgba(255,175,0,0.12)");
    c.beginPath();
    F.q90.forEach((v, i) => (i ? c.lineTo(X(i), Y(v)) : c.moveTo(X(i), Y(v))));
    for (let i = n - 1; i >= 0; i--) c.lineTo(X(i), Y(F.q10[i]));
    c.closePath(); c.fillStyle = g; c.fill();
    // threshold
    c.setLineDash([5, 4]); c.strokeStyle = "#e10500"; c.lineWidth = 1.5;
    c.beginPath(); c.moveTo(padL, Y(F.threshold)); c.lineTo(w - padR, Y(F.threshold)); c.stroke();
    c.setLineDash([]);
    // median
    c.strokeStyle = "#ffaf00"; c.lineWidth = opts.axes ? 2.5 : 1.8;
    c.beginPath(); F.q50.forEach((v, i) => (i ? c.lineTo(X(i), Y(v)) : c.moveTo(X(i), Y(v)))); c.stroke();
    // actual (revealed progressively = replay)
    const upto = Math.min(n, opts.reveal ?? n);
    c.strokeStyle = "#fbf5ec"; c.lineWidth = opts.axes ? 2 : 1.4;
    c.beginPath(); for (let i = 0; i < upto; i++) (i ? c.lineTo(X(i), Y(F.actual[i])) : c.moveTo(X(i), Y(F.actual[i]))); c.stroke();
    // peak-risk marker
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
    reveal = (reveal + 0.08) % (F ? F.q50.length + 12 : 1);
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
  resize();
  tick();
  setInterval(tick, 1000);
  requestAnimationFrame(frame);
})();
