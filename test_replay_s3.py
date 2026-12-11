import json
import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path

from aws_s3_adapter import AwsS3Adapter
from replay_s3 import METHODS, Replay
from replay_workloads import DAY, GIB, generated_workload, hand_workload, object_spec


FIXTURE = Path(__file__).resolve().parent / "fixtures" / "synthetic-aws-s3-prices.json"


class PolicyReplayTests(unittest.TestCase):
    def replay(self, workload, method):
        adapter = AwsS3Adapter(json.loads(FIXTURE.read_text(encoding="utf-8")))
        return Replay(adapter, workload, method, date(2026, 12, 1)).run()

    def test_future_events_do_not_change_same_or_earlier_transitions(self):
        boundary = 30 * DAY
        common = {"duration_minutes": 40 * DAY, "objects": [object_spec("x", GIB)]}
        future_reads = [
            {"minute": boundary + offset, "object_id": "x", "kind": "read"}
            for offset in range(50)
        ]
        future_delete = [{"minute": boundary + 60, "object_id": "x", "kind": "delete"}]
        for method in METHODS:
            with self.subTest(method=method):
                _, before = self.replay({**common, "events": []}, method)
                _, after = self.replay({**common, "events": future_reads + future_delete}, method)
                transitions_before = [e for e in before if e["kind"] == "transition" and e["minute"] <= boundary]
                transitions_after = [e for e in after if e["kind"] == "transition" and e["minute"] <= boundary]
                self.assertEqual(transitions_before, transitions_after)
                self.assertEqual(len(transitions_after), int(method != "always_standard"))

    def test_cost_aware_uses_observed_reads(self):
        workload = {
            "duration_minutes": 31 * DAY, "objects": [object_spec("x", GIB)],
            "events": [
                {"minute": day * DAY, "object_id": "x", "kind": "read"}
                for day in range(30)
            ],
        }
        summary, _ = self.replay(workload, "cost_aware")
        self.assertEqual(summary["transitions"], 0)

    def test_hand_checked_costs_restore_reuse_and_commitments(self):
        summary, events = self.replay(hand_workload(), "fixed_age")
        self.assertEqual((summary["transitions"], summary["restores"], summary["restored_copy_hits"]), (2, 1, 1))
        reads = [event for event in events if event["object_id"] == "early-exit" and event["kind"] == "read"]
        self.assertEqual([event["wait_minutes"] for event in reads], [300, 240, 0])
        self.assertEqual(summary["workload_retention_breaches"], 1)
        self.assertEqual(summary["workload_hold_breaches"], 0)
        self.assertEqual(summary["policy_action_violations"], 0)
        self.assertEqual(summary["total_restore_wait_minutes"], 540)
        self.assertEqual(summary["blocked_transition_attempts"], 20)
        self.assertEqual(summary["distinct_blocked_objects"], 2)
        for rule in ("hold", "retrieval_delay"):
            self.assertEqual(summary[f"blocked_attempts_{rule}"], 10)
            self.assertEqual(summary[f"blocked_objects_{rule}"], 1)
        violation, = (event for event in events if event["kind"] == "policy_violation")
        self.assertEqual((violation["object_id"], violation["minute"]), ("early-exit", 2 * DAY))
        self.assertEqual(violation["violation_source"], "workload_deletion")
        self.assertEqual(violation["rule"], "minimum_retention")
        self.assertEqual(violation["rule_origin"], "initial_inventory")
        self.assertEqual(violation["storage_class_origin"], "policy_action")
        self.assertEqual(summary["missed_retrieval_targets"], 0)
        # Two 10-day Standard objects, and archive payload stored for 2 + 10 days.
        expected = {
            "storage": (Decimal(".02") * 20 + Decimal(".004") * 12) / 30,
            "archive_metadata": (32 * Decimal(".004") + 8 * Decimal(".02")) / 2 ** 20 * 12 / 30,
            "get_requests": Decimal(".000002") * 3 + Decimal(".000001") * 2,
            "restore_requests": Decimal(".0001"), "retrieval_bytes": Decimal(".01"),
            "restored_copy_storage": Decimal(".02") * 1140 / (30 * DAY),
            "transition": Decimal(".002"), "early_exit": Decimal(".004") * 88 / 30,
            "outstanding_minimum_storage": Decimal(".004") * 80 / 30,
            "outstanding_restored_copy": Decimal(0),
        }
        for field, amount in expected.items():
            self.assertEqual(summary[f"{field}_usd"], f"{amount:.10f}")
        self.assertEqual(summary["total_with_commitments_usd"], f"{sum(expected.values()):.10f}")
        always, _ = self.replay(hand_workload(), "always_standard")
        self.assertEqual(always["reads"], 5)
        self.assertEqual(always["restores"], 0)
        self.assertEqual(always["workload_retention_breaches"], 1)
        self.assertEqual(always["policy_action_violations"], 0)

    def test_input_deletion_can_breach_hold_and_retention_separately(self):
        workload = {
            "duration_minutes": DAY, "objects": [object_spec("held", GIB, hold=True)],
            "events": [{"minute": 1, "object_id": "held", "kind": "delete"}],
        }
        summary, events = self.replay(workload, "always_standard")
        self.assertEqual(summary["workload_retention_breaches"], 1)
        self.assertEqual(summary["workload_hold_breaches"], 1)
        self.assertEqual(summary["policy_action_violations"], 0)
        breaches = [event for event in events if event["kind"] == "policy_violation"]
        self.assertEqual({event["rule"] for event in breaches}, {"hold", "minimum_retention"})
        self.assertEqual({event["storage_class_origin"] for event in breaches}, {"initial_inventory"})

    def test_pending_copy_commitment_and_canceled_read(self):
        workload = {
            "duration_minutes": DAY, "objects": [object_spec("x", GIB, age_days=45)],
            "events": [{"minute": DAY - 60, "object_id": "x", "kind": "read"}],
        }
        survives, _ = self.replay(workload, "fixed_age")
        self.assertEqual(survives["restored_copy_storage_usd"], "0.0000000000")
        self.assertEqual(survives["outstanding_restored_copy_usd"], "0.0013333333")
        workload["events"].append({"minute": DAY - 30, "object_id": "x", "kind": "delete"})
        deleted, _ = self.replay(workload, "fixed_age")
        self.assertEqual(deleted["get_requests_usd"], "0.0000000000")
        self.assertEqual(deleted["outstanding_restored_copy_usd"], "0.0000000000")
        self.assertEqual(deleted["canceled_reads"], 1)
        self.assertEqual(deleted["missed_retrieval_targets"], 1)

    def test_generated_workloads_are_reproducible(self):
        workload = generated_workload(42)
        self.assertEqual(workload, generated_workload(42))
        self.assertNotEqual(workload["events"], generated_workload(43)["events"])
        self.assertEqual(len({row["size_bytes"] for row in workload["objects"]}), 3)
