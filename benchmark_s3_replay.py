"""Run the fixed multi-seed benchmark with the audited local S3 replay."""

import argparse
import csv
import hashlib
import json
from datetime import date
from decimal import Decimal
from pathlib import Path
from statistics import median

from aws_s3_adapter import AwsS3Adapter
from import_external import write_json
from replay_s3 import AGE_DAYS, ARCHIVE, COPY_DAYS, INACTIVE_DAYS, LOOKBACK_DAYS, METHODS, REGION, Replay
from replay_workloads import BENCHMARK_SCENARIOS, generated_workload


SEEDS = (42, 43, 44, 45, 46)
COST = "total_with_commitments_usd"
COUNTS = (
    "restores", "total_restore_wait_minutes", "missed_retrieval_targets",
    "workload_retention_breaches", "workload_hold_breaches", "policy_action_violations",
)
PAIRED_FIELDS = (
    "savings_vs_always_standard_usd", "savings_vs_always_standard_pct",
    "cost_minus_fixed_inactivity_usd",
)


def annotate_run(scenario, seed, results):
    costs = {result["method"]: Decimal(result[COST]) for result in results}
    baseline = costs["always_standard"]
    fixed_inactivity = costs["fixed_inactivity"]
    cheapest = min(costs.values())
    tie_count = sum(cost == cheapest for cost in costs.values())
    rows = []
    for result in results:
        cost = costs[result["method"]]
        savings = baseline - cost
        rows.append({
            "scenario": scenario, "seed": seed, **result,
            "savings_vs_always_standard_usd": savings,
            "savings_vs_always_standard_pct": savings / baseline * 100,
            "cost_minus_fixed_inactivity_usd": cost - fixed_inactivity,
            "cost_minus_cheapest_usd": cost - cheapest,
            "is_cheapest": cost == cheapest,
            "is_sole_cheapest": cost == cheapest and tie_count == 1,
        })
    return rows


def aggregate(rows):
    summary = []
    for scenario in (*BENCHMARK_SCENARIOS, "all"):
        for method in METHODS:
            group = [
                row for row in rows
                if row["method"] == method and (scenario == "all" or row["scenario"] == scenario)
            ]
            if not group:
                continue
            metrics = {
                "scenario": scenario, "method": method, "runs": len(group),
                "cheapest_runs": sum(row["is_cheapest"] for row in group),
                "sole_cheapest_runs": sum(row["is_sole_cheapest"] for row in group),
                "runs_costlier_than_always_standard": sum(row[PAIRED_FIELDS[0]] < 0 for row in group),
                "runs_costlier_than_fixed_inactivity": sum(row[PAIRED_FIELDS[2]] > 0 for row in group),
            }
            for field in (*PAIRED_FIELDS, "total_restore_wait_minutes"):
                values = [row[field] for row in group]
                metrics.update({
                    f"median_{field}": median(values), f"min_{field}": min(values),
                    f"max_{field}": max(values),
                })
            metrics.update({f"sum_{field}": sum(row[field] for row in group) for field in COUNTS})
            summary.append(metrics)
    return summary


def write_csv(path, rows, fields):
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=fields)
        writer.writeheader()
        writer.writerows(
            {key: f"{value:.10f}" if isinstance(value, Decimal) else value for key, value in row.items()}
            for row in rows
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=Path("output/policy-benchmark"))
    args = parser.parse_args()
    prices_path = Path(__file__).resolve().parent / "pricing" / "aws-s3-us-east-1.json"
    prices_bytes = prices_path.read_bytes()
    snapshot = json.loads(prices_bytes)
    adapter = AwsS3Adapter(snapshot)
    start_date = date.fromisoformat(snapshot["snapshot_date"])
    rows, runs = [], []
    for scenario in BENCHMARK_SCENARIOS:
        for seed in SEEDS:
            workload = generated_workload(seed, scenario=scenario)
            payload = json.dumps(workload, sort_keys=True, separators=(",", ":")).encode("utf-8")
            runs.append({
                "scenario": scenario, "seed": seed, "objects": len(workload["objects"]),
                "events": len(workload["events"]), "duration_minutes": workload["duration_minutes"],
                "workload_sha256": hashlib.sha256(payload).hexdigest(),
            })
            results = [Replay(adapter, workload, method, start_date).run()[0] for method in METHODS]
            rows.extend(annotate_run(scenario, seed, results))

    summary = aggregate(rows)
    losses = [row for row in rows if row["method"] == "cost_aware" and row["cost_minus_cheapest_usd"] > 0]
    args.output_dir.mkdir(parents=True, exist_ok=True)
    per_run_path = args.output_dir / "per_run.csv"
    summary_path = args.output_dir / "summary.csv"
    losses_path = args.output_dir / "cost_aware_losses.csv"
    manifest_path = args.output_dir / "manifest.json"
    write_csv(per_run_path, rows, list(rows[0]))
    write_csv(summary_path, summary, list(summary[0]))
    write_csv(losses_path, losses, list(rows[0]))
    write_json(manifest_path, {
        "seeds": list(SEEDS), "scenarios": BENCHMARK_SCENARIOS, "methods": list(METHODS),
        "region": REGION, "start_date_utc": start_date.isoformat(),
        "price_snapshot_sha256": hashlib.sha256(prices_bytes).hexdigest(), "price_snapshot": snapshot,
        "age_days": AGE_DAYS, "inactivity_days": INACTIVE_DAYS, "lookback_days": LOOKBACK_DAYS,
        "archive_minimum_days": adapter.minimum_days[ARCHIVE],
        "restore_wait_minutes": adapter.restore_minutes[ARCHIVE], "restored_copy_days": COPY_DAYS,
        "runs": runs,
    })
    for path in (per_run_path, summary_path, losses_path, manifest_path):
        print(path.resolve())


if __name__ == "__main__":
    main()
