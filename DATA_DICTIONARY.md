# ERCOT data dictionary

## Person 2 handoff

The [real ERCOT sample](data/sample_ercot.csv) contains **1,344 observations, 168 hours and eight zones**. Its hour-ending UTC timestamps run from 2020-08-26 06:00 through 2020-09-02 05:00 inclusive. Each hour has all eight distinct zones, with zero duplicate timestamp/zone keys or null demand values. Use this seven-day sample to develop ingestion and model interfaces. A seasonal backtest needs more history.

| Column | Type | Meaning |
| --- | --- | --- |
| `interval_end_utc` | `DateTime('UTC')` | End of the preceding one-hour measurement interval. |
| `zone` | `LowCardinality(String)` | ERCOT weather zone code. |
| `energy_mwh` | `Float64` | Reported EIA-930 hourly energy in MWh. Divide by the one-hour interval duration to obtain average MW. |
| `source` | `LowCardinality(String)` | `EIA-930`, the provider for this sample. |

Zones are **COAS** Coast, **EAST** East, **FWES** Far West, **NCEN** North Central, **NRTH** North, **SCEN** South Central, **SOUT** South and **WEST** West. Sum only complete hours. The EIA sample is a revised historical archive. It has no row-level first-publication time and is for development only.

[Source metadata](https://www.eia.gov/electricity/930-content/about.html) · [Reproduce the sample via EIA API](https://api.eia.gov/v2/electricity/rto/region-sub-ba-data/data/?api_key=DEMO_KEY&frequency=hourly&data%5B0%5D=value&facets%5Bparent%5D%5B0%5D=ERCO&start=2020-08-26T06&end=2020-09-02T05&length=1500)

## ClickHouse sample queries

Run from the repository root with a local ClickHouse binary.

```bash
clickhouse local --query "
  SELECT interval_end_utc, sum(energy_mwh) AS average_mw
  FROM file('data/sample_ercot.csv', CSVWithNames,
    'interval_end_utc DateTime(\x27UTC\x27), zone String, energy_mwh Float64, source String')
  GROUP BY interval_end_utc
  HAVING count() = 8 AND uniqExact(zone) = 8
  ORDER BY interval_end_utc"
```

On the hackathon connection, start with `DESCRIBE TABLE ercot` and `SHOW CREATE TABLE ercot`. Verify the timestamp label, timezone, zone identifiers and units before mapping the event-provided table. Keep the public sample separate from the event table and jury holdout.

## Dataset selection

Use the event-provided ERCOT table for the submission after verifying its schema and use the regulator's ERCOT/PUCT 4CP labels for evaluation only. EIA-930 is the public development and cross-check source. OpenAlex identified the [Chronos dataset provenance paper](https://doi.org/10.48550/arXiv.2403.07815) and a [review of probabilistic load forecast evaluation](https://doi.org/10.1016/j.ijforecast.2015.11.011). The data themselves come from EIA. [Source comparison](docs/ERCOT_DATASET_CHALLENGE.md)
