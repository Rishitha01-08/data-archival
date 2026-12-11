"""Run chronological, credential-free S3 Standard and Flexible Retrieval replays."""

import argparse
import csv
import json
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from pathlib import Path

from aws_s3_adapter import AwsS3Adapter
from import_external import write_json
from replay_workloads import DAY, GIB, generated_workload, hand_workload


STANDARD = "STANDARD"
ARCHIVE = "GLACIER"
REGION = "us-east-1"
METHODS = ("always_standard", "fixed_age", "fixed_inactivity", "cost_aware")
AGE_DAYS = 30
INACTIVE_DAYS = 30
LOOKBACK_DAYS = 30
COPY_DAYS = 2
BLOCK_REASONS = ("hold", "retrieval_delay", "minimum_size", "minimum_retention")
COMPONENTS = (
    "storage", "archive_metadata", "get_requests", "restore_requests", "retrieval_bytes",
    "restored_copy_storage", "transition", "early_exit",
    "outstanding_minimum_storage", "outstanding_restored_copy",
)


@dataclass
class ObjectState:
    spec: dict
    tier: str = STANDARD
    entered: int = 0
    billed_until: int = 0
    restore_ready: int = 0
    copy_expires: int = 0
    deleted: bool = False
    reads: list[int] = field(default_factory=list)
    pending_reads: list[dict] = field(default_factory=list)


class Replay:
    def __init__(self, adapter, workload, method, start_date):
        self.adapter = adapter
        self.workload = workload
        self.method = method
        self.start_date = start_date
        self.objects = {obj["object_id"]: ObjectState(obj) for obj in workload["objects"]}
        self.cost = Counter({component: Decimal(0) for component in COMPONENTS})
        self.details = []
        self.wait = adapter.restore_minutes[ARCHIVE]
        adapter.validate_snapshot()
        self.get_rates = {tier: adapter.price(REGION, tier, "get_per_request") for tier in (STANDARD, ARCHIVE)}
        self.standard_storage = adapter.price(REGION, STANDARD, "storage_per_gb_month")
        self.restore_fee = adapter.price(REGION, ARCHIVE, "restore_per_request")
        self.retrieval_rate = adapter.price(REGION, ARCHIVE, "retrieval_per_gb")
        self.transition_fee = adapter.price(REGION, ARCHIVE, "transition_per_request")
        adapter.price(REGION, ARCHIVE, "early_delete_per_gb_month")
        self.storage = {
            (tier, size): adapter.monthly_storage(REGION, tier, size)
            for size in {state.spec["size_bytes"] for state in self.objects.values()}
            for tier in (STANDARD, ARCHIVE)
        }

    def copy_cost(self, state, minutes):
        return Decimal(state.spec["size_bytes"]) / GIB * self.standard_storage * minutes / (30 * DAY)

    def accrue(self, state, minute):
        storage, metadata = self.storage[state.tier, state.spec["size_bytes"]]
        elapsed = Decimal(minute - state.billed_until) / (30 * DAY)
        self.cost["storage"] += storage * elapsed
        self.cost["archive_metadata"] += metadata * elapsed
        copy_minutes = max(0, min(minute, state.copy_expires) - max(state.billed_until, state.restore_ready))
        self.cost["restored_copy_storage"] += self.copy_cost(state, copy_minutes)
        state.billed_until = minute

    def retrieval_cost(self, state):
        return Decimal(state.spec["size_bytes"]) / GIB * self.retrieval_rate

    def minimum_cost(self, state, minute):
        remaining = self.adapter.minimum_days[state.tier] * DAY - (minute - state.entered)
        policy = {"current_storage_class": state.tier, "region": REGION}
        return self.adapter.minimum_duration_charge(
            policy, state.spec["size_bytes"], Decimal(remaining) / DAY,
        )

    def wants_archive(self, state, minute):
        if self.method == "always_standard":
            return False
        if self.method == "fixed_age":
            return minute - state.spec["created_minute"] >= AGE_DAYS * DAY
        if self.method == "fixed_inactivity":
            last_read = state.reads[-1] if state.reads else 0
            return minute - last_read >= INACTIVE_DAYS * DAY
        if minute < LOOKBACK_DAYS * DAY:
            return False

        lookback = [time for time in state.reads if minute - LOOKBACK_DAYS * DAY <= time < minute]
        expires = -1
        restores = 0
        for time in lookback:
            if time >= expires:
                restores += 1
                expires = time + self.wait + COPY_DAYS * DAY
        standard, _ = self.storage[STANDARD, state.spec["size_bytes"]]
        archive, metadata = self.storage[ARCHIVE, state.spec["size_bytes"]]
        standard += len(lookback) * self.get_rates[STANDARD]
        archive += metadata + len(lookback) * self.get_rates[ARCHIVE]
        archive += restores * (
            self.restore_fee + self.retrieval_cost(state) + self.copy_cost(state, COPY_DAYS * DAY)
        )
        months = Decimal(self.adapter.minimum_days[ARCHIVE]) / 30
        return archive * months + self.transition_fee < standard * months

    def record(self, state, minute, kind, **fields):
        event = {"object_id": state.spec["object_id"], "minute": minute, "kind": kind, **fields}
        self.details.append(event)
        return event

    def decide(self, state, minute):
        if state.tier != STANDARD or not self.wants_archive(state, minute):
            return
        block = self.archive_block(state, minute)
        if block:
            code, reason = block
            self.record(state, minute, "blocked_transition", rule=code, reason=reason)
            return
        self.accrue(state, minute)
        state.tier, state.entered = ARCHIVE, minute
        self.cost["transition"] += self.transition_fee
        self.record(state, minute, "transition", source=STANDARD, destination=ARCHIVE)

    def archive_block(self, state, minute):
        if state.spec["on_hold"]:
            return "hold", "Object is on hold."
        policy = {
            **state.spec, "region": REGION, "current_storage_class": state.tier,
            "minimum_retention_days": max(0, state.spec["minimum_retention_days"] - minute // DAY),
        }
        return self.adapter.transition_block(policy, state.spec["size_bytes"], ARCHIVE)

    def record_violation(self, state, minute, source, rule, *, tier=None):
        tier = state.tier if tier is None else tier
        timestamp = datetime.combine(self.start_date, time(), tzinfo=timezone.utc) + timedelta(minutes=minute)
        self.record(
            state, minute, "policy_violation", timestamp_utc=timestamp.isoformat(),
            violation_source=source, rule=rule, rule_origin="initial_inventory",
            initial_storage_class=STANDARD, storage_class=tier,
            storage_class_origin="initial_inventory" if tier == STANDARD else "policy_action",
            class_entry_minute=0 if tier == STANDARD else state.entered,
            initial_on_hold=state.spec["on_hold"],
            retention_until_minute=state.spec["minimum_retention_days"] * DAY,
        )

    def read(self, state, minute):
        state.reads.append(minute)
        source = "standard"
        wait = 0
        if state.tier == ARCHIVE:
            if minute >= state.copy_expires:
                self.accrue(state, minute)
                state.restore_ready = minute + self.wait
                state.copy_expires = state.restore_ready + COPY_DAYS * DAY
                self.cost["restore_requests"] += self.restore_fee
                self.cost["retrieval_bytes"] += self.retrieval_cost(state)
                self.record(state, minute, "restore", ready_minute=state.restore_ready,
                            expires_minute=state.copy_expires)
                source = "restore_started"
            elif minute < state.restore_ready:
                source = "pending_restore"
            else:
                source = "restored_copy"
            wait = max(0, state.restore_ready - minute)
        self.cost["get_requests"] += self.get_rates[state.tier]
        outcome = self.record(
            state, minute, "read", source=source, wait_minutes=wait,
            missed_target=wait > state.spec["maximum_retrieval_minutes"],
        )
        if wait:
            if source == "restore_started":
                state.pending_reads.clear()
            state.pending_reads.append(outcome)

    def delete(self, state, minute):
        self.accrue(state, minute)
        self.cost["early_exit"] += self.minimum_cost(state, minute)
        for outcome in state.pending_reads:
            if outcome["minute"] + outcome["wait_minutes"] > minute:
                self.cost["get_requests"] -= self.get_rates[ARCHIVE]
                outcome.update(canceled=True, wait_minutes=None, missed_target=True)
        if state.spec["on_hold"]:
            self.record_violation(state, minute, "workload_deletion", "hold")
        if minute < state.spec["minimum_retention_days"] * DAY:
            self.record_violation(state, minute, "workload_deletion", "minimum_retention")
        state.deleted = True
        self.record(state, minute, "delete", storage_class=state.tier)

    def run(self):
        end = self.workload["duration_minutes"]
        next_decision = 0
        previous = -1
        for event in self.workload["events"]:
            minute = event["minute"]
            if not previous <= minute < end or minute < 0:
                raise ValueError("Workload events must be in chronological order within the replay window")
            previous = minute
            while next_decision <= minute:
                for state in self.objects.values():
                    if not state.deleted:
                        self.decide(state, next_decision)
                next_decision += DAY
            state = self.objects[event["object_id"]]
            if state.deleted:
                raise ValueError(f"Event after deletion for {event['object_id']}")
            if event["kind"] == "read":
                self.read(state, minute)
            elif event["kind"] == "delete":
                self.delete(state, minute)
            else:
                raise ValueError(f"Unknown workload event {event['kind']!r}")
        while next_decision < end:
            for state in self.objects.values():
                if not state.deleted:
                    self.decide(state, next_decision)
            next_decision += DAY
        for state in self.objects.values():
            if not state.deleted:
                self.accrue(state, end)
                self.cost["outstanding_minimum_storage"] += self.minimum_cost(state, end)
                copy_minutes = max(0, state.copy_expires - max(end, state.restore_ready))
                self.cost["outstanding_restored_copy"] += self.copy_cost(state, copy_minutes)
        for event in [event for event in self.details if event["kind"] == "transition"]:
            state = self.objects[event["object_id"]]
            block = self.archive_block(state, event["minute"])
            if block:
                self.record_violation(state, event["minute"], "policy_action", block[0], tier=event["destination"])
        self.details.sort(key=lambda event: event["minute"])
        return self.summary(), self.details

    def summary(self):
        counts = Counter(event["kind"] for event in self.details)
        reads = [event for event in self.details if event["kind"] == "read"]
        violations = Counter(
            (event["violation_source"], event["rule"])
            for event in self.details if event["kind"] == "policy_violation"
        )
        blocked_attempts = Counter()
        blocked_objects = defaultdict(set)
        for event in self.details:
            if event["kind"] == "blocked_transition":
                blocked_attempts[event["rule"]] += 1
                blocked_objects[event["rule"]].add(event["object_id"])
        outstanding = self.cost["outstanding_minimum_storage"] + self.cost["outstanding_restored_copy"]
        total = sum(self.cost.values())
        return {
            "method": self.method,
            **{f"{name}_usd": f"{cost:.10f}" for name, cost in self.cost.items()},
            "accrued_usd": f"{total - outstanding:.10f}",
            "total_with_commitments_usd": f"{total:.10f}",
            "reads": len(reads), "transitions": counts["transition"], "restores": counts["restore"],
            "restored_copy_hits": sum(event["source"] == "restored_copy" for event in reads),
            "total_restore_wait_minutes": sum(event["wait_minutes"] or 0 for event in reads),
            "missed_retrieval_targets": sum(event["missed_target"] for event in reads),
            "canceled_reads": sum(event.get("canceled", False) for event in reads),
            "workload_retention_breaches": violations["workload_deletion", "minimum_retention"],
            "workload_hold_breaches": violations["workload_deletion", "hold"],
            "policy_action_violations": counts["policy_violation"] - sum(
                violations["workload_deletion", rule] for rule in ("hold", "minimum_retention")
            ),
            "blocked_transition_attempts": counts["blocked_transition"],
            "distinct_blocked_objects": len(set().union(*blocked_objects.values())),
            **{f"blocked_attempts_{rule}": blocked_attempts[rule] for rule in BLOCK_REASONS},
            **{f"blocked_objects_{rule}": len(blocked_objects[rule]) for rule in BLOCK_REASONS},
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prices", type=Path, default=Path("pricing/aws-s3-us-east-1.json"))
    parser.add_argument("--output-dir", type=Path, default=Path("output/policy-replay"))
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    snapshot = json.loads(args.prices.read_text(encoding="utf-8"))
    adapter = AwsS3Adapter(snapshot)
    start_date = date.fromisoformat(snapshot["snapshot_date"])
    args.output_dir.mkdir(parents=True, exist_ok=True)
    summaries, details = [], {}
    workloads = {"hand": hand_workload(), "generated": generated_workload(args.seed)}
    for name, workload in workloads.items():
        details[name] = {}
        for method in METHODS:
            summary, events = Replay(adapter, workload, method, start_date).run()
            summaries.append({"workload": name, **summary})
            details[name][method] = events
    summary_path = args.output_dir / "summary.csv"
    detail_path = args.output_dir / "events.json"
    workloads_path = args.output_dir / "workloads.json"
    violations_path = args.output_dir / "violations.csv"
    with summary_path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=list(summaries[0]))
        writer.writeheader()
        writer.writerows(summaries)
    write_json(detail_path, details)
    violation_fields = (
        "workload", "method", "object_id", "minute", "timestamp_utc", "violation_source", "rule",
        "rule_origin", "initial_storage_class", "storage_class", "storage_class_origin",
        "class_entry_minute", "initial_on_hold", "retention_until_minute",
    )
    with violations_path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=violation_fields, extrasaction="ignore")
        writer.writeheader()
        for workload, methods in details.items():
            for method, events in methods.items():
                writer.writerows(
                    {"workload": workload, "method": method, **event}
                    for event in events if event["kind"] == "policy_violation"
                )
    write_json(workloads_path, {
        "start_date_utc": start_date.isoformat(), "region": REGION, "pricing_snapshot": snapshot,
        "age_days": AGE_DAYS, "inactivity_days": INACTIVE_DAYS, "lookback_days": LOOKBACK_DAYS,
        "restore_wait_minutes": adapter.restore_minutes[ARCHIVE], "restored_copy_days": COPY_DAYS,
        "workloads": workloads,
    })
    for path in (summary_path, detail_path, workloads_path, violations_path):
        print(path.resolve())


if __name__ == "__main__":
    main()
