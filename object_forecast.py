"""Object-level features and compact, dependency-free scoring."""

from collections import Counter
from datetime import timedelta
from math import exp, log1p


HISTORY_DAYS = 28
HORIZON_DAYS = 28
FEATURE_NAMES = ("reads_week_1", "reads_week_2", "reads_week_3", "reads_week_4",
                 "active_days", "days_since_read", "peak_daily_reads", "log_size_bytes")


def features(daily, size):
    """Use four ordered seven-day bins ending before the decision timestamp."""
    if len(daily) != HISTORY_DAYS:
        raise ValueError("Object forecasting requires 28 verified days")
    weekly = [log1p(sum(daily[start:start + 7])) for start in range(0, HISTORY_DAYS, 7)]
    recency = next((distance for distance, count in enumerate(reversed(daily)) if count), HISTORY_DAYS)
    return [*weekly, sum(count > 0 for count in daily), recency, log1p(max(daily)), log1p(size)]


def predict(model, daily, size):
    if model["features"] != list(FEATURE_NAMES) or model["horizon_days"] != HORIZON_DAYS:
        raise ValueError("Forecast model does not match the object feature contract")
    value = model["intercept"] + sum(
        weight * (feature - mean) / scale
        for feature, weight, mean, scale in zip(
            features(daily, size), model["weights"], model["means"], model["scales"], strict=True,
        )
    )
    return 1 / (1 + exp(-max(-700, min(700, value))))


def verified_daily_counts(times, start, end):
    days = Counter((value - start).days for value in times if start <= value < end)
    return [days[index] for index in range(HISTORY_DAYS)]


def feature_start(decision):
    return decision - timedelta(days=HISTORY_DAYS)
