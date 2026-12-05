import { loadObservations, replayAt, scenario, stepMs } from './replay.js';

const byId = id => document.getElementById(id);
const slider = byId('slider');
const altitude = byId('altitude');
const chart = byId('chart');
const ctx = chart.getContext('2d');
const dates = ['2022-01-29T03:00Z', '2022-02-03T18:00Z', '2022-02-04T18:00Z', '2022-02-09T00:00Z'].map(Date.parse);
const dateFormat = new Intl.DateTimeFormat('en-GB', { timeZone: 'UTC', day: 'numeric', month: 'short' });
const clockFormat = new Intl.DateTimeFormat('en-GB', { timeZone: 'UTC', day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' });
const formatKp = value => value == null ? '—' : value.toFixed(2);
let timer;

async function start() {
  const response = await fetch('/kp.json');
  if (!response.ok) throw new Error('GFZ snapshot could not be loaded');
  const observations = loadObservations(await response.json());
  if (!observations.length) throw new Error('GFZ snapshot is empty');
  const beginning = observations[0].availableAt;
  const last = observations.at(-1).availableAt;
  const decisions = new Map();
  slider.max = (last - beginning) / stepMs;
  const jump = time => { slider.value = Math.round((time - beginning) / stepMs); };
  jump(dates[2]);

  const cursor = () => beginning + Number(slider.value) * stepMs;
  const decisionKey = () => slider.value + '/' + altitude.value;

  function render() {
    const time = cursor();
    const replay = replayAt(observations, time);
    const plan = scenario(replay.latest.kp, Number(altitude.value));
    byId('kp').textContent = formatKp(replay.latest.kp);
    byId('forecast').textContent = formatKp(replay.forecast.kp);
    byId('mae').textContent = formatKp(replay.mae);
    byId('mae').title = replay.evaluated + ' contiguous three-hour predictions evaluated';
    byId('clock').textContent = clockFormat.format(time) + ' UTC';
    slider.setAttribute('aria-valuetext', byId('clock').textContent);
    byId('altitude-value').textContent = altitude.value + ' km';
    byId('recommendation').textContent = plan.title;
    byId('rationale').textContent = plan.rationale;
    const decision = decisions.get(decisionKey());
    byId('decision').textContent = decision || 'Awaiting human decision.';
    byId('approve').disabled = Boolean(decision);
    byId('dismiss').disabled = Boolean(decision);
    const incident = byId('incident');
    incident.textContent = 'The public incident report is revealed at the Feb 8 milestone.';
    if (time >= dates[3]) {
      incident.textContent = 'SpaceX reported that up to 40 of 49 newly deployed satellites were expected to re-enter after increased atmospheric drag. ';
      const link = document.createElement('a');
      link.href = 'https://www.spacex.com/updates/#starlink-update';
      link.textContent = 'SpaceX report ↗';
      link.target = '_blank';
      link.rel = 'noopener';
      incident.append(link);
    }
    draw(replay, time, beginning);
  }

  slider.addEventListener('input', render);
  altitude.addEventListener('input', render);
  document.querySelectorAll('[data-jump]').forEach(button => button.addEventListener('click', () => {
    stop();
    jump(dates[Number(button.dataset.jump)]);
    render();
  }));
  function stop() {
    clearInterval(timer);
    timer = undefined;
    byId('play').textContent = '▶ Play replay';
  }
  byId('play').addEventListener('click', () => {
    if (timer) { stop(); return; }
    if (cursor() === last) { slider.value = slider.min; render(); }
    byId('play').textContent = 'Ⅱ Pause replay';
    timer = setInterval(() => {
      slider.stepUp();
      render();
      if (cursor() >= last) stop();
    }, 320);
  });
  for (const [id, message] of [
    ['approve', 'Approved for this simulated scenario.'],
    ['dismiss', 'Dismissed for this simulated scenario.'],
  ]) {
    byId(id).addEventListener('click', () => {
      decisions.set(decisionKey(), message);
      render();
    });
  }
  new ResizeObserver(render).observe(chart);
  render();
}

function draw({ history, forecast }, time, beginning) {
  const { width, height } = chart.getBoundingClientRect();
  const scale = window.devicePixelRatio || 1;
  chart.width = width * scale;
  chart.height = height * scale;
  ctx.scale(scale, scale);

  const first = Math.max(beginning, time - 40 * stepMs);
  const end = time + 4 * stepMs;
  const left = 31, right = width - 14, top = 14, bottom = height - 31;
  const x = t => left + (t - first) / (end - first) * (right - left);
  const y = kp => bottom - kp / 9 * (bottom - top);
  ctx.font = '11px ui-monospace, monospace';
  ctx.fillStyle = '#a3b2c7';
  ctx.textAlign = 'right';
  for (const kp of [0, 3, 5, 6, 9]) {
    ctx.strokeStyle = kp === 5 ? '#a97952' : '#223146';
    ctx.setLineDash(kp === 5 ? [5, 5] : []);
    ctx.beginPath();
    ctx.moveTo(left, y(kp));
    ctx.lineTo(right, y(kp));
    ctx.stroke();
    ctx.fillText(kp, left - 7, y(kp) + 4);
  }
  ctx.setLineDash([]);
  ctx.textAlign = 'center';
  const ticks = width < 375 ? 3 : 5;
  for (let i = 0; i < ticks; i++) {
    const fraction = i / (ticks - 1);
    ctx.fillText(dateFormat.format(first + fraction * (end - first)), left + fraction * (right - left), height - 8);
  }

  const visible = history.filter(row => row.availableAt >= first);
  const gradient = ctx.createLinearGradient(0, top, 0, bottom);
  gradient.addColorStop(0, '#63e7de48');
  gradient.addColorStop(1, '#63e7de00');
  const path = new Path2D();
  visible.forEach((row, i) => {
    if (i === 0) path.moveTo(x(row.availableAt), y(row.kp));
    else path.lineTo(x(row.availableAt), y(row.kp));
  });
  const area = new Path2D(path);
  area.lineTo(x(visible.at(-1).availableAt), bottom);
  area.lineTo(x(visible[0].availableAt), bottom);
  area.closePath();
  ctx.fillStyle = gradient;
  ctx.fill(area);
  ctx.strokeStyle = '#63e7de';
  ctx.lineWidth = 2;
  ctx.stroke(path);
  ctx.strokeStyle = '#a399fa';
  ctx.setLineDash([4, 4]);
  ctx.beginPath();
  ctx.moveTo(x(visible.at(-1).availableAt), y(visible.at(-1).kp));
  ctx.lineTo(x(forecast.availableAt), y(forecast.kp));
  ctx.stroke();
  ctx.fillStyle = '#a399fa';
  ctx.beginPath();
  ctx.arc(x(forecast.availableAt), y(forecast.kp), 4, 0, 2 * Math.PI);
  ctx.fill();
}

start().catch(error => {
  byId('decision').textContent = error.message;
  byId('play').disabled = true;
  byId('approve').disabled = true;
  byId('dismiss').disabled = true;
});
