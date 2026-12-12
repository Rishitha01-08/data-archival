"""Collect a scoped AWS inventory and delivered CloudTrail files without AWS writes."""

import argparse
import csv
import gzip
import json
import os
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from io import TextIOWrapper
from pathlib import Path
from urllib.parse import unquote_plus, urlsplit
from urllib.request import Request

from aws_object_pipeline import SCHEMA, feature_start, load_object_rows, load_policies, score_inventory, stamp
from import_external import parse_timestamp, write_json
from recommend_external import RESTORE_WORKLOAD_FIELDS
from web_app import PRICE_PATH


def read_body(client, bucket, key):
    with closing(client.get_object(Bucket=bucket, Key=key)["Body"]) as body:
        return body.read()


def inventory(client, config):
    bucket = config["inventory_bucket"]
    manifest_key = config.get("manifest_key")
    if not manifest_key:
        manifests = (
            item for page in client.get_paginator("list_objects_v2").paginate(
                Bucket=bucket, Prefix=config["inventory_manifest_prefix"],
            ) for item in page.get("Contents", []) if item["Key"].endswith("/manifest.json")
        )
        latest = max(manifests, key=lambda item: (item["LastModified"], item["Key"]), default=None)
        if latest is None:
            raise ValueError("No S3 Inventory manifest was found")
        manifest_key = latest["Key"]
    manifest = json.loads(read_body(client, bucket, manifest_key))
    fields = [name.strip() for name in manifest["fileSchema"].split(",")]
    required = {"Bucket", "Key", "Size", "StorageClass", "LastModifiedDate"}
    if manifest["fileFormat"] != "CSV" or not required <= set(fields):
        raise ValueError("Configure CSV Inventory with Size, Storage class and Last modified date")
    if {"VersionId", "IsLatest", "IsDeleteMarker"} & set(fields):
        raise ValueError("The pilot accepts current-version inventory only")
    snapshot = datetime.fromtimestamp(int(manifest["creationTimestamp"]) / 1000, timezone.utc)
    objects = {}
    for file in manifest["files"]:
        key = file["key"]
        if not key.startswith(config["inventory_data_prefix"]) or not key.endswith(".csv.gz"):
            raise ValueError("Inventory shard is outside its configured prefix or format")
        with closing(client.get_object(Bucket=bucket, Key=key)["Body"]) as body:
            with TextIOWrapper(gzip.GzipFile(fileobj=body), encoding="utf-8", newline="") as source:
                for values in csv.reader(source, strict=True):
                    row = dict(zip(fields, values, strict=True))
                    object_key = unquote_plus(row["Key"], errors="strict")
                    if row["Bucket"] != config["source_bucket"] or not object_key.startswith(config["source_prefix"]):
                        continue
                    object_id = f"s3://{row['Bucket']}/{object_key}"
                    size = int(row["Size"])
                    if object_id in objects or size < 0:
                        raise ValueError("Duplicate object or invalid size in Inventory")
                    objects[object_id] = {
                        "object_id": object_id, "size_bytes": size,
                        "inventory_class": row["StorageClass"],
                        "inventory_hold": row.get("ObjectLockLegalHoldStatus") == "ON",
                        "last_modified": parse_timestamp(row["LastModifiedDate"]),
                    }
    if not objects:
        raise ValueError("Inventory contains no objects for the approved prefix")
    return snapshot, objects


def ingest_deliveries(db, client, config, now):
    db.execute("CREATE TABLE IF NOT EXISTS delivered_files (bucket TEXT, key TEXT, PRIMARY KEY(bucket, key))")
    bucket, prefix = config["trail_bucket"], config["trail_prefix"].rstrip("/") + "/"
    added = 0
    for offset in range(int(config.get("delivery_lookback_days", 35))):
        partition = prefix + (now - timedelta(days=offset)).strftime("%Y/%m/%d/")
        for page in client.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=partition):
            for file in page.get("Contents", []):
                key = file["Key"]
                if not key.endswith(".json.gz") or db.execute(
                    "SELECT 1 FROM delivered_files WHERE bucket = ? AND key = ?", (bucket, key),
                ).fetchone():
                    continue
                records = json.loads(gzip.decompress(read_body(client, bucket, key)))["Records"]
                with db:
                    for event in records:
                        if (event.get("eventSource"), event.get("eventName")) != ("s3.amazonaws.com", "GetObject") or event.get("errorCode"):
                            continue
                        params = event.get("requestParameters") or {}
                        object_key = params.get("key") or ""
                        if params.get("bucketName") != config["source_bucket"] or not object_key.startswith(config["source_prefix"]):
                            continue
                        if params.get("versionId"):
                            raise ValueError("A scoped read specifies an object version. Use a version-aware pilot scope.")
                        record = (event["eventID"], f"s3://{config['source_bucket']}/{object_key}",
                                  stamp(parse_timestamp(event["eventTime"])))
                        changed = db.execute("INSERT OR IGNORE INTO read_events VALUES (?, ?, ?)", record).rowcount
                        if not changed and db.execute(
                            "SELECT * FROM read_events WHERE event_id = ?", (record[0],),
                        ).fetchone() != record:
                            raise ValueError("Conflicting CloudTrail event ID")
                        added += changed
                    db.execute("INSERT INTO delivered_files VALUES (?, ?)", (bucket, key))
    return added


def publish(url, token, report):
    target = urlsplit(url)
    if target.scheme != "https" or target.username or target.password or target.path != "/api/pilot/publish":
        raise ValueError("Use the exact HTTPS pilot publication endpoint")
    from urllib.request import HTTPRedirectHandler, build_opener

    class NoRedirect(HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            return None

    request = Request(url, data=json.dumps(report).encode("utf-8"),
                      headers={"Content-Type": "application/json", "X-Archival-Pilot-Token": token}, method="POST")
    with build_opener(NoRedirect).open(request, timeout=30) as response:
        if response.status != 200:
            raise ValueError("Website did not accept the queue")


def collect(config, client, db, now):
    snapshot_at, objects = inventory(client, config)
    age = now - snapshot_at
    if not timedelta(0) <= age <= timedelta(hours=48):
        raise ValueError("Inventory snapshot is in the future or older than 48 hours")
    added = ingest_deliveries(db, client, config, now)
    end = parse_timestamp(config["finalized_through"]) if config.get("finalized_through") else now
    if end > now:
        raise ValueError("Finalized coverage cannot end in the future")
    start = feature_start(end)
    with Path(config["policy"]).open(newline="", encoding="utf-8-sig") as file:
        policies = load_policies(file)
    policies = {key: row for key, row in policies.items()
                if key in objects and row["current_storage_class"] == objects[key]["inventory_class"]}
    for key, row in policies.items():
        if objects[key]["inventory_hold"]:
            row["on_hold"] = "true"
    workloads = {}
    if config.get("restore_workload"):
        with Path(config["restore_workload"]).open(newline="", encoding="utf-8-sig") as file:
            workloads = load_object_rows(file, RESTORE_WORKLOAD_FIELDS, "restore workload")
    # Coverage is supplied by the source owner after reconciliation, never inferred from delivery.
    verified_start = config.get("verified_from")
    with db:
        db.execute("DELETE FROM coverage")
        if verified_start and config.get("finalized_through"):
            first = parse_timestamp(verified_start)
            if first >= end:
                raise ValueError("Verified coverage start must precede the finalized watermark")
            scan_date = (now - timedelta(days=int(config.get("delivery_lookback_days", 35)) - 1)).date()
            if start.date() < scan_date or now - end > timedelta(hours=48):
                raise ValueError("The scoring window exceeds the scanned partitions or the coverage watermark is stale")
            first = max(start, first)
            db.executemany("INSERT INTO coverage VALUES (?, ?, ?)",
                           ((key, stamp(first), stamp(end)) for key, item in objects.items()
                            if item["last_modified"] <= first))
    snapshot = json.loads(PRICE_PATH.read_text(encoding="utf-8"))
    report = score_inventory(db, objects, policies, workloads, start, end, snapshot)
    return {**report, "generated_at": stamp(now), "inventory_as_of": stamp(snapshot_at),
            "price_date": snapshot["snapshot_date"],
            "new_events": added, "review_only": True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path)
    args = parser.parse_args()
    import boto3

    config = json.loads(args.config.read_text(encoding="utf-8"))
    if not config.get("source_prefix") or not config.get("inventory_data_prefix") or not config.get("trail_prefix"):
        parser.error("Set nonempty pilot source, inventory data, and CloudTrail prefixes")
    db_path = Path(config["database"])
    db_path.parent.mkdir(parents=True, exist_ok=True)
    session = boto3.Session(profile_name=config.get("aws_profile"), region_name=config["region"])
    with closing(sqlite3.connect(db_path)) as db:
        db.executescript(SCHEMA)
        report = collect(config, session.client("s3"), db, datetime.now(timezone.utc))
    output = Path(config["output"])
    output.parent.mkdir(parents=True, exist_ok=True)
    temp = output.with_suffix(".tmp")
    write_json(temp, report)
    temp.replace(output)
    if config.get("publish_url"):
        publish(config["publish_url"], os.environ["ARCHIVAL_PILOT_TOKEN"], report)
    print(f"Review queue: {len(report['recommendations'])} objects, {report['new_events']} new reads")


if __name__ == "__main__":
    main()
