# Multi-seed S3 replay benchmark

## Fixed run design

Run each of three predeclared synthetic scenarios with seeds **42, 43, 44, 45, and 46**. Each scenario-seed pair generates its inventory and event sequence once, then supplies that same workload to all four replay policies. The price snapshot is the checked-in December 11, 2026 `us-east-1` configuration. All settings follow the [audited replay protocol](s3-policy-replay.md), including the 30-day age and inactivity thresholds, 30-day cost-aware lookback and 90-day cost comparison, 300-minute Standard restore, and two-day restored copy.

| Scenario | Five equally sized cohorts |
| --- | --- |
| Cold-heavy | Three independent sparse-read cohorts, one periodic cohort, and one seasonal cohort. |
| Bursty | Two independent weekly-burst cohorts, one seasonal cohort, one late-burst cohort, and one hot cohort. |
| Mixed | One each of hot, weekly-burst, seasonal, periodic, and sparse. This is the existing audited generator. |

Each run lasts 150 days and starts with 60 objects in Standard. Each cohort includes four replicas at each of 64 KiB, 1 GiB, and 100 GiB. Replica ages are 0, 15, 30, and 45 days at the start. Replica 0 is deleted on day 95. Replica 1 has 60 days of guaranteed retention. Replicas 2 and 3 respectively have a 60-minute retrieval limit and a hold. Other limits and guarantees are 300 minutes and 180 days.

Hot objects receive one to three reads daily. Weekly bursts have five reads on one replica-specific day each week. Seasonal objects receive three reads a day on days 70–84. Periodic objects receive one read every 21 days. The late-burst cohort follows the periodic pattern except on days 40–64, when it receives four reads daily. This tests how an archival decision based on modest periodic demand responds to a later rise in reads. Sparse objects have a 1.5% daily read probability. The seed controls sparse-read occurrences, hot-read counts, and within-day timing. Reads clustered on a day begin at a seeded offset and are 20 minutes apart.

## Comparison and exports

Compare estimated costs **including outstanding commitments**. Savings are the matched always-Standard cost minus policy cost, in USD and as a percentage of the matched baseline. Paired cost difference is policy cost minus the matched fixed-inactivity cost, in USD. Positive savings favor the policy. A positive paired difference favors fixed inactivity. Report the median, minimum, and maximum of the paired observations within each scenario and across all 15 runs.

Determine the cheapest policy from the commitment-inclusive total at the same ten-decimal precision as the replay export. Count every tied minimum in the cheapest count and record sole wins separately. Keep every run, including negative savings and higher costs than fixed inactivity. The separate cost-aware losses file includes every run where cost-aware exceeds the cheapest policy.

The per-run export retains all audited replay fields. The aggregate includes total restore waits and median and range of per-run wait minutes, plus counts of restores, missed retrieval targets, workload retention and hold breaches, and policy-action violations. These are descriptive results for the specified synthetic scenarios.
