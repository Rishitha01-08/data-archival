"""Why the hosted estimator can accept provider-specific online pricing."""

import json
from pathlib import Path
from unittest import TestCase

from web_app import FILES, ROOT, SAMPLE, analyze


def payload_for(provider):
    request = {name: (SAMPLE / name).read_text(encoding="utf-8") for name in FILES.values()}
    profile = json.loads(
        (ROOT / "templates/external/online-profiles-v1.example.json").read_text(encoding="utf-8")
    )
    profile["profiles"][0]["provider"] = provider
    request["storage-policy.csv"] = request["storage-policy.csv"].replace(
        "aws-s3,us-east-1,STANDARD", f"{provider},example-region,HOT"
    )
    request["restore-workload.csv"] = request["restore-workload.csv"].replace(
        "scenario,1,107374182400,214748364800,0", "scenario,0,1073741824,0,0"
    )
    request.update({
        "window_start": "2026-11-01T00:00:00Z",
        "window_end": "2026-12-01T00:00:00Z",
        "online-profiles.json": json.dumps(profile),
    })
    return request


class OnlineTierTests(TestCase):
    def test_comparison_with_uploaded_rates(self):
        for provider in ("google-gcs", "azure-blob", "ibm-cos", "example-online"):
            with self.subTest(provider=provider):
                status, response = analyze(payload_for(provider))
                self.assertEqual(status, 200)
                rows = {row["object_id"]: row for row in response["recommendations"]}
                self.assertEqual(rows["archive"]["recommended_storage_class"], "COOL")
                self.assertEqual(rows["archive"]["estimates_usd"]["COOL"]["total"], "1.01002200")
                self.assertEqual(rows["held"]["status"], "keep")
                self.assertEqual(rows["unknown"]["status"], "insufficient_data")
                self.assertEqual(response["online_price_sources"][0]["provider"], provider)

    def test_candidate_needs_retrieved_bytes_when_reads_are_present(self):
        request = payload_for("google-gcs")
        request.pop("restore-workload.csv")
        status, response = analyze(request)
        self.assertEqual(status, 200)
        row = response["recommendations"][0]
        self.assertEqual(row["candidate_pricing"]["COOL"]["status"], "pricing_unverified")
        self.assertEqual(row["recommended_storage_class"], "HOT")

    def test_profile_cannot_override_bundled_aws(self):
        status, response = analyze(payload_for("aws-s3"))
        self.assertEqual(status, 422)
        self.assertEqual(response["errors"][0]["file"], "online-profiles.json")
