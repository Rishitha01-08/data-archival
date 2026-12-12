"""Run a chronological, synthetic object forecasting comparison."""

import argparse
from collections import defaultdict
from pathlib import Path

from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from forecast import scores
from import_external import write_json
from object_forecast import FEATURE_NAMES, HISTORY_DAYS, HORIZON_DAYS, features
from replay_workloads import BENCHMARK_SCENARIOS, DAY, generated_workload


PERIODS = {"train": (28, 70), "validation": (70, 105), "test": (105, 150)}


def examples(workload, split):
    """Include only rows with a full history and a target inside the split and object lifetime."""
    start, end = split
    daily = defaultdict(lambda: [0] * (workload["duration_minutes"] // DAY))
    deleted = {}
    for event in workload["events"]:
        day = event["minute"] // DAY
        if event["kind"] == "read":
            daily[event["object_id"]][day] += 1
        else:
            deleted[event["object_id"]] = day
    for obj in workload["objects"]:
        object_id = obj["object_id"]
        for decision in range(max(start, HISTORY_DAYS), min(end, deleted.get(object_id, end)) - HORIZON_DAYS + 1, 7):
            counts = daily[object_id]
            history = counts[decision - HISTORY_DAYS:decision]
            active_weeks = sum(any(history[i:i + 7]) for i in range(0, HISTORY_DAYS, 7))
            yield (features(history, obj["size_bytes"]), int(any(counts[decision:decision + HORIZON_DAYS])),
                   1 - (1 - active_weeks / 4) ** 4)


def train():
    workloads = [generated_workload(seed, scenario=scenario)
                 for scenario in BENCHMARK_SCENARIOS for seed in range(42, 47)]
    datasets = {
        name: list(zip(*(row for workload in workloads for row in examples(workload, period)), strict=True))
        for name, period in PERIODS.items()
    }
    train_x, train_y, _ = datasets["train"]
    val_x, val_y, _ = datasets["validation"]
    candidates = []
    for c in (0.01, 0.1, 1, 10):
        model = make_pipeline(StandardScaler(), LogisticRegression(C=c, max_iter=1000))
        model.fit(train_x, train_y)
        metric = scores(val_y, model.predict_proba(val_x)[:, 1])
        candidates.append((c, model, metric))
    c, model, _ = min(candidates, key=lambda row: (-row[2]["average_precision"], row[2]["brier_score"], row[0]))
    scaler, regression = model.steps[0][1], model.steps[1][1]
    artifact = {
        "kind": "synthetic_object_demo", "features": list(FEATURE_NAMES), "horizon_days": HORIZON_DAYS,
        "means": scaler.mean_.tolist(), "scales": scaler.scale_.tolist(),
        "weights": regression.coef_[0].tolist(), "intercept": float(regression.intercept_[0]), "C": c,
    }
    metrics = {"kind": artifact["kind"], "target_periods_days": PERIODS, "selected_C": c}
    for name in ("validation", "test"):
        x, target, baseline = datasets[name]
        metrics[name] = {"rows": len(target), "positive_rate": sum(target) / len(target),
                         "frequency": scores(target, baseline),
                         "logistic": scores(target, model.predict_proba(x)[:, 1])}
    return artifact, metrics


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=Path("output/object-forecast"))
    args = parser.parse_args()
    artifact, metrics = train()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    write_json(args.output_dir / "model.json", artifact)
    write_json(args.output_dir / "metrics.json", metrics)
    print((args.output_dir / "metrics.json").resolve())


if __name__ == "__main__":
    main()
