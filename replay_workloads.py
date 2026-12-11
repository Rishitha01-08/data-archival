"""Reproducible synthetic object workloads for storage policy replay."""

from random import Random


DAY = 1440
GIB = 2 ** 30
BENCHMARK_SCENARIOS = {
    "cold_heavy": {
        "cold-a": "cold", "cold-b": "cold", "cold-c": "cold",
        "periodic": "periodic", "seasonal": "seasonal",
    },
    "bursty": {
        "weekly-a": "weekly-burst", "weekly-b": "weekly-burst", "seasonal": "seasonal",
        "late-burst": "late-burst", "hot": "hot",
    },
    "mixed": {pattern: pattern for pattern in ("hot", "weekly-burst", "seasonal", "periodic", "cold")},
}


def object_spec(object_id, size_bytes, *, age_days=0, hold=False, delay=300, retention=180):
    return {
        "object_id": object_id, "size_bytes": size_bytes, "created_minute": -age_days * DAY,
        "on_hold": hold, "maximum_retrieval_minutes": delay, "minimum_retention_days": retention,
    }


def hand_workload():
    return {
        "duration_minutes": 10 * DAY,
        "objects": [
            object_spec("early-exit", GIB, age_days=45),
            object_spec("survivor", GIB, age_days=45),
            object_spec("held", GIB, age_days=45, hold=True),
            object_spec("fast", GIB, age_days=45, delay=30),
        ],
        "events": [
            {"minute": minute, "object_id": object_id, "kind": kind}
            for minute, object_id, kind in [
                (DAY, "early-exit", "read"),
                (DAY + 60, "early-exit", "read"),
                (DAY + 360, "early-exit", "read"),
                (DAY + 360, "held", "read"),
                (DAY + 360, "fast", "read"),
                (2 * DAY, "early-exit", "delete"),
            ]
        ],
    }


def generated_workload(seed=42, *, scenario="mixed"):
    rng = Random(seed)
    duration_days = 150
    objects, events = [], []
    for size_name, size in [("small", 64 * 1024), ("medium", GIB), ("large", 100 * GIB)]:
        for cohort, pattern in BENCHMARK_SCENARIOS[scenario].items():
            for replica in range(4):
                object_id = f"{size_name}-{cohort}-{replica}"
                objects.append(object_spec(
                    object_id, size, age_days=replica * 15, hold=replica == 3,
                    delay=60 if replica == 2 else 300, retention=60 if replica == 1 else 180,
                ))
                delete_day = 95 if replica == 0 else duration_days
                if delete_day < duration_days:
                    events.append({"minute": delete_day * DAY, "object_id": object_id, "kind": "delete"})
                for day in range(delete_day):
                    if pattern == "hot":
                        reads = 1 + rng.randrange(3)
                    elif pattern == "weekly-burst":
                        reads = 5 if day % 7 == replica else 0
                    elif pattern == "seasonal":
                        reads = 3 if 70 <= day < 85 else 0
                    elif pattern == "periodic":
                        reads = int(day % 21 == 12 + replica)
                    elif pattern == "late-burst":
                        reads = 4 if 40 <= day < 65 else int(day % 21 == 12 + replica)
                    else:
                        reads = int(rng.random() < 0.015)
                    base = rng.randrange(DAY - 120)
                    for read in range(reads):
                        events.append({
                            "minute": day * DAY + base + 20 * read, "object_id": object_id, "kind": "read",
                        })
    return {
        "seed": seed, "duration_minutes": duration_days * DAY, "objects": objects,
        "events": sorted(events, key=lambda event: event["minute"]),
    }
