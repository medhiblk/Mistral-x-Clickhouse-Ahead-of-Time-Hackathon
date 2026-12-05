import { readFile } from 'node:fs/promises';
import { loadObservations, replayAt } from './public/replay.js';

const data = JSON.parse(await readFile(new URL('./public/kp.json', import.meta.url), 'utf8'));
const observations = loadObservations(data);
const results = replayAt(observations, observations.at(-1).availableAt);
console.log(JSON.stringify({
  model: 'persistence baseline',
  horizonHours: 3,
  fromUtc: new Date(observations[0].availableAt).toISOString(),
  throughUtc: new Date(observations.at(-1).availableAt).toISOString(),
  evaluated: results.evaluated,
  maeKp: results.mae,
}, null, 2));
