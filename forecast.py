"""Run validation or the frozen final test for weekly namespace forecasting."""

import argparse
import csv
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import joblib
import numpy as np
import sklearn
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import FunctionTransformer, StandardScaler


SPLITS = {
    "Pop1": {"train": (0, 15), "validation": (16, 23), "test": (24, 31)},
    "Pop2": {"train": (0, 23), "validation": (24, 35), "test": (36, 47)},
}
WEEK_ENDPOINTS = {
    "Pop1": [("39_2013", "01_2014"), ("02_2014", "09_2014"), ("10_2014", "17_2014")],
    "Pop2": [("27_2013", "50_2013"), ("51_2013", "09_2014"), ("10_2014", "21_2014")],
}
HISTORY = 4
HORIZON = 4
C_VALUES = (0.01, 0.1, 1, 10)
FROZEN_C = {"Pop1": 10, "Pop2": 0.01}
EXPECTED_FINAL_TEST_ROWS = {"Pop1": 63795, "Pop2": 44586}


def load_counts(path):
    """Return a namespace-by-week count matrix for each population."""
    labels = {population: {} for population in SPLITS}
    counts = {population: {} for population in SPLITS}
    week_counts = {
        population: splits["test"][1] + 1 for population, splits in SPLITS.items()
    }
    with path.open(newline="", encoding="utf-8-sig") as source:
        for row in csv.DictReader(source):
            population = row["population"]
            namespace = row["namespace"]
            index = int(row["week_index"])
            count = int(row["access_count"])
            label = row["source_week"]
            if population not in SPLITS or not namespace or count < 0:
                raise ValueError(f"Invalid population, namespace or count: {row}")
            width = week_counts[population]
            if not 0 <= index < width or labels[population].setdefault(index, label) != label:
                raise ValueError(f"{population}: invalid week index or label at {index}")
            series = counts[population].setdefault(namespace, [None] * width)
            if series[index] is not None:
                raise ValueError(f"{population}/{namespace}: duplicate week {index}")
            series[index] = count

    matrices = {}
    for population, splits in SPLITS.items():
        weeks = labels[population]
        series = list(counts[population].values())
        if len(weeks) != week_counts[population] or any(None in row for row in series):
            raise ValueError(f"{population}: incomplete weekly history")
        endpoints = [(weeks[start], weeks[end]) for start, end in splits.values()]
        if endpoints != WEEK_ENDPOINTS[population] or len(set(weeks.values())) != len(weeks):
            raise ValueError(f"{population}: week labels do not match the experiment protocol")
        matrices[population] = np.asarray(series, dtype=np.int64)
    return matrices


def decision_weeks(split):
    start, end = split
    return range(max(HISTORY - 1, start - 1), end - HORIZON + 1)


def examples(counts, split):
    """Build ordered count lags and binary labels in namespace-major order."""
    starts = np.asarray(list(decision_weeks(split)), dtype=int) - (HISTORY - 1)
    windows = np.lib.stride_tricks.sliding_window_view(counts, HISTORY + HORIZON, axis=1)
    windows = windows[:, starts, :]
    features = windows[..., :HISTORY].reshape(-1, HISTORY)
    target = (windows[..., HISTORY:] > 0).any(axis=-1).ravel()
    return features, target


def scores(target, probabilities):
    return {
        "average_precision": float(average_precision_score(target, probabilities)),
        "brier_score": float(brier_score_loss(target, probabilities)),
    }


def selection_key(candidate):
    return -candidate["average_precision"], candidate["brier_score"], candidate["C"]


def fit_logistic(features, target, c):
    model = make_pipeline(
        FunctionTransformer(np.log1p),
        StandardScaler(),
        LogisticRegression(C=c, solver="lbfgs", max_iter=1000),
    )
    return model.fit(features, target)


def historical_frequency(features):
    frequency = (features > 0).mean(axis=1)
    return 1 - (1 - frequency) ** HORIZON


def validate_population(counts, splits):
    train_x, train_y = examples(counts, splits["train"])
    validation_x, validation_y = examples(counts, splits["validation"])
    baseline = scores(validation_y, historical_frequency(validation_x))
    candidates = []
    fits = {}
    for c in C_VALUES:
        model = fit_logistic(train_x, train_y, c)
        probabilities = model.predict_proba(validation_x)[:, 1]
        candidates.append({"C": c, **scores(validation_y, probabilities)})
        fits[c] = model

    selected = min(candidates, key=selection_key)
    return {
        "training_rows": int(train_y.size),
        "validation_rows": int(validation_y.size),
        "validation_positive_rate": float(validation_y.mean()),
        "historical_frequency": baseline,
        "logistic_candidates": candidates,
        "selected_logistic": selected,
    }, fits[selected["C"]]


def final_test(counts, input_path):
    results = {}
    for population, splits in SPLITS.items():
        train_x, train_y = examples(counts[population], splits["train"])
        test_x, test_y = examples(counts[population], splits["test"])
        expected = EXPECTED_FINAL_TEST_ROWS[population]
        if test_y.size != expected:
            raise ValueError(f"{population}: expected {expected:,} final-test rows, got {test_y.size:,}")
        c = FROZEN_C[population]
        model = fit_logistic(train_x, train_y, c)
        test_decisions = decision_weeks(splits["test"])
        results[population] = {
            "training_rows": int(train_y.size),
            "final_test_rows": int(test_y.size),
            "positive_targets": int(test_y.sum()),
            "positive_target_rate": float(test_y.mean()),
            "training_week_indices_inclusive": splits["train"],
            "final_test_week_indices_inclusive": splits["test"],
            "final_test_decision_indices_inclusive": [test_decisions[0], test_decisions[-1]],
            "historical_frequency": scores(test_y, historical_frequency(test_x)),
            "logistic_regression": {"C": c, **scores(test_y, model.predict_proba(test_x)[:, 1])},
        }
    with input_path.open("rb") as source:
        input_digest = hashlib.file_digest(source, "sha256").hexdigest()
    return {
        "protocol": "docs/experiment-protocol.md",
        "run_timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "input": str(input_path),
        "input_sha256": input_digest,
        "numpy_version": np.__version__,
        "scikit_learn_version": sklearn.__version__,
        "history_weeks": HISTORY,
        "target_weeks": HORIZON,
        "logistic_features": "Ordered log1p access counts, standardized on training rows",
        "logistic_settings": {"penalty": "l2", "solver": "lbfgs", "max_iter": 1000},
        "populations": results,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=Path("output/motta-weekly.csv"))
    parser.add_argument("--final-test", action="store_true", help="Score the reserved final-test split")
    args = parser.parse_args()
    output = Path("output")
    metrics_path = output / ("forecast-final-test.json" if args.final_test else "forecast-validation.json")
    models_path = output / "forecast-models.joblib"
    if args.input.resolve() in {metrics_path.resolve(), models_path.resolve()}:
        parser.error("Input path must differ from the forecast artifact paths")
    counts = load_counts(args.input)
    if args.final_test:
        results = final_test(counts, args.input)
        output.mkdir(exist_ok=True)
    else:
        results = {}
        models = {}
        for population, splits in SPLITS.items():
            results[population], models[population] = validate_population(counts[population], splits)
        output.mkdir(exist_ok=True)
        joblib.dump(models, models_path)
    report = json.dumps(results, indent=2) + "\n"
    metrics_path.write_text(report, encoding="utf-8")
    print(report, end="")


if __name__ == "__main__":
    main()
