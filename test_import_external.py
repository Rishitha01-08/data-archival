import unittest
from io import StringIO

from import_external import EVENT_FIELDS, INVENTORY_FIELDS, import_dataset


ACTIVE = "1,active,100,complete,2026-11-01T00:00:00Z,2026-12-01T00:00:00Z\n"
READ = "1,event-1,active,2026-11-01T00:00:00Z\n"


def run_import(objects=ACTIVE, events=READ):
    return import_dataset(
        StringIO(",".join(INVENTORY_FIELDS) + "\n" + objects),
        StringIO(",".join(EVENT_FIELDS) + "\n" + events),
        window_start="2026-11-01T00:00:00Z",
        window_end="2026-12-01T00:00:00Z",
    )


class ExternalImportTests(unittest.TestCase):
    def test_valid_dataset_distinguishes_verified_zero_from_unknown(self):
        objects = ACTIVE + ACTIVE.replace("active", "idle") + "1,unknown,200,unknown,,\n"
        objects += ACTIVE.replace("active", "partial").replace("11-01", "11-10")
        events = READ + "1,event-2,active,2026-12-01T00:00:00Z\n"
        events += "1,event-3,partial,2026-11-12T02:30:00+02:00\n"
        dataset, report = run_import(objects, events)
        items = {item["object_id"]: item for item in dataset["objects"]}
        self.assertEqual(report["status"], "valid")
        self.assertEqual(report["unique_events_outside_window"], 1)
        self.assertEqual(report["verified_zero_read_objects"], 1)
        self.assertEqual(report["unknown_coverage_objects"], 2)
        self.assertEqual(items["active"]["verified_read_count"], 1)
        self.assertEqual(items["idle"]["verified_read_count"], 0)
        self.assertEqual(items["unknown"]["observed_read_count"], 0)
        self.assertIsNone(items["unknown"]["verified_read_count"])
        self.assertEqual(items["partial"]["observed_read_count"], 1)
        self.assertIsNone(items["partial"]["verified_read_count"])
        self.assertEqual(dataset["access_events"][1]["accessed_at"], "2026-11-12T00:30:00Z")

    def test_duplicate_event_is_counted_once(self):
        equivalent = "1,event-1,active,2026-11-01T01:00:00+01:00\n"
        distinct_event = READ.replace("event-1", "event-2")
        dataset, report = run_import(events=READ + equivalent + distinct_event)
        self.assertEqual(report["duplicates_removed"], 1)
        self.assertEqual(len(dataset["access_events"]), 2)
        self.assertEqual(dataset["objects"][0]["verified_read_count"], 2)

    def test_conflicting_duplicate_is_rejected(self):
        dataset, report = run_import(events=READ + READ.replace("11-01", "11-02"))
        self.assertIsNone(dataset)
        self.assertIn("conflicting records", report["errors"][0])

    def test_unmatched_object_id_is_rejected(self):
        dataset, report = run_import(events=READ.replace("active", "missing"))
        self.assertIsNone(dataset)
        self.assertEqual(report["status"], "invalid")
        self.assertIn("unmatched object_id", report["errors"][0])

    def test_missing_coverage_is_rejected(self):
        for objects in ("1,active,100,,,\n", "1,active,100,complete,,\n"):
            with self.subTest(objects=objects):
                dataset, report = run_import(objects=objects, events="")
                self.assertIsNone(dataset)
                self.assertIn("coverage", report["errors"][0])

    def test_malformed_timestamp_is_rejected(self):
        for timestamp in ("2026-02-30T00:00:00Z", "2026-11-01T00:00:00"):
            with self.subTest(timestamp=timestamp):
                dataset, report = run_import(events=f"1,event-1,active,{timestamp}\n")
                self.assertIsNone(dataset)
                self.assertIn("access events line 2", report["errors"][0])
