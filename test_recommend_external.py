import json
import subprocess
import sys
import tempfile
import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path

from aws_s3_adapter import AwsS3Adapter
from recommend_external import load_policies, recommend_dataset


ROOT = Path(__file__).resolve().parent
EXAMPLE = ROOT / "examples" / "external-recommendation"
PRICES = ROOT / "fixtures" / "synthetic-aws-s3-prices.json"


class ExternalRecommendationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory)
            subprocess.run([
                sys.executable, str(ROOT / "import_external.py"),
                "--inventory", str(EXAMPLE / "inventory.csv"),
                "--events", str(EXAMPLE / "access-events.csv"),
                "--window-start", "2026-11-01T00:00:00Z",
                "--window-end", "2026-12-01T00:00:00Z", "--output-dir", directory,
            ], check=True, capture_output=True, text=True)
            subprocess.run([
                sys.executable, str(ROOT / "recommend_external.py"),
                "--dataset", str(out / "dataset.json"),
                "--policy", str(EXAMPLE / "storage-policy.csv"),
                "--restore-workload", str(EXAMPLE / "restore-workload.csv"),
                "--prices", str(PRICES), "--output", str(out / "recommendations.json"),
            ], check=True, capture_output=True, text=True)
            cls.dataset = json.loads((out / "dataset.json").read_text(encoding="utf-8"))
            cls.report = json.loads((out / "recommendations.json").read_text(encoding="utf-8"))
        with (EXAMPLE / "storage-policy.csv").open(newline="", encoding="utf-8") as file:
            cls.policies = load_policies(file)

    def test_end_to_end_recommendations(self):
        rows = {row["object_id"]: row for row in self.report["recommendations"]}
        self.assertEqual(self.report["price_snapshot"]["kind"], "synthetic_test_fixture")
        archive = rows["archive"]
        self.assertEqual(archive["status"], "transition")
        self.assertEqual(archive["recommended_storage_class"], "GLACIER")
        self.assertEqual(archive["estimates_usd"]["STANDARD"]["total"], "2.00000100")
        self.assertEqual(archive["estimates_usd"]["GLACIER"]["total"], "1.53443561")
        self.assertEqual(rows["held"]["recommended_storage_class"], "STANDARD")
        self.assertIn("on hold", rows["held"]["reason"])
        self.assertEqual(rows["low-delay"]["recommended_storage_class"], "STANDARD")
        self.assertTrue(all("retrieval delay" in reason for reason in rows["low-delay"]["blocked_transitions"]))
        self.assertEqual(len(rows["low-delay"]["blocked_transitions"]), 2)
        self.assertEqual(rows["unknown"]["status"], "insufficient_data")
        self.assertIn("complete log coverage", rows["unknown"]["reason"])

    def test_missing_required_fields_and_prices(self):
        archive = self.policies["archive"]
        snapshot = json.loads(PRICES.read_text(encoding="utf-8"))
        del snapshot["regions"]["us-east-1"]["GLACIER"]["retrieval_per_gb"]
        workloads = {row["object_id"]: row for row in self.report["restore_workloads"]}
        adapter = {"aws-s3": AwsS3Adapter(snapshot, workloads)}
        result = recommend_dataset(self.dataset, self.policies, adapter)[0]
        self.assertEqual(result["candidate_pricing"]["GLACIER"]["status"], "pricing_unverified")
        self.assertNotIn("GLACIER", result["ranked_storage_classes"])
        for changes, reason in [
            ({"region": ""}, "region"),
            ({"current_storage_class": "GLACIER"}, "class_entry_date"),
        ]:
            with self.subTest(changes=changes):
                policy = {**self.policies, "archive": {**archive, **changes}}
                row = recommend_dataset(self.dataset, policy, adapter)[0]
                self.assertEqual(row["status"], "insufficient_data")
                self.assertIn(reason, row["reason"])

    def test_unverified_candidate_is_excluded_even_with_a_numeric_rate(self):
        snapshot = json.loads(PRICES.read_text(encoding="utf-8"))
        snapshot["missing_current_regional_offer_matches"] = [
            "DEEP_ARCHIVE/storage_per_gb_month", "DEEP_ARCHIVE/restore_per_request",
            "DEEP_ARCHIVE/early_delete_per_gb_month",
        ]
        workloads = {row["object_id"]: row for row in self.report["restore_workloads"]}
        result = recommend_dataset(
            self.dataset, self.policies, {"aws-s3": AwsS3Adapter(snapshot, workloads)},
        )[0]
        deep = result["candidate_pricing"]["DEEP_ARCHIVE"]
        self.assertEqual(deep["status"], "pricing_unverified")
        self.assertEqual(
            {issue["rate"] for issue in deep["missing_rates"]},
            {"DEEP_ARCHIVE/storage_per_gb_month", "DEEP_ARCHIVE/restore_per_request"},
        )
        self.assertEqual(result["ranked_storage_classes"], ["GLACIER", "STANDARD"])
        self.assertNotIn("DEEP_ARCHIVE", result["estimates_usd"])
        self.assertEqual(result["estimates_usd"]["GLACIER"]["total"], "1.53443561")

    def test_unverified_current_class_prevents_comparison(self):
        snapshot = json.loads(PRICES.read_text(encoding="utf-8"))
        snapshot["missing_current_regional_offer_matches"] = ["STANDARD/get_per_request"]
        workloads = {row["object_id"]: row for row in self.report["restore_workloads"]}
        result = recommend_dataset(
            self.dataset, self.policies, {"aws-s3": AwsS3Adapter(snapshot, workloads)},
        )[0]
        self.assertEqual(result["status"], "insufficient_pricing")
        self.assertEqual(result["current_storage_class"], "STANDARD")
        self.assertIsNone(result["recommended_storage_class"])
        self.assertEqual(result["ranked_storage_classes"], [])
        self.assertEqual(result["estimates_usd"], {})
        current = result["candidate_pricing"]["STANDARD"]
        self.assertEqual(current["status"], "pricing_unverified")
        self.assertEqual([issue["rate"] for issue in current["missing_rates"]], ["STANDARD/get_per_request"])

    def test_minimum_retention_and_class_age(self):
        adapter = AwsS3Adapter(json.loads(PRICES.read_text(encoding="utf-8")))
        policy = {
            "current_storage_class": "GLACIER", "class_entry_date": date(2026, 11, 1),
            "minimum_retention_days": 179, "maximum_retrieval_minutes": 720, "region": "us-east-1",
        }
        targets, blocked = adapter.eligible(policy, 2 ** 30, date(2026, 12, 1))
        self.assertEqual(targets, [])
        self.assertIn("has not elapsed", blocked[0])
        # One GiB leaves after 30 of 90 days, so 60/30 months at $0.004.
        self.assertIn("USD 0.00800000", blocked[0])
        self.assertEqual(adapter.early_exit_charge(policy, 2 ** 30, date(2027, 3, 1)), 0)
        targets, blocked = adapter.eligible(policy, 2 ** 30, date(2027, 3, 1))
        self.assertEqual(targets, [])
        self.assertIn("remaining retention", blocked[0])

    def test_restore_existing_archive_matches_hand_calculation(self):
        workload = {"x": {"basis": "scenario", "restore_requests": "1",
                           "retrieved_bytes": str(2 ** 30), "restored_copy_byte_days": str(3 * 2 ** 30),
                           "additional_get_requests": "1"}}
        adapter = AwsS3Adapter(json.loads(PRICES.read_text(encoding="utf-8")), workload)
        policy = {"object_id": "x", "region": "us-east-1"}
        quote = adapter.quote(policy, "GLACIER", 2 ** 30, 3, Decimal(1), False)
        expected = {
            "storage": "0.004", "archive_metadata": "0.00000027", "get_requests": "0.000008",
            "restore_requests": "0.0001", "retrieval_bytes": "0.01", "restored_copy_storage": "0.002",
            "transition": "0", "total": "0.01610827",
        }
        for component, value in expected.items():
            self.assertEqual(quote[component].quantize(Decimal("0.00000001")), Decimal(value))

    def test_missing_restore_workload_is_reported(self):
        snapshot = json.loads(PRICES.read_text(encoding="utf-8"))
        row = recommend_dataset(self.dataset, self.policies, {"aws-s3": AwsS3Adapter(snapshot)})[0]
        self.assertEqual(row["status"], "insufficient_data")
        self.assertIn("missing or invalid restore workload", row["reason"])
