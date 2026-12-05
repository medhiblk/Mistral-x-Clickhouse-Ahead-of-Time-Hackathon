"""ClickHouse client & SQL data-access layer for COUPE LES GPU (Slice 1).

Rule 2 compliance:
- Reads ERCOT history from the preloaded `ercot` table (NEVER supplements from HuggingFace).
- Aggregates the 8 ERCOT zones into `ercot_system_hourly` inside ClickHouse SQL.
- Computes strictly causal monthly `running_max` up to `as_of_timestamp` (zero future leakage).
- Persists every Timestral forecast (`forecasts`) and every agent decision (`agent_outputs`)
  with `run_id` and `langfuse_trace_id`.
"""

from __future__ import annotations

import csv
import json
import os
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from src.contracts import AgentOutputRecord, ForecastPoint

OFFICIAL_4CP_CSV = Path(__file__).resolve().parent.parent / "data" / "ercot_official_4cp.csv"
SCHEMA_SQL_PATH = Path(__file__).resolve().parent.parent / "sql" / "01_schema.sql"


@dataclass(frozen=True)
class Official4CPPeak:
    """Verified ERCOT 15-minute 4CP peak interval from official PUCT/ERCOT filings."""

    year: int
    month: int
    interval_end_ct: datetime
    official_mw: float
    source_doc: str


@dataclass(frozen=True)
class ErcotStateSnapshot:
    """Strictly causal state of the ERCOT system load at `as_of_timestamp`."""

    as_of_timestamp: datetime
    series_id: str
    zones_present: int
    latest_timestamp: datetime
    latest_system_mw: float
    monthly_running_max_mw: float
    data_freshness_lag_hours: float
    history_timestamps: tuple[datetime, ...]
    history_values_mw: tuple[float, ...]
    sql_query: str


def load_official_4cp_peaks(csv_path: Path = OFFICIAL_4CP_CSV) -> tuple[Official4CPPeak, ...]:
    """Load verified ERCOT 4CP 15-minute peak intervals from local CSV."""
    peaks: list[Official4CPPeak] = []
    with csv_path.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            peaks.append(
                Official4CPPeak(
                    year=int(row["year"]),
                    month=int(row["month"]),
                    interval_end_ct=datetime.strptime(row["interval_end_ct"], "%Y-%m-%d %H:%M:%S"),
                    official_mw=float(row["official_mw"]),
                    source_doc=row["source_doc"],
                )
            )
    return tuple(peaks)


class ClickHouseERCOTClient:
    """Thin, transparent ClickHouse client for ERCOT SQL aggregations and persistence."""

    def __init__(
        self,
        host: str | None = None,
        port: int | None = None,
        username: str | None = None,
        password: str | None = None,
        database: str | None = None,
        secure: bool | None = None,
        ercot_table: str = "ercot",
        timestamp_col: str = "timestamp",
        value_col: str = "target",
        series_col: str = "id",
    ) -> None:
        self.host = host or os.getenv("CLICKHOUSE_HOST", "localhost")
        self.port = port or int(os.getenv("CLICKHOUSE_PORT", "8123"))
        self.username = username or os.getenv("CLICKHOUSE_USER", "default")
        self.password = password if password is not None else os.getenv("CLICKHOUSE_PASSWORD", "")
        self.database = database or os.getenv("CLICKHOUSE_DATABASE", "default")
        if secure is None:
            self.secure = os.getenv("CLICKHOUSE_SECURE", "false").lower() in {"1", "true", "yes"}
        else:
            self.secure = secure
        self.ercot_table = ercot_table
        self.timestamp_col = timestamp_col
        self.value_col = value_col
        self.series_col = series_col
        self._client: Any = None

    def connect(self) -> Any:
        if self._client is None:
            import clickhouse_connect  # type: ignore[import-not-found]

            self._client = clickhouse_connect.get_client(
                host=self.host,
                port=self.port,
                username=self.username,
                password=self.password,
                database=self.database,
                secure=self.secure,
            )
        return self._client

    def inspect_ercot_table(self) -> dict[str, Any]:
        """Inspect preloaded `ercot` schema, row count, and exact timestamp bounds."""
        client = self.connect()
        cols = client.query(f"DESCRIBE TABLE {self.ercot_table}").result_rows
        col_names = [row[0] for row in cols]

        # Auto-detect common Chronos column names on the shared cluster
        ts_col = next((c for c in ("timestamp", "ds", "ts", "time") if c in col_names), col_names[0])
        val_col = next((c for c in ("target", "value", "load", "mw", "y") if c in col_names), col_names[-1])
        id_col = next((c for c in ("id", "item_id", "series_id", "zone") if c in col_names), col_names[0])

        self.timestamp_col = ts_col
        self.value_col = val_col
        self.series_col = id_col

        stats = client.query(
            f"SELECT count(), uniqExact({id_col}), min({ts_col}), max({ts_col}) FROM {self.ercot_table}"
        ).result_rows[0]
        return {
            "table": self.ercot_table,
            "columns": col_names,
            "detected": {"id": id_col, "timestamp": ts_col, "value": val_col},
            "row_count": int(stats[0]),
            "series_count": int(stats[1]),
            "min_timestamp": str(stats[2]),
            "max_timestamp": str(stats[3]),
        }

    def apply_schema(self, sql_path: Path = SCHEMA_SQL_PATH) -> None:
        """Apply DDL statements from `sql/01_schema.sql`."""
        client = self.connect()
        raw_sql = sql_path.read_text(encoding="utf-8")
        # Substitute detected columns in the `ercot_system_hourly` view if non-default
        raw_sql = raw_sql.replace("FROM ercot", f"FROM {self.ercot_table}")
        if self.timestamp_col != "timestamp":
            raw_sql = raw_sql.replace("SELECT\n    timestamp,", f"SELECT\n    {self.timestamp_col} AS timestamp,")
            raw_sql = raw_sql.replace("GROUP BY timestamp", f"GROUP BY {self.timestamp_col}")
        if self.value_col != "target":
            raw_sql = raw_sql.replace("sum(target)", f"sum({self.value_col})")

        for statement in raw_sql.split(";"):
            cleaned = "\n".join(
                line for line in statement.splitlines() if not line.strip().startswith("--")
            ).strip()
            if cleaned:
                client.command(cleaned)

    def load_official_4cp(self, csv_path: Path = OFFICIAL_4CP_CSV) -> int:
        """Populate `ercot_official_4cp` table idempotently from verified CSV."""
        client = self.connect()
        peaks = load_official_4cp_peaks(csv_path)
        client.command("TRUNCATE TABLE IF EXISTS ercot_official_4cp")
        rows = [
            [p.year, p.month, p.interval_end_ct, p.official_mw, p.source_doc]
            for p in peaks
        ]
        client.insert(
            "ercot_official_4cp",
            rows,
            column_names=["year", "month", "interval_end_ct", "official_mw", "source_doc"],
        )
        return len(rows)

    def query_ercot_state(
        self,
        as_of_timestamp: datetime,
        history_hours: int = 720,
        series_id: str = "ERCOT_SYSTEM",
    ) -> ErcotStateSnapshot:
        """Query strictly causal ERCOT history and monthly running max up to `as_of_timestamp`."""
        client = self.connect()
        as_of_str = as_of_timestamp.strftime("%Y-%m-%d %H:%M:%S")
        month_start_str = as_of_timestamp.replace(day=1, hour=0, minute=0, second=0, microsecond=0).strftime(
            "%Y-%m-%d %H:%M:%S"
        )
        history_start_str = (as_of_timestamp - timedelta(hours=history_hours)).strftime("%Y-%m-%d %H:%M:%S")

        if series_id == "ERCOT_SYSTEM":
            sql_history = f"""
            SELECT
                {self.timestamp_col} AS ts,
                sum({self.value_col}) AS system_mw,
                count() AS zones_present
            FROM {self.ercot_table}
            WHERE {self.timestamp_col} > toDateTime('{history_start_str}')
              AND {self.timestamp_col} <= toDateTime('{as_of_str}')
            GROUP BY ts
            ORDER BY ts ASC
            """.strip()

            sql_running_max = f"""
            SELECT max(system_mw)
            FROM (
                SELECT {self.timestamp_col} AS ts, sum({self.value_col}) AS system_mw
                FROM {self.ercot_table}
                WHERE {self.timestamp_col} >= toDateTime('{month_start_str}')
                  AND {self.timestamp_col} <= toDateTime('{as_of_str}')
                GROUP BY ts
                HAVING count() = 8
            )
            """.strip()
        else:
            sql_history = f"""
            SELECT
                {self.timestamp_col} AS ts,
                {self.value_col} AS system_mw,
                1 AS zones_present
            FROM {self.ercot_table}
            WHERE {self.series_col} = '{series_id}'
              AND {self.timestamp_col} > toDateTime('{history_start_str}')
              AND {self.timestamp_col} <= toDateTime('{as_of_str}')
            ORDER BY ts ASC
            """.strip()

            sql_running_max = f"""
            SELECT max({self.value_col})
            FROM {self.ercot_table}
            WHERE {self.series_col} = '{series_id}'
              AND {self.timestamp_col} >= toDateTime('{month_start_str}')
              AND {self.timestamp_col} <= toDateTime('{as_of_str}')
            """.strip()

        rows = client.query(sql_history).result_rows
        if not rows:
            raise ValueError(f"No ERCOT rows found for series={series_id} up to {as_of_str}")

        timestamps = tuple(r[0] if isinstance(r[0], datetime) else datetime.fromisoformat(str(r[0])) for r in rows)
        values = tuple(float(r[1]) for r in rows)
        latest_zones = int(rows[-1][2])
        latest_ts = timestamps[-1]
        lag_hours = max(0.0, (as_of_timestamp - latest_ts).total_seconds() / 3600.0)

        rm_rows = client.query(sql_running_max).result_rows
        raw_running_max = float(rm_rows[0][0]) if rm_rows and rm_rows[0][0] is not None else max(values[-24:])
        # Strictly causal prior-years monthly-peak floor (year < current_year, zero leakage)
        prior_floor = 0.0
        if series_id == "ERCOT_SYSTEM":
            pf_rows = client.query(
                f"""
                SELECT quantileExact(0.50)(monthly_max_mw)
                FROM (
                    SELECT toYear({self.timestamp_col}) AS y, max(system_mw) AS monthly_max_mw
                    FROM (
                        SELECT {self.timestamp_col}, sum({self.value_col}) AS system_mw
                        FROM {self.ercot_table}
                        WHERE toMonth({self.timestamp_col}) = {int(as_of_timestamp.month)}
                          AND toYear({self.timestamp_col}) >= {int(as_of_timestamp.year - 5)}
                          AND toYear({self.timestamp_col}) < {int(as_of_timestamp.year)}
                        GROUP BY {self.timestamp_col}
                        HAVING count() = 8
                    )
                    GROUP BY y
                )
                """
            ).result_rows
            if pf_rows and pf_rows[0][0] is not None:
                prior_floor = float(pf_rows[0][0])
        running_max = max(raw_running_max, prior_floor)

        return ErcotStateSnapshot(
            as_of_timestamp=as_of_timestamp,
            series_id=series_id,
            zones_present=latest_zones if series_id == "ERCOT_SYSTEM" else 8,
            latest_timestamp=latest_ts,
            latest_system_mw=values[-1],
            monthly_running_max_mw=running_max,
            data_freshness_lag_hours=lag_hours,
            history_timestamps=timestamps,
            history_values_mw=values,
            sql_query=sql_history,
        )

    def insert_forecasts(self, points: list[ForecastPoint] | tuple[ForecastPoint, ...]) -> int:
        """Persist every Timestral forecast row into ClickHouse `forecasts`."""
        if not points:
            return 0
        client = self.connect()
        cols = [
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
        rows = [[p.to_clickhouse_row()[c] for c in cols] for p in points]
        client.insert("forecasts", rows, column_names=cols)
        return len(rows)

    def insert_agent_output(self, record: AgentOutputRecord) -> None:
        """Persist an agent step / Critic VETO / HITL decision into ClickHouse `agent_outputs`."""
        client = self.connect()
        cols = [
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
            record.proposed_mw,
            record.safe_mw,
            _as_utc(record.window_start),
            _as_utc(record.window_end),
            record.p_exceed_max,
            record.cost_threshold,
            record.critic_verdict,
            1 if record.constraints_pass else 0,
            record.human_decision,
            record.cost_usd,
            record.latency_ms,
            json.dumps(record.payload, default=str),
        ]
        client.insert("agent_outputs", [row], column_names=cols)


class InMemoryERCOTStore:
    """Deterministic in-memory ClickHouse mirror for offline tests and dry-run demos."""

    def __init__(self, series_by_ts: dict[datetime, float] | None = None) -> None:
        self.series_by_ts: dict[datetime, float] = series_by_ts or self._default_summer_curve()
        self.forecasts: list[ForecastPoint] = []
        self.agent_outputs: list[AgentOutputRecord] = []

    @staticmethod
    def _default_summer_curve() -> dict[datetime, float]:
        """Deterministic Texas summer diurnal load curve (for dry-run unit tests ONLY)."""
        import math

        base = datetime(2020, 8, 1, 0, 0)
        data: dict[datetime, float] = {}
        for h in range(24 * 16):
            ts = base + timedelta(hours=h)
            hour = ts.hour
            # Realistic Texas August diurnal curve: ~50 GW overnight, ~71-74.5 GW at 16:00-17:00
            diurnal = 60_500.0 + 11_200.0 * math.sin((hour - 9.5) * math.pi / 12.0)
            heatwave = 1_900.0 if ts.day in {12, 13} else (800.0 if ts.day == 11 else 0.0)
            data[ts] = round(diurnal + heatwave, 1)
        return data

    def query_ercot_state(
        self,
        as_of_timestamp: datetime,
        history_hours: int = 720,
        series_id: str = "ERCOT_SYSTEM",
    ) -> ErcotStateSnapshot:
        month_start = as_of_timestamp.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        hist_start = as_of_timestamp - timedelta(hours=history_hours)
        items = sorted(
            (ts, val)
            for ts, val in self.series_by_ts.items()
            if hist_start < ts <= as_of_timestamp
        )
        if not items:
            raise ValueError(f"No in-memory ERCOT rows up to {as_of_timestamp}")

        month_vals = [val for ts, val in self.series_by_ts.items() if month_start <= ts <= as_of_timestamp]
        latest_ts, latest_val = items[-1]
        lag_hours = max(0.0, (as_of_timestamp - latest_ts).total_seconds() / 3600.0)
        sql_preview = (
            f"SELECT timestamp, sum(target) AS system_mw, count() AS zones_present "
            f"FROM ercot WHERE timestamp <= toDateTime('{as_of_timestamp:%Y-%m-%d %H:%M:%S}') "
            f"GROUP BY timestamp ORDER BY timestamp ASC"
        )
        return ErcotStateSnapshot(
            as_of_timestamp=as_of_timestamp,
            series_id=series_id,
            zones_present=8,
            latest_timestamp=latest_ts,
            latest_system_mw=latest_val,
            monthly_running_max_mw=max(month_vals) if month_vals else max(v for _, v in items),
            data_freshness_lag_hours=lag_hours,
            history_timestamps=tuple(ts for ts, _ in items),
            history_values_mw=tuple(v for _, v in items),
            sql_query=sql_preview,
        )

    def insert_forecasts(self, points: list[ForecastPoint] | tuple[ForecastPoint, ...]) -> int:
        self.forecasts.extend(points)
        return len(points)

    def insert_agent_output(self, record: AgentOutputRecord) -> None:
        self.agent_outputs.append(record)
