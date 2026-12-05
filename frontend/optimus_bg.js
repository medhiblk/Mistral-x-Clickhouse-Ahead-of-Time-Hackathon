/*
 * COUPE LES GPU · by Optimistral — procedural backdrop (frontend/optimus_bg.js)
 *
 * Zero-dependency vanilla canvas layer rendered behind .shell:
 *   a) chamfered armor plates that transform & lock in along the viewport edges
 *   b) Energon grid corridors (orthogonal + 45° buses) with gliding pulses and Mistral flame sparks
 *   c) original procedural geometric crest watermark (upper-right) with counter-rotating halos
 *   d) reactive choreography: window events 'optimus:rollout' | 'optimus:veto' | 'optimus:go'
 *
 * Light-paper safe: standard 'source-over' alpha compositing only (no 'lighter'/'screen').
 * All geometry is procedural canvas paths — no images, no external assets.
 *
 * API: window.OptimusBG = { triggerRollout, triggerVeto, triggerGo, setMode, destroy }
 */
(function () {
  'use strict';

  if (typeof window === 'undefined' || typeof document === 'undefined') return;
  if (window.OptimusBG && window.OptimusBG.__alive) return; // duplicate load guard

  // ---------------------------------------------------------------- palette
  const PAL = {
    paper: '#FFFAEB',
    cobalt: '#1D4ED8',
    cobaltDeep: '#0F2C8C',
    energon: '#38BDF8',
    energonDeep: '#0EA5E9',
    chrome: '#94A3B8',
    chromeLight: '#CBD5E1',
    crimson: '#DC1414',
    emeraldDeep: '#047857',
    emerald: '#10B981',
    white: '#FFFFFF'
  };
  const FLAME = ['#FFD800', '#FFAF00', '#FF8205', '#FA500F', '#E10500'];
  const PULSE_BASE = [PAL.energonDeep, PAL.energon, PAL.cobalt];
  const PULSE_GO = [PAL.emerald, PAL.energon, PAL.emeraldDeep];

  const MAX_PULSES = 32;
  const MAX_SPARKS = 44;
  const ROLL_DUR = 2.2;
  const VETO_DUR = 2.0;
  const VETO_FX = 0.24;
  const VETO_FY = 0.48;
  const TAIL_SEGS = 8;
  const TAU = Math.PI * 2;

  // ---------------------------------------------------------------- utils
  const clamp = (v, a, b) => (v < a ? a : v > b ? b : v);
  const lerp = (a, b, k) => a + (b - a) * k;
  const easeOutCubic = (k) => 1 - Math.pow(1 - k, 3);
  const easeInOutCubic = (k) => (k < 0.5 ? 4 * k * k * k : 1 - Math.pow(-2 * k + 2, 3) / 2);

  const rgbCache = Object.create(null);
  function hexRgb(h) {
    let c = rgbCache[h];
    if (c) return c;
    const n = parseInt(h.slice(1), 16);
    c = [(n >> 16) & 255, (n >> 8) & 255, n & 255];
    rgbCache[h] = c;
    return c;
  }
  function rgba(h, a) {
    const c = hexRgb(h);
    return 'rgba(' + c[0] + ',' + c[1] + ',' + c[2] + ',' + clamp(a, 0, 1).toFixed(3) + ')';
  }
  function mix(h1, h2, k, a) {
    const p = hexRgb(h1);
    const q = hexRgb(h2);
    k = clamp(k, 0, 1);
    return 'rgba(' + Math.round(lerp(p[0], q[0], k)) + ',' + Math.round(lerp(p[1], q[1], k)) + ',' +
      Math.round(lerp(p[2], q[2], k)) + ',' + clamp(a, 0, 1).toFixed(3) + ')';
  }

  function mulberry32(seed) {
    let s = seed >>> 0;
    return function () {
      s = (s + 0x6D2B79F5) >>> 0;
      let r = Math.imul(s ^ (s >>> 15), 1 | s);
      r = (r + Math.imul(r ^ (r >>> 7), 61 | r)) ^ r;
      return ((r ^ (r >>> 14)) >>> 0) / 4294967296;
    };
  }
  const rand = mulberry32(0x0B1220);

  // Chamfered rectangle -> flat [x,y,...] octagon. c = number | [tl, tr, br, bl]
  function chamfRect(x, y, w, h, c) {
    const cc = typeof c === 'number' ? [c, c, c, c] : c;
    const tl = cc[0], tr = cc[1], br = cc[2], bl = cc[3];
    return [
      x + tl, y, x + w - tr, y, x + w, y + tr, x + w, y + h - br,
      x + w - br, y + h, x + bl, y + h, x, y + h - bl, x, y + tl
    ];
  }
  function tracePoly(ctx, pts) {
    ctx.beginPath();
    ctx.moveTo(pts[0], pts[1]);
    for (let i = 2; i < pts.length; i += 2) ctx.lineTo(pts[i], pts[i + 1]);
    ctx.closePath();
  }
  function traceRegular(ctx, cx, cy, r, n, rot) {
    ctx.beginPath();
    for (let i = 0; i < n; i++) {
      const a = rot + (i / n) * TAU;
      const x = cx + Math.cos(a) * r;
      const y = cy + Math.sin(a) * r;
      if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
    }
    ctx.closePath();
  }

  // ---------------------------------------------------------------- state
  const S = {
    t: 0, W: 0, H: 0, dpr: 1, m: 24, u: 48,
    rollStart: -1e9, vetoStart: -1e9,
    goMix: 0, goTarget: 0, mode: 'idle',
    speedMul: 1, spawnCd: 0, lastRollAt: -1e9
  };
  const reducedMQ = window.matchMedia ? window.matchMedia('(prefers-reduced-motion: reduce)') : null;
  let reduced = !!(reducedMQ && reducedMQ.matches);

  let layer = null, canvas = null, ctx = null, createdLayer = false;
  let raf = 0, lastTs = null, destroyed = false, mounted = false;
  let ro = null, settleTimer = 0;
  const pendingTimers = new Set();

  const plates = [];
  const corridors = [];
  const nodes = [];
  let corridorTotal = 0;
  const crest = { cx: 0, cy: 0, R: 80, outer: [], face: [], visor: [], core: { x: 0, y: 0, r: 10 } };

  // Pre-allocated pools (no GC churn)
  const pulses = [];
  for (let i = 0; i < MAX_PULSES; i++) {
    pulses.push({ on: false, c: null, s: 0, v: 0, len: 0, kind: 0, flame: -1 });
  }
  const sparks = [];
  for (let i = 0; i < MAX_SPARKS; i++) {
    sparks.push({ on: false, x: 0, y: 0, vx: 0, vy: 0, life: 0, max: 1, col: 0, size: 2 });
  }
  const PA = { x: 0, y: 0 };
  const PB = { x: 0, y: 0 };

  // ---------------------------------------------------------------- geometry
  function chamferPath(corners, c) {
    const out = [corners[0][0], corners[0][1]];
    for (let i = 1; i < corners.length - 1; i++) {
      const p = corners[i - 1], q = corners[i], r = corners[i + 1];
      const d1x = q[0] - p[0], d1y = q[1] - p[1];
      const d2x = r[0] - q[0], d2y = r[1] - q[1];
      const l1 = Math.hypot(d1x, d1y), l2 = Math.hypot(d2x, d2y);
      const ortho1 = d1x === 0 || d1y === 0;
      const ortho2 = d2x === 0 || d2y === 0;
      const perp = Math.abs(d1x * d2x + d1y * d2y) < 1e-6;
      if (ortho1 && ortho2 && perp && l1 > 0 && l2 > 0) {
        const cc = Math.min(c, l1 * 0.45, l2 * 0.45);
        out.push(q[0] - (d1x / l1) * cc, q[1] - (d1y / l1) * cc, q[0] + (d2x / l2) * cc, q[1] + (d2y / l2) * cc);
      } else {
        out.push(q[0], q[1]);
      }
    }
    const last = corners[corners.length - 1];
    out.push(last[0], last[1]);
    return out;
  }

  function addCorridor(corners, chamfer) {
    const pts = chamferPath(corners, chamfer);
    const seg = [];
    let total = 0, mx = 0, my = 0;
    for (let i = 0; i < pts.length - 2; i += 2) {
      const l = Math.hypot(pts[i + 2] - pts[i], pts[i + 3] - pts[i + 1]);
      seg.push(l);
      total += l;
    }
    for (let i = 0; i < pts.length; i += 2) { mx += pts[i]; my += pts[i + 1]; }
    const n = pts.length / 2;
    const cor = { pts: pts, seg: seg, total: total, mx: mx / n, my: my / n, cum: 0 };
    corridors.push(cor);
    for (let i = 0; i < corners.length; i++) addNode(corners[i][0], corners[i][1], i);
    return cor;
  }

  function addNode(x, y, i) {
    for (let k = 0; k < nodes.length; k++) {
      if (Math.abs(nodes[k].x - x) < 6 && Math.abs(nodes[k].y - y) < 6) return;
    }
    nodes.push({ x: x, y: y, hex: (nodes.length + i) % 2 === 1, phase: rand() * TAU });
  }

  function pointAt(cor, d, out) {
    const pts = cor.pts, seg = cor.seg;
    if (d <= 0) { out.x = pts[0]; out.y = pts[1]; return out; }
    for (let i = 0; i < seg.length; i++) {
      const l = seg[i];
      if (d <= l) {
        const k = l > 0 ? d / l : 0;
        const j = i * 2;
        out.x = pts[j] + (pts[j + 2] - pts[j]) * k;
        out.y = pts[j + 1] + (pts[j + 3] - pts[j + 1]) * k;
        return out;
      }
      d -= l;
    }
    out.x = pts[pts.length - 2];
    out.y = pts[pts.length - 1];
    return out;
  }

  function addPlate(x, y, w, h, c, fx, fy, delay) {
    const u = S.u;
    const nl = Math.hypot(fx, fy) || 1;
    const nx = fx / nl, ny = fy / nl;
    const ins = u * 0.15;
    const cc = typeof c === 'number' ? [c, c, c, c] : c;
    const ci = cc.map((v) => Math.max(0, v - ins * 0.45));
    plates.push({
      x: x, y: y, w: w, h: h,
      outer: chamfRect(x, y, w, h, cc),
      inner: chamfRect(x + ins, y + ins, w - ins * 2, h - ins * 2, ci),
      ins: ins, seamY: y + h * 0.58,
      cx: x + w / 2, cy: y + h / 2,
      nx: nx, ny: ny, travel: u * 2.8,
      delay: delay, dur: 0.95, phase: rand() * TAU
    });
  }

  function build() {
    const W = S.W, H = S.H, mn = Math.min(W, H);
    const m = clamp(mn * 0.035, 16, 42);
    const u = clamp(mn * 0.068, 30, 86);
    S.m = m; S.u = u;

    // a) armor plates — edges & corners only, central column stays clean
    plates.length = 0;
    // top-left cluster
    addPlate(-u * 0.5, -u * 0.5, u * 3.4, u * 1.55, [0, u * 0.2, u * 0.55, u * 0.2], -1, -1, 0.0);
    addPlate(-u * 0.5, u * 1.25, u * 1.55, u * 2.3, [u * 0.2, u * 0.45, u * 0.3, 0], -1, 0, 0.1);
    addPlate(u * 1.25, u * 1.25, u * 1.15, u * 0.85, [u * 0.18, u * 0.18, u * 0.3, u * 0.18], 0, -1, 0.18);
    // bottom-left cluster
    addPlate(-u * 0.5, H - u * 1.4, u * 2.9, u * 1.9, [u * 0.2, u * 0.5, 0, 0], -1, 1, 0.06);
    addPlate(u * 2.6, H - u * 0.95, u * 1.6, u * 1.4, [u * 0.3, u * 0.3, 0, u * 0.2], 0, 1, 0.22);
    addPlate(-u * 0.5, H - u * 3.25, u * 1.15, u * 1.65, [u * 0.2, u * 0.35, u * 0.2, 0], -1, 0, 0.3);
    // right edge
    addPlate(W - u * 0.95, H * 0.4, u * 1.6, u * 2.4, [u * 0.4, 0, 0, u * 0.4], 1, 0, 0.14);
    addPlate(W - u * 1.85, H * 0.4 + u * 0.6, u * 0.7, u * 1.2, u * 0.2, 1, 0, 0.32);
    // top-right edge
    addPlate(W - u * 0.8, -u * 0.5, u * 1.4, u * 1.6, [0, 0, 0, u * 0.4], 1, -1, 0.26);
    // bottom-right cluster
    addPlate(W - u * 3.2, H - u * 1.35, u * 3.7, u * 1.85, [u * 0.55, 0, 0, u * 0.2], 1, 1, 0.04);
    addPlate(W - u * 1.25, H - u * 3.1, u * 1.75, u * 1.6, [u * 0.35, 0, 0, u * 0.25], 1, 0, 0.2);
    addPlate(W - u * 4.6, H - u * 0.85, u * 1.25, u * 1.2, [u * 0.25, u * 0.25, 0, u * 0.15], 0, 1, 0.36);

    // b) Energon corridors — perimeter + margin buses
    corridors.length = 0;
    nodes.length = 0;
    const k = m * 1.6;
    const ch = m * 0.9;
    addCorridor([[m, H * 0.64], [m, m], [W * 0.44, m]], ch);
    addCorridor([[W * 0.56, H - m], [W - m, H - m], [W - m, m], [W * 0.66, m]], ch);
    addCorridor([[W * 0.38, H - m * 2.1], [m * 2.3, H - m * 2.1], [m * 2.3, H * 0.44]], ch);
    addCorridor([[W - m * 2.4, H * 0.88], [W - m * 2.4, H * 0.62], [W - m * 2.4 - k * 1.4, H * 0.62 - k * 1.4], [W - m * 2.4 - k * 1.4, H * 0.42]], ch);
    addCorridor([[m, H * 0.3], [m * 3.6, H * 0.3], [m * 3.6 + k, H * 0.3 + k], [m * 3.6 + k, H * 0.52]], ch);
    addCorridor([[W * 0.62, H - m * 2.4], [W * 0.8, H - m * 2.4], [W * 0.8 + k, H - m * 2.4 - k], [W - m * 2.4, H - m * 2.4 - k]], ch);
    corridorTotal = 0;
    for (let i = 0; i < corridors.length; i++) {
      corridorTotal += corridors[i].total;
      corridors[i].cum = corridorTotal;
    }

    // c) crest watermark (upper-right)
    const R = clamp(mn * 0.12, 52, 140);
    crest.R = R;
    crest.cx = W < 720 ? W * 0.8 : W * 0.835;
    crest.cy = Math.max(H * 0.2, R * 1.2 + m);
    const half = [
      0, -0.3, 0.14, -0.42, 0.3, -0.98, 0.42, -0.5, 0.62, -0.58, 0.98, -0.7,
      0.8, -0.22, 0.66, 0.1, 0.48, 0.46, 0.22, 0.78, 0, 0.98
    ];
    const faceHalf = [0, -0.12, 0.26, -0.2, 0.36, 0.08, 0.2, 0.5, 0, 0.66];
    crest.outer = mirrorHalf(half, R, crest.cx, crest.cy);
    crest.face = mirrorHalf(faceHalf, R, crest.cx, crest.cy);
    crest.visor = [
      crest.cx - 0.42 * R, crest.cy - 0.3 * R,
      crest.cx, crest.cy - 0.17 * R,
      crest.cx + 0.42 * R, crest.cy - 0.3 * R
    ];
    crest.core.x = crest.cx;
    crest.core.y = crest.cy + 0.18 * R;
    crest.core.r = 0.16 * R;

    // invalidate pulses whose corridor geometry was replaced
    for (let i = 0; i < MAX_PULSES; i++) pulses[i].on = false;
    for (let i = 0; i < MAX_SPARKS; i++) sparks[i].on = false;
    seedPulses(10);
  }

  function mirrorHalf(half, R, cx, cy) {
    const out = [];
    for (let i = 0; i < half.length; i += 2) out.push(cx + half[i] * R, cy + half[i + 1] * R);
    for (let i = half.length - 4; i >= 2; i -= 2) out.push(cx - half[i] * R, cy + half[i + 1] * R);
    return out;
  }

  // ---------------------------------------------------------------- pools
  function pickCorridor() {
    if (!corridors.length) return null;
    const r = rand() * corridorTotal;
    for (let i = 0; i < corridors.length; i++) if (r <= corridors[i].cum) return corridors[i];
    return corridors[corridors.length - 1];
  }

  function spawnPulse(atRandom, flame) {
    const cor = pickCorridor();
    if (!cor) return;
    for (let i = 0; i < MAX_PULSES; i++) {
      const p = pulses[i];
      if (p.on) continue;
      p.on = true;
      p.c = cor;
      p.len = 40 + rand() * 60;
      p.v = 85 + rand() * 80;
      p.kind = (rand() * 3) | 0;
      p.flame = flame ? (rand() * FLAME.length) | 0 : -1;
      p.s = atRandom ? rand() * cor.total : 0;
      return;
    }
  }
  function seedPulses(n) { for (let i = 0; i < n; i++) spawnPulse(true, false); }

  function spawnSpark(x, y, power) {
    for (let i = 0; i < MAX_SPARKS; i++) {
      const s = sparks[i];
      if (s.on) continue;
      const a = rand() * TAU;
      const sp = (18 + rand() * 46) * power;
      s.on = true;
      s.x = x; s.y = y;
      s.vx = Math.cos(a) * sp;
      s.vy = Math.sin(a) * sp - 10 * power;
      s.max = 0.35 + rand() * 0.5;
      s.life = s.max;
      s.col = (rand() * FLAME.length) | 0;
      s.size = 1.4 + rand() * 1.8;
      return true;
    }
    return false;
  }
  function sparkAtNode(count, power) {
    if (!nodes.length) return;
    const n = nodes[(rand() * nodes.length) | 0];
    for (let i = 0; i < count; i++) spawnSpark(n.x, n.y, power);
  }
  function sparkBurstAlongCorridors(count) {
    for (let i = 0; i < count; i++) {
      const cor = pickCorridor();
      if (!cor) return;
      pointAt(cor, rand() * cor.total, PA);
      if (!spawnSpark(PA.x, PA.y, 1.4)) return;
    }
  }

  // ---------------------------------------------------------------- envelopes
  function rollEnv() {
    const a = S.t - S.rollStart;
    if (a < 0 || a >= ROLL_DUR) return 0;
    if (a < 0.22) return a / 0.22;
    return Math.pow(1 - (a - 0.22) / (ROLL_DUR - 0.22), 1.4);
  }
  function vetoEnv() {
    const a = S.t - S.vetoStart;
    if (a < 0 || a >= VETO_DUR) return 0;
    if (a < 0.08) return a / 0.08;
    return Math.pow(1 - (a - 0.08) / (VETO_DUR - 0.08), 1.6);
  }

  // ---------------------------------------------------------------- simulation
  function step(dt) {
    S.t += dt;
    S.goMix += (S.goTarget - S.goMix) * (1 - Math.exp(-dt * 2.2));
    const rE = rollEnv();
    S.speedMul = (1 + 2.2 * rE) * (1 - 0.15 * S.goMix);

    // pulses
    for (let i = 0; i < MAX_PULSES; i++) {
      const p = pulses[i];
      if (!p.on) continue;
      p.s += p.v * S.speedMul * dt;
      if (p.s - p.len > p.c.total) p.on = false;
    }
    let active = 0;
    for (let i = 0; i < MAX_PULSES; i++) if (pulses[i].on) active++;
    const target = rE > 0.1 ? MAX_PULSES - 2 : 12 + Math.round(2 * S.goMix);
    S.spawnCd -= dt;
    if (active < target && S.spawnCd <= 0) {
      spawnPulse(false, rE > 0.1 && rand() < 0.45);
      S.spawnCd = rE > 0.1 ? 0.03 : 0.18 + rand() * 0.25;
    }

    // sparks
    for (let i = 0; i < MAX_SPARKS; i++) {
      const s = sparks[i];
      if (!s.on) continue;
      s.life -= dt;
      if (s.life <= 0) { s.on = false; continue; }
      s.vx *= 1 - dt * 2.2;
      s.vy = s.vy * (1 - dt * 2.2) + 28 * dt;
      s.x += s.vx * dt;
      s.y += s.vy * dt;
    }
    if (rand() < dt * 1.3) sparkAtNode(2 + ((rand() * 3) | 0), 0.8);
    if (rE > 0.05 && rand() < dt * 14 * rE) sparkBurstAlongCorridors(2);
  }

  // ---------------------------------------------------------------- render
  function render() {
    if (!ctx) return;
    const W = S.W, H = S.H;
    ctx.setTransform(S.dpr, 0, 0, S.dpr, 0, 0);
    ctx.globalCompositeOperation = 'source-over';
    ctx.globalAlpha = 1;
    ctx.clearRect(0, 0, W, H);
    if (W <= 0 || H <= 0) return;

    const rE = rollEnv();
    const vE = vetoEnv();
    ctx.lineJoin = 'miter';
    ctx.miterLimit = 4;

    drawCorridors(rE, vE);
    drawCrest(rE, vE);
    drawPlates(rE, vE);
    drawPulses(rE);
    drawSparks();
    if (vE > 0) drawVeto(vE);
    if (rE > 0) drawSweep();
  }

  function drawCorridors(rE, vE) {
    const t = S.t;
    const vx = S.W * VETO_FX, vy = S.H * VETO_FY, vR = Math.min(S.W, S.H) * 0.9;
    ctx.lineCap = 'butt';
    for (let i = 0; i < corridors.length; i++) {
      const cor = corridors[i];
      const pts = cor.pts;
      ctx.beginPath();
      ctx.moveTo(pts[0], pts[1]);
      for (let j = 2; j < pts.length; j += 2) ctx.lineTo(pts[j], pts[j + 1]);
      // chrome rail bed
      ctx.strokeStyle = rgba(PAL.chrome, 0.2 + 0.06 * rE);
      ctx.lineWidth = 3;
      ctx.stroke();
      // cobalt bus core
      ctx.strokeStyle = mix(PAL.cobalt, PAL.emeraldDeep, S.goMix * 0.55, 0.18 + 0.1 * rE);
      ctx.lineWidth = 0.9;
      ctx.stroke();
      if (vE > 0) {
        const prox = clamp(1 - Math.hypot(cor.mx - vx, cor.my - vy) / vR, 0, 1);
        if (prox > 0) {
          ctx.strokeStyle = rgba(PAL.crimson, 0.32 * vE * prox);
          ctx.lineWidth = 1.6;
          ctx.stroke();
        }
      }
    }
    // substation nodes
    for (let i = 0; i < nodes.length; i++) {
      const n = nodes[i];
      const hum = 0.5 + 0.5 * Math.sin(t * 1.6 + n.phase);
      const r = 4.2;
      if (n.hex) traceRegular(ctx, n.x, n.y, r + 0.6, 6, Math.PI / 6);
      else traceRegular(ctx, n.x, n.y, r + 0.8, 4, 0);
      ctx.fillStyle = rgba(PAL.paper, 0.96);
      ctx.fill();
      ctx.strokeStyle = mix(PAL.cobaltDeep, PAL.emeraldDeep, S.goMix * 0.6, 0.28 + 0.12 * rE);
      ctx.lineWidth = 1.1;
      ctx.stroke();
      ctx.beginPath();
      ctx.arc(n.x, n.y, 1.3, 0, TAU);
      ctx.fillStyle = mix(PAL.energonDeep, PAL.emerald, S.goMix, 0.28 + 0.15 * hum);
      ctx.fill();
      if (S.goMix > 0.02) {
        ctx.beginPath();
        ctx.arc(n.x, n.y, r + 3 + hum * 3, 0, TAU);
        ctx.strokeStyle = rgba(PAL.emerald, 0.22 * S.goMix * (0.5 + 0.5 * hum));
        ctx.lineWidth = 1;
        ctx.stroke();
      }
    }
  }

  function drawPlates(rE, vE) {
    const t = S.t, u = S.u;
    const rAge = t - S.rollStart;
    const vx = S.W * VETO_FX, vy = S.H * VETO_FY, vR = Math.min(S.W, S.H) * 0.85;
    const seamCol = mix(PAL.cobaltDeep, PAL.emeraldDeep, S.goMix * 0.6, 0.16);

    for (let i = 0; i < plates.length; i++) {
      const p = plates[i];
      const lp = clamp((t - p.delay) / p.dur, 0, 1);
      if (lp <= 0) continue;
      const e = easeOutCubic(lp);
      const appear = clamp(lp * 1.8, 0, 1);
      const br = Math.sin(t * 0.55 + p.phase);

      let ox = p.nx * p.travel * (1 - e) + Math.cos(p.phase) * br * 1.2;
      let oy = p.ny * p.travel * (1 - e) + Math.sin(p.phase) * br * 1.2;

      // rollout articulation: plates unlatch outward, then re-seat
      let artic = 0;
      const relock = 1.05 + p.delay * 0.4;
      if (rAge >= 0 && rAge < relock) artic = Math.sin(Math.PI * (rAge / relock));
      ox += p.nx * u * 0.32 * artic;
      oy += p.ny * u * 0.32 * artic;

      // lock-in glint (intro seating + rollout re-seating)
      let g = 0;
      const sinceLock = t - (p.delay + p.dur);
      if (lp >= 1 && sinceLock < 0.7) g = Math.pow(1 - sinceLock / 0.7, 2);
      const sinceRelock = rAge - relock;
      if (sinceRelock >= 0 && sinceRelock < 0.8) g = Math.max(g, Math.pow(1 - sinceRelock / 0.8, 2));

      const vk = vE > 0 ? vE * clamp(1 - Math.hypot(p.cx - vx, p.cy - vy) / vR, 0, 1) : 0;

      ctx.save();
      ctx.translate(ox, oy);

      // beveled translucent cobalt plate
      tracePoly(ctx, p.outer);
      const grad = ctx.createLinearGradient(p.x, p.y, p.x + p.w, p.y + p.h);
      grad.addColorStop(0, rgba(PAL.cobalt, (0.07 + 0.015 * br + 0.05 * rE) * appear));
      grad.addColorStop(1, rgba(PAL.cobaltDeep, (0.13 + 0.015 * br + 0.06 * rE) * appear));
      ctx.fillStyle = grad;
      ctx.fill();

      // bevel: white top-left hairline + chrome edge
      ctx.save();
      ctx.translate(0.8, 0.8);
      tracePoly(ctx, p.outer);
      ctx.strokeStyle = rgba(PAL.white, 0.55 * appear);
      ctx.lineWidth = 1;
      ctx.stroke();
      ctx.restore();
      tracePoly(ctx, p.outer);
      ctx.strokeStyle = vk > 0 ? mix(PAL.chrome, PAL.crimson, vk * 1.4, (0.3 + 0.15 * vk) * appear)
        : rgba(PAL.chrome, 0.3 * appear);
      ctx.lineWidth = 1 + vk * 0.8;
      ctx.stroke();

      // recessed seam
      tracePoly(ctx, p.inner);
      ctx.strokeStyle = seamCol;
      ctx.lineWidth = 0.8;
      ctx.stroke();
      ctx.beginPath();
      ctx.moveTo(p.x + p.ins * 1.6, p.seamY);
      ctx.lineTo(p.x + p.w - p.ins * 1.6, p.seamY);
      ctx.strokeStyle = rgba(PAL.chromeLight, 0.5 * appear);
      ctx.lineWidth = 1;
      ctx.stroke();
      ctx.beginPath();
      ctx.moveTo(p.x + p.ins * 1.6, p.seamY + 1);
      ctx.lineTo(p.x + p.w - p.ins * 1.6, p.seamY + 1);
      ctx.strokeStyle = rgba(PAL.cobaltDeep, 0.12 * appear);
      ctx.stroke();

      // corner alignment ticks
      const tk = u * 0.12;
      const ax = p.x + p.ins * 2.2, ay = p.y + p.ins * 2.2;
      const bx = p.x + p.w - p.ins * 2.2, by = p.y + p.h - p.ins * 2.2;
      ctx.beginPath();
      ctx.moveTo(ax, ay + tk); ctx.lineTo(ax, ay); ctx.lineTo(ax + tk, ay);
      ctx.moveTo(bx, by - tk); ctx.lineTo(bx, by); ctx.lineTo(bx - tk, by);
      ctx.strokeStyle = rgba(PAL.cobalt, 0.3 * appear);
      ctx.lineWidth = 1;
      ctx.stroke();

      // Energon lock-in glint
      if (g > 0.01) {
        tracePoly(ctx, p.outer);
        ctx.strokeStyle = rgba(PAL.energonDeep, 0.45 * g);
        ctx.lineWidth = 1.6;
        ctx.stroke();
        const gx = p.x + p.w * (1 - g);
        const gl = Math.min(p.w * 0.35, u * 1.2);
        const sg = ctx.createLinearGradient(gx - gl, p.y, gx, p.y);
        sg.addColorStop(0, rgba(PAL.energon, 0));
        sg.addColorStop(1, rgba(PAL.cobalt, 0.45 * g));
        ctx.beginPath();
        ctx.moveTo(Math.max(p.x, gx - gl), p.y + 1);
        ctx.lineTo(gx, p.y + 1);
        ctx.strokeStyle = sg;
        ctx.lineWidth = 2;
        ctx.stroke();
      }
      ctx.restore();
    }
  }

  function drawCrest(rE, vE) {
    const t = S.t, R = crest.R, cx = crest.cx, cy = crest.cy;
    const intro = clamp((t - 0.35) / 1.05, 0, 1);
    if (intro <= 0) return;
    const ia = easeOutCubic(intro);
    const hum = 0.5 + 0.5 * Math.sin(t * 2.1);
    const breathe = 1 + 0.012 * Math.sin(t * 0.7);
    const gm = S.goMix;

    ctx.save();
    ctx.translate(cx, cy);
    ctx.scale(breathe, breathe);
    ctx.translate(-cx, -cy);

    // counter-rotating chamfered halo rings
    ctx.lineWidth = 1;
    ctx.setLineDash([R * 0.09, R * 0.05]);
    traceRegular(ctx, cx, cy, R * 1.28, 8, t * 0.05 + Math.PI / 8);
    ctx.strokeStyle = mix(PAL.chrome, PAL.emerald, gm * 0.5, (0.26 + 0.1 * rE) * ia);
    ctx.stroke();
    ctx.setLineDash([R * 0.02, R * 0.1]);
    traceRegular(ctx, cx, cy, R * 1.52, 8, -t * 0.035);
    ctx.strokeStyle = mix(PAL.cobalt, PAL.energonDeep, gm, (0.2 + 0.12 * rE) * ia);
    ctx.lineWidth = 1.4;
    ctx.stroke();
    ctx.setLineDash([]);
    // ring ticks
    ctx.beginPath();
    for (let i = 0; i < 16; i++) {
      const a = -t * 0.035 + (i / 16) * TAU;
      const c = Math.cos(a), s = Math.sin(a);
      ctx.moveTo(cx + c * R * 1.6, cy + s * R * 1.6);
      ctx.lineTo(cx + c * R * (i % 4 === 0 ? 1.72 : 1.66), cy + s * R * (i % 4 === 0 ? 1.72 : 1.66));
    }
    ctx.strokeStyle = rgba(PAL.cobaltDeep, 0.22 * ia);
    ctx.lineWidth = 1;
    ctx.stroke();

    // shield silhouette
    tracePoly(ctx, crest.outer);
    const grad = ctx.createLinearGradient(cx, cy - R, cx, cy + R);
    grad.addColorStop(0, rgba(PAL.cobalt, (0.08 + 0.06 * rE) * ia));
    grad.addColorStop(1, rgba(PAL.cobaltDeep, (0.14 + 0.06 * rE) * ia));
    ctx.fillStyle = grad;
    ctx.fill();
    ctx.save();
    ctx.translate(0.9, 0.9);
    tracePoly(ctx, crest.outer);
    ctx.strokeStyle = rgba(PAL.white, 0.6 * ia);
    ctx.lineWidth = 1;
    ctx.stroke();
    ctx.restore();
    tracePoly(ctx, crest.outer);
    ctx.strokeStyle = vE > 0 ? mix(PAL.chrome, PAL.crimson, vE * 0.6, 0.34 * ia) : rgba(PAL.chrome, 0.34 * ia);
    ctx.lineWidth = 1.3;
    ctx.stroke();
    if (rE > 0) {
      tracePoly(ctx, crest.outer);
      ctx.strokeStyle = rgba(FLAME[2], 0.42 * rE);
      ctx.lineWidth = 2;
      ctx.stroke();
    }

    // facets from core to silhouette vertices
    ctx.beginPath();
    const o = crest.outer;
    for (let i = 0; i < o.length; i += 4) {
      ctx.moveTo(crest.core.x, crest.core.y);
      ctx.lineTo(o[i], o[i + 1]);
    }
    ctx.strokeStyle = rgba(PAL.cobaltDeep, 0.09 * ia);
    ctx.lineWidth = 0.8;
    ctx.stroke();

    // inner faceplate + visor chevron
    tracePoly(ctx, crest.face);
    ctx.fillStyle = rgba(PAL.paper, 0.35 * ia);
    ctx.fill();
    ctx.strokeStyle = rgba(PAL.cobaltDeep, 0.24 * ia);
    ctx.lineWidth = 1;
    ctx.stroke();
    ctx.beginPath();
    ctx.moveTo(crest.visor[0], crest.visor[1]);
    ctx.lineTo(crest.visor[2], crest.visor[3]);
    ctx.lineTo(crest.visor[4], crest.visor[5]);
    ctx.strokeStyle = mix(PAL.energonDeep, PAL.emerald, gm, (0.3 + 0.1 * hum + 0.15 * rE) * ia);
    ctx.lineWidth = 2;
    ctx.stroke();

    // faceted Energon core
    const k = crest.core;
    const coreA = clamp(0.2 + 0.1 * hum + 0.25 * rE, 0, 0.45) * ia;
    const coreCol = rE > 0.02 ? FLAME[2] : gm > 0.5 ? PAL.emerald : PAL.energonDeep;
    const coreMix = rE > 0.02 ? rE : 0;
    const glow = ctx.createRadialGradient(k.x, k.y, 0, k.x, k.y, k.r * 2.6);
    glow.addColorStop(0, mix(gm > 0.5 ? PAL.emerald : PAL.energon, coreCol, coreMix, coreA));
    glow.addColorStop(1, rgba(PAL.energon, 0));
    ctx.fillStyle = glow;
    ctx.beginPath();
    ctx.arc(k.x, k.y, k.r * 2.6, 0, TAU);
    ctx.fill();
    traceRegular(ctx, k.x, k.y, k.r, 6, Math.PI / 6 + t * 0.12);
    ctx.fillStyle = mix(mix_hex(PAL.energonDeep, PAL.emerald, gm), FLAME[1], coreMix, coreA * 0.8);
    ctx.fill();
    ctx.strokeStyle = mix(PAL.cobalt, PAL.emeraldDeep, gm, 0.4 * ia);
    ctx.lineWidth = 1.2;
    ctx.stroke();
    traceRegular(ctx, k.x, k.y, k.r * 0.5, 4, -t * 0.2);
    ctx.fillStyle = rgba(PAL.white, 0.55 * ia);
    ctx.fill();

    ctx.restore();
  }

  // hex-level color blend (used where a blended base color is needed as input to mix())
  const hexMixCache = Object.create(null);
  function mix_hex(h1, h2, k) {
    const q = Math.round(clamp(k, 0, 1) * 32);
    const key = h1 + h2 + q;
    let v = hexMixCache[key];
    if (v) return v;
    const a = hexRgb(h1), b = hexRgb(h2), kk = q / 32;
    const r = Math.round(lerp(a[0], b[0], kk)), g = Math.round(lerp(a[1], b[1], kk)), bl = Math.round(lerp(a[2], b[2], kk));
    v = '#' + ((1 << 24) | (r << 16) | (g << 8) | bl).toString(16).slice(1).toUpperCase();
    hexMixCache[key] = v;
    return v;
  }

  function drawPulses(rE) {
    const gm = S.goMix;
    ctx.lineCap = 'round';
    for (let i = 0; i < MAX_PULSES; i++) {
      const p = pulses[i];
      if (!p.on) continue;
      const cor = p.c;
      const base = p.flame >= 0 ? FLAME[p.flame] : mix_hex(PULSE_BASE[p.kind], PULSE_GO[p.kind], gm);
      const amp = 0.34 + 0.11 * rE;
      for (let k = 0; k < TAIL_SEGS; k++) {
        const d0 = p.s - p.len * (1 - k / TAIL_SEGS);
        const d1 = p.s - p.len * (1 - (k + 1) / TAIL_SEGS);
        if (d1 <= 0 || d0 >= cor.total) continue;
        pointAt(cor, Math.max(0, d0), PA);
        pointAt(cor, Math.min(cor.total, d1), PB);
        const f = (k + 1) / TAIL_SEGS;
        ctx.beginPath();
        ctx.moveTo(PA.x, PA.y);
        ctx.lineTo(PB.x, PB.y);
        ctx.strokeStyle = rgba(base, amp * f * f);
        ctx.lineWidth = 0.6 + 2.2 * f;
        ctx.stroke();
      }
      if (p.s > 0 && p.s < cor.total) {
        pointAt(cor, p.s, PA);
        const r = 6 + 2 * rE;
        const g = ctx.createRadialGradient(PA.x, PA.y, 0, PA.x, PA.y, r);
        g.addColorStop(0, rgba(base, 0.42));
        g.addColorStop(1, rgba(base, 0));
        ctx.fillStyle = g;
        ctx.beginPath();
        ctx.arc(PA.x, PA.y, r, 0, TAU);
        ctx.fill();
        ctx.beginPath();
        ctx.arc(PA.x, PA.y, 1.5, 0, TAU);
        ctx.fillStyle = rgba(p.flame >= 0 ? FLAME[4] : PAL.cobaltDeep, 0.45);
        ctx.fill();
      }
    }
    ctx.lineCap = 'butt';
  }

  function drawSparks() {
    for (let i = 0; i < MAX_SPARKS; i++) {
      const s = sparks[i];
      if (!s.on) continue;
      const k = s.life / s.max;
      const a = 0.45 * Math.min(1, k * 1.6);
      const col = FLAME[s.col];
      // streak along velocity
      ctx.beginPath();
      ctx.moveTo(s.x, s.y);
      ctx.lineTo(s.x - s.vx * 0.05, s.y - s.vy * 0.05);
      ctx.strokeStyle = rgba(col, a * 0.8);
      ctx.lineWidth = 1;
      ctx.stroke();
      // diamond spark head
      const z = s.size * (0.6 + 0.4 * k);
      ctx.beginPath();
      ctx.moveTo(s.x, s.y - z);
      ctx.lineTo(s.x + z * 0.6, s.y);
      ctx.lineTo(s.x, s.y + z);
      ctx.lineTo(s.x - z * 0.6, s.y);
      ctx.closePath();
      ctx.fillStyle = rgba(col, a);
      ctx.fill();
    }
  }

  function drawVeto(vE) {
    const age = S.t - S.vetoStart;
    const k = clamp(age / VETO_DUR, 0, 1);
    const ox = S.W * VETO_FX, oy = S.H * VETO_FY;
    const maxR = Math.hypot(S.W, S.H) * 0.42;
    const env = Math.min(vE, 1);

    for (let i = 0; i < 4; i++) {
      const ri = easeOutCubic(clamp(k * 1.25 - i * 0.12, 0, 1)) * maxR;
      if (ri <= 1) continue;
      traceRegular(ctx, ox, oy, ri, 6, Math.PI / 6);
      if (i === 0) {
        ctx.fillStyle = rgba(PAL.crimson, 0.05 * env);
        ctx.fill();
      }
      ctx.strokeStyle = rgba(PAL.crimson, 0.45 * env * (1 - i * 0.22));
      ctx.lineWidth = Math.max(0.8, 2.2 - i * 0.4);
      ctx.stroke();
    }

    // defensive chamfered shield at origin + tactical brackets
    const r0 = 26 + 8 * (1 - env);
    traceRegular(ctx, ox, oy, r0, 6, 0);
    ctx.fillStyle = rgba(PAL.crimson, 0.08 * env);
    ctx.fill();
    ctx.strokeStyle = rgba(PAL.crimson, 0.45 * env);
    ctx.lineWidth = 2;
    ctx.stroke();
    ctx.beginPath();
    ctx.moveTo(ox - r0 * 0.4, oy - r0 * 0.4);
    ctx.lineTo(ox + r0 * 0.4, oy + r0 * 0.4);
    ctx.moveTo(ox + r0 * 0.4, oy - r0 * 0.4);
    ctx.lineTo(ox - r0 * 0.4, oy + r0 * 0.4);
    ctx.stroke();
    const b = r0 * 1.9, bl = r0 * 0.5;
    ctx.beginPath();
    for (let q = 0; q < 4; q++) {
      const sx = q & 1 ? 1 : -1, sy = q & 2 ? 1 : -1;
      ctx.moveTo(ox + sx * b, oy + sy * (b - bl));
      ctx.lineTo(ox + sx * b, oy + sy * b);
      ctx.lineTo(ox + sx * (b - bl), oy + sy * b);
    }
    ctx.strokeStyle = rgba(PAL.crimson, 0.4 * env);
    ctx.lineWidth = 1.4;
    ctx.stroke();
  }

  function drawSweep() {
    const age = S.t - S.rollStart;
    if (age < 0 || age > ROLL_DUR) return;
    const prog = easeInOutCubic(clamp(age / 1.7, 0, 1));
    const fade = age < 0.15 ? age / 0.15 : age > 1.5 ? clamp(1 - (age - 1.5) / 0.7, 0, 1) : 1;
    if (fade <= 0) return;
    const W = S.W, H = S.H;
    const diag = Math.hypot(W, H);
    const bw = Math.max(10, diag * 0.012);
    const group = bw * FLAME.length;
    const x = lerp(-diag / 2 - group, diag / 2 + group, prog);

    ctx.save();
    ctx.translate(W / 2, H / 2);
    ctx.rotate(-0.62);
    // 5-band Mistral flame wave (crisp hard stops, trailing in from yellow to red)
    for (let i = 0; i < FLAME.length; i++) {
      ctx.fillStyle = rgba(FLAME[i], 0.3 * fade);
      ctx.fillRect(x - (i + 1) * bw, -diag / 2, bw, diag);
    }
    // soft trailing wash + crisp cobalt leading edge
    const g = ctx.createLinearGradient(x - group - bw * 6, 0, x - group, 0);
    g.addColorStop(0, rgba(PAL.cobalt, 0));
    g.addColorStop(1, rgba(PAL.cobalt, 0.08 * fade));
    ctx.fillStyle = g;
    ctx.fillRect(x - group - bw * 6, -diag / 2, bw * 6, diag);
    ctx.beginPath();
    ctx.moveTo(x + 1, -diag / 2);
    ctx.lineTo(x + 1, diag / 2);
    ctx.strokeStyle = rgba(PAL.cobalt, 0.42 * fade);
    ctx.lineWidth = 1.5;
    ctx.stroke();
    ctx.restore();
  }

  // ---------------------------------------------------------------- loop
  function frame(ts) {
    raf = 0;
    if (destroyed || reduced || document.hidden) return;
    if (lastTs === null) lastTs = ts;
    let dt = (ts - lastTs) / 1000;
    lastTs = ts;
    if (dt > 0.05) dt = 0.05;
    if (dt < 0) dt = 0;
    step(dt);
    render();
    raf = window.requestAnimationFrame(frame);
  }
  function start() {
    if (destroyed || !mounted || reduced || raf || document.hidden) return;
    lastTs = null;
    raf = window.requestAnimationFrame(frame);
  }
  function stop() {
    if (raf) window.cancelAnimationFrame(raf);
    raf = 0;
    lastTs = null;
  }

  // Reduced motion: single crisp locked frame; events render a static snapshot then settle.
  function renderStatic() {
    if (!mounted) return;
    if (S.t < 6) S.t = 6; // fully locked, intro glints decayed
    render();
  }
  function staticSnapshot(setup, settleMs) {
    if (!mounted) return;
    if (S.t < 6) S.t = 6;
    setup();
    render();
    if (settleTimer) { window.clearTimeout(settleTimer); pendingTimers.delete(settleTimer); }
    settleTimer = window.setTimeout(function () {
      pendingTimers.delete(settleTimer);
      settleTimer = 0;
      S.rollStart = -1e9;
      S.vetoStart = -1e9;
      for (let i = 0; i < MAX_SPARKS; i++) sparks[i].on = false;
      render();
    }, settleMs);
    pendingTimers.add(settleTimer);
  }

  // ---------------------------------------------------------------- triggers
  function triggerRollout() {
    if (destroyed) return;
    const now = performance.now();
    S.lastRollAt = now;
    if (S.t - S.rollStart < 0.3) return; // de-bounce event + API double fire
    S.mode = 'rollout';
    if (reduced) {
      staticSnapshot(function () {
        S.rollStart = S.t - 0.85;
        sparkBurstAlongCorridors(18);
      }, 2300);
      return;
    }
    S.rollStart = S.t;
    sparkBurstAlongCorridors(22);
    for (let i = 0; i < 6; i++) spawnPulse(true, true);
  }

  function triggerVeto() {
    if (destroyed) return;
    S.mode = 'veto';
    S.goTarget = 0;
    if (reduced) {
      S.goMix = 0;
      staticSnapshot(function () { S.vetoStart = S.t - 0.55; }, 2100);
      return;
    }
    S.vetoStart = S.t;
  }

  function triggerGo() {
    if (destroyed) return;
    S.mode = 'go';
    S.goTarget = 1;
    if (reduced) { S.goMix = 1; renderStatic(); }
  }

  function setMode(mode) {
    switch (mode) {
      case 'rollout': triggerRollout(); break;
      case 'veto': triggerVeto(); break;
      case 'go': triggerGo(); break;
      case 'idle':
      default:
        S.mode = 'idle';
        S.goTarget = 0;
        if (reduced) { S.goMix = 0; renderStatic(); }
    }
  }

  // ---------------------------------------------------------------- events
  function onRolloutEvt() { triggerRollout(); }
  function onVetoEvt() { triggerVeto(); }
  function onGoEvt() { triggerGo(); }

  function onDocClick(e) {
    let el = e.target;
    if (el && el.nodeType !== 1) el = el.parentElement;
    if (!el || typeof el.closest !== 'function' || !el.closest('#run-btn')) return;
    const clickedAt = performance.now();
    const id = window.setTimeout(function () {
      pendingTimers.delete(id);
      if (S.lastRollAt < clickedAt) triggerRollout();
    }, 60);
    pendingTimers.add(id);
  }

  function onVisibility() {
    if (document.hidden) stop();
    else if (!reduced) start();
  }

  function onReducedChange() {
    reduced = !!(reducedMQ && reducedMQ.matches);
    if (reduced) { stop(); renderStatic(); } else start();
  }

  function resize() {
    if (!canvas || !layer) return;
    const W = Math.max(1, layer.clientWidth || window.innerWidth || 1);
    const H = Math.max(1, layer.clientHeight || window.innerHeight || 1);
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    if (W === S.W && H === S.H && dpr === S.dpr) return;
    S.W = W; S.H = H; S.dpr = dpr;
    canvas.width = Math.round(W * dpr);
    canvas.height = Math.round(H * dpr);
    build();
    if (reduced || document.hidden || !raf) render();
  }
  function onWinResize() { resize(); }

  window.addEventListener('optimus:rollout', onRolloutEvt);
  window.addEventListener('optimus:veto', onVetoEvt);
  window.addEventListener('optimus:go', onGoEvt);
  document.addEventListener('click', onDocClick, true);

  // ---------------------------------------------------------------- mount
  function mount() {
    if (destroyed || mounted || !document.body) return;
    layer = document.getElementById('optimus-bg-layer');
    if (!layer) {
      layer = document.createElement('div');
      layer.id = 'optimus-bg-layer';
      layer.setAttribute('aria-hidden', 'true');
      layer.style.cssText = 'position:fixed;inset:0;z-index:0;pointer-events:none;overflow:hidden;';
      document.body.insertBefore(layer, document.body.firstChild);
      createdLayer = true;
    }
    const existing = layer.querySelector('canvas[data-optimus-bg]');
    if (existing) existing.parentNode.removeChild(existing);

    canvas = document.createElement('canvas');
    canvas.setAttribute('data-optimus-bg', '1');
    canvas.setAttribute('aria-hidden', 'true');
    canvas.style.cssText = 'width:100%;height:100%;display:block;pointer-events:none;';
    layer.appendChild(canvas);
    ctx = canvas.getContext('2d');
    if (!ctx) return;
    mounted = true;

    resize();
    if (typeof ResizeObserver === 'function') {
      ro = new ResizeObserver(resize);
      ro.observe(layer);
    }
    window.addEventListener('resize', onWinResize);
    document.addEventListener('visibilitychange', onVisibility);
    if (reducedMQ) {
      if (reducedMQ.addEventListener) reducedMQ.addEventListener('change', onReducedChange);
      else if (reducedMQ.addListener) reducedMQ.addListener(onReducedChange);
    }

    if (reduced) renderStatic();
    else start();
  }

  function destroy() {
    if (destroyed) return;
    destroyed = true;
    stop();
    pendingTimers.forEach(function (id) { window.clearTimeout(id); });
    pendingTimers.clear();
    window.removeEventListener('optimus:rollout', onRolloutEvt);
    window.removeEventListener('optimus:veto', onVetoEvt);
    window.removeEventListener('optimus:go', onGoEvt);
    window.removeEventListener('resize', onWinResize);
    document.removeEventListener('click', onDocClick, true);
    document.removeEventListener('visibilitychange', onVisibility);
    document.removeEventListener('DOMContentLoaded', mount);
    if (reducedMQ) {
      if (reducedMQ.removeEventListener) reducedMQ.removeEventListener('change', onReducedChange);
      else if (reducedMQ.removeListener) reducedMQ.removeListener(onReducedChange);
    }
    if (ro) { ro.disconnect(); ro = null; }
    if (canvas && canvas.parentNode) canvas.parentNode.removeChild(canvas);
    if (createdLayer && layer && layer.parentNode) layer.parentNode.removeChild(layer);
    canvas = null; ctx = null; layer = null; mounted = false;
    if (window.OptimusBG === api) {
      try { delete window.OptimusBG; } catch (_) { window.OptimusBG = undefined; }
    }
  }

  const api = {
    triggerRollout: triggerRollout,
    triggerVeto: triggerVeto,
    triggerGo: triggerGo,
    setMode: setMode,
    destroy: destroy
  };
  Object.defineProperty(api, '__alive', { get: function () { return !destroyed; } });
  window.OptimusBG = api;

  if (document.readyState === 'loading' || !document.body) {
    document.addEventListener('DOMContentLoaded', mount, { once: true });
  } else {
    mount();
  }
})();
