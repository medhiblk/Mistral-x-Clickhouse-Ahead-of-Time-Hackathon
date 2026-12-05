# Mistral × ClickHouse — Ahead of Time Hackathon (Paris)

> **One rule:** Forecast what's coming with **Timestral** (called from ClickHouse SQL), then prescribe what to do about it with **Mistral Large 4** (with explicit `q10/q50/q90` uncertainty, HITL sandbox gating, and full Langfuse tracing & domain evaluation).

## Team Ideation & Docs
- 💡 **[THOMASIDEA.md](THOMASIDEA.md)** — Les 2 pistes Open Track de Thomas (`GRID-REBALANCE` sur `mexico_city_bikes` 39M rows + `NAPPE-ZERO` Farming sur Hub'Eau & VigiEau).
- **[Idées de projets — Medhi Balouka](IDEES_PROJETS_MEDHI_BALOUKA.md)** — PharmaStock et quatre pistes pour les stocks hospitaliers.
- 📋 **[docs/HACKATHON_CONTEXT.md](docs/HACKATHON_CONTEXT.md)** — Official schedule, tracks, judging rubric (100 pts), and required 5-beat demo script.
- 🤖 **[AGENTS.md](AGENTS.md)** — Engineering guardrails and canonical multi-agent architecture.

## Pre-Existing Code Disclosure
All project code built during the hackathon will be documented here prior to submission (per Rule 6 of the hackathon guidelines).

## Pharmacie et projets hospitaliers

- [PharmaStock — demande d’amoxicilline en France et aux États-Unis](docs/demo-us-france.md)
- [Quatre fiches hospitalières présentées par Medhi Balouka](docs/hospital-projects.zip)
- [Démo Starlink archivée](docs/refus/demo-orbital-us-france.md)

## Prototype archivé · Orbital Sentinel

Historical mission-control prototype for the February 2022 Starlink deployment loss. It replays observed geomagnetic activity and lets an operator approve or dismiss a simulated recommendation.

### Run locally

Use Node.js 20 or later. No dependencies or credentials are required.

```sh
npm start
npm run backtest
```

Open http://localhost:3000. Set `PORT` to use another port.

### Three-minute demo

1. Start at **Feb 3 · Launch day**. Explain the GFZ Kp chart and its 3-hour persistence forecast.
2. Jump to **Feb 4 · Disturbance**. Compare the observed Kp with the NOAA G1 threshold and move the scenario altitude slider. Explain that the rule-based guidance is illustrative.
3. Approve or dismiss the scenario, then advance to the incident report. Close with the measured baseline and the gap between a historical replay and an operational forecast.

### Data and validation

- [GFZ Potsdam definitive Kp](https://kp.gfz.de/app/json/?start=2022-01-28T00:00:00Z&end=2022-02-11T00:00:00Z&index=Kp), CC BY 4.0, bundled in `public/kp.json`. Kp represents a planetary 3-hour interval. The replay assumes availability at the end of each bin because publication timestamps for the definitive series are unavailable here.
- The forecast carries the latest usable Kp forward by one bin. The full snapshot yields a mean absolute error of **0.7083 Kp over 112 predictions**. The chart and score exclude bins after the replay cursor. No forecast uncertainty interval is estimated in this version.
- [NOAA space weather scales](https://www.spaceweather.gov/noaa-scales-explanation) define Kp 5 as the G1 threshold. The 300 km cutoff is an illustrative scenario rule. The prototype does not estimate actual drag or reentry risk.
- The approval state is held in browser memory and scoped to the current replay time and altitude. No commands are sent to any operational system.
- Earth image: [Apollo 17 / NASA](https://commons.wikimedia.org/wiki/File:The_Earth_seen_from_Apollo_17.jpg).

### Hackathon references

- [Main slides](docs/hackathon-slides.md)
- [Resource pack](docs/resource-pack.md)

The slides list a 16:00 submission and three-minute demo. The resource pack lists a 17:00 submission and five-minute judging demo. The project brief uses 16:00 Paris time as its working deadline.

The first version uses a bundled dataset, a persistence baseline and rule-based scenario guidance. The hackathon integration still requires ClickHouse storage, Timestral forecasts, Mistral Large 4 orchestration, Langfuse tracing, and a validated orbital model.
