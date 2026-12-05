# Ahead of Time — Resource pack

Source PDF: `Ahead of Time resource pack.pdf`.

The conversion preserves extractable text in source page order. Fixed-width blocks retain the reading layout of tables and columns. Graphics and QR codes are omitted.

## Page 1

×

RESOURCE PACK

Ahead of Time
A hackathon about agents that act before the problem shows up.
Saturday, December 5, 2026, at Albert School in Paris.

The one rule: forecast what’s coming with Timestral, then prescribe what to do
about it with Mistral Large 4.
A forecast says “4,200 units, q90 of 4,800”. A prescription says “order 4,800 for the stores near the
stadium because there’s a game on Saturday, and 4,200 everywhere else”. That second sentence is what
we want your agents to write.

```text
RUN OF SHOW                                                      GETTING THERE
```

```text
The day                                                          Be on time
 9:00             Check-in and breakfast                           Albert School, 18 Rue de Paradis, Paris. Metro:
                                                                   Gare de l’Est.
 9:30             Kick-off and briefing: rules, logistics          Arrive by 9:00. If you arrive after 9:15 and we’re
                  and judging criteria                             full, your spot may go to someone on the waitlist.
```

```text
9:45             Team formation                                   It’s in person only, with no remote option.
                                                                  Bring your laptop, your charger, your Luma QR
10:00            Hacking starts                                   code and an ID card.
```

```text
12:30            Lunch. Team registration closes
```

```text
                                                                TEAMS
17:00            Hard stop: projects must be
                 submitted                                      Four to five people
17:00–18:00      Apéro and little surprises
                                                                  Team formation is at 9:45.
18:00            Round one: five-minute demos in                  Register your team name and members by 12:30
                 parallel judging rooms                           to get your team number for judging.
                                                                  Bring any code you like, as long as you’re upfront
19:30            Finalists announced
                                                                  about what you built during the event.
20:00            Final round
```

```text
21:00            Awards
```

```text
21:30            End of the evening
```

```text
AHEAD OF TIME · MISTRAL × CLICKHOUSE · PARIS, DECEMBER 5, 2026                                                          1
```

## Page 2

GET CONNECTED

Discord, credits and help

```text
Join the Discord
 1    Join the Mistral Discord at discord.com/invite/mistralai
 2    Go to #hackathon-access and react to the bot’s message to unlock the
      hackathon channels.
 3    Done a Mistral hackathon before? Un-react, then react to the bot’s message
      again.
Your Mistral API credits are handed out in the hackathon channels.
```

ClickHouse Cloud credits

$400 for every hacker
Sign up through clickhou.se/mistral-hack-2026 to get them. The credits are for
new Cloud accounts, and every teammate can claim their own.

THE STACK

```text
Four tools, and everything else is up to you
Timestral     github.com/mistralai/timestral
Mistral’s time-series foundation model. Every forecast and anomaly score comes from it, called straight from SQL,
zero-shot, with a range around every step. It runs on a plain CPU, and the weights are 837 MB, so download them
early.
```

```text
Mistral Large 4      docs.mistral.ai/models/mistral-large-4-0.md
Your orchestrating agent: it plans, delegates and decides, with a 1M-token context. Smaller Mistral models are
fine for sub-agents.
```

```text
ClickHouse      clickhouse.com/docs
Where your data, forecasts and agent outputs live. Forecasting runs inside SQL.
```

```text
Langfuse      langfuse.com/docs
Traces every prompt, tool call and query, and scores your evaluations.
```

```text
LibreChat (optional)       clickhouse.com/docs/products/agentic-data-stack/components/librechat
A ready-made chat UI for your agents, already connected to ClickHouse and Langfuse.
```

Every team builds on the same four tools, so judging comes down to your idea and your agent design. Language, agent
framework and extra libraries are your call.

Mentors all day
Engineers from Mistral, ClickHouse and Langfuse are on the floor for the whole event, with office hours on
Timestral, on SQL and MCP, and on tracing and evals. Event page: luma.com/clickh-mistral-hack-paris

```text
AHEAD OF TIME · MISTRAL × CLICKHOUSE · PARIS, DECEMBER 5, 2026                                                        2
```

Extracted links

- <https://clickhou.se/mistral-hack-2026>
- <https://clickhouse.com/docs>
- <https://clickhouse.com/docs/products/agentic-data-stack/components/librechat>
- <https://discord.com/invite/mistralai>
- <https://docs.mistral.ai/models/mistral-large-4-0.md>
- <https://github.com/mistralai/timestral>
- <https://langfuse.com/docs>
- <https://luma.com/clickh-mistral-hack-paris>

## Page 3

TRACKS AND DATA

Pick a problem worth solving
Pick one of five tracks, or bring your own idea. Each comes with a real user, data that’s ready on day one
and the same two jobs: forecast, then prescribe. Everything except ClickPy is preloaded on a shared
ClickHouse cluster. Treat the tracks as starting points, and if you find a better question in the data, chase it.

```text
TRACK 1                                                       TRACK 2
The inventory desk                                            The on-call agent
For the retail buyer who restocks 10 stores every             For the engineer whose pager goes off at 3 a.m.
week                                                          FORECAST
FORECAST                                                      Request rate, latency and errors per service,
Daily demand for every product in every store, four           knowing when deploys are planned
weeks out                                                     PRESCRIBE
PRESCRIBE                                                     Roll back, scale up or leave it alone, and who needs
What to reorder, how much and at what service                 to know
level, and what to do about the stockouts you find            DATA
DATA                                                          ClickStack sample data from ClickHouse’s
M5, five years of Walmart sales: 3,049 products in            OpenTelemetry demo store: service logs,
3 categories and 7 departments, sold in 10 stores             distributed traces, metrics and session replays.
across California, Texas and Wisconsin. 30,490                Payments fail at checkout with HTTP 500 errors,
daily series from January 29, 2011 to June 19, 2016,          and the traces lead to a full cache in the payment
about 48M rows. The original competition also                 service. During the event we run a live copy and
published prices and an event calendar.                       break it in new ways for judging.
```

```text
TRACK 3                                                       TRACK 4
The plant room                                                The breakout detector
For grid operators and factories that plan around             For a developer relations team (hello, it’s us)
the weather                                                   FORECAST
FORECAST                                                      Daily downloads for thousands of Python packages
Related sensors or grid zones together, using                 PRESCRIBE
weather and schedules                                         Which packages to integrate with, write docs for or
PRESCRIBE                                                     sponsor, and which spikes to ignore
When to schedule maintenance, shift load or bring             DATA
extra capacity online                                         ClickPy, every PyPI download: 3.7 trillion rows in
DATA                                                          pypi.pypi, and pypi.pypi_downloads_per_day with
ercot (hourly load for 8 Texas weather zones, 2004            one row per package per day since January 22,
to 2021, 1.2M rows), solar_1h (5,166 US solar                 2016. Query it live at sql-clickhouse.clickhouse.com
plants, 2006, 45M rows), wind_farms_hourly (337               as user demo, no password. It’s rate-limited, so
wind farms, August 2019 to July 2020, 2.9M rows),             aggregate before you pull. Dashboard:
electricity_15min (370 customers every 15                     clickpy.clickhouse.com, code:
minutes, 2011 to 2014, 42M rows) and                          github.com/ClickHouse/clickpy
weatherbench_hourly (global hourly weather, with
the regions you need preloaded)
```

```text
AHEAD OF TIME · MISTRAL × CLICKHOUSE · PARIS, DECEMBER 5, 2026                                                          3
```

Extracted links

- <https://clickpy.clickhouse.com/>
- <https://github.com/ClickHouse/clickpy>

## Page 4

```text
TRACK 5                                                     OPEN TRACK
Agents watching agents                                      Bring your own idea
For whoever pays the LLM bill                               Mobility, finance operations, hospital capacity,
FORECAST                                                    farming
Tokens, cost and latency per agent and per tool             RULES
```

```text
PRESCRIBE                                                   Same four tools, same rules, and an action a real
Switch models, cap a budget, cache more or roll             operator would take
back a prompt                                               DATA
```

```text
DATA                                                        mexico_city_bikes (494 bike-share stations, 2011 to
Your own Langfuse traces from this event: every             2022, 39M rows), taxi_1h (2,428 hourly series,
LLM call, tool call and query with its tokens, cost         2015, 1.8M rows), uber_tlc_hourly (262 New York
and latency, plus your evaluation scores. Need              City locations, January to June 2015, 1.1M rows)
more volume? Run synthetic load against your own            and exchange_rate (8 currencies, about 7,600 days
agents.                                                     each)
```

M5 and the energy, weather, mobility and exchange-rate datasets come from
huggingface.co/datasets/autogluon/chronos_datasets. Each dataset keeps its original source’s license.

RULES

```text
A few ground rules
 1    Timestral does the forecasting. Mistral Large 4 decides what to forecast and what to do with the answer, but
      the numbers come from the model. Other forecasting models are welcome only as a baseline to beat.
 2    Everything lands in ClickHouse: your raw data, every forecast (with when it was made and which model size
      made it) and every agent output. Any public or synthetic data is fine.
 3    Everything shows up in Langfuse. If an agent ran, there’s a trace for it.
 4    Show one backtest. Forecast a window the model never saw and tell us how far off it was. We also score you
      on a holdout we only release at judging time.
 5    Nothing touches the real world unsupervised. Tickets, orders and messages go to a sandbox or wait for a
      human to approve them.
 6    Tell us what’s new. Bring whatever code you like, as long as you’re upfront about what you built during the
      event.
```

```text
AHEAD OF TIME · MISTRAL × CLICKHOUSE · PARIS, DECEMBER 5, 2026                                                         4
```

Extracted links

- <https://huggingface.co/datasets/autogluon/chronos_datasets>

## Page 5

SCORING AND JUDGING

Evidence beats polish

```text
What we score                    What gets you there                                                           Points
```

```text
Forecast and prescription        A held-out backtest, recommendations an expert would sign off on,                    25
quality                          and honesty about the misses
```

```text
Multi-agent design               Clear roles and handoffs, and agents that stop and ask before anything               25
                                 risky
```

```text
Observability and                Every run traced, at least one scored evaluation, and the cost per run               20
evaluation
```

```text
Using ClickHouse at scale        SQL doing the heavy lifting, plenty of series, forecasts stored for later            15
```

```text
Decision and impact              An action a real operator would take, with the uncertainty right next to             15
                                 it
```

A plain UI with a measured backtest beats a slick demo with no numbers, every time.

```text
Your five-minute demo                                            Judging
 1   A question, or a live trigger like an incident we           A jury of AI and technical experts from Mistral and
     inject                                                      ClickHouse. Round one starts at 18:00 with five-
 2   The orchestrator’s plan, and which agent takes              minute demos in parallel judging rooms, by team
     each step                                                   number. We announce the finalists at 19:30, the final
                                                                 round starts at 20:00 and the awards are at 21:00.
 3   The SQL and the forecast call that produced the
     numbers                                                     In every demo we check that the forecasts come from
                                                                 Timestral and that every agent run shows up in
 4   The decision with its range, like “order 420 units
                                                                 Langfuse.
     to cover the q90, or 310 at the median”
 5   The Langfuse trace for that exact run, with its
     latency and cost
Submit by 17:00: the repo, a short demo video and a
link to your Langfuse project.
```

```text
PRIZES FOR THE TOP THREE TEAMS                                 THE WINNING TEAM ALSO GETS
```

```text
$1,000                                                         Tickets to Fulham vs Tottenham
                                                               A Fulham kit
in ClickHouse Cloud credits for each team
```

We think the most useful agents of the next few years will be the unglamorous
ones that see trouble coming and say so early. Come build one.

```text
AHEAD OF TIME · MISTRAL × CLICKHOUSE · PARIS, DECEMBER 5, 2026                                                              5
```
