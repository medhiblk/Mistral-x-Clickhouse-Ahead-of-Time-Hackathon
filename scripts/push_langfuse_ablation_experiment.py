#!/usr/bin/env python3
"""Push the Native Timestral-209M Super-Powers Ablation runs to the existing Langfuse Cloud Dataset.

Adds `ercot-4cp-timestral-2880h-long-context` (4-month context) and
`ercot-4cp-timestral-calendar-known-cov` (deterministic continuous calendar known_covariates)
onto `ercot-4cp-2018-2020-official-peaks` using the exact same independent Hour-Ending code evaluator.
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

ABLATION_JSON = ROOT / "data" / "timestral_superpowers_ablation.json"
DATASET_NAME = "ercot-4cp-2018-2020-official-peaks"


def _field(obj: Any, key: str) -> Any:
    return obj.get(key) if isinstance(obj, dict) else getattr(obj, key, None)


def _norm_he(ts: str) -> str:
    return str(ts).replace("T", " ")[:16]


def _score_independent(output: dict[str, Any], expected_output: dict[str, Any]) -> tuple[bool, float, float, float]:
    target_he = _norm_he(expected_output["official_target_he"])
    curtailed_hes = {_norm_he(h) for h in (output.get("curtailed_hour_endings") or [])}
    hit = target_he in curtailed_hes
    hours = len(curtailed_hes)
    gross = 700_000.0 if hit else 0.0
    cost = float(hours) * 10_000.0
    return hit, gross, cost, gross - cost


def main() -> int:
    load_dotenv(ROOT / ".env", override=True)
    lf = get_langfuse_client()
    if lf is None:
        raise RuntimeError("LANGFUSE_PUBLIC_KEY / LANGFUSE_SECRET_KEY missing in .env")

    data = json.loads(ABLATION_JSON.read_text(encoding="utf-8"))
    dataset = lf.get_dataset(DATASET_NAME)

    arms_to_push = [
        (
            "uni_720h_calendar_known_cov",
            "policy_raw_c_star",
            "ercot-4cp-timestral-720h-calendar-cov-9of12",
            "Native Timestral-209M 720h + 4 deterministic continuous known_covariates (sin/cos hour, weekend, US holiday) — 9/12 hits, +$4.82M net",
        ),
        (
            "uni_2880h_long_context",
            "policy_raw_c_star",
            "ercot-4cp-timestral-2880h-long-ctx-10of12",
            "CHAMPION: Native Timestral-209M 2,880h (4-month) long context — 10/12 hits (83.3%), +$5.50M net, MAE 2,103 MW (-4.6%), zero external data",
        ),
        (
            "uni_2880h_long_context",
            "policy_cqr_c_star",
            "ercot-4cp-timestral-2880h-cqr-10of12",
            "Native Timestral-209M 2,880h (4-month) long context + Causal Online CQR — 10/12 hits, +$5.34M net, 78.5% q10-q90 coverage",
        ),
    ]

    for arm_key, pol_key, run_name, desc in arms_to_push:
        arm = data["arms"][arm_key]
        pol = arm[pol_key]
        by_ym = {f"{r['year']}-{r['month']:02d}": r for r in pol["monthly_breakdown"]}

        def make_task(rows_map: dict[str, dict[str, Any]], label: str):
            def task(*, item: Any, **kwargs: Any) -> dict[str, Any]:
                if hasattr(lf, "set_current_trace_as_public"):
                    lf.set_current_trace_as_public()
                inp = _field(item, "input") or {}
                ym = str(inp.get("month", ""))
                row = rows_map[ym]
                curtailed_hes = list(row.get("curtailed_hour_endings") or [])
                return {
                    "policy": label,
                    "month": ym,
                    "curtailed_hours": len(curtailed_hes),
                    "triggered_days": list(row["triggered_days"]),
                    "curtailed_hour_endings": curtailed_hes,
                }

            return task

        def eval_official_hit(*, output: dict[str, Any], expected_output: dict[str, Any], **kwargs: Any) -> Evaluation:
            hit, _, _, _ = _score_independent(output, expected_output)
            return Evaluation(
                name="official_4cp_hit",
                value=1.0 if hit else 0.0,
                data_type="BOOLEAN",
                comment=(
                    f"{output['month']} target_he={expected_output['official_target_he']} "
                    f"| independent_he_hit={hit} | curtailed_hours={output['curtailed_hours']}"
                ),
            )

        def eval_net_value(*, output: dict[str, Any], expected_output: dict[str, Any], **kwargs: Any) -> Evaluation:
            _, gross, cost, net = _score_independent(output, expected_output)
            return Evaluation(
                name="net_value_usd",
                value=float(net),
                data_type="NUMERIC",
                comment=f"Independent score: Gross ${gross:,.0f} - Curtailment ${cost:,.0f} ({output['curtailed_hours']}h)",
            )

        def eval_run_aggregate(*, item_results: list[Any], **kwargs: Any) -> list[Evaluation]:
            hits = sum(
                1
                for r in item_results
                for ev in r.evaluations
                if ev.name == "official_4cp_hit" and ev.value == 1.0
            )
            net = sum(
                float(ev.value)
                for r in item_results
                for ev in r.evaluations
                if ev.name == "net_value_usd"
            )
            hours = sum(int(r.output.get("curtailed_hours", 0)) for r in item_results if r.output)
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

        res = dataset.run_experiment(
            name=run_name,
            run_name=run_name,
            description=desc,
            task=make_task(by_ym, f"{arm_key}:{pol_key}"),
            evaluators=[eval_official_hit, eval_net_value],
            run_evaluators=[eval_run_aggregate],
            max_concurrency=1,
            metadata={
                "arm_id": arm_key,
                "policy_mode": pol_key,
                "context_hours": arm["context_hours"],
                "uses_known_covariates": arm["uses_known_covariates"],
                "mae_q50_mw": arm["raw_calibration"]["mae_q50_mw"],
                "equal_monthly_cap_hours": 18,
            },
        )
        hits = sum(
            1
            for r in res.item_results
            for ev in r.evaluations
            if ev.name == "official_4cp_hit" and ev.value == 1.0
        )
        net_sum = sum(
            float(ev.value)
            for r in res.item_results
            for ev in r.evaluations
            if ev.name == "net_value_usd"
        )
        exp_url = getattr(res, "experiment_url", None)
        print(f"  Experiment `{run_name}`: {hits}/12 hits | Net=${net_sum:,.0f} | url={exp_url}")

    lf.flush()
    print("DONE: Native Timestral Super-Powers Experiments pushed to Langfuse Cloud!")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
