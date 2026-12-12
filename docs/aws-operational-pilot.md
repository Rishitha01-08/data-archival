# AWS archival decision pilot

A storage or FinOps team reviews a recurring queue before making Lifecycle changes. The queue shows the proposed class, first-month savings, blocking rules, and evidence to check next. Start with a pilot prefix for backups, exports, or logs whose owners can tolerate restores. The app proposes changes for human approval.

## Ingest small increments

Refresh S3 Inventory daily and process small CloudTrail GetObject log partitions as they arrive. Enable object-level read data events for the pilot scope. AWS delivers them in batches and charges for data events. [S3 Inventory setup](https://docs.aws.amazon.com/AmazonS3/latest/userguide/configure-inventory.html) · [CloudTrail S3 logging](https://docs.aws.amazon.com/AmazonS3/latest/userguide/enable-cloudtrail-logging-for-s3.html) · [S3 logging options](https://docs.aws.amazon.com/AmazonS3/latest/userguide/logging-with-S3.html)

The original worker accepts downloaded CloudTrail JSON or JSON.GZ and version 1 inventory and policy CSVs. Use the exact case-sensitive object ID s3://bucket/key. Use a pilot scope where objects are neither overwritten in place nor explicitly read by version. Refresh policy metadata from the approved source on each scoring run. Keep the worker database private. The AWS collector below reads delivered Inventory and CloudTrail files using a scoped profile, and the Windows scheduler can run it once the account-specific setup is complete.

Call ingest for each partition. The worker deduplicates by CloudTrail event ID, rolls back on conflicting IDs, and saves events in SQLite. Pass --certify-complete only after the source owner reconciles the delivered files and confirms continuous read logging for the selected scope and interval. Uncertified gaps produce unknown coverage. Late events can be ingested on retry. Rerun scoring when late data changes a finalized window. For a pilot, test recurring ingestion and daily review against your data volume and freshness needs.

## Forecast and decide

Regularized logistic regression estimates the probability of at least one read over the next 28 days. It uses four weekly read counts, active days, recency, peak daily reads, and size from the preceding 28 verified days. The trainer compares against historical active-week frequency, fits on training dates only, selects regularization on validation, and reports average precision and Brier score on a later test partition. This experiment uses synthetic objects and is separate from the namespace benchmark.

Before relying on probabilities for company data, train and calibrate on finalized object logs and replay against always-Standard and inactivity using measured workloads. Compare calibration, costs after restores, and missed retrieval objectives. Test gradient-boosted trees as a challenger once there is enough labeled history. If restore volumes vary materially, add a separate forecast of restore counts and bytes. Embeddings and retrieval-augmented generation do not supply the structured read history this model needs.

The cost engine checks holds, retrieval delay, minimum duration, retention, and regional rates. Supply a restore workload for the same decision window or a declared scenario. The pilot queue tests whether one extra full restore with a two-day copy erases first-month savings. The sample model is opt-in and advisory. Its probabilities cannot override cost or policy checks. The worker requires inventory metadata no older than 24 hours and returns a JSON review queue. The website shows next steps and estimates for interactive analyses.

## Synthetic demo

Run from the repository folder in PowerShell. The trainer uses requirements-forecast.txt.

```powershell
.\.venv\Scripts\python.exe .\train_object_forecast.py
.\.venv\Scripts\python.exe .\aws_object_pipeline.py --db .\output\aws-pilot-sample.sqlite3 ingest --inventory .\examples\external-recommendation\aws-inventory.csv --start 2026-11-03T00:00:00Z --end 2026-12-01T00:00:00Z --logs .\examples\external-recommendation\cloudtrail-sample.json --certify-complete
.\.venv\Scripts\python.exe .\aws_object_pipeline.py --db .\output\aws-pilot-sample.sqlite3 score --inventory .\examples\external-recommendation\aws-inventory.csv --inventory-as-of 2026-12-01T00:00:00Z --decision 2026-12-01T00:00:00Z --policy .\examples\external-recommendation\aws-policy.csv --restore-workload .\examples\external-recommendation\aws-restore-workload.csv --synthetic-model .\output\object-forecast\model.json
```

The commands write output/aws-decision-queue.json and output/object-forecast/metrics.json.

## Connect AWS and the private website queue

Choose one stable source prefix in us-east-1. Configure daily CSV Inventory for current versions with Size, Storage class, and Last modified date. Include legal-hold status for Object Lock storage and provide the independent policy CSV and restore scenario. Configure CloudTrail to deliver read data events for the selected bucket and prefix to a separate log location. Use the actual regional path before its date folders for the trail prefix, including the organization/account path when applicable. [Inventory manifest format](https://docs.aws.amazon.com/AmazonS3/latest/userguide/storage-inventory-location.html) · [CloudTrail delivery paths](https://docs.aws.amazon.com/awscloudtrail/latest/userguide/get-and-view-cloudtrail-log-files.html)

Use an existing Windows AWS profile that can assume the approved role. Grant the role s3:ListBucket restricted to the Inventory manifest and regional CloudTrail prefixes, s3:GetObject restricted to the Inventory manifests, CSV shards and scoped CloudTrail delivery files, and kms:Decrypt only for the relevant keys if SSE-KMS is in use. No source-object access, storage-class changes, or Lifecycle writes are needed. If using AWS IAM Identity Center, renew the session when its credentials expire. The scheduled task uses the signed-in Windows account and stops when credentials cannot refresh.

Copy the [collector configuration](../templates/external/aws-pilot-config.example.json) under ignored output/ and fill in the real names. Provide current policy metadata for each object. Add restore_workload for verified cost comparisons, using the version 1 restore workload schema. Add verified_from and finalized_through only after the source owner reconciles a continuous observation window. Without those fields the collector imports reads and reports unknown coverage. Advance finalized_through as data is reconciled. The scheduled collector checks the most recent 35 delivery days unless configured otherwise and reads only newly delivered filenames.

For private website publication, configure ARCHIVAL_PILOT_OWNER to the registered account's exact username and use a generated ARCHIVAL_PILOT_TOKEN of at least 32 characters in the web server environment. Apply the Django migration and use the exact HTTPS /api/pilot/publish endpoint as publish_url in the collector config. Give the Windows collector the same token through a user-protected file, never through Git or chat. The website persists only the latest generated report and shows **Archive review queue** to the configured owner. Company object identifiers and derived estimates are stored on that host. Confirm the host is approved for that data before enabling publication.

```powershell
.\.venv\Scripts\python.exe -m pip install -r .\requirements-aws-pilot.txt
Read-Host 'Pilot publication token' -AsSecureString | ConvertFrom-SecureString | Set-Content .\output\pilot-token.dpapi
.\scripts\run-aws-pilot.ps1 -Config .\output\aws-pilot.json -ProtectedToken .\output\pilot-token.dpapi
.\scripts\register-aws-pilot.ps1 -Config .\output\aws-pilot.json -ProtectedToken .\output\pilot-token.dpapi
```

For a local-only check, omit publish_url and ProtectedToken. The registration command schedules a run every 15 minutes while the Windows user is signed in. Run the collector manually and check its queue before registering the task.
