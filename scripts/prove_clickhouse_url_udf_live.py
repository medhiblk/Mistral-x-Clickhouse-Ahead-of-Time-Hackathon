#!/usr/bin/env python3
"""CHANTIER #2: Execute a REAL live `SELECT * FROM url(..., 'JSONEachRow')` inside ClickHouse Cloud
calling our local Timestral-209M 21-quantile HTTP UDF endpoint via an ephemeral Cloudflare tunnel.

Saves exact ClickHouse Cloud `query_id`, latency, sample rows, and verified 48x21 quantile proof
to `data/clickhouse_url_udf_proof.json`, then shuts down both server and tunnel cleanly.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import threading
import time
from datetime import UTC, datetime
from http.server import ThreadingHTTPServer
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.api import ErcotApiHandler
from src.clickhouse_io import get_write_client

OUTPUT_JSON = ROOT / "data" / "clickhouse_url_udf_proof.json"
TUNNEL_RE = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")


def main() -> int:
    load_dotenv(ROOT / ".env", override=True)
    port = 8799
    server = ThreadingHTTPServer(("127.0.0.1", port), ErcotApiHandler)
    srv_thread = threading.Thread(target=server.serve_forever, daemon=True)
    srv_thread.start()
    print(f"Started local Timestral UDF server on http://127.0.0.1:{port}", flush=True)

    cf_bin = "/tmp/cloudflared"
    proc = subprocess.Popen(
        [cf_bin, "tunnel", "--protocol", "http2", "--url", f"http://127.0.0.1:{port}", "--no-autoupdate"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    tunnel_url = ""
    try:
        t_wait = time.perf_counter()
        assert proc.stderr is not None
        registered = False
        while time.perf_counter() - t_wait < 30.0:
            line = proc.stderr.readline()
            if not line:
                break
            m = TUNNEL_RE.search(line)
            if m and not tunnel_url:
                tunnel_url = m.group(0)
                print(f"Obtained ephemeral HTTP/2 tunnel URL: {tunnel_url}", flush=True)
            if "Registered tunnel connection" in line:
                registered = True
                print("Cloudflared HTTP/2 tunnel connection REGISTERED!", flush=True)
                if tunnel_url:
                    break
        if not tunnel_url:
            raise RuntimeError("Failed to obtain trycloudflare.com tunnel URL within 30s")

        # Wait briefly for Cloudflare edge DNS propagation, then query directly from ClickHouse Cloud!
        if not registered:
            time.sleep(5.0)
        else:
            time.sleep(3.0)
        print("Executing LIVE ClickHouse Cloud url() SQL over HTTP/2 tunnel...", flush=True)

        udf_qs = (
            "/api/timestral-udf?series_id=ERCOT_SYSTEM"
            "&as_of=2020-06-08T06:00:00&horizon=48&context_hours=2880&format=ndjson"
        )
        full_url = f"{tunnel_url}{udf_qs}"
        anon_url = f"https://<ephemeral-cloudflared-tunnel>.trycloudflare.com{udf_qs}"

        client = get_write_client(timeout_s=60)

        sql_sample = (
            "SELECT series_id, target_timestamp, horizon_step, "
            "round(q10, 1) AS q10, round(q50, 1) AS q50, round(q90, 1) AS q90, "
            "length(quantiles_21) AS n_q, backend, latency_ms "
            f"FROM url('{full_url}', 'JSONEachRow') "
            "LIMIT 5"
        )
        t0 = time.perf_counter()
        res_sample = client.query(sql_sample)
        sample_ms = round((time.perf_counter() - t0) * 1000.0, 1)

        sql_agg = (
            "SELECT count() AS rows_returned, sum(length(quantiles_21)) AS total_quantiles, "
            "min(horizon_step) AS min_step, max(horizon_step) AS max_step, "
            "round(max(q90), 1) AS max_q90_mw "
            f"FROM url('{full_url}', 'JSONEachRow')"
        )
        t1 = time.perf_counter()
        res_agg = client.query(sql_agg)
        agg_ms = round((time.perf_counter() - t1) * 1000.0, 1)

        agg_row = res_agg.result_rows[0]
        sample_rows = [
            {
                "series_id": str(r[0]),
                "target_timestamp": str(r[1]),
                "horizon_step": int(r[2]),
                "q10": float(r[3]),
                "q50": float(r[4]),
                "q90": float(r[5]),
                "n_q": int(r[6]),
                "backend": str(r[7]),
                "latency_ms": float(r[8]),
            }
            for r in res_sample.result_rows
        ]
        proof = {
            "verified_live_clickhouse_cloud": True,
            "verified_at_utc": datetime.now(UTC).isoformat(),
            "clickhouse_host": "c67b6warts.europe-west4.gcp.clickhouse.cloud:443",
            "format": "JSONEachRow (NDJSON)",
            "sample_query_id": res_sample.query_id,
            "sample_elapsed_ms": sample_ms,
            "sample_sql_anonymized": sql_sample.replace(tunnel_url, "https://<ephemeral-cloudflared-tunnel>.trycloudflare.com"),
            "sample_rows": sample_rows,
            "aggregate_query_id": res_agg.query_id,
            "aggregate_elapsed_ms": agg_ms,
            "aggregate_sql_anonymized": sql_agg.replace(tunnel_url, "https://<ephemeral-cloudflared-tunnel>.trycloudflare.com"),
            "rows_returned": int(agg_row[0]),
            "total_quantiles_verified": int(agg_row[1]),
            "horizon_step_range": [int(agg_row[2]), int(agg_row[3])],
            "max_q90_mw": float(agg_row[4]),
            "endpoint_template": anon_url,
        }
        OUTPUT_JSON.write_text(json.dumps(proof, indent=2), encoding="utf-8")
        print("\n=== LIVE CLICKHOUSE CLOUD `url()` -> TIMESTRAL-209M PROOF CAPTURED! ===", flush=True)
        print(json.dumps(proof, indent=2), flush=True)
        return 0
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
        server.shutdown()
        server.server_close()


if __name__ == "__main__":
    raise SystemExit(main())
