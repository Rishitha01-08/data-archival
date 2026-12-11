"""Validate and normalize provider-independent object inventories and read logs."""

import argparse
import csv
import json
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import TextIO


SCHEMA_VERSION = "1"
INVENTORY_FIELDS = (
    "schema_version", "object_id", "size_bytes", "coverage_status",
    "coverage_start", "coverage_end",
)
EVENT_FIELDS = ("schema_version", "event_id", "object_id", "accessed_at")
TIMESTAMP = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}"
    r"(?:\.[0-9]{1,6})?(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])"
)


def parse_timestamp(value):
    if not TIMESTAMP.fullmatch(value) or value.endswith("-00:00"):
        raise ValueError("expected a timestamp with an explicit UTC offset")
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)
    except (ValueError, OverflowError) as error:
        raise ValueError("invalid calendar date or time") from error


def utc_text(value):
    return value.isoformat().replace("+00:00", "Z")


def read_rows(source, fields, name, errors):
    reader = csv.reader(source, strict=True)
    try:
        header = next(reader, [])
        if len(header) != len(fields) or set(header) != set(fields):
            errors.append(f"{name}: expected CSV columns {', '.join(fields)}")
            return
        for values in reader:
            if not values:
                continue
            location = f"{name} line {reader.line_num}"
            if len(values) != len(header):
                errors.append(f"{location}: expected {len(header)} fields, got {len(values)}")
                continue
            row = dict(zip(header, values, strict=True))
            if row["schema_version"] != SCHEMA_VERSION:
                errors.append(f"{location}: schema_version must be {SCHEMA_VERSION}")
                continue
            yield location, row
    except (csv.Error, UnicodeError) as error:
        errors.append(f"{name} line {reader.line_num}: {error}")


def require_id(value, field):
    if not value or value != value.strip():
        raise ValueError(f"{field} must be nonempty and have no surrounding whitespace")
    return value


def inventory_row(row, window_start, window_end):
    object_id = require_id(row["object_id"], "object_id")
    if not re.fullmatch(r"[0-9]+", row["size_bytes"]):
        raise ValueError("size_bytes must be a nonnegative integer")
    size = int(row["size_bytes"])
    status = row["coverage_status"]
    coverage_start = coverage_end = None
    if status == "complete":
        if not row["coverage_start"] or not row["coverage_end"]:
            raise ValueError("complete coverage requires coverage_start and coverage_end")
        coverage_start = parse_timestamp(row["coverage_start"])
        coverage_end = parse_timestamp(row["coverage_end"])
        if coverage_start >= coverage_end:
            raise ValueError("coverage_start must precede coverage_end")
    elif status != "unknown" or row["coverage_start"] or row["coverage_end"]:
        raise ValueError("coverage_status must be complete with bounds or unknown with blank bounds")
    verified = status == "complete" and coverage_start <= window_start and window_end <= coverage_end
    return object_id, {
        "object_id": object_id,
        "size_bytes": size,
        "coverage_status": status,
        "coverage_start": utc_text(coverage_start) if coverage_start is not None else None,
        "coverage_end": utc_text(coverage_end) if coverage_end is not None else None,
        "window_coverage": "complete" if verified else "unknown",
    }


def import_dataset(
    inventory: TextIO, events: TextIO, *, window_start: str, window_end: str,
) -> tuple[dict | None, dict]:
    """Return (normalized dataset or None, validation report) without filesystem effects."""
    errors: list[str] = []
    report = {"schema_version": SCHEMA_VERSION, "status": "invalid", "errors": errors}
    try:
        start, end = parse_timestamp(window_start), parse_timestamp(window_end)
        if start >= end:
            raise ValueError("window_start must precede window_end")
    except ValueError as error:
        errors.append(f"analysis window: {error}")
        return None, report

    window = {"start": utc_text(start), "end": utc_text(end)}
    report["analysis_window"] = window
    objects = {}
    for location, row in read_rows(inventory, INVENTORY_FIELDS, "inventory", errors):
        try:
            object_id, item = inventory_row(row, start, end)
            if object_id in objects:
                raise ValueError(f"duplicate object_id {object_id!r}")
            objects[object_id] = item
        except ValueError as error:
            errors.append(f"{location}: {error}")
    if not objects and not errors:
        errors.append("inventory: expected at least one object")

    seen = {}
    normalized_events = []
    reads = Counter()
    duplicates = outside = 0
    for location, row in read_rows(events, EVENT_FIELDS, "access events", errors):
        try:
            event_id = require_id(row["event_id"], "event_id")
            object_id = require_id(row["object_id"], "object_id")
            accessed_at = parse_timestamp(row["accessed_at"])
            if object_id not in objects:
                raise ValueError(f"unmatched object_id {object_id!r}")
            event = object_id, accessed_at
            if event_id in seen:
                if seen[event_id] != event:
                    raise ValueError(f"conflicting records for event_id {event_id!r}")
                duplicates += 1
                continue
            seen[event_id] = event
            if not start <= accessed_at < end:
                outside += 1
                continue
            reads[object_id] += 1
            normalized_events.append({
                "event_id": event_id, "object_id": object_id, "accessed_at": utc_text(accessed_at),
            })
        except ValueError as error:
            errors.append(f"{location}: {error}")

    report.update({
        "inventory_objects": len(objects),
        "unique_events_in_window": len(normalized_events),
        "duplicates_removed": duplicates,
        "unique_events_outside_window": outside,
    })
    if errors:
        return None, report

    verified_zero = unknown = 0
    for object_id, item in objects.items():
        observed = reads[object_id]
        verified = item["window_coverage"] == "complete"
        item["observed_read_count"] = observed
        item["verified_read_count"] = observed if verified else None
        verified_zero += verified and observed == 0
        unknown += not verified
    report.update({
        "status": "valid",
        "verified_zero_read_objects": verified_zero,
        "unknown_coverage_objects": unknown,
    })
    return {
        "schema_version": SCHEMA_VERSION,
        "analysis_window": window,
        "objects": list(objects.values()),
        "access_events": normalized_events,
    }, report


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inventory", type=Path, required=True)
    parser.add_argument("--events", type=Path, required=True)
    parser.add_argument("--window-start", required=True)
    parser.add_argument("--window-end", required=True)
    parser.add_argument("--output-dir", type=Path, default=Path("output/external"))
    args = parser.parse_args()
    dataset_path = args.output_dir / "dataset.json"
    report_path = args.output_dir / "validation-report.json"
    paths = [args.inventory, args.events, dataset_path, report_path]
    if len({path.resolve() for path in paths}) != len(paths):
        parser.error("Input and output paths must be distinct")
    try:
        with (
            args.inventory.open(newline="", encoding="utf-8-sig") as inventory,
            args.events.open(newline="", encoding="utf-8-sig") as events,
        ):
            dataset, report = import_dataset(
                inventory, events, window_start=args.window_start, window_end=args.window_end,
            )
        args.output_dir.mkdir(parents=True, exist_ok=True)
        if dataset is not None:
            write_json(dataset_path, dataset)
        write_json(report_path, report)
    except OSError as error:
        parser.exit(1, f"Import failed: {error}\n")
    if dataset is None:
        parser.exit(1, f"Validation failed. Report: {report_path.resolve()}\n")
    print(dataset_path.resolve())
    print(report_path.resolve())


if __name__ == "__main__":
    main()
