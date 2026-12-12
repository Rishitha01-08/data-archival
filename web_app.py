"""Serve the local capstone UI and its read-only analysis API."""

import argparse
import csv
import json
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import StringIO
from pathlib import Path
from urllib.parse import urlsplit

from analysis_window import dates_to_window, suggest_window
from aws_s3_adapter import AwsS3Adapter
from decision_queue import attach_actions
from import_external import import_dataset
from online_tier_adapter import load_online_adapters
from recommend_external import POLICY_FIELDS, RESTORE_WORKLOAD_FIELDS, load_object_rows, parse_policy, recommend_dataset


ROOT = Path(__file__).resolve().parent
ASSETS = ROOT / "web"
SAMPLE = ROOT / "examples" / "external-recommendation"
PRICE_PATH = ROOT / "pricing" / "aws-s3-us-east-1.json"
BENCHMARK = ROOT / "output" / "policy-benchmark" / "summary.csv"
MAX_BODY = 16 * 1024 * 1024
FILES = {
    "inventory": "inventory.csv", "access events": "access-events.csv",
    "storage policy": "storage-policy.csv", "restore workload": "restore-workload.csv",
}


def issue_details(messages):
    details = []
    for message in messages:
        location, _, problem = message.partition(": ")
        name, _, row = location.partition(" line ")
        line = int(row) if row.isdigit() else 1 if problem.startswith("expected CSV columns") else None
        details.append({"file": FILES.get(name, name), "row": line,
                        "message": problem or message})
    return details


def analyze(payload):
    errors = []
    streams = {}
    for name, filename in FILES.items():
        text = payload.get(filename)
        if not isinstance(text, str) or not text.strip():
            if name != "restore workload" or text is not None:
                errors.append(f"{name}: Upload a nonempty UTF-8 CSV.")
        else:
            streams[name] = StringIO(text.removeprefix("\ufeff"), newline="")
    start, end = payload.get("window_start"), payload.get("window_end")
    if "start_date" in payload or "last_date" in payload:
        try:
            start, end = dates_to_window(payload.get("start_date"), payload.get("last_date"))
        except ValueError as error:
            start = end = None
            errors.append(f"analysis window: {error}")
    elif not isinstance(start, str) or not isinstance(end, str):
        errors.append("analysis window: Supply both UTC timestamps.")
    dataset = validation = None
    if {"inventory", "access events"} <= streams.keys() and isinstance(start, str) and isinstance(end, str):
        dataset, validation = import_dataset(
            streams["inventory"], streams["access events"], window_start=start, window_end=end,
        )
        errors.extend(validation["errors"])

    policies = {}
    workloads = {}
    object_ids = {row["object_id"] for row in dataset["objects"]} if dataset is not None else None
    for name, fields in (("storage policy", POLICY_FIELDS), ("restore workload", RESTORE_WORKLOAD_FIELDS)):
        if name not in streams:
            continue
        locations = {}
        rows = load_object_rows(streams[name], fields, name, errors=errors, locations=locations)
        restore_validation = AwsS3Adapter(None, rows) if name == "restore workload" else None
        for object_id, row in rows.items():
            if object_ids is not None and object_id not in object_ids:
                errors.append(f"{locations[object_id]}: Unknown inventory object {object_id!r}.")
            try:
                if name == "storage policy":
                    parse_policy(row)
                else:
                    restore_validation.restore_workload(object_id)
            except ValueError as error:
                errors.append(f"{locations[object_id]}: {error}")
        if name == "storage policy":
            policies = rows
        else:
            workloads = rows
    if errors:
        return 422, {"errors": issue_details(errors)}

    snapshot = json.loads(PRICE_PATH.read_text(encoding="utf-8"))
    adapters = {"aws-s3": AwsS3Adapter(snapshot, workloads)}
    profile_text = payload.get("online-profiles.json")
    profile_sources = []
    if profile_text is not None:
        try:
            if not isinstance(profile_text, str):
                raise ValueError("Upload a UTF-8 JSON file")
            profile_document = json.loads(profile_text.removeprefix("\ufeff"))
            adapters.update(load_online_adapters(profile_document, workloads))
            profile_sources = [
                {key: profile[key] for key in ("provider", "region", "snapshot_date", "source_url")}
                for profile in profile_document["profiles"]
            ]
        except (ValueError, RecursionError) as error:
            return 422, {"errors": issue_details([f"online-profiles.json: {error}"])}
    recommendations = recommend_dataset(dataset, policies, adapters)
    return 200, {
        "window": dataset["analysis_window"], "validation": validation,
        "price_date": snapshot["snapshot_date"], "online_price_sources": profile_sources,
        "recommendations": attach_actions(recommendations),
    }


class AppHandler(BaseHTTPRequestHandler):
    def respond(self, status, body, content_type):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(body)

    def respond_json(self, status, value):
        self.respond(status, json.dumps(value).encode("utf-8"), "application/json; charset=utf-8")

    def do_GET(self):
        route = urlsplit(self.path).path
        files = {
            "/": ("index.html", "text/html; charset=utf-8"),
            "/app.css": ("app.css", "text/css; charset=utf-8"),
            "/app.js": ("app.js", "text/javascript; charset=utf-8"),
        }
        if route in files:
            filename, mime = files[route]
            self.respond(200, (ASSETS / filename).read_bytes(), mime)
        elif route == "/api/benchmark":
            try:
                with BENCHMARK.open(newline="", encoding="utf-8") as source:
                    rows = [row for row in csv.DictReader(source) if row["scenario"] != "all"]
            except FileNotFoundError:
                self.respond_json(404, {"message": "Generate the synthetic benchmark using the README command."})
                return
            self.respond_json(200, {"rows": rows})
        else:
            self.respond_json(404, {"message": "Not found."})

    def do_POST(self):
        route = urlsplit(self.path).path
        if route == "/api/sample":
            payload = {filename: (SAMPLE / filename).read_text(encoding="utf-8-sig")
                       for filename in FILES.values()}
            payload.update(window_start="2026-11-01T00:00:00Z", window_end="2026-12-01T00:00:00Z")
        elif route in {"/api/analyze", "/api/suggest-window"}:
            if self.headers.get_content_type() != "application/json":
                self.respond_json(415, {"message": "Send a JSON upload."})
                return
            length = self.headers.get("Content-Length", "")
            if not re.fullmatch(r"[0-9]{1,10}", length) or int(length) > MAX_BODY:
                self.respond_json(413, {"message": "Upload limit is 16 MiB per request."})
                return
            try:
                payload = json.loads(self.rfile.read(int(length)))
                if not isinstance(payload, dict):
                    raise ValueError("Expected an object")
            except (ValueError, UnicodeError):
                self.respond_json(400, {"message": "Invalid JSON upload."})
                return
        else:
            self.respond_json(404, {"message": "Not found."})
            return
        if route == "/api/suggest-window":
            self.respond_json(200, {"suggestion": suggest_window(payload)})
        else:
            self.respond_json(*analyze(payload))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    with ThreadingHTTPServer(("127.0.0.1", args.port), AppHandler) as server:
        print(f"Archival Lab is available at http://127.0.0.1:{args.port}/", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
