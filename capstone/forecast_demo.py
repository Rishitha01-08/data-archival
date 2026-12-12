"""Offline synthetic stream and decision reports for the forecasting dashboard."""

import json
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path

from aws_s3_adapter import AwsS3Adapter
from decision_queue import attach_actions
from object_forecast import HISTORY_DAYS, HORIZON_DAYS, predict
from recommend_external import recommend_dataset


ROOT = Path(__file__).resolve().parent.parent
START = datetime(2026, 11, 3, tzinfo=timezone.utc)
END_DAY = 42
GIB = 2 ** 30
OBJECTS = {
    "backup/monthly": (100 * GIB, False, 720, True),
    "exports/analytics": (20 * GIB, False, 720, True),
    "finance/hold": (2 * GIB, True, 720, True),
    "app/interactive": (10 * GIB, False, 30, True),
    "legacy/untracked": (50 * GIB, False, 720, False),
}


@lru_cache(maxsize=1)
def artifacts():
    paths = ("fixtures/synthetic-object-forecast-model.json", "fixtures/synthetic-object-forecast-metrics.json",
             "pricing/aws-s3-us-east-1.json")
    return tuple(json.loads((ROOT / path).read_text(encoding="utf-8")) for path in paths)


def observed_batch(day):
    at = (START + timedelta(days=day, hours=12)).isoformat()
    counts = {"backup/monthly": int(day in {5, 34}), "exports/analytics": 4 if day >= 29 else int(day % 14 == 5),
              "finance/hold": int(day % 9 == 0), "app/interactive": 2}
    return [{"object_id": key, "accessed_at": at, "reads": count}
            for key, count in counts.items() if count]


def dashboard(batches, cutoff, saved):
    model, metrics, prices = artifacts()
    first_day = cutoff - HISTORY_DAYS
    first, end = (START + timedelta(days=day) for day in (first_day, cutoff))
    counts = defaultdict(lambda: [0] * HISTORY_DAYS)
    active_days = defaultdict(list)
    for day, observations in batches:
        if first_day <= day < cutoff:
            for row in observations:
                key = row["object_id"]
                counts[key][day - first_day] += row["reads"]
                active_days[key].append(day)

    inventory, policies, workloads, forecasts = [], {}, {}, {}
    for key, (size, hold, delay, verified) in OBJECTS.items():
        daily = counts[key]
        reads = sum(daily)
        inventory.append({
            "object_id": key, "size_bytes": size, "window_coverage": "complete" if verified else "unknown",
            "verified_read_count": reads if verified else None,
        })
        policies[key] = {
            "object_id": key, "provider": "aws-s3", "region": "us-east-1", "current_storage_class": "STANDARD",
            "class_entry_date": "", "on_hold": str(hold).lower(), "minimum_retention_days": "180",
            "maximum_retrieval_minutes": str(delay),
        }
        restores, next_restore_day = 0, -1
        for day in active_days[key]:
            if day >= next_restore_day:
                restores += 1
                next_restore_day = day + 3
        workloads[key] = {
            "basis": "scenario", "restore_requests": str(restores), "retrieved_bytes": str(restores * size),
            "restored_copy_byte_days": str(restores * size * 2), "additional_get_requests": "0",
        }
        if verified:
            weekly = [sum(daily[i:i + 7]) for i in range(0, HISTORY_DAYS, 7)]
            forecasts[key] = {
                "probability_of_any_read": predict(model, daily, size),
                "weekly_reads": weekly, "active_days": len(active_days[key]),
                "days_since_last_read": cutoff - 1 - max(active_days[key]) if active_days[key] else None,
            }
    window = {"start": first.isoformat(), "end": end.isoformat()}
    dataset = {"schema_version": "1", "analysis_window": window, "objects": inventory}
    queue = attach_actions(recommend_dataset(dataset, policies, {"aws-s3": AwsS3Adapter(prices, workloads)}), forecasts)
    return {
        "mode": "synthetic_replay", "saved": saved, "cutoff": cutoff, "can_advance": cutoff < END_DAY,
        "window": window, "forecast_end": (end + timedelta(days=HORIZON_DAYS)).isoformat(),
        "horizon_days": HORIZON_DAYS, "metrics": metrics, "price_date": prices["snapshot_date"],
        "recommendations": queue, "reads_last_batch": sum(row["reads"] for row in observed_batch(cutoff - 1)),
        "recent_batches": [
            {"date": (START + timedelta(days=day)).date().isoformat(),
             "reads": sum(row["reads"] for row in events), "objects": len(events)}
            for day, events in batches[-7:]
        ],
    }
