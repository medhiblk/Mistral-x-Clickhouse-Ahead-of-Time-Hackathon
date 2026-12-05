# Ahead of Time — Hackathon slides

Source PDF: `[Main] Ahead of Time Hackathon Slides.pdf`.

The conversion preserves extractable text in source page order. Fixed-width blocks retain the reading layout of tables and columns. Graphics and QR codes are omitted.

## Page 1

×

ahead
of
time
Build agents that act before the
problem shows up
SATURDAY, DECEMBER 5, 2026 · PARIS

## Page 2

Venue Wi-Fi details omitted from the repository copy.

## Page 3

ALBERT SCHOOL · 18 RUE DE PARADIS

```text
Find your way around
    Main room                       Judging rooms                  Food and drinks
    Kick-off now, then the final    Round one at 1700 in          Breakfast now, lunch at 1230,
    round at 1930 and the awards   numbered rooms. Follow the     apéro at 1600 and finger food
    at 2030                        signs to your teamʼs room      through the evening
```

```text
Mentors                         Paint & Prompt                 Photos
Mistral, ClickHouse and         Our Paint & Prompt station,    Photographers are around all
Langfuse engineers are on the   plus puzzles and crêpes when   day, and thereʼs a photobooth
floor all day. Grab one when    you need a break               to use
youʼre stuck
```

```text
4   AHEAD OF TIME · PARIS                                                               ×
```

## Page 4

SATURDAY, DECEMBER 5 · ALBERT SCHOOL

```text
How today runs
9:00                                       10:30                               10:45
Check-in and breakfast                     Kick-off and briefing               Team formation, 4 to 5 people per
                                                                               team
```

```text
                        Hack time. Lunch is at 1230, so register your team name and members by then to get
10:00–16:00             your team number
```

```text
16:00                                      16:00                               17:00
Hard stop. Submit your project             Apéro and little surprises          Pitches to the judges
```

```text
19:30                                      20:30                               21:30
Final round                                Awards                              End of the evening
```

```text
2   AHEAD OF TIME · PARIS                                                                              ×
```

## Page 5

MEET THE HOSTS

Mistral AI
The Paris AI lab behind the two models youʼre building with
today.

```text
Founded in Paris in 2023    Mistral Large 4 plans, delegates   Timestral forecasts any series,
                            and decides                        zero-shot
```

```text
6   AHEAD OF TIME · PARIS                                                            ×
```

## Page 6

```text
Labs         Open   Premier
```

```text
Mistral AI Model Families
                             Large                                    Medium
                             State of the art                         Balanced performance & efficiency
```

```text
                             Small                                    Ministral
                             Efficient                                Edge and local
Generalist
```

```text
                             OCR                              Voxtral
                             Vision                           Audio
Specialist
                             Codestral                       Devstral
                             Code completion                 Agentic Code
```

```text
Shieldstral                     Timestral
Multimodal content moderation   Time series prediction
```

```text
Robostral                       Clipstral
Robotic Navigation Model
                                Multi-modality embedding model
```

```text
                                Crashstral
                                Physical AI Model
6   AHEAD OF TIME · PARIS                                                                         ×
```

## Page 7

MEET THE HOSTS

ClickHouse
The open-source database for real-time analytics. Huge
history, fast answers.

```text
Open source since 2016      ClickHouse Cloud on AWS, GCP   Langfuse is part of ClickHouse
                            and Azure                      too
```

```text
5   AHEAD OF TIME · PARIS                                                       ×
```

## Page 8

ClickHouse exists because existing analytics tools werenʼt
fast enough. Instead of working around those limits, a new

```text
ClickHouse                                        kind of database was built — optimized for speed at scale.
                                                  That decision shaped everything that followed.
```

```text
Origin Story
                                                                                                                                               2026
                                                                                                                                                 LEAD
             Real-time analytics
 Solutions                                                                                                          2021                  Defining the category
                                                                                                                                             Multi-cloud GA
                                                       2009                           2016                            SCALE
                                                                                                                                           3,000+ customers
             Observability                               BUILD
                                                                                       PROVE
                                                                                                                 Tool to platform            $15B valuation
                                                                              Adopted because it works      Aaron Katz was looking for
                                                Solving a hard problem
                                                                                 Open source launch               his next venture
             Data warehousing                Started by Alexey and a core
                                                                             under the Apache 2.0 license   It took a year to negotiate
                                                  team of 8 engineers.                                         the deal to buy the IP
                                                                             which is what we hold today
                                              It was used at Yandex (the                                     Raised first round of 50M
                                                                             There were over 100 releases
                                             Google of Eastern Europe) for
             Machine learning and GenAI             click stream data
                                                       warehousing
```

LLM Observability Langfuse)

```text
Unified data stack Postgres)                ∼ 50                         1000                          2000                      3000
                                          customers                     customers                      customers                  customers
```

## Page 9

ClickHouse Real-Time Data Platform
Uniﬁed data platform for AI-native apps and workﬂows

```text
Real-Time Apps                 Data Warehousing          Observability          Security
```

```text
For Developers                        For Analysts            For SRE / DevOps        For SecOps / Infosec
```

```text
Build immersive,                      Unleash agents          Transform your          Transform your
interactive data                      on your data and        DevOps and SRE          SecOps and SOC
products and                          modernize your          operations with         operations with
agentic apps                          data warehouse          agents                  agents
```

```text
       AI Engineering (     Langfuse)
We help teams take agentic apps to production
```

```text
9   ©2025 CLICKHOUSE INC., CONFIDENTIAL & PROPRIETARY
```

## Page 10

WHAT CHANGED

Your next user is an AI agent.
51% of web traffic is already bots, not people.

Source: Imperva, 2025 Bad Bot Report

```text
2   ©2026 CLICKHOUSE INC.
```

## Page 11

ClickHouse bench shows that SRE investigations involved
between 6 and 27 database queries as the model
iterated.

```text
11   ©2025 CLICKHOUSE INC., CONFIDENTIAL & PROPRIETARY
```

## Page 12

```text
Tracing and evals for your hackathon                                                       ● LIVE
```

agents
Nikita Kabardin
Senior Software Engineer — Langfuse (part of ClickHouse)
Mistral × ClickHouse Hackathon · Ahead of Time · Sat Dec 5, 2026 · Eugenia School, Paris

## Page 13

01 — INTRODUCTION

Your agents can fail while every metric looks green.
Every infra signal says healthy (200 OK, normal latency, no exceptions), yet the decision is wrong.

```text
TRACE · RESTOCK AGENT                                               Restock Agent                  ● LIVE
```

```text
▸     user                  "Reorder plan for store 4?"
                                                                            Status                    200 OK
↳     sql.query             last_year_sales (stale)
↳     llm.answer            "Order 1,200 units."                            Latency                 p95 1.4s
```

```text
↳     user                  “But there’s a game on Saturday”                Exceptions                     0
```

```text
EVAL FLAGS THE MISSED SIGNAL · ENTERS LOOP   ↗
                                                                    Model confidence            0.94
```

→ Still wrong

## Page 14

01 — INTRODUCTION

Langfuse allows you to continuously observe,
evaluate and improve your AI system

```text
➔     Observe all steps of your
      agent executions
```

```text
➔     Surface interesting signals
      from your production traces
```

```text
➔     Evaluate the quality of your
      system before shipping
      changes
```

## Page 15

03 — THE AI ENGINEERING LOOP

The AI Engineering loop

https://langfuse.com/academy

## Page 16

*No extractable text on this page.*

## Page 17

*No extractable text on this page.*

## Page 18

04 — GET STARTED

Get started in 5 minutes

```text
STEP 01                                    STEP 02                                   STEP 03
```

```text
Start                                      Trace                                     Score
Sign up free at                            Add the Python/TS SDK or                  Add one scored eval and track
cloud.langfuse.com and create              OpenTelemetry and trace your              cost per run. Docs:
API keys.                                  Mistral calls.                            langfuse.com/docs
```

```text
LOOP   Then loop: review traces, add evals, compare variants,
       keep taste on you.
```

## Page 19

Most data is history
Sales, sensor readings, service metrics and package downloads all record what already
happened. One dataset here is 3.7 trillion rows, and itʼs still a normal query.

```text
CLICKHOUSE                    TIMESTRAL                         MISTRAL LARGE 4
```

```text
What happened                  What happens next                 What to do about it
Holds the history and                                            Reads the forecast with the
answers questions about it     Forecasts series it has           logs, runbook and past
fast, however big it gets      never seen, zero-shot, with       incidents, then works out
                               a range around every step         the best move
```

The question has moved from “can we forecast this?ˮ to “what should an agent do about
it?ˮ

```text
3   AHEAD OF TIME · PARIS                                                               ×
```

## Page 20

Forecast, then prescribe
Every project does both. Thatʼs the whole focus of the event.

```text
Dimension               Forecast                             Prescribe
```

```text
The question            What happens next, and how sure      So what should we do about it?
                        are we?
```

```text
What comes out          A range for every future step        A recommended action, with the
                                                             reasoning and the trade-off
```

```text
Who does it             Timestral, called from SQL           Your agents, led by Mistral Large 4
```

```text
How you prove it        A backtest on data the model never   A call a domain expert would sign
                        saw                                  off on
```

```text
4   AHEAD OF TIME · PARIS                                                                    ×
```

## Page 21

WHAT WE WANT TO SEE

From a number to a decision

FORECAST

4,20
PRESCRIPTION

```text
                                       “Order 4,800 for the stores
                                       near the stadium because
0                                      thereʼs a game on Saturday,
                                       and 4,200 everywhere
units                                  else.ˮ
q90: 4,800
```

```text
That
5 AHEADsecond       sentence is the one we want to see your agents write.
        OF TIME · PARIS                                                     ×
```

## Page 22

Four tools, and everything else is up to you
Same stack for every team. Language, framework and libraries are your call.

```text
FORECASTS                    ORCHESTRATES                 DATA AND SQL               TRACES AND SCORES
```

```text
Timestral                    Mistral Large 4             ClickHouse                  Langfuse
Mistralʼs time-series        Plans, delegates and        Where your data,            Traces every prompt,
foundation model.            decides, with a             forecasts and agent         tool call and query,
Every forecast and           1M-token context.           outputs live.               and scores your
anomaly score comes          Smaller Mistral             Forecasting runs            evaluations
from it, on a plain          models are fine for         inside SQL
CPU                          sub-agents
```

Optional: LibreChat, a ready-made chat UI already connected to ClickHouse and Langfuse

```text
6   AHEAD OF TIME · PARIS                                                                               ×
```

## Page 23

How the pieces fit
Start here, then make it yours. Every agent shows up in Langfuse.

```text
 Mistral Large 4 orchestrates
 Plans the work, hands out each step and makes the final call
                                                                                      Langfuse
                                                                                      Traces all of it
Data agent              Forecast agent     Critic               Drafter
                                                                                      • Every prompt and
Pulls the history       Calls Timestral    Checks the range     Drafts the order, a
with SQL                from SQL           before anyone        human approves
                                                                                        tool call
                                           acts                                       • Every SQL query
                                                                                      • Eval scores and
                                                                                        cost per run
 ClickHouse
 Raw data, every forecast and every agent output
```

```text
7   AHEAD OF TIME · PARIS                                                                               ×
```

## Page 24

TRACKS 1 TO 3

```text
Pick a problem worth solving
    TRACK 1                            TRACK 2                             TRACK 3
```

```text
The inventory desk                 The on-call agent                   The plant room
10 stores, 3,049 products, a       3 a.m. page? Hand over a fix, not   Plan the week around weather
restock every week                 a bare alert                        and schedules
```

```text
FORECAST                           FORECAST                            FORECAST
Daily demand per product and       Request rate, latency and errors    Related sensors or grid zones,
store, four weeks out              per service, around deploys         using weather and schedules
PRESCRIBE                          PRESCRIBE                           PRESCRIBE
What to reorder, how much and at   Roll back, scale up or leave it,    Schedule maintenance, shift load
what service level                 and who needs to know               or add capacity
DATA                               DATA                                DATA
Five years of Walmart sales M5   Demo store telemetry with a real    Texas grid load, solar and wind
                                   checkout failure                    output, and weather
```

```text
8   AHEAD OF TIME · PARIS                                                                         ×
```

## Page 25

TRACKS 4 AND 5, PLUS AN OPEN ONE

```text
Pick a problem worth solving
    TRACK 4                                 TRACK 5                            OPEN TRACK
```

```text
The breakout detector                   Agents watching                    Bring your own idea
Which packages are about to             agents                             Mobility, finance ops, hospital
break out?                              Your own agents are a time         capacity, farming
                                        series too
FORECAST                                                                   FORECAST
Daily downloads for thousands of        FORECAST                           Whatever your problem needs,
packages                                Tokens, cost and latency per       with Timestral
PRESCRIBE                               agent and per tool                 PRESCRIBE
Integrate, write docs or sponsor,       PRESCRIBE                          An action a real operator would
or ignore the spike                     Switch models, cap a budget,       take
DATA                                    cache more or roll back a prompt   DATA
ClickPy, 3.7 trillion rows, live on a   DATA                               Bike-share, taxi and
public endpoint                         Your own Langfuse traces from      exchange-rate data, ready to go
                                        this event
```

```text
9   AHEAD OF TIME · PARIS                                                                             ×
```

## Page 26

```text
A few ground rules
Timestral does the                 Everything lands in                 Everything shows up in
forecasting                        ClickHouse                          Langfuse
Mistral Large 4 decides what to    Raw data, every forecast (when it   If an agent ran, thereʼs a trace for it
forecast and what to do with the   was made, which model size) and
answer. Other models only as a     every agent output
baseline to beat
```

```text
Show one backtest                  Nothing touches the real            Tell us whatʼs new
Forecast a window the model        world unsupervised                  Bring whatever code you like, and
never saw and say how far off it   Tickets, orders and messages go     be upfront about what you built
was. We also score a holdout at    to a sandbox or wait for a human    during the event
judging                            to approve them
```

```text
10   AHEAD OF TIME · PARIS                                                                      ×
```

## Page 27

Evidence beats polish
A plain UI with a measured backtest beats a slick demo with no numbers. Hereʼs how the 100
points break down.

```text
25             Forecast and prescription quality
               A held-out backtest, expert-approved calls, honesty about the misses
```

```text
25             Multi-agent design
               Clear roles and handoffs, agents that stop and ask before anything risky
```

```text
20             Observability and evaluation
               Every run traced, at least one scored evaluation, and the cost per run
```

```text
15             Using ClickHouse at scale
               SQL doing the heavy lifting, plenty of series, forecasts stored for later
```

```text
15             Decision and impact
               An action a real operator would take, with the uncertainty right next to it
```

```text
11   AHEAD OF TIME · PARIS                                                                   ×
```

## Page 28

Your three-minute demo
A great one goes something like this

```text
01                           02                   03                   04                   05
A question, or a             The orchestratorʼs   The SQL and the      The decision with    The Langfuse
live trigger like an         plan, and which      forecast call that   its range: “order    trace for that
incident we inject           agent takes each     produced the         420 units to cover   exact run, with its
                             step                 numbers              the q90, or 310 at   latency and cost
                                                                       the medianˮ
```

When you submit, send us the repo, a short demo video and a link to your Langfuse project

```text
12   AHEAD OF TIME · PARIS                                                                          ×
```

## Page 29

JUDGING

How judging works
A jury of AI and technical experts from Mistral and ClickHouse

```text
12:30                        16:00                    17:00                  19:30                      20:30
Register                     Submit                   Round one              Finalists                  Awards
Your team name and           The repo, a short        Five-minute demos in   We announce the            We announce the top
members, so you get          demo video and your      parallel judging       finalists, and the final   three teams
a team number for            Langfuse project link.   rooms, by team         round starts at 2000
judging                      Itʼs a hard stop         number
```

Every demo gets checked for two things: the forecasts come from Timestral, and every agent
run shows up in Langfuse

```text
13   AHEAD OF TIME · PARIS                                                                                       ×
```

## Page 30

PRIZES

What youʼre playing for

TOP THREE TEAMS

$1,000
THE WINNING TEAM ALSO GETS

```text
                                         Tickets to Fulham vs
                                         Tottenham
in ClickHouse Cloud credits for
each team                                A Fulham kit
```

We announce the winners at the 2100 awards.

```text
14   AHEAD OF TIME · PARIS                                                  ×
```

## Page 31

BEFORE YOU START

Get set up
Spend day one building instead of downloading
$400
in ClickHouse Cloud credits for
every hacker
Download Timestral first
The weights are 837 MB, so start now, before everyone else hits
the Wi-Fi

Grab the resource pack
The Ahead of Time PDF in the Discord has every link, the data
behind each track and the rules

```text
Mentors for the whole event
Mistral, ClickHouse and Langfuse, with office hours on              clickhou.se/mistral-hack-2026
Timestral, SQL and MCP, and tracing and evals
                                                                  For new Cloud accounts. Sign up through
                                                                            this link to get them
```

```text
15   AHEAD OF TIME · PARIS                                                                              ×
```

Extracted links

- <https://clickhou.se/mistral-hack-2026>

## Page 32

DISCORD

```text
Join the Discord
Your Mistral API credits and the resource pack are in the
hackathon channels                                                             Scan to join
```

```text
1    Join the Mistral Discord
     Scan the code, or go to discord.com/invite/mistralai
```

```text
2    React in #hackathon-access
     React to the botʼs message to unlock the hackathon channels
```

```text
3    Done a Mistral hackathon before?
     Un-react, then react to the botʼs message again               discord.com/invite/mistralai
```

```text
16   AHEAD OF TIME · PARIS                                                                    ×
```

Extracted links

- <https://discord.com/invite/mistralai>

## Page 33

RESOURCES

```text
Keep these tabs open
Timestral                                               Mistral Large 4
github.com/mistralai/timestral                          docs.mistral.ai
```

```text
ClickHouse docs                                         Langfuse docs
clickhouse.com/docs                                     langfuse.com/docs
```

```text
ClickPy, live (user demo, no password)                  $400 in ClickHouse Cloud credits
sql-clickhouse.clickhouse.com                           clickhou.se/mistral-hack-2026
```

Resource pack PDF) in the Discord: every link LibreChat and the event page too), the data
behind each track, the rules and the schedule

```text
17   AHEAD OF TIME · PARIS                                                                    ×
```

Extracted links

- <https://clickhou.se/mistral-hack-2026>
- <https://clickhouse.com/docs>
- <https://docs.mistral.ai/models/mistral-large-4-0.md>
- <https://github.com/mistralai/timestral>
- <https://langfuse.com/docs>

## Page 34

×

AHEAD OF TIME

The most useful agents of the next few years
will be the unglamorous ones that see trouble
coming and say so early.
Come build one.
clickhou.se/mistral-hack-2026

Extracted links

- <https://clickhou.se/mistral-hack-2026>

## Page 35

THE COMMUNITY

The AI community of Eugenia School
