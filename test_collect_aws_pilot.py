import gzip
import io
import json
import sqlite3
import unittest
from contextlib import closing

from aws_object_pipeline import SCHEMA
from collect_aws_pilot import ingest_deliveries, inventory
from import_external import parse_timestamp


class FakeS3:
    def __init__(self, files):
        self.files = files
        self.reads = []

    def get_object(self, *, Bucket, Key):
        self.reads.append((Bucket, Key))
        return {"Body": io.BytesIO(self.files[Key])}

    def get_paginator(self, operation):
        assert operation == "list_objects_v2"
        return self

    def paginate(self, *, Bucket, Prefix):
        return [{"Contents": [{"Key": key} for key in self.files if key.startswith(Prefix)]}]


class AWSCollectorTests(unittest.TestCase):
    def test_inventory_decodes_keys_and_scopes_to_prefix(self):
        manifest = {"fileFormat": "CSV", "creationTimestamp": 1796083200000,
                    "fileSchema": "Bucket, Key, Size, StorageClass, LastModifiedDate",
                    "files": [{"key": "data/report.csv.gz"}]}
        rows = b'bucket,pilot%2Ffile%2B1,50,STANDARD,2026-10-01T00:00:00Z\nbucket,other,20,STANDARD,2026-10-01T00:00:00Z\n'
        client = FakeS3({"manifest.json": json.dumps(manifest).encode(), "data/report.csv.gz": gzip.compress(rows)})
        _, objects = inventory(client, {"inventory_bucket": "audit", "manifest_key": "manifest.json",
                                        "inventory_data_prefix": "data/", "source_bucket": "bucket",
                                        "source_prefix": "pilot/"})
        self.assertEqual(list(objects), ["s3://bucket/pilot/file+1"])

    def test_delivered_file_checkpoint_and_event_id_are_idempotent(self):
        event = {"eventSource": "s3.amazonaws.com", "eventName": "GetObject", "eventID": "one",
                 "eventTime": "2026-11-30T10:00:00Z",
                 "requestParameters": {"bucketName": "bucket", "key": "pilot/file"}}
        raw = gzip.compress(json.dumps({"Records": [event]}).encode())
        client = FakeS3({"trail/2026/12/01/file.json.gz": raw, "trail/2026/12/01/retry.json.gz": raw})
        config = {"trail_bucket": "logs", "trail_prefix": "trail/", "source_bucket": "bucket",
                  "source_prefix": "pilot/", "delivery_lookback_days": 1}
        with closing(sqlite3.connect(":memory:")) as db:
            db.executescript(SCHEMA)
            today = parse_timestamp("2026-12-01T20:00:00Z")
            self.assertEqual(ingest_deliveries(db, client, config, today), 1)
            self.assertEqual(ingest_deliveries(db, client, config, today), 0)
            self.assertEqual(len(client.reads), 2)
