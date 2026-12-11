"""AWS S3 Lifecycle eligibility and regional USD estimates."""

from datetime import date
from decimal import Decimal, InvalidOperation


class AwsS3Adapter:
    minimum_days = {"STANDARD": 0, "GLACIER": 90, "DEEP_ARCHIVE": 180}
    restore_minutes = {"STANDARD": 0, "GLACIER": 300, "DEEP_ARCHIVE": 720}
    transitions = {
        "STANDARD": ("GLACIER", "DEEP_ARCHIVE"),
        "GLACIER": ("DEEP_ARCHIVE",),
        "DEEP_ARCHIVE": (),
    }

    def __init__(self, snapshot, workloads=None):
        self.snapshot = snapshot
        self.workloads = workloads or {}

    def eligible(self, policy, size_bytes, decision_date):
        current = policy["current_storage_class"]
        if current not in self.transitions:
            raise ValueError(f"unsupported S3 storage class {current!r}")
        minimum = self.minimum_days[current]
        entry_date = policy["class_entry_date"]
        if minimum and entry_date is None:
            raise ValueError(f"class_entry_date is required for {current}")
        if entry_date is not None and entry_date > decision_date:
            raise ValueError("class_entry_date is after the decision date")
        if minimum and (decision_date - entry_date).days < minimum:
            reason = f"Current class minimum storage duration of {minimum} days has not elapsed."
            try:
                charge = self.early_exit_charge(policy, size_bytes, decision_date)
            except ValueError as error:
                reason += f" Early-exit charge unavailable: {error}."
            else:
                reason += f" Estimated payload charge if moved now: USD {charge:.8f}."
            return [], [reason]
        eligible, blocked = [], []
        if self.restore_minutes[current] > policy["maximum_retrieval_minutes"]:
            blocked.append(f"Current class {current} exceeds the modeled retrieval-delay limit.")
        for target in self.transitions[current]:
            block = self.transition_block(policy, size_bytes, target)
            if block:
                blocked.append(f"{target}: {block[1]}")
            else:
                eligible.append(target)
        return eligible, blocked

    def transition_block(self, policy, size_bytes, target):
        """Return the first target constraint in eligibility-check order."""
        if self.restore_minutes[target] > policy["maximum_retrieval_minutes"]:
            return "retrieval_delay", "modeled retrieval delay exceeds maximum_retrieval_minutes."
        if size_bytes < 128 * 1024:
            return "minimum_size", "object is below the default S3 Lifecycle size threshold."
        if policy["minimum_retention_days"] < self.minimum_days[target]:
            return "minimum_retention", "guaranteed remaining retention is shorter than its minimum storage duration."
        return None

    def price(self, region, storage_class, field):
        context = f"{region}/{storage_class}/{field}"
        unresolved = (self.snapshot or {}).get("missing_current_regional_offer_matches") or ()
        if f"{storage_class}/{field}" in unresolved:
            raise ValueError(f"no verified current regional offer rate for {context}")
        try:
            value = Decimal(str(self.snapshot["regions"][region][storage_class][field]))
        except (KeyError, TypeError, InvalidOperation) as error:
            raise ValueError(f"missing or invalid regional price for {context}") from error
        if not value.is_finite() or value < 0:
            raise ValueError(f"invalid regional price for {context}")
        return value

    def validate_snapshot(self):
        if self.snapshot is None:
            raise ValueError("missing AWS pricing snapshot")
        if not self.snapshot.get("source_urls") or self.snapshot.get("currency") != "USD":
            raise ValueError("AWS pricing snapshot requires sources and USD currency")
        try:
            date.fromisoformat(self.snapshot["snapshot_date"])
        except (KeyError, TypeError, ValueError) as error:
            raise ValueError("AWS pricing snapshot requires a valid snapshot_date") from error

    def pricing_issues(self, policy, storage_class, transition):
        required = [(storage_class, "storage_per_gb_month"), (storage_class, "get_per_request")]
        if storage_class != "STANDARD":
            required.extend([
                ("STANDARD", "storage_per_gb_month"),
                (storage_class, "restore_per_request"),
                (storage_class, "retrieval_per_gb"),
            ])
        if transition:
            required.append((storage_class, "transition_per_request"))
        issues = []
        for tier, field in required:
            try:
                self.validate_snapshot()
                self.price(policy["region"], tier, field)
            except ValueError as error:
                issues.append({"rate": f"{tier}/{field}", "reason": str(error)})
        return issues

    def early_exit_charge(self, policy, size_bytes, decision_date):
        current = policy["current_storage_class"]
        minimum = self.minimum_days[current]
        if not minimum:
            return Decimal(0)
        entry = policy["class_entry_date"]
        if entry is None or entry > decision_date:
            raise ValueError("a valid class_entry_date is required for early-exit billing")
        remaining = max(0, minimum - (decision_date - entry).days)
        return self.minimum_duration_charge(policy, size_bytes, Decimal(remaining))

    def minimum_duration_charge(self, policy, size_bytes, remaining_days):
        if remaining_days <= 0:
            return Decimal(0)
        self.validate_snapshot()
        rate = self.price(policy["region"], policy["current_storage_class"], "early_delete_per_gb_month")
        return Decimal(size_bytes) / (2 ** 30) * rate * remaining_days / 30

    def monthly_storage(self, region, storage_class, size_bytes):
        rate = self.price(region, storage_class, "storage_per_gb_month")
        storage = Decimal(size_bytes) / (2 ** 30) * rate
        metadata = Decimal(0)
        if storage_class != "STANDARD":
            standard_rate = self.price(region, "STANDARD", "storage_per_gb_month")
            metadata = (32 * rate + 8 * standard_rate) / (2 ** 20)
        return storage, metadata

    def restore_workload(self, object_id):
        row = self.workloads.get(object_id, {})
        if row.get("basis") not in {"observed", "scenario"}:
            raise ValueError("missing or invalid restore workload basis (observed or scenario)")
        counts = []
        for field in ("restore_requests", "retrieved_bytes", "restored_copy_byte_days",
                      "additional_get_requests"):
            value = row.get(field, "")
            if not value.isascii() or not value.isdecimal():
                raise ValueError(f"missing or invalid restore workload field {field}")
            counts.append(Decimal(value))
        return counts

    def quote(self, policy, storage_class, size_bytes, verified_reads, month_factor, transition):
        self.validate_snapshot()
        region = policy["region"]
        gb = Decimal(size_bytes) / (2 ** 30)
        storage, metadata = self.monthly_storage(region, storage_class, size_bytes)
        restore = retrieval = restored_copy = Decimal(0)
        get_requests = Decimal(verified_reads)
        if storage_class != "STANDARD":
            standard_rate = self.price(region, "STANDARD", "storage_per_gb_month")
            requests, retrieved_bytes, byte_days, additional_gets = self.restore_workload(policy["object_id"])
            get_requests += additional_gets
            restore = requests * month_factor * self.price(region, storage_class, "restore_per_request")
            retrieval = retrieved_bytes / (2 ** 30) * month_factor * self.price(
                region, storage_class, "retrieval_per_gb"
            )
            restored_copy = byte_days / (2 ** 30) / 30 * month_factor * standard_rate
        transition_fee = (
            self.price(region, storage_class, "transition_per_request") if transition else Decimal(0)
        )
        charges = {
            "storage": storage,
            "archive_metadata": metadata,
            "get_requests": get_requests * month_factor * self.price(region, storage_class, "get_per_request"),
            "restore_requests": restore,
            "retrieval_bytes": retrieval,
            "restored_copy_storage": restored_copy,
            "transition": transition_fee,
        }
        return {**charges, "total": sum(charges.values())}
