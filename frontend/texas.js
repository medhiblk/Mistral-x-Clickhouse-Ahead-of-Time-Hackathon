/* OptiMis.tral — Texas 3D hub map + Proof page (zero dependencies). */
(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);

  // Approximate Texas outline (lon, lat), clockwise from the NW panhandle corner.
  const TX = [
    [-103.04, 36.5], [-100.0, 36.5], [-100.0, 34.56], [-99.2, 34.37], [-98.1, 34.13], [-97.0, 33.85],
    [-96.0, 33.85], [-95.2, 33.9], [-94.48, 33.64], [-94.04, 33.55], [-94.04, 31.0], [-93.8, 30.1],
    [-93.84, 29.7], [-94.7, 29.33], [-95.1, 29.1], [-96.0, 28.6], [-96.8, 28.2], [-97.2, 27.7],
    [-97.4, 27.0], [-97.2, 26.0], [-98.2, 26.1], [-99.1, 26.6], [-99.5, 27.5], [-100.3, 28.3],
    [-100.7, 29.1], [-101.4, 29.77], [-102.3, 29.88], [-102.7, 29.7], [-103.1, 28.98], [-103.8, 29.3],
    [-104.5, 29.7], [-104.9, 30.6], [-105.6, 31.1], [-106.2, 31.5], [-106.62, 31.99], [-103.06, 32.0],
  ];

  // REAL ERCOT weather-zone load at the 13 Aug 2020 17:00 CT hour (official 4CP interval 16:45).
  const ZONES = [
    { id: "NORTH_C", name: "North Central", mw: 25506, lon: -97.0, lat: 32.6 },
    { id: "COAST", name: "Coast", mw: 20407, lon: -95.3, lat: 29.6 },
    { id: "SOUTH_C", name: "South Central", mw: 12034, lon: -97.9, lat: 29.9 },
    { id: "SOUTHERN", name: "Southern", mw: 5669, lon: -98.3, lat: 27.2 },
    { id: "FAR_WEST", name: "Far West", mw: 4402, lon: -102.6, lat: 31.2 },
    { id: "EAST", name: "East", mw: 2868, lon: -94.9, lat: 31.8 },
    { id: "WEST", name: "West", mw: 2021, lon: -100.3, lat: 32.0 },
    { id: "NORTH", name: "North", mw: 1420, lon: -98.8, lat: 33.7 },
  ];

  // Hub locations = major ERCOT metros. Capacities are ILLUSTRATIVE (simulated) for the demo.
  const HUBS = [
    { name: "Dallas–Fort Worth", lon: -96.9, lat: 32.85, mw: 1800 },
    { name: "San Antonio", lon: -98.49, lat: 29.42, mw: 900, ldx: -58 },
    { name: "Abilene", lon: -99.73, lat: 32.45, mw: 1200 },
    { name: "Houston", lon: -95.4, lat: 29.8, mw: 700 },
    { name: "Austin", lon: -97.74, lat: 30.27, mw: 550, ldx: 52 },
    { name: "Midland–Odessa", lon: -102.1, lat: 31.95, mw: 300 },
    { name: "Waco", lon: -97.15, lat: 31.55, mw: 250, ldx: 44 },
    { name: "Corpus Christi", lon: -97.4, lat: 27.8, mw: 200 },
    { name: "Tyler", lon: -95.3, lat: 32.35, mw: 150 },
  ].map((h, i) => ({ ldx: 0, ...h, stress: [0.88, 0.5, 0.8, 0.76, 0.45, 0.4, 0.35, 0.3, 0.42][i], phase: i * 0.7 }));

  const totalGw = HUBS.reduce((s, h) => s + h.mw, 0) / 1000;
  $("tx-gw").textContent = totalGw.toFixed(1);

  // Zone bars (real data)
  const zbox = $("zones");
  const zmax = ZONES[0].mw;
  for (const z of ZONES) {
    const row = document.createElement("div");
    row.className = "zrow";
    row.innerHTML = `<span>${z.name}</span><i style="width:${(z.mw / zmax) * 100}%"></i><b>${(z.mw / 1000).toFixed(1)}</b>`;
    zbox.appendChild(row);
  }

  // ---------- 3D projection ----------
  const cv = $("tx");
  const ctx = cv.getContext("2d");
  let W = 0, H = 0, S = 1, yaw = -0.35, dragging = false, lastX = 0, active = false;
  const K = Math.cos((31 * Math.PI) / 180);
  const local = (lon, lat) => [(lon + 99.5) * K, -(lat - 31.2)];
  const TILT = 0.52;

  function resize() {
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    const r = cv.getBoundingClientRect();
    W = r.width; H = r.height;
    if (W < 10) return;
    cv.width = W * dpr; cv.height = H * dpr;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    S = Math.min(W / 13.2, H / 8.8);
  }
  function proj(lon, lat, z) {
    const [x, y] = local(lon, lat);
    const c = Math.cos(yaw), s = Math.sin(yaw);
    const xr = x * c - y * s, yr = x * s + y * c;
    return [W * 0.52 + xr * S, H * 0.57 + yr * S * TILT - z * S, yr];
  }

  function path(pts) {
    ctx.beginPath();
    pts.forEach((p, i) => (i ? ctx.lineTo(p[0], p[1]) : ctx.moveTo(p[0], p[1])));
    ctx.closePath();
  }

  function drawState() {
    const SLAB = 0.35;
    const top = TX.map(([lo, la]) => proj(lo, la, SLAB));
    const bot = TX.map(([lo, la]) => proj(lo, la, 0));
    // walls, back to front
    const walls = TX.map((_, i) => {
      const j = (i + 1) % TX.length;
      return { pts: [bot[i], bot[j], top[j], top[i]], d: (bot[i][2] + bot[j][2]) / 2 };
    }).sort((a, b) => a.d - b.d);
    for (const w of walls) {
      path(w.pts);
      ctx.fillStyle = "#3a1e0c";
      ctx.fill();
      ctx.strokeStyle = "rgba(255,130,5,0.25)";
      ctx.stroke();
    }
    // top surface
    path(top);
    const g = ctx.createLinearGradient(0, H * 0.2, 0, H * 0.9);
    g.addColorStop(0, "#2b1a10");
    g.addColorStop(1, "#4a240c");
    ctx.fillStyle = g;
    ctx.fill();
    ctx.save();
    path(top);
    ctx.clip();
    ctx.strokeStyle = "rgba(255,196,140,0.07)";
    for (let lo = -107; lo <= -93; lo += 1) {
      const a = proj(lo, 25.5, SLAB), b = proj(lo, 37, SLAB);
      ctx.beginPath(); ctx.moveTo(a[0], a[1]); ctx.lineTo(b[0], b[1]); ctx.stroke();
    }
    for (let la = 25; la <= 37; la += 1) {
      const a = proj(-107, la, SLAB), b = proj(-93, la, SLAB);
      ctx.beginPath(); ctx.moveTo(a[0], a[1]); ctx.lineTo(b[0], b[1]); ctx.stroke();
    }
    ctx.restore();
    path(top);
    ctx.strokeStyle = "rgba(255,175,0,0.75)";
    ctx.lineWidth = 1.6;
    ctx.stroke();
    ctx.lineWidth = 1;
    // zone heat glow (real zone load drives glow size)
    for (const z of ZONES) {
      const [x, y] = proj(z.lon, z.lat, SLAB);
      const r = S * (0.35 + Math.sqrt(z.mw / zmax) * 1.5);
      const gg = ctx.createRadialGradient(x, y, 0, x, y, r);
      gg.addColorStop(0, `rgba(255,130,5,${0.18 + 0.3 * (z.mw / zmax)})`);
      gg.addColorStop(1, "rgba(255,130,5,0)");
      ctx.fillStyle = gg;
      ctx.beginPath(); ctx.ellipse(x, y, r, r * TILT, 0, 0, 6.283); ctx.fill();
    }
    return SLAB;
  }

  function drawHub(h, t, base) {
    const hgt = 0.4 + (h.mw / 1800) * 2.6;
    const w = 0.16;
    const [x0, y0] = local(h.lon, h.lat);
    const corners = [[-w, -w], [w, -w], [w, w], [-w, w]].map(([dx, dy]) => {
      const c = Math.cos(yaw), s = Math.sin(yaw);
      const x = x0 + dx, y = y0 + dy;
      const xr = x * c - y * s, yr = x * s + y * c;
      return [W * 0.52 + xr * S, H * 0.57 + yr * S * TILT, yr];
    });
    const lift = (p, z) => [p[0], p[1] - z * S];
    const hot = h.stress > 0.7;
    // stress rings on the ground
    const [cx, cy] = proj(h.lon, h.lat, base);
    if (hot) {
      const intensity = Math.min(1, (h.stress - 0.7) / 0.25 + 0.4);
      const gg = ctx.createRadialGradient(cx, cy, 0, cx, cy, S * 1.1);
      gg.addColorStop(0, `rgba(225,5,0,${0.5 * intensity})`);
      gg.addColorStop(1, "rgba(225,5,0,0)");
      ctx.fillStyle = gg;
      ctx.beginPath(); ctx.ellipse(cx, cy, S * 1.1, S * 1.1 * TILT, 0, 0, 6.283); ctx.fill();
      for (let i = 0; i < 3; i++) {
        const p = (t / 1500 + i / 3 + h.phase) % 1;
        ctx.strokeStyle = `rgba(255,60,20,${(1 - p) * intensity})`;
        ctx.lineWidth = 2;
        ctx.beginPath(); ctx.ellipse(cx, cy, S * (0.25 + p * 0.95), S * (0.25 + p * 0.95) * TILT, 0, 0, 6.283); ctx.stroke();
      }
      ctx.lineWidth = 1;
    }
    // prism faces (draw the two front faces)
    const zb = base, zt = base + hgt;
    const faces = [[0, 1], [1, 2], [2, 3], [3, 0]]
      .map(([a, b]) => ({ a, b, d: (corners[a][2] + corners[b][2]) / 2 }))
      .sort((p, q) => p.d - q.d);
    const col = hot ? [225, 40, 10] : [255, 140, 20];
    faces.forEach((f, idx) => {
      const pts = [lift(corners[f.a], zb), lift(corners[f.b], zb), lift(corners[f.b], zt), lift(corners[f.a], zt)];
      path(pts);
      const shade = 0.45 + idx * 0.12;
      ctx.fillStyle = `rgba(${col[0] * shade | 0},${col[1] * shade | 0},${col[2] * shade | 0},0.95)`;
      ctx.fill();
    });
    path(corners.map((p) => lift(p, zt)));
    ctx.fillStyle = hot ? "#ff5a2a" : "#ffd36b";
    ctx.fill();
    // beacon + label
    const [bx, by] = proj(h.lon, h.lat, zt + 0.25);
    const pulse = 1 + 0.2 * Math.sin(t / 260 + h.phase);
    ctx.fillStyle = hot ? "rgba(225,5,0,0.9)" : "rgba(255,175,0,0.85)";
    ctx.beginPath(); ctx.arc(bx, by, 4 * pulse, 0, 6.283); ctx.fill();
    ctx.font = "600 11px Archivo, sans-serif";
    ctx.textAlign = "center";
    const lx = bx + h.ldx;
    if (h.ldx) {
      ctx.strokeStyle = "rgba(255,196,140,0.35)";
      ctx.beginPath(); ctx.moveTo(bx, by); ctx.lineTo(lx, by - 6); ctx.stroke();
    }
    ctx.fillStyle = "#fbf5ec";
    ctx.fillText(h.name, lx, by - 10);
    ctx.font = "700 10px JetBrains Mono, monospace";
    ctx.fillStyle = hot ? "#ff8a6a" : "#b3a593";
    ctx.fillText(`${h.mw} MW${hot ? " · " + Math.round(h.stress * 100) + "%" : ""}`, lx, by - 22);
  }

  function frame(t) {
    if (active) {
      if (!dragging) yaw += 0.0012;
      ctx.clearRect(0, 0, W, H);
      const base = drawState();
      const order = HUBS.slice().sort((a, b) => proj(a.lon, a.lat, 0)[2] - proj(b.lon, b.lat, 0)[2]);
      for (const h of order) drawHub(h, t, base);
    }
    requestAnimationFrame(frame);
  }

  // simulated live stress (grid peak afternoon pressure)
  setInterval(() => {
    for (const h of HUBS) {
      h.stress += (Math.random() - 0.5) * 0.06;
      h.stress = Math.min(0.97, Math.max(0.15, h.stress));
    }
  }, 1000);

  cv.addEventListener("pointerdown", (e) => { dragging = true; lastX = e.clientX; cv.setPointerCapture(e.pointerId); });
  cv.addEventListener("pointermove", (e) => { if (dragging) { yaw += (e.clientX - lastX) * 0.006; lastX = e.clientX; } });
  cv.addEventListener("pointerup", () => { dragging = false; });
  window.addEventListener("resize", resize);
  window.addEventListener("viewchange", (e) => {
    active = e.detail === "texas";
    if (active) requestAnimationFrame(resize);
  });
  requestAnimationFrame(frame);

  // ---------- Proof page (figures from Coupe-les-GPU Guide & Audit) ----------
  const RANK = [
    ["Timestral 2,880 h (replay)", 10, 5.5],
    ["720 h + calendar", 9, 4.82],
    ["720 h + online CQR", 9, 4.68],
    ["720 h raw (c*)", 8, 4.14],
    ["Median q50", 5, 2.9],
    ["Fixed 16–19 h", 3, -0.02],
    ["J−7 baseline", 0, -0.42],
  ];
  const rank = $("rank");
  RANK.forEach(([name, hits, usd], i) => {
    const row = document.createElement("div");
    row.className = "rrow" + (i === 0 ? " best" : usd < 0 ? " bad" : "");
    row.innerHTML = `<span>${name}</span><div class="rbar"><i style="width:${(hits / 12) * 100}%"></i></div><b>${hits}/12</b><em>${usd > 0 ? "+" : ""}${usd.toFixed(2)} M$</em>`;
    rank.appendChild(row);
  });

  const TILES = [
    ["1.31 M", "ERCOT rows in ClickHouse"],
    ["1.04 M", "Timestral quantiles stored"],
    ["21", "scenarios · 48 h ahead"],
    ["80.3%", "coverage · summer 2024"],
    ["−23.4%", "MAE with NASA weather"],
    ["56 ms", "Timestral on CPU"],
    ["$0.0057", "per live decision"],
    ["8", "public Langfuse experiments"],
  ];
  const tiles = $("tiles");
  for (const [v, l] of TILES) {
    const d = document.createElement("div");
    d.className = "tile";
    d.innerHTML = `<b>${v}</b><small>${l}</small>`;
    tiles.appendChild(d);
  }
})();
