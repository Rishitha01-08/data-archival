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
