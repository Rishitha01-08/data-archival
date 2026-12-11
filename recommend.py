"""Generate S3 archival recommendations using a synthetic cost model."""

import argparse
import csv
from collections import Counter
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path


@dataclass(frozen=True)
class Tier:
    retrieval_minutes: int
    storage_per_gb_month: Decimal
    retrieval_per_gb: Decimal

    def monthly_cost(self, size_gb: Decimal, reads: int) -> Decimal:
        return size_gb * (self.storage_per_gb_month + reads * self.retrieval_per_gb)


# Ordered from warmest to coldest. Rates and delays are demo inputs.
TIERS = {
    "STANDARD": Tier(0, Decimal("0.023"), Decimal("0")),
    "GLACIER_FLEXIBLE_RETRIEVAL": Tier(300, Decimal("0.0036"), Decimal("0.01")),
    "GLACIER_DEEP_ARCHIVE": Tier(720, Decimal("0.00099"), Decimal("0.02")),
}


@dataclass(frozen=True)
class CatalogObject:
    object_id: str
    size_gb: Decimal
    current_tier: str
    on_hold: bool
    max_retrieval_minutes: int


def read_catalog(path: Path) -> dict[str, CatalogObject]:
    objects = {}
    with path.open(newline="", encoding="utf-8-sig") as file:
        for row in csv.DictReader(file):
            object_id = row["object_id"]
            size = Decimal(row["size_gb"])
            tier = row["current_tier"]
            hold = row["on_hold"].strip().lower()
            delay = int(row["max_retrieval_minutes"])
            if not object_id or object_id in objects:
                raise ValueError(f"Missing or duplicate object ID: {object_id!r}")
            if not size.is_finite() or size < 0 or delay < 0:
                raise ValueError(f"{object_id}: size and retrieval limit must be nonnegative and finite")
            if tier not in TIERS or hold not in {"true", "false"}:
                raise ValueError(f"{object_id}: unknown tier or invalid on_hold value")
            objects[object_id] = CatalogObject(object_id, size, tier, hold == "true", delay)
    return objects


def count_reads(path: Path, objects: dict[str, CatalogObject], as_of: date) -> Counter:
    reads = Counter()
    start = as_of - timedelta(days=30)
    with path.open(newline="", encoding="utf-8-sig") as file:
        for row in csv.DictReader(file):
            object_id = row["object_id"]
            accessed_on = date.fromisoformat(row["accessed_on"])
            if object_id not in objects:
                raise ValueError(f"Access log references an unknown object: {object_id!r}")
            if start <= accessed_on < as_of:
                reads[object_id] += 1
    return reads


def recommend(obj: CatalogObject, reads: int) -> dict:
    tier_names = list(TIERS)
    colder = tier_names[tier_names.index(obj.current_tier) + 1:]
    eligible = [name for name in colder if TIERS[name].retrieval_minutes <= obj.max_retrieval_minutes]
    costs = {
        name: TIERS[name].monthly_cost(obj.size_gb, reads)
        for name in [obj.current_tier, *eligible]
    }
    chosen = obj.current_tier if obj.on_hold else min(costs, key=costs.__getitem__)
    if obj.on_hold:
        reason = "Object is on hold. Keep its current tier."
    elif chosen != obj.current_tier:
        reason = "Lower estimated monthly cost within the retrieval-delay limit."
    elif colder and not eligible:
        reason = "All colder tiers exceed the retrieval-delay limit."
    elif not colder:
        reason = "Object is already in the coldest modeled tier."
    else:
        reason = "Eligible colder tiers do not reduce estimated monthly cost."
    if not obj.on_hold and TIERS[obj.current_tier].retrieval_minutes > obj.max_retrieval_minutes:
        reason += " Current tier exceeds the retrieval-delay limit. Review manually."
    current_cost, chosen_cost = costs[obj.current_tier], costs[chosen]
    return {
        "object_id": obj.object_id,
        "current_tier": obj.current_tier,
        "recommended_tier": chosen,
        "reads_last_30_days": reads,
        "max_retrieval_minutes": obj.max_retrieval_minutes,
        "recommended_retrieval_minutes": TIERS[chosen].retrieval_minutes,
        "current_monthly_usd": f"{current_cost:.6f}",
        "recommended_monthly_usd": f"{chosen_cost:.6f}",
        "monthly_savings_usd": f"{current_cost - chosen_cost:.6f}",
        "reason": reason,
    }


FIELDS = (
    "object_id", "current_tier", "recommended_tier", "reads_last_30_days",
    "max_retrieval_minutes", "recommended_retrieval_minutes", "current_monthly_usd",
    "recommended_monthly_usd", "monthly_savings_usd", "reason",
)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path, required=True)
    parser.add_argument("--access-log", type=Path, required=True)
    parser.add_argument("--as-of", type=date.fromisoformat, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.output.resolve() in {args.catalog.resolve(), args.access_log.resolve()}:
            raise ValueError("Output path must differ from both input paths")
        objects = read_catalog(args.catalog)
        reads = count_reads(args.access_log, objects, args.as_of)
        rows = [recommend(obj, reads[obj.object_id]) for obj in objects.values()]
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open("w", newline="", encoding="utf-8") as file:
            writer = csv.DictWriter(file, fieldnames=FIELDS)
            writer.writeheader()
            writer.writerows(rows)
    except (OSError, csv.Error, ValueError, KeyError, InvalidOperation) as error:
        parser.exit(1, f"Error: {error}\n")
    print(args.output.resolve())


if __name__ == "__main__":
    main()
