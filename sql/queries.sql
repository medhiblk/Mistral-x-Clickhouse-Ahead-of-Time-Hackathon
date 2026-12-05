-- 1. Quality checks within one source and declared time window.
SELECT zone, count() AS rows, uniqExact(interval_end_utc) AS observed_hours,
       count() - uniqExact(tuple(interval_end_utc, published_at_utc)) AS repeated_revision_keys,
       min(interval_end_utc) AS first_hour, max(interval_end_utc) AS last_hour
FROM ercot_observation_revisions
WHERE source = {source:String}
  AND interval_end_utc > {start_utc:DateTime64(3, 'UTC')}
  AND interval_end_utc <= {cutoff_utc:DateTime64(3, 'UTC')}
  AND published_at_utc <= {cutoff_utc:DateTime64(3, 'UTC')}
GROUP BY zone ORDER BY zone;

-- 2. Reconstruct known system history and monthly maximum. Pass the Central
-- month boundary as a UTC instant. A midnight-ending hour belongs to the prior month.
SELECT interval_end_utc, system_mw, zones_present, available_at_utc,
       maxIfOrNull(system_mw, interval_end_utc > {month_start_utc:DateTime64(3, 'UTC')})
            OVER (ORDER BY interval_end_utc ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)
            AS monthly_running_max_mw
FROM ercot_hourly_as_of(source={source:String}, start_utc={start_utc:DateTime64(3, 'UTC')},
                       cutoff_utc={cutoff_utc:DateTime64(3, 'UTC')})
ORDER BY interval_end_utc;

-- 3. Retrieve predictions for one evaluation run. Targets are strictly after issuance.
SELECT run_id, langfuse_trace_id, model_name, model_size, forecast_origin,
       target_timestamp, q10, q50, q90, quantiles_21
FROM forecasts
WHERE run_id = {run_id:String} AND series_id = {series_id:String}
  AND forecast_origin <= fromUnixTimestamp({cutoff_epoch:UInt32})
  AND target_timestamp > forecast_origin
ORDER BY forecast_origin, target_timestamp;

-- 4. Decision evaluation only. Legacy interval_end_ct stores Central wall-clock
-- labels. Apply this query after validating that storage convention.
SELECT a.run_id, a.langfuse_trace_id, e.year, e.month, e.interval_end_ct,
       a.window_start, a.window_end, a.human_decision, a.safe_mw,
       (a.window_start <= e.interval_end_ct - INTERVAL 15 MINUTE
        AND a.window_end >= e.interval_end_ct) AS covers_peak
FROM agent_outputs AS a
INNER JOIN ercot_official_4cp AS e
   ON (toYear(a.as_of_timestamp) = e.year AND toMonth(a.as_of_timestamp) = e.month)
WHERE a.run_id = {run_id:String} AND a.agent_role = 'hitl'
  AND a.as_of_timestamp <= a.window_start;

-- 5. Persist results with INSERT INTO backtest_policy_eval FORMAT JSONEachRow.
-- Retrieve scores for the same evaluation identifier.
SELECT policy_name, count() AS months, sum(official_4cp_hit) AS captured,
       sum(curtailed_hours) AS curtailed_hours, sum(false_alert_hours) AS false_alert_hours,
       sum(net_value_usd) AS simulated_net_usd
FROM backtest_policy_eval
WHERE eval_run_id = {run_id:String}
GROUP BY policy_name ORDER BY policy_name;
