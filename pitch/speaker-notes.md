# PeakShift · Three-minute pitch

| Slide | What to say or do |
|---|---|
| 1 · Opening | A training job can wait two hours. A customer request can’t. When would moving that training job actually save money? |
| 2 · Problem | Under applicable Texas tariffs, four summer quarters of an hour help set a year of transmission charges. Operators have to act before the peaks are confirmed. |
| 3 · Economics | In our 40 MW scenario, a two-hour pause costs $20,000. Covering one peak is worth $700,000 gross. A badly timed pause still costs money. |
| 4 · Solution | We forecast peak risk, select a window and check which jobs can safely wait. |
| 5 · Forecast | Point to the shaded band. The median gives one estimate. The full forecast tells us how likely demand is to cross the threshold. |
| 6 · Demo | Start with the 50 MW proposal. Click Run Critic. Pause on VETO. Click Revise plan to show the eligible 25 MW. Click Approve in sandbox. |
| 7 · Architecture | ClickHouse adds demand across eight weather zones. Timestral forecasts the grid. Mistral proposes a GPU schedule. Python blocks unsafe work before a human can approve it. |
| 8 · Langfuse | Open one trace. We can follow the proposal, veto and revision. Our evaluation runner promoted 17 flagged traces into regression cases for future versions. |
| 9 · Results | Across three summers, the fixed schedule caught three of twelve official peaks. Our best long-context replay caught ten. The modeled net value was $5.5 million after deferral costs. |
| 10 · Close | PeakShift gives the operator a time window and a list of jobs that can wait, while critical services keep running. Thank you. |

For questions, open **Appendix · Q&A and sources** on the closing slide.
