-- Additive schema. sql/01_schema.sql owns forecasts, decisions, 4CP and evaluation tables.
CREATE TABLE IF NOT EXISTS ercot_observation_revisions (
    source LowCardinality(String),
    zone LowCardinality(String),
    interval_end_utc DateTime64(3, 'UTC'),
    published_at_utc DateTime64(3, 'UTC'),
    average_mw Float64,
    CONSTRAINT known_zone CHECK zone IN ('COAS','EAST','FWES','NCEN','NRTH','SCEN','SOUT','WEST'),
    CONSTRAINT valid_load CHECK isFinite(average_mw) AND average_mw >= 0,
    CONSTRAINT valid_interval CHECK interval_end_utc = toStartOfHour(interval_end_utc),
    CONSTRAINT publication_after_observation CHECK published_at_utc >= interval_end_utc
) ENGINE = MergeTree
PARTITION BY toYYYYMM(interval_end_utc)
ORDER BY (source, interval_end_utc, zone, published_at_utc);

CREATE VIEW IF NOT EXISTS ercot_hourly_as_of AS
WITH revisions AS (
    SELECT interval_end_utc, zone, published_at_utc,
           min(average_mw) AS revision_mw, uniqExact(average_mw) AS value_count
    FROM ercot_observation_revisions
    WHERE source = {source:String}
      AND interval_end_utc > {start_utc:DateTime64(3, 'UTC')}
      AND interval_end_utc <= {cutoff_utc:DateTime64(3, 'UTC')}
      AND published_at_utc <= {cutoff_utc:DateTime64(3, 'UTC')}
    GROUP BY interval_end_utc, zone, published_at_utc
), latest_by_zone AS (
    SELECT interval_end_utc, zone,
           argMax(tuple(revision_mw, value_count), published_at_utc) AS revision,
           max(published_at_utc) AS zone_published_at_utc
    FROM revisions
    GROUP BY interval_end_utc, zone
)
SELECT interval_end_utc, sum(revision.1) AS system_mw,
       count() AS zones_present, max(zone_published_at_utc) AS available_at_utc
FROM latest_by_zone
GROUP BY interval_end_utc
HAVING zones_present = 8 AND max(revision.2) = 1;
