"""ClickHouse Cloud & Shared Cluster I/O helpers for Track 3 (ERCOT 4CP).

Rule 2 compliance: every forecast (with timestamp, model_size='209m', 21 quantiles)
and every agent/critic/HITL decision lands in ClickHouse with run_id + langfuse_trace_id.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import clickhouse_connect
from clickhouse_connect.driver.client import Client

from src.contracts import AgentOutputRecord, ForecastPoint

# Official ERCOT 4CP 15-minute peak intervals (2018-2021, Central Time).
# Sources: ERCOT 4CP Archives (https://www.ercot.com/mktinfo/data_agg/4cp) & PUCT 4CP filings.
# Proxy note: preloaded `ercot` dataset is hourly; a curtailment window covers an official
# 4CP peak when the window strictly encloses `interval_end_ct`.
OFFICIAL_ERCOT_4CP_2018_2021: tuple[tuple[int, int, datetime, float, str], ...] = (
    # 2018 (stored as UTC-tagged CT wall-clock to align 1:1 with `ercot` Hour-Ending CT timestamps)
    (2018, 6, datetime(2018, 6, 27, 17, 0, tzinfo=UTC), 69_255.0, "ERCOT 2018 4CP Archive"),
    (2018, 7, datetime(2018, 7, 19, 17, 0, tzinfo=UTC), 73_539.0, "ERCOT 2018 4CP Archive"),
    (2018, 8, datetime(2018, 8, 23, 16, 45, tzinfo=UTC), 69_990.0, "ERCOT 2018 4CP Archive"),
    (2018, 9, datetime(2018, 9, 19, 16, 30, tzinfo=UTC), 64_693.0, "ERCOT 2018 4CP Archive"),
    # 2019
    (2019, 6, datetime(2019, 6, 19, 17, 0, tzinfo=UTC), 68_155.0, "ERCOT 2019 4CP Archive"),
    (2019, 7, datetime(2019, 7, 30, 16, 0, tzinfo=UTC), 70_899.0, "ERCOT 2019 4CP Archive"),
    (2019, 8, datetime(2019, 8, 12, 17, 0, tzinfo=UTC), 74_616.0, "ERCOT 2019 4CP Archive"),
    (2019, 9, datetime(2019, 9, 6, 17, 0, tzinfo=UTC), 68_886.0, "ERCOT 2019 4CP Archive"),
    # 2020 (note: Sep 1, 2020 peaked early at 14:30 CT — key honest-miss stress test!)
    (2020, 6, datetime(2020, 6, 8, 18, 0, tzinfo=UTC), 67_839.0, "PUCT Revised 2020 4CP Report"),
    (2020, 7, datetime(2020, 7, 13, 16, 45, tzinfo=UTC), 74_028.0, "PUCT Revised 2020 4CP Report"),
    (2020, 8, datetime(2020, 8, 13, 16, 45, tzinfo=UTC), 74_235.0, "PUCT Revised 2020 4CP Report"),
    (2020, 9, datetime(2020, 9, 1, 14, 30, tzinfo=UTC), 64_829.0, "PUCT Revised 2020 4CP Report p.11"),
    # 2021
    (2021, 6, datetime(2021, 6, 23, 17, 0, tzinfo=UTC), 70_255.0, "ERCOT 2021 4CP Archive"),
    (2021, 7, datetime(2021, 7, 26, 17, 0, tzinfo=UTC), 73_022.0, "ERCOT 2021 4CP Archive"),
    (2021, 8, datetime(2021, 8, 24, 17, 0, tzinfo=UTC), 73_626.0, "ERCOT 2021 4CP Archive"),
    (2021, 9, datetime(2021, 9, 1, 17, 0, tzinfo=UTC), 72_324.0, "ERCOT 2021 4CP Archive"),
)

# Standalone MergeTree DDL (mirrors sql/01_schema.sql; safe to run before `ercot` exists)
WRITE_TABLE_DDLS: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS ercot_official_4cp (
        year            UInt16,
        month           UInt8,
        interval_end_ct DateTime,
        official_mw     Float64,
        source_doc      String
    ) ENGINE = MergeTree()
    ORDER BY (year, month)
    """,
    """
    CREATE TABLE IF NOT EXISTS forecasts (
        run_id              String,
        langfuse_trace_id   String,
        forecast_created_at DateTime64(3) DEFAULT now64(3),
        model_name          LowCardinality(String),
        model_size          LowCardinality(String),
        series_id           LowCardinality(String),
        forecast_origin     DateTime,
        target_timestamp    DateTime,
        horizon_step        UInt16,
        q01                 Float64,
        q05                 Float64,
        q10                 Float64,
        q50                 Float64,
        q90                 Float64,
        q95                 Float64,
        q99                 Float64,
        quantiles_21        Array(Float64),
        anomaly_score       Nullable(Float64)
    ) ENGINE = MergeTree()
    ORDER BY (series_id, forecast_origin, target_timestamp, run_id)
    """,
    """
    CREATE TABLE IF NOT EXISTS agent_outputs (
        run_id            String,
        langfuse_trace_id String,
        created_at        DateTime64(3) DEFAULT now64(3),
        agent_role        LowCardinality(String),
        model_name        LowCardinality(String),
        as_of_timestamp   DateTime,
        series_id         LowCardinality(String),
        proposed_mw       Float64,
        safe_mw           Float64,
        window_start      DateTime,
        window_end        DateTime,
        p_exceed_max      Float64,
        cost_threshold    Float64,
        critic_verdict    LowCardinality(String),
        constraints_pass  UInt8,
        human_decision    LowCardinality(String),
        cost_usd          Float64,
        latency_ms        Float64,
        payload_json      String
    ) ENGINE = MergeTree()
    ORDER BY (created_at, run_id, agent_role)
    """,
    """
    CREATE TABLE IF NOT EXISTS backtest_policy_eval (
        eval_run_id        String,
        created_at         DateTime64(3) DEFAULT now64(3),
        policy_name        LowCardinality(String),
        year               UInt16,
        month              UInt8,
        official_4cp_hit   UInt8,
        curtailed_hours    UInt16,
        false_alert_hours  UInt16,
        gross_saved_usd    Float64,
        curtail_cost_usd   Float64,
        net_value_usd      Float64,
        pinball_q50        Float64,
        pinball_q90        Float64,
        coverage_q10_q90   Float64
    ) ENGINE = MergeTree()
    ORDER BY (eval_run_id, policy_name, year, month)
    """,
)


@dataclass(frozen=True)
class ClickHouseConnConfig:
    host: str
    port: int
    username: str
    password: str
    database: str
    secure: bool


def _parse_bool(value: str | None, default: bool = False) -> bool:
    if value is None or value == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def load_write_config() -> ClickHouseConnConfig:
    host = os.environ.get("CLICKHOUSE_HOST", "").strip()
    if not host:
        raise ValueError("CLICKHOUSE_HOST is not set in environment or .env")
    port = int(os.environ.get("CLICKHOUSE_PORT", "8443"))
    secure = _parse_bool(os.environ.get("CLICKHOUSE_SECURE"), default=(port == 8443))
    return ClickHouseConnConfig(
        host=host,
        port=port,
        username=os.environ.get("CLICKHOUSE_USER", "default").strip(),
        password=os.environ.get("CLICKHOUSE_PASSWORD", ""),
        database=os.environ.get("CLICKHOUSE_DATABASE", "default").strip(),
        secure=secure,
    )


def load_shared_config() -> ClickHouseConnConfig | None:
    host = os.environ.get("CLICKHOUSE_SHARED_HOST", "").strip()
    if not host:
        return None
    port = int(os.environ.get("CLICKHOUSE_SHARED_PORT", "8443"))
    secure = _parse_bool(os.environ.get("CLICKHOUSE_SHARED_SECURE"), default=(port == 8443))
    return ClickHouseConnConfig(
        host=host,
        port=port,
        username=os.environ.get("CLICKHOUSE_SHARED_USER", "default").strip(),
        password=os.environ.get("CLICKHOUSE_SHARED_PASSWORD", ""),
        database=os.environ.get("CLICKHOUSE_SHARED_DATABASE", "default").strip(),
        secure=secure,
    )


def connect_clickhouse(cfg: ClickHouseConnConfig, timeout_s: int = 15) -> Client:
    """Connect to ClickHouse Cloud; auto-fallback 8443 -> 443 when venue Wi-Fi blocks 8443."""
    try:
        return clickhouse_connect.get_client(
            host=cfg.host,
            port=cfg.port,
            username=cfg.username,
            password=cfg.password,
            database=cfg.database,
            secure=cfg.secure,
            connect_timeout=min(timeout_s, 8),
            send_receive_timeout=max(30, timeout_s),
        )
    except Exception:  # noqa: BLE001 - retry on standard HTTPS port 443 for ClickHouse Cloud
        if cfg.secure and cfg.port == 8443:
            return clickhouse_connect.get_client(
                host=cfg.host,
                port=443,
                username=cfg.username,
                password=cfg.password,
                database=cfg.database,
                secure=True,
                connect_timeout=timeout_s,
                send_receive_timeout=max(30, timeout_s),
            )
        raise


def get_write_client(timeout_s: int = 15) -> Client:
    return connect_clickhouse(load_write_config(), timeout_s=timeout_s)


def get_shared_client(timeout_s: int = 15) -> Client:
    shared_cfg = load_shared_config()
    if shared_cfg is not None:
        return connect_clickhouse(shared_cfg, timeout_s=timeout_s)
    return get_write_client(timeout_s=timeout_s)


def init_write_schema(client: Client) -> dict[str, Any]:
    """Create the 4 writable MergeTree tables idempotently and verify row counts."""
    for ddl in WRITE_TABLE_DDLS:
        client.command(ddl)

    tables = [row[0] for row in client.query("SHOW TABLES").result_rows]
    # Also create `ercot_system_hourly` view if `ercot` table already exists on this instance
    view_created = False
    if "ercot" in tables:
        cols = {
            row[0]: row[1]
            for row in client.query("DESCRIBE TABLE ercot").result_rows
        }
        ts_col = "timestamp" if "timestamp" in cols else next(
            (c for c in cols if "time" in c.lower() or "date" in c.lower()), None
        )
        val_col = "target" if "target" in cols else next(
            (c for c in cols if c.lower() in {"value", "load", "mw", "y"}), None
        )
        if ts_col and val_col:
            client.command(
                f"""
                CREATE VIEW IF NOT EXISTS ercot_system_hourly AS
                SELECT
                    {ts_col} AS timestamp,
                    sum({val_col}) AS system_mw,
                    count() AS zones_present
                FROM ercot
                GROUP BY {ts_col}
                HAVING zones_present = 8
                ORDER BY {ts_col}
                """
            )
            view_created = True
            tables = [row[0] for row in client.query("SHOW TABLES").result_rows]

    return {"tables": tables, "ercot_system_hourly_created": view_created}


def seed_official_4cp(client: Client, force_reseed: bool = False) -> int:
    """Idempotently seed 2018-2021 + verified 2024 PUCT Docket 55999 ERCOT 4CP peaks (CT wall-clock)."""
    rows_to_seed = list(OFFICIAL_ERCOT_4CP_2018_2021) + [
        (2024, 6, datetime(2024, 6, 30, 17, 45, tzinfo=UTC), 79_749.85, "PUCT Docket 55999 item 84 (verified)"),
        (2024, 7, datetime(2024, 7, 1, 17, 0, tzinfo=UTC), 81_184.39, "PUCT Docket 55999 item 84 (verified)"),
        (2024, 8, datetime(2024, 8, 20, 17, 0, tzinfo=UTC), 85_357.56, "PUCT Docket 55999 item 84 (verified)"),
        (2024, 9, datetime(2024, 9, 20, 16, 0, tzinfo=UTC), 77_878.82, "PUCT Docket 55999 item 84 (verified)"),
    ]
    existing = client.query("SELECT count() FROM ercot_official_4cp").result_rows[0][0]
    if not force_reseed and existing >= len(rows_to_seed):
        chk = client.query(
            "SELECT toHour(interval_end_ct) FROM ercot_official_4cp WHERE year = 2020 AND month = 9 LIMIT 1"
        ).result_rows
        if chk and int(chk[0][0]) == 14:
            return int(existing)

    client.command("TRUNCATE TABLE IF EXISTS ercot_official_4cp")
    client.insert(
        "ercot_official_4cp",
        data=[list(row) for row in rows_to_seed],
        column_names=["year", "month", "interval_end_ct", "official_mw", "source_doc"],
    )
    return len(rows_to_seed)


def query_prior_month_max_floor(
    client: Client,
    year: int,
    month: int,
    lookback_years: int = 5,
    quantile_level: float = 0.25,
) -> float:
    """Strictly causal prior-years monthly-peak floor computed in ClickHouse SQL.

    Uses ONLY years strictly `< year` (zero future leakage) to prevent wasting curtailment
    budget on trivial early-month provisional records (e.g., June 2 at 56 GW).
    """
    start_year = year - lookback_years
    rows = client.query(
        f"""
        SELECT quantileExact({quantile_level})(monthly_max_mw)
        FROM (
            SELECT toYear(timestamp) AS y, max(system_mw) AS monthly_max_mw
            FROM ercot_system_hourly
            WHERE toMonth(timestamp) = {int(month)}
              AND toYear(timestamp) >= {int(start_year)}
              AND toYear(timestamp) < {int(year)}
            GROUP BY y
        )
        """
    ).result_rows
    if rows and rows[0][0] is not None:
        return float(rows[0][0])
    return 0.0


def query_causal_ercot_window(
    client: Client,
    as_of_timestamp: datetime,
    history_hours: int = 720,
) -> dict[str, Any]:
    """Fetch strictly causal ERCOT 8-zone system history + running max + prior-year floor."""
    as_of_naive = as_of_timestamp.replace(tzinfo=None)
    as_of_str = as_of_naive.strftime("%Y-%m-%d %H:%M:%S")
    start_str = (as_of_naive - timedelta(hours=history_hours)).strftime("%Y-%m-%d %H:%M:%S")
    month_start_str = as_of_naive.replace(day=1, hour=0, minute=0, second=0, microsecond=0).strftime(
        "%Y-%m-%d %H:%M:%S"
    )

    sql_history = f"""
    SELECT timestamp, system_mw, zones_present
    FROM ercot_system_hourly
    WHERE timestamp > toDateTime('{start_str}')
      AND timestamp <= toDateTime('{as_of_str}')
    ORDER BY timestamp ASC
    """.strip()

    rows = client.query(sql_history).result_rows
    if not rows:
        raise ValueError(f"No rows in ercot_system_hourly up to {as_of_str}")

    timestamps = [r[0].replace(tzinfo=None) if isinstance(r[0], datetime) else datetime.fromisoformat(str(r[0])) for r in rows]
    values = [float(r[1]) for r in rows]
    zones_present = int(rows[-1][2])

    rm_rows = client.query(
        f"""
        SELECT max(system_mw)
        FROM ercot_system_hourly
        WHERE timestamp >= toDateTime('{month_start_str}')
          AND timestamp <= toDateTime('{as_of_str}')
        """
    ).result_rows
    raw_running_max = float(rm_rows[0][0]) if rm_rows and rm_rows[0][0] is not None else max(values[-24:])
    prior_floor = query_prior_month_max_floor(client, year=as_of_naive.year, month=as_of_naive.month)
    effective_threshold = max(raw_running_max, prior_floor)

    return {
        "as_of_timestamp": as_of_naive,
        "timestamps": timestamps,
        "values_mw": values,
        "zones_present": zones_present,
        "latest_timestamp": timestamps[-1],
        "latest_system_mw": values[-1],
        "raw_running_max_mw": raw_running_max,
        "prior_years_floor_mw": prior_floor,
        "effective_threshold_mw": effective_threshold,
        "lag_hours": max(0.0, (as_of_naive - timestamps[-1]).total_seconds() / 3600.0),
        "sql_query": sql_history,
    }


def insert_forecasts(client: Client, points: list[ForecastPoint]) -> int:
    """Persist Timestral-209M ForecastPoints into ClickHouse `forecasts`."""
    if not points:
        return 0
    columns = [
        "run_id",
        "langfuse_trace_id",
        "model_name",
        "model_size",
        "series_id",
        "forecast_origin",
        "target_timestamp",
        "horizon_step",
        "q01",
        "q05",
        "q10",
        "q50",
        "q90",
        "q95",
        "q99",
        "quantiles_21",
        "anomaly_score",
    ]
    rows = [[p.to_clickhouse_row()[col] for col in columns] for p in points]
    client.insert("forecasts", data=rows, column_names=columns)
    return len(rows)


def insert_agent_output(client: Client, record: AgentOutputRecord) -> None:
    """Persist one agent / critic / HITL step into ClickHouse `agent_outputs`."""
    columns = [
        "run_id",
        "langfuse_trace_id",
        "agent_role",
        "model_name",
        "as_of_timestamp",
        "series_id",
        "proposed_mw",
        "safe_mw",
        "window_start",
        "window_end",
        "p_exceed_max",
        "cost_threshold",
        "critic_verdict",
        "constraints_pass",
        "human_decision",
        "cost_usd",
        "latency_ms",
        "payload_json",
    ]
    def _as_utc(dt: datetime) -> datetime:
        return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt

    row = [
        record.run_id,
        record.langfuse_trace_id,
        record.agent_role,
        record.model_name,
        _as_utc(record.as_of_timestamp),
        record.series_id,
        float(record.proposed_mw),
        float(record.safe_mw),
        _as_utc(record.window_start),
        _as_utc(record.window_end),
        float(record.p_exceed_max),
        float(record.cost_threshold),
        record.critic_verdict,
        1 if record.constraints_pass else 0,
        record.human_decision,
        float(record.cost_usd),
        float(record.latency_ms),
        json.dumps(record.payload, default=str),
    ]
    client.insert("agent_outputs", data=[row], column_names=columns)


def inspect_cluster(client: Client) -> dict[str, Any]:
    """Inspect server version, tables, forecast UDFs, and ERCOT coverage if present."""
    version = client.query("SELECT version()").result_rows[0][0]
    tables = [row[0] for row in client.query("SHOW TABLES").result_rows]
    udfs = [
        row[0]
        for row in client.query(
            "SELECT name FROM system.functions WHERE name ILIKE '%forecast%' OR name ILIKE '%timestral%' OR name ILIKE '%anomal%'"
        ).result_rows
    ]
    info: dict[str, Any] = {
        "version": version,
        "tables": tables,
        "forecast_functions": udfs,
        "ercot_summary": None,
        "has_weatherbench": "weatherbench_hourly" in tables,
    }
    if "ercot" in tables:
        schema = [
            {"name": row[0], "type": row[1]}
            for row in client.query("DESCRIBE TABLE ercot").result_rows
        ]
        ts_col = next(
            (c["name"] for c in schema if "time" in c["name"].lower() or "date" in c["name"].lower()),
            None,
        )
        summary: dict[str, Any] = {"schema": schema}
        if ts_col:
            row = client.query(
                f"SELECT count(), min({ts_col}), max({ts_col}) FROM ercot"
            ).result_rows[0]
            summary.update(
                {"row_count": int(row[0]), "min_ts": str(row[1]), "max_ts": str(row[2])}
            )
        info["ercot_summary"] = summary
    return info
