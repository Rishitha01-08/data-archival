"""Accumulate AWS access-log partitions and score an object inventory offline."""

import argparse
import gzip
import json
import sqlite3
from collections import defaultdict
from contextlib import closing
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

from aws_s3_adapter import AwsS3Adapter
from decision_queue import attach_actions
from import_external import INVENTORY_FIELDS, inventory_row, parse_timestamp, read_rows, utc_text, write_json
from object_forecast import feature_start, predict, verified_daily_counts
from recommend_external import RESTORE_WORKLOAD_FIELDS, load_object_rows, load_policies, recommend_dataset
from web_app import PRICE_PATH


SCHEMA = """
CREATE TABLE IF NOT EXISTS read_events (
    event_id TEXT PRIMARY KEY, object_id TEXT NOT NULL, accessed_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS reads_by_time ON read_events(accessed_at);
CREATE TABLE IF NOT EXISTS coverage (
    object_id TEXT NOT NULL, first_at TEXT NOT NULL, end_at TEXT NOT NULL,
    PRIMARY KEY(object_id, first_at, end_at)
);
"""


def read_inventory(path, start, end):
    objects, errors = {}, []
    with path.open(newline="", encoding="utf-8-sig") as source:
        for location, row in read_rows(source, INVENTORY_FIELDS, "inventory", errors):
            object_id, item = inventory_row(row, start, end)
            if object_id in objects:
                raise ValueError(f"{location}: duplicate inventory ID {object_id!r}")
            objects[object_id] = item
    if errors or not objects:
        raise ValueError("; ".join(errors) or "Inventory has no objects")
    return objects


def cloudtrail_reads(paths, object_ids):
    for path in paths:
        open_log = gzip.open if path.suffix == ".gz" else open
        with open_log(path, "rt", encoding="utf-8-sig") as stream:
            records = json.load(stream)["Records"]
        for event in records:
            if event.get("eventSource") != "s3.amazonaws.com" or event.get("eventName") != "GetObject" or event.get("errorCode"):
                continue
            params = event.get("requestParameters") or {}
            bucket, key = params.get("bucketName"), params.get("key")
            if not bucket or key is None:
                raise ValueError(f"{path.name}: successful GetObject missing bucket or key")
            object_id = f"s3://{bucket}/{key}"
            if object_id in object_ids:
                if params.get("versionId"):
                    raise ValueError(f"{path.name}: explicit object version requires a version-aware identity")
                yield event["eventID"], object_id, parse_timestamp(event["eventTime"])


def stamp(value):
    return value.isoformat(timespec="microseconds")


def ingest(db, paths, objects, start, end, certified):
    added = 0
    with db:
        for event_id, object_id, accessed_at in cloudtrail_reads(paths, objects):
            if not start <= accessed_at < end:
                raise ValueError("A matched read is outside the ingestion partition")
            record = (event_id, object_id, stamp(accessed_at))
            inserted = db.execute("INSERT OR IGNORE INTO read_events VALUES (?, ?, ?)", record).rowcount
            if not inserted:
                existing = db.execute("SELECT * FROM read_events WHERE event_id = ?", (event_id,)).fetchone()
                if existing != record:
                    raise ValueError(f"Conflicting CloudTrail event ID {event_id!r}")
            added += inserted
        if certified:
            intervals = []
            for object_id, item in objects.items():
                if item["coverage_status"] == "complete":
                    first = max(start, parse_timestamp(item["coverage_start"]))
                    last = min(end, parse_timestamp(item["coverage_end"]))
                    if first < last:
                        intervals.append((object_id, stamp(first), stamp(last)))
            db.executemany("INSERT OR IGNORE INTO coverage VALUES (?, ?, ?)", intervals)
    return added


def spans_window(intervals, start, end):
    covered = start
    for first, last in intervals:
        if first > covered:
            return False
        covered = max(covered, last)
        if covered >= end:
            return True
    return False


def score_inventory(db, objects, policies, workloads, start, end, snapshot, model=None):
    first_at, end_at = stamp(start), stamp(end)
    intervals, reads, forecasts = defaultdict(list), defaultdict(list), {}
    for object_id, first, last in db.execute(
        "SELECT * FROM coverage WHERE end_at > ? AND first_at < ? ORDER BY first_at", (first_at, end_at),
    ):
        intervals[object_id].append((first, last))
    for object_id, accessed_at in db.execute(
        "SELECT object_id, accessed_at FROM read_events WHERE accessed_at >= ? AND accessed_at < ?", (first_at, end_at),
    ):
        reads[object_id].append(parse_timestamp(accessed_at))
    for object_id, item in objects.items():
        complete = spans_window(intervals[object_id], first_at, end_at)
        item["window_coverage"] = "complete" if complete else "unknown"
        item["verified_read_count"] = len(reads[object_id]) if complete else None
        if model is not None and complete:
            forecasts[object_id] = {
                "kind": model["kind"], "horizon_days": model["horizon_days"],
                "probability_of_any_read": round(predict(model, verified_daily_counts(reads[object_id], start, end),
                                                        item["size_bytes"]), 6),
            }
    dataset = {"schema_version": "1", "analysis_window": {"start": utc_text(start), "end": utc_text(end)},
               "objects": list(objects.values())}
    adapter = AwsS3Adapter(snapshot, workloads)
    quotes = recommend_dataset(dataset, policies, {"aws-s3": adapter})
    queue = attach_actions(quotes, forecasts)
    for row in queue:
        if row["status"] == "transition" and row["recommended_storage_class"] == "GLACIER":
            size = Decimal(objects[row["object_id"]]["size_bytes"]) / (2 ** 30)
            region = row["region"]
            extra = (
                adapter.price(region, "GLACIER", "restore_per_request")
                + size * adapter.price(region, "GLACIER", "retrieval_per_gb")
                + size * adapter.price(region, "STANDARD", "storage_per_gb_month") * 2 / 30
                + adapter.price(region, "GLACIER", "get_per_request")
                - adapter.price(region, row["current_storage_class"], "get_per_request")
            )
            savings = Decimal(row["review"]["first_month_savings_usd"])
            row["review"]["savings_after_one_extra_full_restore_usd"] = f"{savings - extra:.8f}"
            if savings <= extra:
                row["review"]["action"] = "Review restore-cost sensitivity"
                row["review"]["next_step"] = (
                    "One extra full-object restore with a two-day copy erases the modeled savings. "
                    "Validate demand with the storage owner before approving a move."
                )
    queue.sort(key=lambda row: (
        row["status"] != "transition", -Decimal(row["review"]["first_month_savings_usd"] or "0"),
        row["object_id"],
    ))
    return {"window": dataset["analysis_window"], "recommendations": queue}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=Path("output/aws-object-history.sqlite3"))
    commands = parser.add_subparsers(dest="command", required=True)
    batch = commands.add_parser("ingest")
    batch.add_argument("--inventory", type=Path, required=True)
    batch.add_argument("--start", required=True)
    batch.add_argument("--end", required=True)
    batch.add_argument("--logs", type=Path, nargs="*", default=[])
    batch.add_argument("--certify-complete", action="store_true")
    score = commands.add_parser("score")
    score.add_argument("--inventory", type=Path, required=True)
    score.add_argument("--inventory-as-of", required=True)
    score.add_argument("--decision", required=True)
    score.add_argument("--policy", type=Path, required=True)
    score.add_argument("--restore-workload", type=Path)
    score.add_argument("--synthetic-model", type=Path)
    score.add_argument("--output", type=Path, default=Path("output/aws-decision-queue.json"))
    args = parser.parse_args()
    try:
        args.db.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(args.db)) as db:
            db.executescript(SCHEMA)
            if args.command == "ingest":
                start, end = parse_timestamp(args.start), parse_timestamp(args.end)
                if start >= end:
                    raise ValueError("Ingestion start must precede end")
                objects = read_inventory(args.inventory, start, end)
                print(f"New read events: {ingest(db, args.logs, objects, start, end, args.certify_complete)}")
                return
            end = parse_timestamp(args.decision)
            age = end - parse_timestamp(args.inventory_as_of)
            if not timedelta(0) <= age <= timedelta(days=1):
                raise ValueError("Inventory snapshot must be no later than the decision and at most one day old")
            start = feature_start(end)
            objects = read_inventory(args.inventory, start, end)
            with args.policy.open(newline="", encoding="utf-8-sig") as file:
                policies = load_policies(file)
            workloads = {}
            if args.restore_workload:
                with args.restore_workload.open(newline="", encoding="utf-8-sig") as file:
                    workloads = load_object_rows(file, RESTORE_WORKLOAD_FIELDS, "restore workload")
            model = json.loads(args.synthetic_model.read_text(encoding="utf-8")) if args.synthetic_model else None
            if model is not None and model.get("kind") != "synthetic_object_demo":
                raise ValueError("Expected a labeled synthetic demo model")
            snapshot = json.loads(PRICE_PATH.read_text(encoding="utf-8"))
            report = score_inventory(db, objects, policies, workloads, start, end, snapshot, model)
            report.update(inventory_as_of=args.inventory_as_of, price_date=snapshot["snapshot_date"])
            args.output.parent.mkdir(parents=True, exist_ok=True)
            write_json(args.output, report)
            print(args.output.resolve())
    except (OSError, ValueError, KeyError, sqlite3.Error) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
