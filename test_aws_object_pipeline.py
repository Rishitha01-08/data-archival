import sqlite3
import unittest
from pathlib import Path

from aws_object_pipeline import SCHEMA, ingest, read_inventory, spans_window, stamp
from import_external import parse_timestamp
from object_forecast import features, verified_daily_counts


EXAMPLE = Path(__file__).parent / "examples" / "external-recommendation"


class ObjectPipelineTests(unittest.TestCase):
    def test_partition_retries_and_coverage(self):
        start = parse_timestamp("2026-11-03T00:00:00Z")
        end = parse_timestamp("2026-12-01T00:00:00Z")
        objects = read_inventory(EXAMPLE / "aws-inventory.csv", start, end)
        with sqlite3.connect(":memory:") as db:
            db.executescript(SCHEMA)
            paths = [EXAMPLE / "cloudtrail-sample.json"]
            self.assertEqual(ingest(db, paths, objects, start, end, False), 1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM coverage").fetchone()[0], 0)
            self.assertEqual(ingest(db, paths, objects, start, end, True), 0)
            first, last = db.execute("SELECT first_at, end_at FROM coverage").fetchone()
            self.assertTrue(spans_window([(first, last)], stamp(start), stamp(end)))
            self.assertEqual(db.execute("SELECT COUNT(*) FROM read_events").fetchone()[0], 1)

    def test_coverage_gap_is_not_zero_reads(self):
        self.assertFalse(spans_window([("01", "03"), ("04", "07")], "01", "07"))
        self.assertTrue(spans_window([("01", "03"), ("03", "07")], "01", "07"))

    def test_feature_cutoff_excludes_future_reads(self):
        start = parse_timestamp("2026-11-03T00:00:00Z")
        end = parse_timestamp("2026-12-01T00:00:00Z")
        daily = verified_daily_counts([start, end], start, end)
        self.assertEqual(sum(daily), 1)
        self.assertEqual(features(daily, 1)[4:6], [1, 27])
