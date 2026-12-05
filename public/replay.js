export const stepMs = 3 * 60 * 60 * 1000;

export function loadObservations(data) {
  return data.datetime.map((start, index) => ({
    availableAt: Date.parse(start) + stepMs,
    kp: data.Kp[index],
  })).filter(row => Number.isFinite(row.availableAt) && row.kp >= 0 && row.kp <= 9);
}

export function replayAt(observations, time) {
  const history = observations.filter(row => row.availableAt <= time);
  const latest = history.at(-1);
  if (!latest) return { history, latest, forecast: null, mae: null, evaluated: 0 };
  const errors = history.slice(1).flatMap((row, i) => {
    const prior = history[i];
    return row.availableAt - prior.availableAt === stepMs ? [Math.abs(row.kp - prior.kp)] : [];
  });
  return {
    history,
    latest,
    forecast: { availableAt: latest.availableAt + stepMs, kp: latest.kp },
    mae: errors.length ? errors.reduce((sum, error) => sum + error, 0) / errors.length : null,
    evaluated: errors.length,
  };
}

export function scenario(kp, altitude) {
  if (kp >= 5 && altitude < 300) return {
    title: 'Review deployment timing',
    rationale: 'Kp meets the G1 threshold and the illustrative orbit is below 300 km. Compare a delayed deployment with the original plan in simulation.',
  };
  if (kp >= 5) return {
    title: 'Review drag exposure',
    rationale: 'Kp meets the G1 threshold. Compare candidate drag assumptions for this altitude in simulation.',
  };
  return {
    title: 'Continue monitoring',
    rationale: 'The current Kp bin is below the G1 threshold. Review the next update before changing the simulated deployment plan.',
  };
}
