#!/usr/bin/env python3
"""Reproducible ClickHouse Cloud (:443) ingestion for ERCOT 8-zone EIA-930 archives.

Writes ONLY to `ercot_observation_revisions` under explicit dev/archive source tags so
the event's preloaded `ercot` table and hidden jury holdout are never modified (Rule 4).

Usage:
  python3 scripts/ingest_eia930_clickhouse.py --load-sample --load-summer-2024
"""

from __future__ import annotations

import argparse
import base64
import csv
import json
import os
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

VALID_ZONES = {"COAS", "EAST", "FWES", "NCEN", "NRTH", "SCEN", "SOUT", "WEST"}
REPO_ROOT = Path(__file__).resolve().parent.parent


def _load_dotenv() -> None:
    env_path = REPO_ROOT / ".env"
    if not env_path.exists():
        return
    for line in env_path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip())


def _ch_request(sql: str, body: str | bytes | None = None) -> str:
    host = os.environ["CLICKHOUSE_HOST"]
    port = os.environ.get("CLICKHOUSE_PORT", "443")
    scheme = "https" if os.environ.get("CLICKHOUSE_SECURE", "true").lower() == "true" else "http"
    user = os.environ.get("CLICKHOUSE_USER", "default")
    pw = os.environ.get("CLICKHOUSE_PASSWORD", "")
    auth = base64.b64encode(f"{user}:{pw}".encode()).decode()

    url = f"{scheme}://{host}:{port}/"
    if body is not None:
        url += "?query=" + urllib.parse.quote(sql)
        data = body if isinstance(body, bytes) else body.encode()
    else:
        data = sql.encode()
    req = urllib.request.Request(url, data=data, method="POST")
    req.add_header("Authorization", f"Basic {auth}")
    with urllib.request.urlopen(req, timeout=45) as resp:
        return resp.read().decode()


def ingest_sample_csv(source_tag: str = "EIA-930-DEV-2020") -> int:
    sample_path = REPO_ROOT / "data" / "sample_ercot.csv"
    _ch_request(
        f"ALTER TABLE ercot_observation_revisions DELETE WHERE source = '{source_tag}' "
        "SETTINGS mutations_sync=1"
    )
    rows: list[str] = []
    with sample_path.open(newline="") as handle:
        for row in csv.DictReader(handle):
            ts = datetime.strptime(row["interval_end_utc"], "%Y-%m-%d %H:%M:%S").replace(
                tzinfo=timezone.utc
            )
            pub = ts + timedelta(hours=1)
            rows.append(
                json.dumps(
                    {
                        "source": source_tag,
                        "zone": row["zone"],
                        "interval_end_utc": ts.strftime("%Y-%m-%d %H:%M:%S.000"),
                        "published_at_utc": pub.strftime("%Y-%m-%d %H:%M:%S.000"),
                        "average_mw": float(row["energy_mwh"]),
                    }
                )
            )
    _ch_request("INSERT INTO ercot_observation_revisions FORMAT JSONEachRow", "\n".join(rows))
    return len(rows)


def ingest_eia930_window(
    start_iso: str,
    end_iso: str,
    source_tag: str = "EIA-930-ARCHIVE-2024",
    api_key: str = "DEMO_KEY",
) -> int:
    offset = 0
    total = 0
    while True:
        url = (
            "https://api.eia.gov/v2/electricity/rto/region-sub-ba-data/data/"
            f"?api_key={urllib.parse.quote(api_key)}&frequency=hourly&data[0]=value"
            f"&facets[parent][]=ERCO&start={start_iso}&end={end_iso}&length=5000&offset={offset}"
        )
        with urllib.request.urlopen(url, timeout=30) as resp:
            payload = json.loads(resp.read().decode())
        data_rows = payload.get("response", {}).get("data", [])
        if not data_rows:
            break
        batch: list[str] = []
        for item in data_rows:
            zone = item.get("subba")
            val_raw = item.get("value")
            period = item.get("period")
            if zone not in VALID_ZONES or val_raw is None or period is None:
                continue
            val = float(val_raw)
            if val < 0:
                continue
            ts = datetime.strptime(period, "%Y-%m-%dT%H").replace(tzinfo=timezone.utc)
            pub = ts + timedelta(hours=1)
            batch.append(
                json.dumps(
                    {
                        "source": source_tag,
                        "zone": zone,
                        "interval_end_utc": ts.strftime("%Y-%m-%d %H:%M:%S.000"),
                        "published_at_utc": pub.strftime("%Y-%m-%d %H:%M:%S.000"),
                        "average_mw": val,
                    }
                )
            )
        if batch:
            _ch_request(
                "INSERT INTO ercot_observation_revisions FORMAT JSONEachRow", "\n".join(batch)
            )
            total += len(batch)
        if len(data_rows) < 5000:
            break
        offset += 5000
    return total


def main() -> None:
    parser = argparse.ArgumentParser(description="Ingest ERCOT 8-zone EIA-930 data into ClickHouse.")
    parser.add_argument("--load-sample", action="store_true", help="Load data/sample_ercot.csv")
    parser.add_argument(
        "--load-summer-2024",
        action="store_true",
        help="Fetch and load Summer 2024 (Jun-Sep) 8-zone EIA-930 archive",
    )
    parser.add_argument("--api-key", default=os.environ.get("EIA_API_KEY", "DEMO_KEY"))
    args = parser.parse_args()

    _load_dotenv()
    if args.load_sample:
        n = ingest_sample_csv()
        print(f"Loaded sample_ercot.csv -> {n} rows")
    if args.load_summer_2024:
        _ch_request(
            "ALTER TABLE ercot_observation_revisions DELETE WHERE source = 'EIA-930-ARCHIVE-2024' "
            "SETTINGS mutations_sync=1"
        )
        total = 0
        for s, e in [
            ("2024-06-01T00", "2024-06-30T23"),
            ("2024-07-01T00", "2024-07-31T23"),
            ("2024-08-01T00", "2024-08-31T23"),
            ("2024-09-01T00", "2024-09-30T23"),
        ]:
            n = ingest_eia930_window(s, e, api_key=args.api_key)
            print(f"Loaded {s}..{e} -> {n} rows")
            total += n
        print(f"Total Summer 2024 rows loaded: {total}")

    print(
        _ch_request(
            "SELECT source, count() AS rows, uniqExact(zone) AS zones, "
            "min(interval_end_utc) AS first_ts, max(interval_end_utc) AS last_ts "
            "FROM ercot_observation_revisions GROUP BY source ORDER BY source FORMAT PrettyCompact"
        )
    )


if __name__ == "__main__":
    main()
