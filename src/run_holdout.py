"""Parameterized CLI entrypoint for live runs and the jury's hidden holdout (Rule 4).

Usage:
  # Offline dry-run smoke test (zero external credentials required):
  python3 -m src.run_holdout --as-of "2020-08-12T06:00:00" --horizon 48 --dry-run

  # Live ClickHouse + Timestral SQL + Mistral Large 4 + Langfuse run:
  python3 -m src.run_holdout --as-of "2021-07-25T06:00:00" --horizon 48 --series ERCOT_SYSTEM
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime
from typing import Any

from src.agents import run_ercot_4cp_pipeline
from src.clickhouse_client import ClickHouseERCOTClient, InMemoryERCOTStore
from src.contracts import EconomicConfig, HitlDecision


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run Track 3 ERCOT 4CP 5-agent curtailment pipeline on any AS_OF holdout cutoff."
    )
    parser.add_argument("--as-of", required=True, help="ISO timestamp cutoff, e.g. 2020-08-12T06:00:00")
    parser.add_argument("--horizon", type=int, default=48, help="Forecast horizon in hours (default: 48)")
    parser.add_argument("--series", default="ERCOT_SYSTEM", help="Series ID (default: ERCOT_SYSTEM)")
    parser.add_argument("--hours-used", type=float, default=3.0, help="Monthly curtailment hours already used")
    parser.add_argument("--window-hours", type=int, default=3, help="Curtailment window length in hours")
    parser.add_argument(
        "--context-hours",
        type=int,
        default=2880,
        help="Timestral context lookback hours clamped 168..2880 (default: 2880 champion)",
    )
    parser.add_argument("--cqr", action="store_true", help="Apply strictly causal Online CQR conformal calibration")
    parser.add_argument("--dry-run", action="store_true", help="Run offline with in-memory fixture")
    parser.add_argument(
        "--approve",
        choices=["PENDING", "APPROVED", "REDUCED", "REJECTED"],
        default="PENDING",
        help="Optional sandbox HITL decision to record as Langfuse ANNOTATION",
    )
    parser.add_argument("--inspect-only", action="store_true", help="Inspect ClickHouse ercot schema only")
    args = parser.parse_args(argv)

    try:
        from dotenv import load_dotenv  # type: ignore[import-not-found]

        load_dotenv(override=True)
    except ImportError:
        pass

    if args.inspect_only:
        ch = ClickHouseERCOTClient()
        print(json.dumps(ch.inspect_ercot_table(), indent=2))
        return 0

    as_of = datetime.fromisoformat(args.as_of)
    store: ClickHouseERCOTClient | InMemoryERCOTStore = (
        InMemoryERCOTStore() if args.dry_run else ClickHouseERCOTClient()
    )
    if isinstance(store, ClickHouseERCOTClient):
        store.inspect_ercot_table()

    eff_context_hours = max(168, min(2880, int(args.context_hours)))
    decision: HitlDecision = args.approve
    result = run_ercot_4cp_pipeline(
        as_of_timestamp=as_of,
        store=store,
        horizon=args.horizon,
        series_id=args.series,
        monthly_hours_used=args.hours_used,
        window_hours=args.window_hours,
        config=EconomicConfig(),
        use_live_llm=not args.dry_run,
        use_live_sql_forecast=not args.dry_run,
        enable_remote_langfuse=not args.dry_run,
        human_decision=decision,
        apply_cqr_conformal=bool(args.cqr),
        context_hours=eff_context_hours,
    )

    output: dict[str, Any] = {
        "run_id": result.run_id,
        "langfuse_trace_id": result.langfuse_trace_id,
        "langfuse_url": result.langfuse_url,
        "orchestrator_mode": result.orchestrator_mode,
        "forecast_backend": result.forecast.backend,
        "context_hours": eff_context_hours,
        "cqr_applied": result.cqr_applied,
        "monthly_running_max_mw": result.snapshot.monthly_running_max_mw,
        "peak_forecast": {
            "target_timestamp": result.forecast.peak_step.target_timestamp.isoformat(),
            "q10_mw": result.forecast.peak_step.q10,
            "q50_mw": result.forecast.peak_step.q50,
            "q90_mw": result.forecast.peak_step.q90,
            "p_exceed_monthly_max": result.forecast.peak_exceedance_prob,
            "cost_threshold_c_star": round(result.revised_plan.cost_threshold, 4),
        },
        "initial_critic": {
            "verdict": result.initial_verdict.verdict,
            "constraints_pass": result.initial_verdict.constraints_pass,
            "blocked_job_ids": list(result.initial_verdict.blocked_job_ids),
        },
        "final_critic": {
            "verdict": result.final_verdict.verdict,
            "constraints_pass": result.final_verdict.constraints_pass,
            "safe_mw": result.final_verdict.safe_mw,
            "safe_job_ids": list(result.final_verdict.safe_job_ids),
            "expected_net_value_usd": result.final_verdict.expected_net_value_usd,
        },
        "human_decision": result.human_decision,
        "operator_prescription": result.operator_prescription,
        "total_cost_usd": result.total_cost_usd,
        "elapsed_ms": result.elapsed_ms,
        "langfuse_scores": list(result.scores),
    }
    print(json.dumps(output, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
