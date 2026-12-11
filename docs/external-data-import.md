# External dataset CSV format, version 1

Export an inventory of objects and a log with one row per observed object read. The format uses provider-independent IDs. Keep them stable and unique within the upload, including across buckets or containers if they are combined. Both files use UTF-8 with comma-separated fields and a header. Column order may vary. Every data row must set `schema_version` to `1`. Copy the templates and replace the sample rows.

## Object inventory

[Object inventory template v1](../templates/external/object-inventory-v1.csv)

| Column | Meaning |
| --- | --- |
| `schema_version` | Format version, `1`. |
| `object_id` | Required case-sensitive ID with no surrounding whitespace. One row per ID. |
| `size_bytes` | Required nonnegative whole number of bytes. |
| `coverage_status` | Required. Use `complete` if the log captures every read for this object during the declared coverage interval. Use `unknown` when completeness cannot be asserted. |
| `coverage_start` | Inclusive coverage start. Required for `complete` and blank for `unknown`. |
| `coverage_end` | Exclusive coverage end. Required for `complete` and blank for `unknown`. Must be later than the start. |

Declare a continuous interval only when it has no gaps in read capture. Coverage describes the submitted log for each object and is asserted by the uploader. Even an empty event file can support verified zero reads when complete coverage is declared. An empty event file still needs its header.

## Access events

[Access events template v1](../templates/external/access-events-v1.csv)

| Column | Meaning |
| --- | --- |
| `schema_version` | Format version, `1`. |
| `event_id` | Required case-sensitive read-event ID with no surrounding whitespace. Reuse the same ID when the same event appears in multiple exports. |
| `object_id` | Required ID from the inventory. |
| `accessed_at` | Required timestamp of the observed read. |

Use timestamps such as `2026-11-10T13:45:00Z` or `2026-11-10T15:45:00+02:00`, with seconds and an explicit UTC offset. Fractional seconds may use one to six digits. The unknown offset `-00:00` is invalid. The importer converts timestamps to UTC. Repeated event IDs with the same object and UTC instant are counted once. A repeated ID with conflicting values or an unmatched object ID fails validation. Distinct event IDs at the same instant are distinct reads.

## Analysis window and outputs

Supply an inclusive `window_start` and exclusive `window_end` with each upload. The CLI accepts them as `--window-start` and `--window-end`. The importer validates and deduplicates the full event input, then retains reads in the analysis window. The normalized JSON contains the inventory and retained events linked by `object_id`.

On the website, select the first and last calendar days in UTC. The preview includes both days. Suggested dates come from the shared full UTC days in complete inventory coverage records. If there are no shared full days, the website uses the dates of the earliest and latest valid read timestamps. This fallback does not establish log coverage. Objects whose logs do not span the chosen period still have unknown coverage.

- `observed_read_count` counts unique submitted reads in the window for every object.
- `verified_read_count` contains that count when declared complete coverage spans the full window. A value of `0` represents verified zero reads under that declaration.
- `verified_read_count` is `null` if coverage is unknown or covers only part of the window. An observed count of zero in that case leaves the true count unknown. Version 1 can describe at most one continuous complete interval per object. Never span a gap with a complete interval.

The validation report records status, row-level validation errors, retained and excluded unique event counts, duplicates removed, and, on success, counts of verified-zero and unknown-coverage objects. Invalid input exits with status 1 and writes a report without publishing a new dataset. In a reused output folder, any dataset from an earlier successful run is still present. Use the report status to determine whether the current upload succeeded.

## Web API integration

Call `import_external.import_dataset(inventory, events, window_start=..., window_end=...)` with decoded text streams opened using `newline=""` and UTF-8 with optional BOM handling (`utf-8-sig`). The function returns `(dataset, report)` and performs no file writes. When validation fails, `dataset` is `None`. The CLI and any future upload handler can both use this function for schema validation, timestamp normalization, event joins, deduplication, and coverage accounting.

## Storage policy and recommendations

Join the normalized dataset to the [storage policy template v1](../templates/external/storage-policy-v1.csv) by `object_id`. The inventory and event templates are also version 1 and retain their original schemas. Supply one policy row per inventory object.

| Column | Meaning |
| --- | --- |
| `schema_version` | Format version, `1`. |
| `object_id` | Exact case-sensitive inventory ID. |
| `provider` | Adapter identifier. Use `aws-s3` for S3. |
| `region` | Provider region code, such as `us-east-1`. |
| `current_storage_class` | Provider class code. |
| `class_entry_date` | UTC date in `YYYY-MM-DD` when the object entered its current class. Required for S3 `GLACIER` and `DEEP_ARCHIVE`. |
| `on_hold` | `true` or `false`. A held object stays in its current class. |
| `minimum_retention_days` | Nonnegative whole number of days the object is guaranteed to remain stored from the decision date. Limits entry into classes with a longer minimum billing duration. |
| `maximum_retrieval_minutes` | Nonnegative whole number of minutes allowed for modeled retrieval delay. Use `0` for classes that need no restore. |

The analysis window ends at the decision time. Recommendations use only verified reads from that window. Missing policy values, incomplete window coverage, and unsupported providers or classes produce an `insufficient_data` row and no proposed move. Candidates with missing or unresolved required rates are marked `pricing_unverified` and excluded from the ranking. If the current class has unresolved required rates, the comparison reports `insufficient_pricing`. Duplicate and unmatched policy IDs fail the command.

The local engine accepts a mapping of provider adapters. Each adapter supplies eligibility and cost quotes, and the engine applies holds and chooses the lowest first-month estimate. Ties favor staying. The S3 adapter models the Lifecycle paths from `STANDARD` to `GLACIER` or `DEEP_ARCHIVE`, and from `GLACIER` to `DEEP_ARCHIVE`. It models the default 128 KiB transition threshold and waits for the current class's minimum billing duration to elapse. For Standard restores, it screens against 300 minutes for Flexible Retrieval and 720 minutes for Deep Archive. These are typical planning times, and actual restores can take longer. [S3 Lifecycle transition rules](https://docs.aws.amazon.com/AmazonS3/latest/userguide/lifecycle-transition-general-considerations.html) · [S3 restore options](https://docs.aws.amazon.com/AmazonS3/latest/userguide/restoring-objects-retrieval-options.html)

The [AWS S3 benchmark rate audit](aws-s3-benchmark-rates.md) records the sources, units, billing assumptions, and supported tiers. Supply the [restore workload CSV](../templates/external/s3-restore-workload-v1.csv) when pricing archive classes. The command uses the selected regional snapshot for every estimate, including retrospective windows.

The [synthetic price fixture](../fixtures/synthetic-aws-s3-prices.json) is labeled and used by tests. The README demo uses the public price snapshot and makes no AWS calls.
