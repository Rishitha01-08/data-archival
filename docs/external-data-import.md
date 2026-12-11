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

- `observed_read_count` counts unique submitted reads in the window for every object.
- `verified_read_count` contains that count when declared complete coverage spans the full window. A value of `0` represents verified zero reads under that declaration.
- `verified_read_count` is `null` if coverage is unknown or covers only part of the window. An observed count of zero in that case leaves the true count unknown. Version 1 can describe at most one continuous complete interval per object. Never span a gap with a complete interval.

The validation report records status, row-level validation errors, retained and excluded unique event counts, duplicates removed, and, on success, counts of verified-zero and unknown-coverage objects. Invalid input exits with status 1 and writes a report without publishing a new dataset. In a reused output folder, any dataset from an earlier successful run is still present. Use the report status to determine whether the current upload succeeded.

## Web API integration

Call `import_external.import_dataset(inventory, events, window_start=..., window_end=...)` with decoded text streams opened using `newline=""` and UTF-8 with optional BOM handling (`utf-8-sig`). The function returns `(dataset, report)` and performs no file writes. When validation fails, `dataset` is `None`. The CLI and any future upload handler can both use this function for schema validation, timestamp normalization, event joins, deduplication, and coverage accounting.
