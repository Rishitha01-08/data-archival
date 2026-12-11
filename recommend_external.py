"""Recommend storage classes locally for a normalized external dataset."""

import argparse
import json
import re
from datetime import date
from decimal import Decimal
from pathlib import Path

from import_external import parse_timestamp, read_rows, require_id, write_json


POLICY_FIELDS = (
    "schema_version", "object_id", "provider", "region", "current_storage_class",
    "class_entry_date", "on_hold", "minimum_retention_days", "maximum_retrieval_minutes",
)
RESTORE_WORKLOAD_FIELDS = (
    "schema_version", "object_id", "basis", "restore_requests", "retrieved_bytes",
    "restored_copy_byte_days", "additional_get_requests",
)


def load_object_rows(source, fields, name, *, errors=None, locations=None):
    policies = {}
    issues = [] if errors is None else errors
    for location, row in read_rows(source, fields, name, issues):
        try:
            object_id = require_id(row["object_id"], "object_id")
        except ValueError as error:
            issues.append(f"{location}: {error}")
            continue
        if object_id in policies:
            issues.append(f"{location}: duplicate object_id {object_id!r}")
        policies[object_id] = row
        if locations is not None:
            locations[object_id] = location
    if errors is None and issues:
        raise ValueError("; ".join(issues))
    return policies


def load_policies(source):
    return load_object_rows(source, POLICY_FIELDS, "storage policy")


def parse_policy(row):
    policy = {"object_id": row["object_id"]}
    for field in ("provider", "region", "current_storage_class"):
        policy[field] = require_id(row.get(field, ""), field)
    if row.get("on_hold") not in {"true", "false"}:
        raise ValueError("on_hold must be true or false")
    policy["on_hold"] = row["on_hold"] == "true"
    for field in ("minimum_retention_days", "maximum_retrieval_minutes"):
        if not re.fullmatch(r"[0-9]+", row.get(field, "")):
            raise ValueError(f"{field} must be a nonnegative integer")
        policy[field] = int(row[field])
    entry = row.get("class_entry_date")
    try:
        policy["class_entry_date"] = date.fromisoformat(entry) if entry else None
    except ValueError as error:
        raise ValueError("class_entry_date must be an ISO date (YYYY-MM-DD)") from error
    if entry and entry != policy["class_entry_date"].isoformat():
        raise ValueError("class_entry_date must use YYYY-MM-DD")
    return policy


def recommend_dataset(dataset, policies, adapters):
    """Score normalized inventory rows with the supplied provider adapters."""
    if dataset.get("schema_version") != "1":
        raise ValueError("expected a version 1 normalized external dataset")
    window = dataset.get("analysis_window") or {}
    seconds = Decimal(0)
    if window.get("start") and window.get("end"):
        end = parse_timestamp(window["end"])
        seconds = Decimal(str((end - parse_timestamp(window["start"])).total_seconds()))
    objects = dataset["objects"]
    unmatched = policies.keys() - {item["object_id"] for item in objects}
    if unmatched:
        raise ValueError(f"storage policy references unknown object IDs: {', '.join(sorted(unmatched))}")

    results = []
    for item in objects:
        row = policies.get(item["object_id"], {})
        current = row.get("current_storage_class") or None
        result = {
            "object_id": item["object_id"], "provider": row.get("provider") or None,
            "region": row.get("region") or None, "current_storage_class": current,
            "recommended_storage_class": current, "window_coverage": item.get("window_coverage"),
            "verified_read_count": item.get("verified_read_count"),
        }
        try:
            if not row:
                raise ValueError("missing storage policy row")
            policy = parse_policy(row)
            adapter = adapters.get(policy["provider"])
            if adapter is None:
                raise ValueError(f"no adapter for provider {policy['provider']!r}")
            if seconds <= 0 or item.get("window_coverage") != "complete" or result["verified_read_count"] is None:
                raise ValueError("complete log coverage for the analysis window is required")
            size = item.get("size_bytes")
            if type(size) is not int or size < 0:
                raise ValueError("size_bytes must be a nonnegative integer")
            policy["verified_read_count"] = result["verified_read_count"]
            eligible, blocked = adapter.eligible(policy, size, end.date())
            if policy["on_hold"]:
                eligible = []
            current_issues = adapter.pricing_issues(policy, current, transition=False)
            if current_issues:
                result.update({
                    "status": "insufficient_pricing",
                    "reason": f"Insufficient pricing for comparison. Required rates for current class {current} are unresolved.",
                    "recommended_storage_class": None,
                    "candidate_pricing": {
                        current: {"status": "pricing_unverified", "missing_rates": current_issues},
                    },
                    "blocked_transitions": blocked,
                    "ranked_storage_classes": [],
                    "estimates_usd": {},
                })
                results.append(result)
                continue
            month_factor = Decimal(30 * 86400) / seconds
            quotes = {}
            candidate_pricing = {}
            for tier in [current, *eligible]:
                transition = tier != current
                issues = adapter.pricing_issues(policy, tier, transition) if transition else []
                if issues:
                    candidate_pricing[tier] = {"status": "pricing_unverified", "missing_rates": issues}
                    continue
                quotes[tier] = adapter.quote(
                    policy, tier, size, result["verified_read_count"], month_factor, transition,
                )
                candidate_pricing[tier] = {"status": "priced"}
            ranked = sorted(quotes, key=lambda tier: quotes[tier]["total"])
            chosen = ranked[0]
            if policy["on_hold"]:
                reason = "Object is on hold. Keep its current class."
            elif chosen != current:
                reason = "Lower estimated first-month cost among priced classes within the policy limits."
            else:
                reason = "Keep its current class. No priced, eligible transition lowers estimated first-month cost."
            result.update({
                "status": "transition" if chosen != current else "keep",
                "reason": reason,
                "recommended_storage_class": chosen,
                "blocked_transitions": blocked,
                "candidate_pricing": candidate_pricing,
                "ranked_storage_classes": ranked,
                "estimates_usd": {
                    tier: {key: f"{value:.8f}" for key, value in quote.items()}
                    for tier, quote in quotes.items()
                },
            })
        except ValueError as error:
            hold = " Object is on hold. Keep its current class." if row.get("on_hold") == "true" else ""
            result.update(status="insufficient_data", reason=f"Insufficient data: {error}.{hold}")
        results.append(result)
    return results


def main():
    from aws_s3_adapter import AwsS3Adapter
    from online_tier_adapter import load_online_adapters

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--policy", type=Path, required=True)
    parser.add_argument("--prices", type=Path)
    parser.add_argument("--online-profiles", type=Path)
    parser.add_argument("--restore-workload", type=Path)
    parser.add_argument("--output", type=Path, default=Path("output/external/recommendations.json"))
    args = parser.parse_args()
    inputs = [
        path.resolve() for path in (args.dataset, args.policy, args.prices, args.restore_workload, args.online_profiles)
        if path is not None
    ]
    if args.output.resolve() in inputs:
        parser.error("Output path must differ from the input paths")
    try:
        dataset = json.loads(args.dataset.read_text(encoding="utf-8"))
        snapshot = None
        if args.prices is not None and args.prices.exists():
            snapshot = json.loads(args.prices.read_text(encoding="utf-8"))
        with args.policy.open(newline="", encoding="utf-8-sig") as source:
            policies = load_policies(source)
        workloads = {}
        if args.restore_workload is not None:
            with args.restore_workload.open(newline="", encoding="utf-8-sig") as source:
                workloads = load_object_rows(source, RESTORE_WORKLOAD_FIELDS, "restore workload")
            validator = AwsS3Adapter(None, workloads)
            for object_id in workloads:
                validator.restore_workload(object_id)
            unmatched = workloads.keys() - {row["object_id"] for row in dataset["objects"]}
            if unmatched:
                raise ValueError(f"restore workload references unknown object IDs: {', '.join(sorted(unmatched))}")
        adapters = {"aws-s3": AwsS3Adapter(snapshot, workloads)}
        online_profiles = None
        if args.online_profiles:
            online_profiles = json.loads(args.online_profiles.read_text(encoding="utf-8-sig"))
            adapters.update(load_online_adapters(online_profiles, workloads))
        report = {
            "online_profiles": online_profiles,
            "schema_version": "1",
            "analysis_window": dataset.get("analysis_window"),
            "restore_workloads": list(workloads.values()),
            "price_snapshot": {
                field: snapshot.get(field)
                for field in (
                    "snapshot_date", "currency", "source_urls", "kind", "regional_offer_version",
                    "missing_current_regional_offer_matches",
                )
            } if snapshot is not None else None,
            "recommendations": recommend_dataset(dataset, policies, adapters),
        }
        args.output.parent.mkdir(parents=True, exist_ok=True)
        write_json(args.output, report)
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(1, f"Insufficient data: {error}\n")
    print(args.output.resolve())


if __name__ == "__main__":
    main()
