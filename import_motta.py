"""Validate and normalize weekly namespace measurements from the Motta trace."""

import argparse
import csv
import json
import re
from decimal import Decimal, InvalidOperation
from pathlib import Path


def read_matrix(path):
    with path.open(encoding="utf-8-sig") as source:
        header = source.readline().split()
        weeks = header[1:]
        if header[:1] != ["NameSpace"] or not weeks or len(set(weeks)) != len(weeks):
            raise ValueError(f"{path.name}: invalid namespace or week header")
        rows = {}
        for line_number, line in enumerate(source, start=2):
            fields = line.split()
            if len(fields) != len(header) or fields[0] in rows:
                raise ValueError(f"{path.name}:{line_number}: invalid width or duplicate ID")
            rows[fields[0]] = fields[1:]
    if not rows:
        raise ValueError(f"{path.name}: no namespace rows")
    return weeks, rows


def whole_number(value, field):
    try:
        number = Decimal(value)
    except InvalidOperation as error:
        raise ValueError(f"{field}: invalid value {value!r}") from error
    if not number.is_finite() or number < 0 or number != number.to_integral_value():
        raise ValueError(f"{field}: expected a nonnegative whole number, got {value!r}")
    return int(number)


def week_key(label):
    if not re.fullmatch(r"(0[0-9]|[1-4][0-9]|5[0-3])_[0-9]{4}", label):
        raise ValueError(f"Invalid source week label: {label!r}")
    week, year = map(int, label.split("_"))
    return year, week


def load_population(data_dir, population):
    weeks, access = read_matrix(data_dir / f"access_{population}.txt")
    volume_weeks, volume = read_matrix(data_dir / f"vol_bytes_{population}.txt")
    target_weeks, targets = read_matrix(data_dir / f"target_{population}.txt")
    if weeks != sorted(weeks, key=week_key):
        raise ValueError(f"{population}: weeks are not in chronological order")
    if weeks != volume_weeks or weeks != target_weeks:
        raise ValueError(f"{population}: week columns do not match")
    if access.keys() != volume.keys() or access.keys() != targets.keys():
        raise ValueError(f"{population}: namespace IDs do not match")

    rows = []
    for namespace, counts in access.items():
        for index, (week, count, size, target) in enumerate(
            zip(weeks, counts, volume[namespace], targets[namespace], strict=True)
        ):
            reads = whole_number(count, f"{population}/{namespace}/{week} access count")
            size_bytes = whole_number(size, f"{population}/{namespace}/{week} volume")
            if whole_number(target, f"{population}/{namespace}/{week} target") != int(reads > 0):
                raise ValueError(f"{population}/{namespace}/{week}: target disagrees with access")
            rows.append((population, namespace, index, week, reads, size_bytes))

    summary = {
        "population": population,
        "namespaces": len(access),
        "weeks": len(weeks),
        "first_week": weeks[0],
        "last_week": weeks[-1],
        "namespace_weeks": len(rows),
        "positive_access_zero_volume": sum(reads > 0 and size == 0 for *_, reads, size in rows),
        "namespaces_with_no_access": len(access) - len({row[1] for row in rows if row[4] > 0}),
    }
    return rows, summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, help="Optional normalized CSV destination")
    args = parser.parse_args()
    try:
        results = [load_population(args.data_dir, population) for population in ("Pop1", "Pop2")]
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            with args.output.open("w", encoding="utf-8", newline="") as destination:
                writer = csv.writer(destination)
                writer.writerow(("population", "namespace", "week_index", "source_week",
                                 "access_count", "namespace_volume_bytes"))
                for rows, _ in results:
                    writer.writerows(rows)
        print(json.dumps([summary for _, summary in results], indent=2))
    except (OSError, ValueError) as error:
        parser.exit(1, f"Import failed: {error}\n")


if __name__ == "__main__":
    main()
