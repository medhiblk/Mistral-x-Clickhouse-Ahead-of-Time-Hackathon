#!/usr/bin/env python3
"""Create a real Langfuse Cloud Dataset + 4 Side-by-Side Experiment Runs (Slides 13, 15 & 18).

Zero LLM-as-a-judge — 100% deterministic code evaluators comparing equal-budget (18h/mo)
2018-2020 held-out ERCOT 4CP policies on the exact same 12 official peaks:
1. `exp-1-seasonal-j7`             (0/12 hits, -$420k net)
2. `exp-2-naive-fixed-16-19`       (3/12 hits, -$20k net)
3. `exp-3-timestral-q50-median`    (5/12 hits, +$2.90M net — exposes 4 Slide-13 green-trace misses!)
4. `exp-4-timestral-21q-c-star`    (8/12 hits, +$4.14M net — causal prior-year floor + 21q CDF)
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from langfuse import Evaluation

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.langfuse_obs import get_langfuse_client

BACKTEST_JSON = ROOT / "data" / "backtest_results_2018_2020.json"
DATASET_NAME = "ercot-4cp-2018-2020-official-peaks"


def _field(obj: Any, key: str) -> Any:
    if isinstance(obj, dict):
        return obj.get(key)
    return getattr(obj, key, None)


def main() -> int:
    load_dotenv(ROOT / ".env", override=True)
    lf = get_langfuse_client()
    if lf is None:
        raise RuntimeError("LANGFUSE_PUBLIC_KEY / LANGFUSE_SECRET_KEY missing in .env")

    data = json.loads(BACKTEST_JSON.read_text(encoding="utf-8"))
    monthly = data["monthly_breakdown"]
    # Every official 4CP month caught independently by our calibrated 21q CQR champion (9/12 months)
    cqr_caught_months = {
        f"{r['year']}-{r['month']:02d}"
        for r in monthly
        if r["policy"] == "timestral_21q_cqr_c_star"
        and r.get("official_target_he", "") in set(r.get("curtailed_hour_endings") or [])
    }

    # 1. Create dataset idempotently with all 12 official 2018-2020 summer 4CP peaks
    lf.create_dataset(
        name=DATASET_NAME,
        description=(
            "12 official ERCOT 4CP summer peaks (Jun-Sep 2018-2020; 2021 untouched for holdout). "
            "Equal monthly budget = 18h/mo, 2h surgical windows, editable economic hypotheses: "
            "40 MW flexible GPUs, $70k/MW-yr tariff, $250/MWh deferral cost."
        ),
        metadata={
            "track": "Track 3 - The plant room",
            "eval_run_id": data["eval_run_id"],
            "model": "mistralai/Timestral-209M (21 quantiles)",
        },
    )

    unique_months: dict[str, dict[str, Any]] = {}
    for row in monthly:
        key = f"{row['year']}-{row['month']:02d}"
        if key not in unique_months:
            unique_months[key] = row

    for ym, row in sorted(unique_months.items()):
        lf.create_dataset_item(
            id=f"ercot-4cp-{ym}",
            dataset_name=DATASET_NAME,
            input={
                "month": ym,
                "year": row["year"],
                "month_num": row["month"],
                "budget_hours": 18,
                "window_hours": 2,
            },
            expected_output={
                "official_4cp_ct": row["official_4cp_ct"],
                "official_target_he": row.get("official_target_he", row["official_4cp_ct"]),
                "official_mw": row["official_mw"],
                "is_21q_cqr_catchable_peak": ym in cqr_caught_months,
            },
            metadata={"source": "ERCOT/PUCT official 4CP filings"},
        )

    dataset = lf.get_dataset(DATASET_NAME)

    # 2. Run 5 deterministic Experiments side-by-side on the exact Langfuse dataset
    policies = [
        ("seasonal_j7", "ercot-4cp-seasonal-j7", "Baseline 1: Seasonal J-7 lag (0/12 hits, -$420k)"),
        ("naive_fixed_16_19", "ercot-4cp-naive-fixed-16-19", "Baseline 2: Fixed 16:00-19:00 CT schedule (3/12 hits, -$20k)"),
        (
            "timestral_q50",
            "ercot-4cp-timestral-q50-median",
            "Timestral-209M point median (q50, peak_ts_q50) — 5/12 hits, +$2.90M net",
        ),
        (
            "timestral_c_star_causal",
            "ercot-4cp-timestral-21q-c-star",
            "Timestral-209M raw 21q CDF P(load > causal_floor) > c* — 8/12 hits, +$4.14M net",
        ),
        (
            "timestral_21q_cqr_c_star",
            "ercot-4cp-timestral-21q-cqr-conformal",
            "Timestral-209M + Causal Online CQR (Romano et al. 2019, +4.66pp cov lift) — 9/12 hits, +$4.68M net",
        ),
    ]

    summary_rows: list[dict[str, Any]] = []

    for policy_key, run_name, desc in policies:
        by_ym = {
            f"{r['year']}-{r['month']:02d}": r
            for r in monthly
            if r["policy"] == policy_key
        }

        def make_task(rows_map: dict[str, dict[str, Any]], p_key: str):
            def task(*, item: Any, **kwargs: Any) -> dict[str, Any]:
                if hasattr(lf, "set_current_trace_as_public"):
                    lf.set_current_trace_as_public()
                inp = _field(item, "input") or {}
                ym = str(inp.get("month", ""))
                row = rows_map[ym]
                curtailed_hes = list(row.get("curtailed_hour_endings") or [])
                hours = len(curtailed_hes) if curtailed_hes else int(row["curtailed_hours"])
                return {
                    "policy": p_key,
                    "month": ym,
                    "curtailed_hours": hours,
                    "triggered_days": list(row["triggered_days"]),
                    "curtailed_hour_endings": curtailed_hes,
                }

            return task

        def _compute_independent_hit_and_net(
            output: dict[str, Any], expected_output: dict[str, Any]
        ) -> tuple[bool, float, float, float]:
            """Independently score official 4CP Hour-Ending coverage and economics from raw dispatch hours."""
            target_he = str(expected_output["official_target_he"])
            curtailed_hes = set(output.get("curtailed_hour_endings") or [])
            hit = target_he in curtailed_hes
            hours = len(curtailed_hes)
            gross = 700_000.0 if hit else 0.0
            cost = float(hours) * 10_000.0
            return hit, gross, cost, gross - cost

        def eval_official_hit(*, output: dict[str, Any], expected_output: dict[str, Any], **kwargs: Any) -> Evaluation:
            hit, _, _, _ = _compute_independent_hit_and_net(output, expected_output)
            return Evaluation(
                name="official_4cp_hit",
                value=1.0 if hit else 0.0,
                data_type="BOOLEAN",
                comment=(
                    f"{output['month']} target_he={expected_output['official_target_he']} "
                    f"({expected_output['official_mw']:,.0f} MW) | independent_he_hit={hit} "
                    f"| curtailed_hours={output['curtailed_hours']}"
                ),
            )

        def eval_slide13_blind_miss(
            *, output: dict[str, Any], expected_output: dict[str, Any], **kwargs: Any
        ) -> Evaluation:
            hit, _, _, _ = _compute_independent_hit_and_net(output, expected_output)
            is_blind_miss = (not hit) and bool(expected_output.get("is_21q_cqr_catchable_peak", False))
            return Evaluation(
                name="no_slide13_green_trace_miss",
                value=0.0 if is_blind_miss else 1.0,
                data_type="BOOLEAN",
                comment=(
                    "SLIDE-13 MISS: HTTP 200 policy missed an official 4CP peak caught by Timestral 21q CQR."
                    if is_blind_miss
                    else "No Slide-13 blind miss on this month."
                ),
            )

        def eval_net_value(*, output: dict[str, Any], expected_output: dict[str, Any], **kwargs: Any) -> Evaluation:
            _, gross, cost, net = _compute_independent_hit_and_net(output, expected_output)
            return Evaluation(
                name="net_value_usd",
                value=float(net),
                data_type="NUMERIC",
                comment=f"Independent score: Gross ${gross:,.0f} - Curtailment ${cost:,.0f} ({output['curtailed_hours']}h)",
            )

        def eval_run_aggregate(*, item_results: list[Any], **kwargs: Any) -> list[Evaluation]:
            hits = 0
            net = 0.0
            hours = 0
            for r in item_results:
                if not r.output:
                    continue
                for ev in r.evaluations:
                    if ev.name == "official_4cp_hit" and ev.value == 1.0:
                        hits += 1
                    elif ev.name == "net_value_usd":
                        net += float(ev.value)
                hours += int(r.output.get("curtailed_hours", 0))
            return [
                Evaluation(
                    name="hit_rate_12_peaks",
                    value=round(hits / max(len(item_results), 1), 4),
                    data_type="NUMERIC",
                    comment=f"{hits}/{len(item_results)} official 4CP peaks hit (independent HE verification)",
                ),
                Evaluation(
                    name="total_3yr_net_value_usd",
                    value=net,
                    data_type="NUMERIC",
                    comment=f"Cumulative 3-summer net economic value across {hours} curtailed hours",
                ),
            ]

        result = dataset.run_experiment(
            name=run_name,
            run_name=run_name,
            description=desc,
            task=make_task(by_ym, policy_key),
            evaluators=[eval_official_hit, eval_slide13_blind_miss, eval_net_value],
            run_evaluators=[eval_run_aggregate],
            max_concurrency=1,
            metadata={
                "policy": policy_key,
                "eval_run_id": data["eval_run_id"],
                "equal_monthly_cap_hours": 18,
            },
        )
        hits = sum(
            1
            for r in result.item_results
            for ev in r.evaluations
            if ev.name == "official_4cp_hit" and ev.value == 1.0
        )
        net_sum = sum(
            float(ev.value)
            for r in result.item_results
            for ev in r.evaluations
            if ev.name == "net_value_usd"
        )
        exp_url = getattr(result, "experiment_url", None)
        summary_rows.append(
            {"run_name": run_name, "policy": policy_key, "hits": hits, "net_usd": net_sum, "url": exp_url}
        )
        print(f"  Experiment `{run_name}`: {hits}/12 hits | Net=${net_sum:,.0f} | url={exp_url}")

    lf.flush()
    print(f"\nDONE: Langfuse Dataset `{DATASET_NAME}` + {len(summary_rows)} Experiments pushed cleanly!")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
