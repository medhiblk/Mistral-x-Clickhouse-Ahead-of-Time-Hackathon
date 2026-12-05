#!/usr/bin/env python3
"""End-to-end hackathon stack smoke test & ClickHouse Cloud schema bootstrap.

Verifies all 4 mandatory hackathon pillars WITHOUT printing any secret:
1. ClickHouse Cloud (write instance) + optional `--init-schema` & official 4CP seeding.
2. ClickHouse Shared Cluster (if CLICKHOUSE_SHARED_HOST is set) -> `ercot` inspection.
3. Mistral AI API (`mistral-large-4` / model availability + latency).
4. Langfuse Cloud v5 (`auth_check` + public smoke trace + deterministic score).
5. Timestral-209M local CPU inference (48h, 21 quantiles + latency benchmark).
"""

from __future__ import annotations

import argparse
import os
import sys
import time
import uuid
from datetime import datetime
from pathlib import Path

import numpy as np
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.clickhouse_io import (
    connect_clickhouse,
    init_write_schema,
    inspect_cluster,
    load_shared_config,
    load_write_config,
    seed_official_4cp,
)
from src.langfuse_obs import get_langfuse_client
from src.timestral_engine import forecast_hourly_series


def check_clickhouse_write(init_schema: bool) -> bool:
    print("\n[1/5] ClickHouse Cloud (Write instance)")
    try:
        cfg = load_write_config()
    except ValueError as exc:
        print(f"  SKIP: {exc}")
        return False

    try:
        t0 = time.perf_counter()
        client = connect_clickhouse(cfg)
        ping = client.query("SELECT 1").result_rows[0][0]
        ping_ms = (time.perf_counter() - t0) * 1000.0
        info = inspect_cluster(client)
        print(f"  OK: SELECT 1 -> {ping} ({ping_ms:.0f} ms) | host={cfg.host} | v{info['version']}")
        print(f"  Tables: {info['tables']}")
        print(f"  Forecast/Anomaly SQL functions: {info['forecast_functions']}")

        if init_schema:
            schema_res = init_write_schema(client)
            seeded = seed_official_4cp(client)
            print(f"  BOOTSTRAPPED tables: {schema_res['tables']}")
            print(f"  SEEDED ercot_official_4cp: {seeded} official 2018-2021 summer peaks")
        return True
    except Exception as exc:  # noqa: BLE001
        print(f"  FAIL: {type(exc).__name__}: {exc}")
        return False


def check_clickhouse_shared() -> bool:
    print("\n[2/5] ClickHouse Shared Cluster (Preloaded `ercot`)")
    cfg = load_shared_config()
    if cfg is None:
        print("  PENDING: CLICKHOUSE_SHARED_HOST not set in .env yet (waiting for Discord/mentor creds).")
        return False
    try:
        t0 = time.perf_counter()
        client = connect_clickhouse(cfg)
        info = inspect_cluster(client)
        dt_ms = (time.perf_counter() - t0) * 1000.0
        print(f"  OK: connected to {cfg.host} ({dt_ms:.0f} ms) | v{info['version']}")
        print(f"  Tables ({len(info['tables'])}): {info['tables'][:20]}")
        print(f"  Forecast/Anomaly SQL functions: {info['forecast_functions']}")
        print(f"  Has weatherbench_hourly: {info['has_weatherbench']}")
        if info["ercot_summary"]:
            print(f"  ERCOT summary: {info['ercot_summary']}")
        else:
            print("  WARN: `ercot` table not found in default database (try SHOW DATABASES).")
        return True
    except Exception as exc:  # noqa: BLE001
        print(f"  FAIL: {type(exc).__name__}: {exc}")
        return False


def check_mistral() -> bool:
    print("\n[3/5] Mistral AI API")
    api_key = os.environ.get("MISTRAL_API_KEY", "").strip()
    if not api_key:
        print("  SKIP: MISTRAL_API_KEY not found in environment or .env.")
        return False

    from mistralai.client import Mistral

    model = os.environ.get("MISTRAL_ORCHESTRATOR_MODEL", "mistral-large-4").strip()
    client = Mistral(api_key=api_key)
    try:
        t0 = time.perf_counter()
        resp = client.chat.complete(
            model=model,
            messages=[{"role": "user", "content": "Reply with exactly: READY"}],
            max_tokens=16,
            temperature=0.0,
        )
        dt_ms = (time.perf_counter() - t0) * 1000.0
        text = resp.choices[0].message.content if resp.choices else ""
        usage = resp.usage
        print(
            f"  OK: model={model} replied {text!r} ({dt_ms:.0f} ms) | "
            f"tokens in={getattr(usage, 'prompt_tokens', '?')} out={getattr(usage, 'completion_tokens', '?')}"
        )
        return True
    except Exception as exc:  # noqa: BLE001
        print(f"  WARN: model={model} failed ({type(exc).__name__}: {exc})")
        # List matching large/ministral model IDs so we immediately know exact API names
        try:
            models = client.models.list()
            ids = sorted(
                m.id
                for m in (models.data or [])
                if any(tok in m.id.lower() for tok in ("large", "ministral", "small"))
            )
            print(f"  Available Mistral models (large/small/ministral): {ids[:15]}")
        except Exception as list_exc:  # noqa: BLE001
            print(f"  FAIL listing models: {type(list_exc).__name__}: {list_exc}")
        return False


def check_langfuse() -> bool:
    print("\n[4/5] Langfuse Cloud (v5)")
    lf = get_langfuse_client()
    if lf is None:
        print("  PENDING: LANGFUSE_PUBLIC_KEY / LANGFUSE_SECRET_KEY not set in .env yet.")
        return False

    try:
        ok = lf.auth_check()
        print(f"  auth_check() -> {ok}")
        if not ok:
            print("  FAIL: Langfuse auth_check returned False (verify keys and EU/US host).")
            return False

        with lf.start_as_current_observation(
            name="hackathon-smoke-test",
            as_type="agent",
            input={"check": "stack-bootstrap", "track": "track-3-ercot-4cp"},
        ) as span:
            trace_id = lf.get_current_trace_id()
            lf.set_current_trace_as_public()
            span.update(output={"status": "ok"})
            lf.create_score(
                trace_id=trace_id,
                name="smoke_test_pass",
                value=1.0,
                data_type="NUMERIC",
                comment="Deterministic stack smoke test",
            )
        lf.flush()
        trace_url = lf.get_trace_url(trace_id=trace_id) if trace_id else "n/a"
        print(f"  OK: trace_id={trace_id} | url={trace_url}")
        return True
    except Exception as exc:  # noqa: BLE001
        print(f"  FAIL: {type(exc).__name__}: {exc}")
        return False


def check_timestral(local_only: bool) -> bool:
    print("\n[5/5] Timestral-209M Local CPU Benchmark (48h, 21 quantiles)")
    try:
        # Realistic 30-day (720h) Texas summer diurnal curve (~45-72 GW)
        hours = np.arange(720, dtype=np.float32)
        diurnal = 11_000.0 * np.sin(2.0 * np.pi * (hours - 9.0) / 24.0)
        weekly = 2_500.0 * np.sin(2.0 * np.pi * hours / 168.0)
        trend = np.linspace(0.0, 3_500.0, 720, dtype=np.float32)
        synthetic_ercot = 56_000.0 + diurnal + weekly + trend

        res = forecast_hourly_series(
            synthetic_ercot,
            forecast_origin=datetime(2020, 8, 12, 6, 0),
            horizon=48,
            run_id=f"smoke-{uuid.uuid4().hex[:8]}",
            langfuse_trace_id="smoke-local",
            series_id="ERCOT_SYSTEM_SYNTHETIC_SMOKE",
            local_files_only=local_only,
        )
        peak = max(res.points, key=lambda p: p.q90)
        print(
            f"  OK: {len(res.points)}h forecast x 21 quantiles on {res.device} "
            f"in {res.latency_ms:.0f} ms (context={res.context_length}h)"
        )
        print(
            f"  Peak step +{peak.horizon_step}h ({peak.target_timestamp}): "
            f"q10={peak.q10:,.0f} MW | q50={peak.q50:,.0f} MW | q90={peak.q90:,.0f} MW"
        )
        return True
    except Exception as exc:  # noqa: BLE001
        print(f"  FAIL: {type(exc).__name__}: {exc}")
        return False


def main() -> int:
    parser = argparse.ArgumentParser(description="Hackathon stack smoke test & ClickHouse bootstrap.")
    parser.add_argument(
        "--init-schema",
        action="store_true",
        help="Create forecasts, agent_outputs, ercot_official_4cp, backtest_policy_eval and seed 4CP peaks.",
    )
    parser.add_argument("--skip-timestral", action="store_true", help="Skip local Timestral-209M test.")
    parser.add_argument("--only-timestral", action="store_true", help="Run only offline Timestral-209M test.")
    args = parser.parse_args()

    # Load .env with override=True so hackathon credentials in .env take priority over old global keys
    load_dotenv(ROOT / ".env", override=True)

    if args.only_timestral:
        ok = check_timestral(local_only=True)
        return 0 if ok else 1

    results = {
        "clickhouse_write": check_clickhouse_write(init_schema=args.init_schema),
        "clickhouse_shared": check_clickhouse_shared(),
        "mistral": check_mistral(),
        "langfuse": check_langfuse(),
        "timestral": True if args.skip_timestral else check_timestral(local_only=True),
    }
    print("\n=== SUMMARY ===")
    for k, v in results.items():
        print(f"  {k:20s}: {'PASS' if v else 'NOT READY'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
