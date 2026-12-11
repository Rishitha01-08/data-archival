import csv
import subprocess
import sys
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path


ROOT = Path(__file__).resolve().parent


class RecommendationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "recommendations.csv"
            subprocess.run(
                [
                    sys.executable, str(ROOT / "recommend.py"),
                    "--catalog", str(ROOT / "catalog.csv"),
                    "--access-log", str(ROOT / "access-log.csv"),
                    "--as-of", "2026-12-01", "--output", str(output),
                ],
                check=True,
                capture_output=True,
                text=True,
            )
            with output.open(newline="", encoding="utf-8") as file:
                cls.rows = {row["object_id"]: row for row in csv.DictReader(file)}

    def test_hold_keeps_current_tier(self):
        row = self.rows["legal/records.tar"]
        self.assertEqual(row["recommended_tier"], row["current_tier"])
        self.assertIn("on hold", row["reason"])

    def test_strict_retrieval_limit_blocks_archive(self):
        row = self.rows["media/source.tar"]
        self.assertEqual(row["reads_last_30_days"], "0")
        # With no reads, Deep Archive would be cheaper, but it exceeds 300 minutes.
        self.assertEqual(row["recommended_tier"], "GLACIER_FLEXIBLE_RETRIEVAL")
        self.assertEqual(row["recommended_retrieval_minutes"], "300")
        row = self.rows["reports/recent.tar"]
        self.assertEqual(row["recommended_tier"], "STANDARD")
        self.assertIn("exceed the retrieval-delay limit", row["reason"])

    def test_sample_cost_matches_hand_calculation(self):
        row = self.rows["backups/monthly.tar"]
        self.assertEqual(row["reads_last_30_days"], "1")
        self.assertEqual(row["recommended_tier"], "GLACIER_FLEXIBLE_RETRIEVAL")
        # 100 GB costs $0.36 to store and $1.00 to retrieve once.
        self.assertEqual(Decimal(row["recommended_monthly_usd"]), Decimal("1.36"))
        self.assertEqual(Decimal(row["current_monthly_usd"]), Decimal("2.30"))
        self.assertEqual(Decimal(row["monthly_savings_usd"]), Decimal("0.94"))
