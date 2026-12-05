# Orbital Sentinel repository guidance

- `public/replay.js` owns observation availability, the persistence baseline, and scenario rules. The dashboard and CLI backtest share this module.
- Keep ingestion, forecasting, orbital modelling, orchestration, and tracing independently replaceable. Preserve the as-of boundary at every tool entry point.
- Identify observed, forecast, and illustrative values in the interface. Preserve source, units, and availability assumptions.
- Keep all recommendations simulated and subject to an explicit human decision.
- Before opening a PR, run `npm run backtest` and check replay, scenario changes, and approval in the dashboard.
