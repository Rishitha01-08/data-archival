# AWS S3 benchmark rate audit

Benchmark region is US East (N. Virginia), `us-east-1`. USD list prices were checked on December 11, 2026. The [regional AWS Price List offer 20261210175531](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonS3/20261210175531/us-east-1/index.csv) was published December 10, 2026. Its rows cited below are effective December 1, 2026. The other regional source is the [AWS Storage Blog, October 21, 2024](https://aws.amazon.com/blogs/storage/analyze-access-patterns-and-use-the-most-cost-effective-amazon-s3-storage-class/). The table records the source date for each rate.

| Storage class | Charge | Rate and unit | Retrieval option | AWS source |
| --- | --- | --- | --- | --- |
| Standard | Storage, restored copies and Standard-rated metadata | $0.023 per GB-month | — | Regional offer, Dec 2026, `WP9ANXZGBYYSGJEA`, first 50 TB |
| Standard | GET | $0.0000004 per request | — | Regional offer, Dec 2026, `ZWQ6Q48CRJXX4FXE` |
| Glacier Flexible Retrieval | Storage and archive-rated metadata | $0.0036 per GB-month | — | Regional offer, Dec 2026, `ZGASJWMFVH7NM8RK` |
| Glacier Flexible Retrieval | GET | $0.0000004 per request | Standard restore | Regional offer, Dec 2026, `MCSM8FJDHGJSZXJQ` |
| Glacier Flexible Retrieval | Restore request | $0.00005 per request | Standard restore | Regional offer, Dec 2026, `XMSYDEX5BP3Q5UJE` |
| Glacier Flexible Retrieval | Retrieved bytes | $0.01 per GB | Standard restore | Regional offer, Dec 2026, `RWFBVGMQR3SY34J8` |
| Glacier Flexible Retrieval | Lifecycle transition into class | $0.00003 per request | — | Regional offer, Dec 2026, `M2EZ4Q623R8XZ29A` |
| Glacier Flexible Retrieval | Early exit, prorated | $0.0036 per GB-month | — | Regional offer, Dec 2026, `AVHPNKWHP35GZ5ZH` |
| Glacier Deep Archive | Storage and archive-rated metadata | $0.00099 per GB-month | — | AWS Storage Blog, Oct 2024, Table 2 |
| Glacier Deep Archive | GET | $0.0000004 per request | Standard restore | Regional offer, Dec 2026, `WDAC2WRXVNRSNQS6` |
| Glacier Deep Archive | Restore request | $0.00010 per request | Standard restore | AWS Storage Blog, Oct 2024, Table 1 |
| Glacier Deep Archive | Retrieved bytes | $0.02 per GB | Standard restore | Regional offer, Dec 2026, `XEWBRUYWR8PSDPD3` |
| Glacier Deep Archive | Lifecycle transition into class | $0.00005 per request | — | Regional offer, Dec 2026, `GQYN2VTWYJQVTWHQ` |
| Glacier Deep Archive | Early exit, prorated | $0.00099 per GB-month | — | Oct 2024 storage rate above and the [AWS pricing proration rule](https://aws.amazon.com/s3/pricing/), checked Dec 2026 |

The regional offer lacks a current standalone match for Deep Archive storage, the Standard restore request, and the early-exit rate. The table retains AWS's published reference values for audit. The estimator treats those rates as unresolved and excludes any candidate that needs them. Reports list the required missing rates under `pricing_unverified`. For the demo, Deep Archive requires verified storage and Standard restore request rates. An early-exit rate is only needed to estimate an early exit. If the current class cannot be priced, the report returns `insufficient_pricing` with an empty ranking and no recommended class.

## Scope and billing model

The first comparison uses S3 Standard (`STANDARD`), Glacier Flexible Retrieval (`GLACIER`), and Glacier Deep Archive (`DEEP_ARCHIVE`). **Standard-IA is excluded** to keep this comparison focused on Standard versus restore-required archive classes. In either archive tier, the benchmark uses Standard retrieval without Batch Operations. Standard storage and GET rates include the stated volume-tier assumption. No AWS credentials are needed.

- Each verified read event represents one billable GET. A standard archive restore is billed independently of GETs on the temporary copy. Additional actions billed as GETs, such as a repeated restore on an already restored object, can be entered separately.
- Retrieval-byte charges use bytes restored. Temporary copy storage uses the sum of billable copy bytes × billed days, priced at the Standard storage rate. A copy may serve multiple GETs. The original archive and its 32 KiB archive-rate and 8 KiB Standard-rate metadata are billed separately. [S3 restore behavior](https://docs.aws.amazon.com/AmazonS3/latest/userguide/restoring-objects.html) · [S3 pricing and units](https://aws.amazon.com/s3/pricing/)
- Activity is scaled to 30 days. One transition charge applies when moving to a new class. The model omits egress, taxes, discounts, and unrelated requests.
- The current class must complete its 90-day Flexible Retrieval or 180-day Deep Archive minimum before a move is recommended. The report estimates the early-exit payload charge as GB × early-exit rate × remaining days ÷ 30. Charge estimates use UTC dates and a 30-day model month. AWS describes the remaining-period charge separately from normal storage. The payload estimate leaves the treatment of archive metadata on early exit unverified. The destination's minimum storage duration must fit the guaranteed retention. [S3 pricing and minimum durations](https://aws.amazon.com/s3/pricing/)

## Restore workload

Pass `--restore-workload` with the [S3 restore workload template v1](../templates/external/s3-restore-workload-v1.csv). Provide one row per object when an archive class is being priced. All measures refer to the same analysis window and use the same modeled workload across eligible archive candidates. Set `basis` to `observed` for measured totals or `scenario` for explicitly specified counterfactual assumptions.

| Field | Meaning |
| --- | --- |
| `restore_requests` | Number of Standard restore requests that are billed as restores. |
| `retrieved_bytes` | Bytes charged for those restores. |
| `restored_copy_byte_days` | Sum of billed temporary-copy byte-days. Include the actual billed duration or declare it in the scenario. |
| `additional_get_requests` | Billable GET-equivalent actions outside the verified read events. |

All four fields require nonnegative whole numbers, including explicit zeroes. The v1 access logs contain read events and coverage declarations. Restore request counts, retrieved byte counts and copy durations are missing from those logs. An archive quote with missing workload inputs or rates reports `insufficient_data`. The demo is a scenario with one restore of 100 GiB, one GET and two billed copy days.
