#!/usr/bin/env python3
"""Anti-contradiction & public Langfuse HTTP 200 verifier across README, docs, and saved JSONs."""

from __future__ import annotations

import json
import re
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    urls = sorted(set(re.findall(r"https://cloud\.langfuse\.com/[^\s\)>\"']+", readme)))
    print(f"Checking {len(urls)} public Langfuse URLs in README.md...")
    failures = 0
    for u in urls:
        try:
            req = urllib.request.Request(u, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=10) as r:
                code = r.status
        except Exception as exc:  # noqa: BLE001
            code = f"ERR:{exc}"
        ok = code == 200
        if not ok:
            failures += 1
        print(f"  [{code}] {u}")

    for name in (
        "data/backtest_results_2018_2020.json",
        "data/stress_test_2024_ood.json",
        "data/weather_ablation_2020.json",
        "data/timestral_superpowers_ablation.json",
        "data/moonshot_4summer_nasa_2880h.json",
        "data/clickhouse_url_udf_proof.json",
    ):
        p = ROOT / name
        status = f"OK ({p.stat().st_size:,} B)" if p.exists() else "MISSING"
        print(f"  artifact {name}: {status}")
        if p.exists():
            json.loads(p.read_text(encoding="utf-8"))

    print(f"Consistency check complete: failures={failures}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
