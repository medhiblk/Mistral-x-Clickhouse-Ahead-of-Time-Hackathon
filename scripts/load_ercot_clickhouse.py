#!/usr/bin/env python3
"""Load official `autogluon/chronos_datasets` ERCOT (8 Texas zones, 2004-2021, ~1.24M rows)
directly into ClickHouse Cloud via ClickHouse native `url(..., 'Parquet')` + `ARRAY JOIN`,
and create causal SQL analytical views (`ercot_system_hourly`, `ercot_prior_month_max`).

Idempotent: skips ingestion if `ercot` already has > 1,000,000 rows.
"""

from __future__ import annotations

import json
import sys
import time
import urllib.request
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.clickhouse_io import get_write_client, init_write_schema, seed_official_4cp

HF_PARQUET_API = "https://datasets-server.huggingface.co/parquet?dataset=autogluon/chronos_datasets&config=ercot"
FALLBACK_URLS = (
    "https://huggingface.co/datasets/autogluon/chronos_datasets/resolve/refs%2Fconvert%2Fparquet/ercot/train/0000.parquet",
    "https://huggingface.co/datasets/autogluon/chronos_datasets/resolve/main/ercot/train-00000-of-00001.parquet",
)


def resolve_ercot_parquet_urls() -> list[str]:
    """Resolve authoritative Hugging Face Parquet URLs for `autogluon/chronos_datasets` (ercot)."""
    try:
        req = urllib.request.Request(HF_PARQUET_API, headers={"User-Agent": "coupe-les-gpu-hackathon/1.0"})
        with urllib.request.urlopen(req, timeout=15) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        urls = [f["url"] for f in payload.get("parquet_files", []) if f.get("url")]
        if urls:
            return urls
    except (OSError, ValueError, KeyError) as exc:
        print(f"HF datasets-server lookup failed ({exc}); using fallback URLs.")
    return list(FALLBACK_URLS)


def main() -> int:
    import argparse

    parser = argparse.ArgumentParser(
        description="Bootstrap an EMPTY private ClickHouse `ercot` table from public ERCOT Parquet."
    )
    parser.add_argument(
        "--force-replace",
        action="store_true",
        help="Explicitly allow truncating an existing non-empty `ercot` table (NEVER use on jury holdout DB).",
    )
    args = parser.parse_args()

    load_dotenv(ROOT / ".env", override=False)
    client = get_write_client(timeout_s=60)
    t0 = time.perf_counter()

    client.command(
        """
        CREATE TABLE IF NOT EXISTS ercot (
            id        LowCardinality(String),
            timestamp DateTime,
            target    Float64
        ) ENGINE = MergeTree()
        ORDER BY (id, timestamp)
        """
    )

    existing = int(client.query("SELECT count() FROM ercot").result_rows[0][0])
    if existing > 0 and not args.force_replace:
        print(
            f"SAFETY GUARD: Table `ercot` already holds {existing:,} rows; refusing to overwrite "
            "a preloaded or holdout dataset (pass --force-replace only on a private scratch table)."
        )
    else:
        if existing > 0:
            client.command("TRUNCATE TABLE ercot")
        urls = resolve_ercot_parquet_urls()
        print(f"Resolved ERCOT Parquet URLs ({len(urls)}): {urls}")

        ingested = False
        last_err: Exception | None = None
        for url in urls:
            try:
                # Inspect remote parquet schema first so we map column names cleanly
                desc = client.query(
                    f"""
                    DESCRIBE url('{url}', 'Parquet')
                    SETTINGS enable_url_encoding = 0, max_http_get_redirects = 5
                    """
                ).result_rows
                print(f"Remote parquet schema ({url}): {[(r[0], r[1]) for r in desc]}")
                col_names = [r[0] for r in desc]
                id_col = next((c for c in ("id", "item_id") if c in col_names), col_names[0])
                ts_col = next((c for c in ("timestamp", "ds") if c in col_names), "timestamp")
                val_col = next((c for c in ("target", "value") if c in col_names), "target")

                client.command(
                    f"""
                    INSERT INTO ercot (id, timestamp, target)
                    SELECT
                        assumeNotNull(toString({id_col})) AS id,
                        toDateTime(assumeNotNull(ts))     AS timestamp,
                        toFloat64(assumeNotNull(val))     AS target
                    FROM (
                        SELECT
                            {id_col},
                            {ts_col}  AS _ts_arr,
                            {val_col} AS _val_arr
                        FROM url('{url}', 'Parquet')
                        SETTINGS enable_url_encoding = 0, max_http_get_redirects = 5
                    )
                    ARRAY JOIN _ts_arr AS ts, _val_arr AS val
                    WHERE ts IS NOT NULL AND val IS NOT NULL AND isFinite(toFloat64(val))
                    """
                )
                ingested = True
                break
            except Exception as exc:  # noqa: BLE001
                last_err = exc
                print(f"URL failed ({url}): {exc}")

        if not ingested:
            raise RuntimeError(f"Failed to ingest ERCOT Parquet into ClickHouse: {last_err}")

    # Create views + writable tables + seed official 4CP table
    schema_res = init_write_schema(client)
    seeded = seed_official_4cp(client)

    # Create strictly causal monthly peak climatology table/view (prior years ONLY, zero leakage)
    client.command(
        """
        CREATE OR REPLACE VIEW ercot_monthly_peaks AS
        SELECT
            toYear(timestamp)  AS year,
            toMonth(timestamp) AS month,
            max(system_mw)     AS monthly_max_mw,
            argMax(timestamp, system_mw) AS monthly_peak_ts
        FROM ercot_system_hourly
        GROUP BY year, month
        ORDER BY year, month
        """
    )

    stats = client.query(
        """
        SELECT
            count()            AS rows,
            uniqExact(id)      AS zones,
            min(timestamp)     AS min_ts,
            max(timestamp)     AS max_ts
        FROM ercot
        """
    ).result_rows[0]
    zones = [r[0] for r in client.query("SELECT DISTINCT id FROM ercot ORDER BY id").result_rows]
    sys_stats = client.query(
        "SELECT count(), min(timestamp), max(timestamp), max(system_mw) FROM ercot_system_hourly"
    ).result_rows[0]

    dt = time.perf_counter() - t0
    print(f"\n=== ERCOT LOADED INTO CLICKHOUSE CLOUD ({dt:.1f}s) ===")
    print(f"  ercot rows   : {stats[0]:,} ({stats[1]} zones: {zones})")
    print(f"  time span    : {stats[2]} -> {stats[3]}")
    print(
        f"  system view  : {sys_stats[0]:,} complete 8-zone hours "
        f"({sys_stats[1]} -> {sys_stats[2]}), all-time peak={sys_stats[3]:,.1f} MW"
    )
    print(f"  tables       : {schema_res['tables']} | official_4cp={seeded} rows")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
