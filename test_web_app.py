import csv
import json
import unittest
from contextlib import contextmanager
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from threading import Thread

from web_app import AppHandler, BENCHMARK, FILES, SAMPLE


@contextmanager
def server_connection():
    with ThreadingHTTPServer(("127.0.0.1", 0), AppHandler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        conn = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
        try:
            yield conn
        finally:
            conn.close()
            server.shutdown()
            thread.join()


def response_json(conn, method, path, payload=None):
    body = json.dumps(payload) if payload is not None else None
    conn.request(method, path, body=body, headers={"Content-Type": "application/json"} if body else {})
    response = conn.getresponse()
    return response.status, json.loads(response.read())


def upload_fields():
    return {
        **{filename: (SAMPLE / filename).read_text(encoding="utf-8") for filename in FILES.values()},
        "window_start": "2026-11-01T00:00:00Z", "window_end": "2026-12-01T00:00:00Z",
    }


class WebAppTests(unittest.TestCase):
    def test_window_suggestion_prefers_shared_complete_days(self):
        header = "schema_version,object_id,size_bytes,coverage_status,coverage_start,coverage_end\n"
        inventory = header + (
            "1,a,1,complete,2026-11-01T00:00:00Z,2026-12-01T00:00:00Z\n"
            "1,b,1,complete,2026-11-02T08:00:00Z,2026-11-30T09:00:00Z\n"
            "1,c,1,unknown,,\n"
        )
        with server_connection() as conn:
            status, report = response_json(conn, "POST", "/api/suggest-window", {"inventory.csv": inventory})
        self.assertEqual(status, 200)
        self.assertEqual(report["suggestion"], {
            "start_date": "2026-11-03", "last_date": "2026-11-29", "source": "shared_coverage",
        })

    def test_window_suggestion_falls_back_to_reads_in_utc(self):
        events = (
            "schema_version,event_id,object_id,accessed_at\n"
            "1,r1,a,2026-11-02T00:30:00+02:00\n"
            "1,r2,a,2026-11-30T23:30:00-02:00\n"
            "1,r3,a,invalid\n"
        )
        with server_connection() as conn:
            status, report = response_json(conn, "POST", "/api/suggest-window", {"access-events.csv": events})
            _, empty = response_json(conn, "POST", "/api/suggest-window", {})
        self.assertEqual(status, 200)
        self.assertEqual(report["suggestion"], {
            "start_date": "2026-11-01", "last_date": "2026-12-01", "source": "observed_reads",
        })
        self.assertIsNone(empty["suggestion"])

    def test_picker_includes_last_day_and_excludes_next_midnight(self):
        payload = upload_fields()
        payload.update(start_date="2026-11-10", last_date="2026-11-10")
        payload["access-events.csv"] += (
            "1,final-minute,archive,2026-11-10T23:59:59Z\n"
            "1,next-day,archive,2026-11-11T00:00:00Z\n"
        )
        with server_connection() as conn:
            status, result = response_json(conn, "POST", "/api/analyze", payload)
            invalid, errors = response_json(
                conn, "POST", "/api/analyze", {**payload, "last_date": "2026-11-09"},
            )
        self.assertEqual(status, 200)
        self.assertEqual(result["window"], {"start": "2026-11-10T00:00:00Z", "end": "2026-11-11T00:00:00Z"})
        self.assertEqual(result["validation"]["unique_events_in_window"], 2)
        self.assertEqual(invalid, 422)
        self.assertIn("Last day must be on or after", errors["errors"][0]["message"])

    def test_sample_and_equivalent_upload_use_same_analysis(self):
        with server_connection() as conn:
            conn.request("GET", "/")
            page = conn.getresponse()
            self.assertEqual(page.status, 200)
            self.assertIn(b"New analysis", page.read())
            sample_status, sample = response_json(conn, "POST", "/api/sample")
            upload_status, upload = response_json(conn, "POST", "/api/analyze", upload_fields())
        self.assertEqual((sample_status, upload_status), (200, 200))
        self.assertEqual(sample, upload)
        rows = {row["object_id"]: row for row in sample["recommendations"]}
        self.assertEqual(rows["archive"]["estimates_usd"]["GLACIER"]["total"], "1.51341402")
        self.assertEqual(rows["archive"]["candidate_pricing"]["DEEP_ARCHIVE"]["status"], "pricing_unverified")
        self.assertEqual(rows["unknown"]["window_coverage"], "unknown")

    def test_upload_errors_identify_file_and_row(self):
        payload = upload_fields()
        payload["access-events.csv"] = payload["access-events.csv"].replace("2026-11-10", "2026-99-10")
        payload["storage-policy.csv"] = payload["storage-policy.csv"].replace(",false,", ",maybe,", 1)
        with server_connection() as conn:
            status, report = response_json(conn, "POST", "/api/analyze", payload)
        self.assertEqual(status, 422)
        self.assertEqual({(e["file"], e["row"]) for e in report["errors"]},
                         {("access-events.csv", 2), ("storage-policy.csv", 2)})

    def test_missing_optional_workload_keeps_engine_result(self):
        payload = upload_fields()
        del payload["restore-workload.csv"]
        with server_connection() as conn:
            status, data = response_json(conn, "POST", "/api/analyze", payload)
        self.assertEqual(status, 200)
        self.assertIn("missing or invalid restore workload", data["recommendations"][0]["reason"])

    def test_benchmark_serves_existing_csv(self):
        with server_connection() as conn:
            status, data = response_json(conn, "GET", "/api/benchmark")
        if not BENCHMARK.is_file():
            self.assertEqual(status, 404)
            self.assertIn("Generate", data["message"])
            return
        with BENCHMARK.open(newline="", encoding="utf-8") as file:
            expected = [row for row in csv.DictReader(file) if row["scenario"] != "all"]
        self.assertEqual(status, 200)
        self.assertEqual(data["rows"], expected)
